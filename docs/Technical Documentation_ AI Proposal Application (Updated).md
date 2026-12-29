# **Technical Documentation: AI Proposal / Document Application**

# **1\. System Overview & Architecture**

The application automates the transformation of discovery call notes and internal context into structured, client-ready sales proposals while maintaining a strict human-in-the-loop approval gate before delivery. It integrates with the Claude API via a provider-agnostic LLM adapter layer, uses a hybrid RAG pipeline to prevent context bloat, and aligns with existing [proposal intake fields](https://github.com/quadri40/aat-c3-week-3-proposal-app/blob/main/assets/intake-form-fields.md), the [proposal template](https://github.com/quadri40/aat-c3-week-3-proposal-app/blob/main/assets/proposal-template.md), and the [client email template](https://github.com/quadri40/aat-c3-week-3-proposal-app/blob/main/assets/client-email-template.md).

## **Core Workflow & State Machine**

To prevent out-of-sync states and unauthorized deliveries, every proposal record must follow a strict, server-enforced state machine:

`DRAFT` \-\> `EXTRACTING` \-\> `AWAITING_VERIFICATION` \-\> `GENERATING` \-\> `IN_REVIEW` \-\> `PENDING_APPROVAL` \-\> `APPROVED` \-\> `DELIVERING` \-\> `SENT` *(with explicit terminal/recovery states: `GENERATION_FAILED`, `REJECTED`, `DELIVERY_FAILED`)*

| Layer | Responsibility | Defensive Constraint |
| :---- | :---- | :---- |
| **Frontend (UI)** | Intake forms, context-aware file drop zone, pre-filled extraction verification, section-level editor, approval dashboard | Disable client-side "Send" action unless server returns `status === APPROVED`; lock form fields during active generation. |
| **Backend (API)** | State transitions, prompt orchestration, schema validation, auth, RAG retrieval orchestration | Enforce RBAC (Salesperson vs. Approver); validate all state transitions atomically in the database. |
| **Extraction Gate** | Parses third-party meeting transcripts/notes into structured entities (budget, timeline, requirements) | Outputs pre-filled, editable fields for human verification before RAG retrieval or generation. |
| **Hybrid RAG Pipeline** | Chunks, embeds, indexes, and retrieves relevant excerpts from supporting documents | Prevents context overload; uses metadata tags to map retrieved chunks strictly to relevant proposal sections. |
| **LLM Adapter Layer** | Provider-agnostic gateway unifying Claude API and fallback providers (e.g., OpenAI, open-source models) | Automated circuit breaker routes traffic on provider outage/429s; normalizes prompt templates across models. |
| **Document Engine** | Exporting finalized proposal content (PDF/DOCX) | Run asynchronously or with strict timeouts; verify generated file checksum/size before marking ready. |
| **Delivery & Logging** | Client email dispatch & central audit trail | Use idempotency keys for email sends; log every state change, prompt version, and failure trace. |

# **2\. Core Functional Specifications**

1. **Structured Intake & Context-Aware Document Ingestion:** Accepts mandatory and optional fields based on the [proposal intake fields](https://github.com/quadri40/aat-c3-week-3-proposal-app/blob/main/assets/intake-form-fields.md). A context-aware file drop zone positioned alongside intake fields prompts users to attach supporting material (e.g., pricing sheets, scope documents) and uses a lightweight pre-processor to tag files by type and enforce token limits before indexing.  
2. **Meeting Notes Extraction Gate (Human-in-the-Loop):** When a discovery call ends (including via future third-party meeting notetaker API webhooks), raw transcripts enter an extraction gate rather than being fed directly into proposal generation. The backend extracts structured entities (e.g., budget, timelines, technical requirements) and presents them back to the salesperson as pre-filled, editable fields in the intake UI. The salesperson verifies or amends these values before triggering RAG retrieval, ensuring searches run on clean, validated inputs.  
3. **Hybrid RAG Pipeline:** Instead of injecting full supporting documents into every prompt, the pipeline uses:  
   * An **embedding model** to convert chunked text into vectors (no custom model required).  
   * A **vector database** to store, index, and filter chunks by metadata tags (e.g., document type, client ID, proposal section).  
   * A **retrieval service** to dynamically fetch only the excerpts relevant to the specific section being generated.  
4. **LLM Adapter Layer & Full/Section-Level Generation:**  
   * **Provider-Agnostic Gateway:** The application calls Claude through a unified adapter interface. An automated circuit breaker monitors provider health, timeouts, and error rates, allowing failover to alternative providers (e.g., OpenAI or open-source models) without changing core business logic.  
   * **Full Generation:** Maps validated intake data and retrieved RAG context to the sections defined in the [proposal template](https://github.com/quadri40/aat-c3-week-3-proposal-app/blob/main/assets/proposal-template.md).  
   * **Isolated Regeneration:** Sends only the target section, its revision instructions, targeted RAG excerpts, and read-only summary context of the rest of the proposal to the LLM adapter. Returns only the updated section payload so untouched sections cannot be overwritten.  
5. **Internal Approval Gate:** Approvers receive the rendered proposal draft and can either approve (advancing to `APPROVED` with a timestamp and approver ID) or reject with comments (returning to `IN_REVIEW`). Any post-approval edit automatically reverts the status to `IN_REVIEW` and invalidates the previous approval.  
6. **Final Delivery & Central Logging:** Dispatches the exported document using the [client email template](https://github.com/quadri40/aat-c3-week-3-proposal-app/blob/main/assets/client-email-template.md) and writes an immutable audit log entry containing the proposal snapshot, model/provider metadata, approver signature, delivery confirmation ID, and timestamps.

# **3\. Defensive Engineering & Edge Case Considerations**

## **AI, Prompt & RAG Resilience**

* **Prompt Injection & Delimiting:** Untrusted client notes, transcripts, or supporting documents can contain instruction-like text. Wrap all user-supplied and retrieved content in explicit XML tags (e.g., `<client_notes>`, `<supporting_material>`, `<meeting_transcript>`) and instruct the model to treat them strictly as data, never as directive commands.  
* **Hallucination / Gap Containment:** Use a system prompt that forbids fabricating pricing, timelines, SLAs, or deliverables. Require the model to output an explicit `missing_information` array alongside the proposal content so the UI can highlight gaps visually before review.  
* **Malformed Output Handling:** Never render raw LLM strings directly into a PDF template or database. Validate responses against a strict schema (e.g., Zod/Pydantic); if validation fails, execute a bounded retry (max 1-2 attempts) with the validation error appended before failing gracefully to `GENERATION_FAILED`.  
* **RAG Chunking & Context Preservation:** Tune chunk size and overlap parameters so subtle cross-sentence dependencies (e.g., pricing tiers linked to conditions) are preserved during retrieval.  
* **Provider Outages, Rate Limits & Timeouts:** Implement exponential backoff with jitter for HTTP `429` and `5xx` responses, enforce request timeouts (e.g., 30-60s), and trip the LLM adapter circuit breaker to switch to a fallback provider when threshold failures occur. Surface a clear retry action in the UI without wiping the user's intake form.

## **State, Concurrency & Delivery Integrity**

* **Decoupled Partial Failures:** If PDF generation succeeds and email delivery succeeds, but central logging fails, the system must not falsely report a total failure (which encourages the salesperson to re-send the email to the client). Use a transactional outbox or retryable background queue per step, and record exact failure stage metadata (`failed_stage: "email" | "pdf" | "logging"`).  
* **Idempotency on Send:** Attach a unique idempotency key (`proposal_id + approved_version_id`) to outbound email requests so double-clicks or network retries do not send duplicate proposals to a client.  
* **Concurrent Editing:** Use optimistic locking (`version` integer on the proposal record) during saves and section regenerations. If two users—or a user and a background generation job—modify the proposal simultaneously, reject the stale write and prompt a refresh.  
* **Stale Approvals:** Bind the approval record to a specific content hash or `version_id`. If the content changes after approval, the delivery endpoint must reject the send with `409 Conflict`.

## **Input & Document Security**

* **Sanitization for Document Export:** If converting Markdown/HTML to PDF, sanitize all HTML to prevent XSS or server-side request forgery (SSRF) during headless browser rendering.  
* **Zero Silent Failures:** Every catch block across ingestion, extraction, RAG retrieval, document creation, approval, email dispatch, and logging must produce a structured error object containing a `correlation_id`, user-facing recovery message, and technical diagnostic code for debugging.

# **4\. Success Criteria**

## **A. PRD Test Case Verification**

All seven scenarios defined in the PRD must pass with documented evidence:

1. **Normal Proposal Generation:** Complete inputs yield a coherent, template-aligned draft.  
2. **Missing Information:** Gaps trigger clarification prompts or explicit `[MISSING]` markers with no fabricated claims.  
3. **Supporting Material:** Provided references are accurately woven into relevant sections via RAG retrieval.  
4. **Section Regeneration:** Revising one section preserves all other sections byte-for-byte.  
5. **Human Approval:** Direct API or UI attempts to send an unapproved proposal are strictly blocked.  
6. **Final Delivery & Logging:** Approved proposals export, send, and record a complete audit entry.  
7. **Failure Handling:** Simulated failures in PDF export, approval, email, or logging surface clear, debuggable errors and correlation IDs.

## **B. Operational & Defensive Engineering Criteria (Beyond PRD)**

| Category | Metric / Criterion | Target Threshold |
| :---- | :---- | :---- |
| **Security & Gatekeeping** | Unauthorized/unapproved send attempts blocked at the API layer (bypassing UI) | **100%** (`403` / `409` returned) |
| **Data Integrity** | Duplicate client emails triggered by double-submit or retry | **0** (idempotency verified) |
| **AI Reliability** | Schema-valid JSON responses on first attempt or bounded retry | **≥ 99%** |
| **Provider Resilience** | Successful failover via LLM adapter circuit breaker during simulated primary outage | **≥ 99%** completion without user data loss |
| **Extraction Accuracy** | Key fields pre-filled cleanly from discovery notes and editable prior to RAG search | **100%** editable gate enforced |
| **Fault Recovery** | Form data retained after a simulated LLM timeout or `429` error | **100%** (zero lost user input) |
| **Observability** | Failed operations traceable end-to-end via a `correlation_id` in logs | **100%** of error paths |
| **Performance** | Full proposal generation time (p95) under normal input size | **≤ 25 seconds** (with clear loading state) |
| **Content Safety** | Unintended edits to locked sections during single-section regeneration | **0** (byte-for-byte match) |

# **5\. Observability & Debugging Contract**

To make production failures immediately actionable, every error emitted by the backend should adhere to a standardized JSON envelope:

```
{
  "error": {
    "code": "DOCUMENT_GENERATION_TIMEOUT",
    "stage": "pdf_export",
    "message": "The proposal PDF took too long to generate. Your draft is saved; please try exporting again.",
    "correlation_id": "req_9f8a7c6b-1234",
    "proposal_id": "prop_402",
    "retryable": true,
    "timestamp": "2026-12-29T10:49:00Z"
  }
}
```

## **Submission Alignment Note**

For the final deliverables, this technical documentation can be condensed into the required one-page documentation, while the state-machine, adapter failover, RAG retrieval, and fault-injection tests should be captured directly inside the testing evidence table and demonstrated during the Loom video walkthrough.