# Build Decisions: AI Proposal Application

Status: **confirmed 2026-12-29**, delivery due 2027-01-01

This records what was decided while reviewing the technical document. Where the two disagree, this file wins. Section 9 lists defaults that were confirmed with the record but not discussed one by one.

## 1. Scope

- Build the full technical specification, plus the seven PRD scenarios.
- No grading rubric is known. The target is a production-ready product with realistic edge cases and defensive engineering.
- Fictional client data only, stated in the UI. Controls are built as if real data were coming, with a documented go-live checklist.
- Code goes to the owner's own repository, not `quadri40/aat-c3-week-3-proposal-app`.

**Production ready includes:** automated tests on every push, database migrations, health checks, login rate limits, structured logs, a tested backup restore, and the [go-live checklist](go-live.md).

**Excluded, and documented as such:** single sign-on, multiple companies, malware scanning, OCR, multi-region hosting, load testing, DOCX export, e-signature, and a client accept button.

## 2. Stack and hosting

| Part | Decision |
| --- | --- |
| Frontend | Next.js with TypeScript |
| Backend | FastAPI |
| Database | Postgres with pgvector |
| Jobs | Queue in Postgres, with a separate always-on worker. No Redis |
| Hosting | Fly.io. The web and API servers may sleep when idle |
| Hosting budget | $10 total for a limited period |
| AI testing budget | Separate, $15, enforced by the app alongside a daily cap. A model call that gets no answer counts at a high estimate, marked `unknown`, because it may still be charged |

Fly offers spending alerts but no documented hard cap, so hosting spend must be watched and the app shut down on time.

## 3. People and permissions

This is how the app works today. Section 12 holds the agreed replacement, which is being built in steps.

| Role | Can do |
| --- | --- |
| Salesperson | Create, edit, generate, submit, withdraw and send their own proposals |
| Approver | Take any proposal from a shared queue, then approve or reject with a comment |
| Manager | Read every submitted proposal, see who is working on what, and confirm new approvers and managers |
| Admin | Manage users, model settings and the company library |

- Accounts are seeded, or added by an Admin. There is no public signup. Reviewers get demo credentials.
- An Admin sees a new password once and passes it on. Suspending or turning off an account, changing its role or resetting its password signs that person out. Admins can't change their own account.
- An Admin asks for the Approver or Manager role, and a Manager who isn't involved confirms it within 7 days. The database insists on two different people. Taking a role away needs only an Admin.
- The first Manager comes from a command run on the server, which is logged. The name it logs is only what was typed.
- While the owner is working on a proposal, Managers see only the client, owner, status and history. If it was sent back, Managers and the approver who decided can still read that version, but not the rework.
- One person can hold any mix of roles. Someone with open work can gain roles, but must stay a salesperson.
- An Admin can suspend anyone else at once. Client links keep working. If the person has open work, Managers get an email, and each proposal is on their home page until it is moved or closed.
- Turning an account off, or taking Salesperson away, is refused while the person has open work: a proposal not sent yet, or a client link that still works. Sent proposals whose links no longer work don't count, and Managers and Approvers can still read them.
- Managers can only be turned off, or lose the role, while there is another active Manager. An Admin can't change their own account, so one always remains.
- Seeing a proposal as an approver never allows changing it, or opening its notes and files. Only its owner can.
- Nobody can approve a proposal if they have owned it or submitted any revision of it, whatever their roles. The server enforces this. If that leaves no active approver, submitting still works, the salesperson sees a warning, and Managers get an email and an alert on their home page.
- A Manager can move a proposal to another active salesperson. All its revisions move together, and client links and a waiting approval request carry on. Managers can also turn off any client link.
- Approvers are alerted by email. Approval does not send; the owning salesperson presses Send.

## 4. Proposal lifecycle

`DRAFT` -> `EXTRACTING` -> `AWAITING_VERIFICATION` -> `GENERATING` -> `IN_REVIEW` -> `PENDING_APPROVAL` -> `APPROVED` -> `DELIVERING` -> `SENT`

Recovery states: `GENERATION_FAILED`, `DELIVERY_FAILED`, `DELIVERY_UNCERTAIN`

- The form is the source of truth and call notes are optional. Without notes, `DRAFT` goes straight to `GENERATING`.
- Extraction fills only empty fields, and never price or timeline (section 11). Conflicts are shown for the salesperson to resolve, and block generating until they are.
- Price and timeline found in call notes must be word-for-word quotes, checked by code. They are shown beside the form, and a person enters the figures (changed 2026-12-30).
- Call notes can only be read before the first draft. Approvers can't see them.
- Rejection is a recorded event with a required comment, and the status returns to `IN_REVIEW`.
- Content is locked in `PENDING_APPROVAL`. The salesperson can withdraw it.
- Editing an approved proposal cancels the approval and returns it to `IN_REVIEW`.
- `SENT` is permanent. Later changes create a new revision that needs fresh approval.

## 5. Generation

- Client name, client email, company name and needs summary are required before generating.
- Other gaps are marked `[MISSING]`. Any unresolved marker blocks submission for approval, with no override.
- Code lays out price and timeline from what a person entered, and works out the total. The AI never writes or rewrites them.
- Deliverables may only expand on the recommended services. The approach may be AI-drafted, and is labelled as AI-proposed for reviewers.
- No model is hardcoded. An Admin sets model, effort and fallback separately for extraction, generation and regeneration, from a tested list. API keys stay in server secrets.
- Starting default: Claude Opus 5.6, which requires 30-day data retention. Fallback: OpenAI.
- **Switching to the backup:** any provider error left after retries, including a rejected key, moves the request to the backup, which must be from another provider. An answer that fails our own checks doesn't.
- After three failures in a row, the main provider is skipped for two minutes and then tried again. It is never skipped when there is no backup.
- Without an OpenAI key there is no backup, and the Admin page says so.
- Each draft records its provider, model and prompt version. Reviewers see when the fallback wrote it.

### Supporting material

- Files: PDF, DOCX, TXT and Markdown, up to 10 MB each and five per proposal. Scanned PDFs are rejected with a clear message.
- Two separate search pools: files private to each proposal, and an Admin-managed library of non-client-specific material. Past client proposals are never searchable.
- Embeddings: Voyage `voyage-4`, stored in pgvector. Search compares every passage, because each proposal has too few for an index to help.
- An uploaded file is deleted once its text has been read. Only the text and the file's name are kept.
- Client name, client email, company name and salesperson name must be filled in before files can be added, so we know what to mask.
- The AI gets the closest passages, up to about 14,000 characters from the client's files and 5,000 from the library. Reviewers see which files it was given.
- Sums of money that appear only in files, such as a client's budget, are refused in drafts.
- Client files that fit within the limit are given to the AI in full, without searching.
- When a proposal's files are over that limit, the form tells the salesperson that specific details help find the right parts. It is only guidance and blocks nothing.
- **Backup search (added 2026-12-29):** when Voyage can't be used, passages are found with Postgres full-text search instead, matching any shared word, under the same proposal isolation and limits. This includes a rejected key or request, which is also logged as an error for an admin. The spending limit still blocks.
- A file uploaded during an outage is usable straight away through the backup. Its vectors are filled in later by retries, then hourly.
- Limited search is never silent: it shows on the draft for the salesperson and reviewer, and is in the audit log. It stays on later versions of that draft.
- Notetaker webhook: one generic signed endpoint that creates a draft with the transcript. Tested with simulated calls.
- It uses the Standard Webhooks signature. The event names the salesperson by email, creates one draft however often it is sent, and alerts them. Nothing goes to the AI until they fill in the names and ask for it.

### Masking client details

Client identifiers are replaced with placeholders before any text leaves for Anthropic, OpenAI or Voyage, and restored afterwards by our own code.

- **Masked:** the known form values (client name, client email, company name, salesperson name) wherever they appear, plus emails and phone numbers found by pattern. This covers the form, call notes, uploaded files and regenerated sections.
- **Before extraction:** client name, client email, company name and salesperson name must be filled in before call notes can be extracted, so we know what to mask. Webhook drafts wait in `DRAFT` until someone fills them in.
- **Consistent:** the same value gets the same placeholder throughout a proposal. The mapping stays in our database, is never logged, and is deleted with the proposal content.
- **Where:** in the LLM adapter, so the fallback provider is covered too, and before text is embedded.
- **Restoring:** by code only, never by another LLM call. An altered or invented placeholder triggers the bounded retry, then `GENERATION_FAILED`. A missing one does so only in a section that requires it, because pricing or timeline may have no reason to name the client. An unrestored placeholder blocks submission for approval.
- **Not covered:** other names in free text, a company name shortened in a way we can't predict (such as "Acme" for "Acme Robotics"), and context that identifies a client indirectly. Automatic name detection is a go-live checklist item. Masked data is still personal data because it can be reversed.

## 6. Delivery

- Email goes through **Resend's API, not SMTP**. The API documents email IDs and duplicate handling; the SMTP docs leave both unclear.
- Sent from a verified subdomain of the owner's domain. A server-side allowlist limits recipients.
- Retries reuse one idempotency key and are safe for 24 hours. Sends still unresolved after that become `DELIVERY_UNCERTAIN` and need a person to check them.
- `SENT` means Resend accepted the email. Delivered and bounced are tracked separately through signed webhooks. A bounce alerts the salesperson.
- The client gets an unguessable link to the exact approved text. It expires after 30 days and can be revoked.
- The client page is plain: the proposal as a web page and a PDF download button, with no logo. The approver reads the same locked version.
- PDFs are never stored (changed 2026-12-29). Each download makes one from the locked version and keeps no copy. Each link allows 10 downloads in 10 minutes.
- Link access logs record time, link, browser type and a shortened IP address, and are deleted after 90 days. They are shown as "link accessed", because email scanners also open links.

## 7. Audit and data deletion

- The permanent audit log keeps IDs, timestamps, approver, model details and a content hash.
- Proposal content is stored separately and can be deleted without breaking the log.
- Retention periods go in the go-live checklist.

## 8. Evidence and plan

- **Quality:** about 10 fictional briefs, including incomplete, contradictory and prompt-injection cases. Automated checks cover exact price and timeline, marked gaps and invented claims. An AI judge scores relevance, clarity and tone. The owner scores at least five proposals to check the judge.
- **Reliability:** hundreds of failover runs against simulated outages, and about 30 live generations for schema validity and speed. Report actual counts, not a claimed 99%.
- **PRD:** an evidence table covering all seven scenarios.

| Day | Work |
| --- | --- |
| 1 (Dec 30) | Login, roles, intake, lifecycle, audit log, Claude generation with masking, first deployment |
| 2 (Dec 31) | Section editing, approval, PDF, email, files and RAG, extraction |
| 3 (Jan 1) | Failover, admin settings, webhook, failure tests, evaluation, documentation |

**If time runs short, cut in this order:** webhook, admin screens (falling back to config files), automatic failover. Never cut the approval gate, audit log, masking, error handling or evaluation.

## 9. Defaults not discussed

| Default | Reason |
| --- | --- |
| Submitting locks the text, names and date. Approval is tied to a hash of them, plus the PDF template version | The approver sees exactly the words the client will get. This proves the same text, not an identical file |
| A trial PDF is made at submission and thrown away | Problems surface before the client downloads |
| Sections are edited as Markdown | Simple to store, compare and sanitize |
| PDFs are made with WeasyPrint, with remote resources blocked | Lighter and safer than running a browser |
| Uploads sit in Postgres only until their text is read. Generated PDFs are not stored | The API and worker both need the upload. Keeping either would be extra copies of personal data |
| A failed extraction returns to `DRAFT` with the error shown | No typed input is lost |
| Quality pass mark: every automated check passes, and the AI judge averages at least 4 out of 5 | The spec sets no quality threshold |

## 10. Changes to the technical document

| Original | Now |
| --- | --- |
| Every proposal passes through `EXTRACTING` | Only proposals with call notes |
| `REJECTED` is a state | It is an event; status returns to `IN_REVIEW` |
| No state for an unknown send result | `DELIVERY_UNCERTAIN` added |
| Two roles | Admin added |
| Client details sent to providers as written | Known identifiers masked first, then restored by code |
| PDF or DOCX export | PDF only |
| The exported document is emailed | A link to a web page is emailed; the PDF is made on download and never stored |
| Immutable log holds the full proposal | It holds a hash; content is deletable |
| Targets of 99% or more | Actual run counts reported |

## 11. Offers, outcomes and the home page (added 2026-12-30)

The first drafts read well but left out what a client needs to say yes, and what we need to deliver.

**What a proposal contains**

- Nine sections: introduction, scope with what is not included, approach, deliverables each with "Done when", timeline, pricing, what we need from the client with our assumptions, how we'll measure success, and next steps.
- One-off projects only. Ongoing support can be offered as a priced option outside the total.
- Measures of success come only from goals the client stated. With none, the section is left out.
- No "Why us" section or case studies: we have no approved facts to put in them.

**Prices and dates**

- A person enters prices, payments and milestones as rows. Code adds up the total and splits the payments. The AI never sees them.
- Payments must add up to 100%. A price range can go in the notes instead of a fixed price, and counts as "no fixed price".
- Milestones count from the start of the work, because calendar dates go wrong when signing is late.
- An offer is open for up to 30 days from submission, the same as the client's link. The date is part of the approved text, and an offer that has ended can't be sent.

**The details form**

- Four sections that open and close: client and call, needs and solution, timeline, pricing. Each shows a one-line summary, and whether it still has something needed to generate or before approval. A section opens by itself when it has an error or details from call notes to check.
- Rarely used fields sit behind a button until wanted, and always show when they hold something.
- Two pricing types: a fixed price, or a range or price not fixed yet. Switching takes the other type's figures out of the proposal, and keeps them only until the page is closed.
- Payments start from a structure (all upfront, deposit and balance, by milestone, or custom) and stay editable. By milestone fills them in once, so a later milestone change never alters payment terms.
- Neither choice is saved. Both are worked out from the figures, so they can't disagree with them.

**Checking the AI's suggestions**

- The salesperson ticks "I've checked this" on the scope, the approach, and what we need from the client. All three are needed before submitting. Changing the text clears the tick, and the approver sees who checked.

**After sending**

- The owner records won, lost (with a reason) or no decision. This sits beside the status, so `SENT` stays permanent. The client never sees it.

**Home page**

- It starts with what needs action and why, then a few numbers, then search and filters. Admins see none of it.
- Values in different currencies are never added together. The win rate always shows its counts. Only the latest sent revision counts.
- Proposals are a table of 25 to a page, most recently changed first, so the page stays short however many there are.
- Search words stay out of the page's address, because they are often a client's name.

**Proposals from before this change**

- Sent ones stay exactly as they were. For the others, and for new revisions, the old price and timeline text moves to the notes. They need rows filled in and a new draft before they can be submitted.

## 12. Roles and access policy (agreed 2026-12-30)

**Built so far:** the client contact address, several roles per person, the Manager role with its two-person grants, transfers, and suspending or turning off accounts. Managers can't yet see sales numbers or the full audit log. Everything else here is still to come, and once built it replaces section 3. It is for one small company, up to about 15 users, with no teams, separate companies, custom roles or approval tiers.

**Roles**

One person can hold any combination of these.

| | Salesperson | Approver | Manager | Admin |
| --- | --- | --- | --- | --- |
| Drafts | Own, in full | No | Client, owner, status and last update | No |
| Submitted through sent | Own | All | All | No |
| Sent back for changes | Own, in full | Last submitted version and decision, if they decided it | Last submitted version and decision, plus the basic draft details | No |
| Call notes and supporting files | Own | No | No | No |
| Sales numbers | Own | No | Company and per salesperson | No |
| Audit log | History of proposals they can open | History of proposals they can open | Everything | Account and settings events |
| Main actions | Write, submit, withdraw, send, revise, revoke own links, record outcome | Approve or reject | Transfer proposals, revoke any link, confirm role grants | Accounts, AI models, company library |

**Approval**

- Every proposal needs one approver, whatever its value. Price ranges and mixed currencies would make a threshold unreliable.
- Nobody can approve a proposal if they have owned or submitted any revision of it, even after a transfer.
- With no eligible approver, submitting still works. The salesperson is warned and Managers are alerted.

**Granting and removing roles**

- An Admin requests Manager or Approver, and a Manager confirms, or declines with a reason. Requests expire after 7 days.
- Nobody can confirm their own request, or a grant to themselves.
- An Admin alone can remove a role. It takes effect immediately and Managers are notified.
- Removing Salesperson waits until open proposals and live links are dealt with.
- The last active Manager and the last active Admin can't be turned off or lose that role.

**Transfers**

- Only a Manager can transfer, and only to an active salesperson. Every revision moves together. Both people are notified, and it is logged.
- The new owner gets everything, including call notes, and the transfer screen says so.
- A Manager who is also a salesperson can transfer to themselves, under the same rules.
- The original submitter stays on record, and a pending approval request stays open.
- If the document names the old salesperson, the new owner can withdraw it, change the name and resubmit.
- Client links keep working.

**Leavers and lockouts**

- An Admin can suspend anyone else at once, including the last Manager. This ends their sessions. Live client links stay up until a Manager acts.
- Turning an account off fully waits until open proposals and live links are dealt with.
- A logged server command creates the first Manager, grants or restores Manager, Approver and Admin, and issues a reset link when email is down. There is no way to do this in the app.

**Passwords and the audit log**

- Admins never see passwords. Reset links are emailed, work once, expire after an hour, and end the person's other sessions when used. Everyone gets a "forgot password" link.
- Nobody can edit or delete audit entries in the app.

**Client contact address**

- Account emails are for signing in and internal notices. They are never shown to clients or used as the sender or reply address.
- One company contact address is a server setting, `EMAIL_CONTACT`, beside `EMAIL_FROM`. It is used for replies and in the proposal's "next steps".
- It never falls back to an account email. Until it is set, submitting is refused. So is submitting text whose "next steps" doesn't show it.
- It is locked at submission with the text. The approver sees it, and every delivery attempt uses the same one, so a transfer never changes where replies go.
- Proposals sent before this change stay as they are. Ones submitted but not sent must be taken back, updated and submitted again.

**Moving over**

- Everyone keeps their current role, and the server command creates the first Manager, who reviews the list of approvers once.
- Anyone with two accounts keeps one, once a Manager has transferred the other's proposals. The demo gets a Manager account.

**Limits we accept**

- Call-note privacy isn't absolute: a Manager who is also a salesperson can reach notes by transferring a proposal to themselves, though it leaves a trace.
- If the only Manager is also the only Admin, granting Manager or Approver needs the server command.
- Approvers can't open the files behind a claim. They have to ask the salesperson.
- Anyone who can run the server command can make themselves a Manager, so few people should have server access.

## 13. Needed from the owner

- [ ] The domain, and access to its DNS settings
- [ ] The business contact address for client replies (section 12)
- [ ] Inboxes allowed to receive demo emails
- [ ] Repository URL
- [ ] Accounts and API keys for Anthropic, OpenAI, Voyage, Resend and Fly.io, set as secrets and never committed or pasted into chat
- [ ] Testing evidence table and reflection sheet from the project page, if available

## 14. Undo and restore (planned 2026-12-30, not built)

Every edit, AI rewrite and regeneration already saves a full copy of the text that never changes. The app doesn't yet offer a way back to them. This comes after the Manager role work in section 12, because both touch the proposal screens.

**What to build, in order**

1. **Undo right after a change:** "Section rewritten. Undo" after an edit, a rewrite or a regeneration.
2. **Restore one section:** "Earlier versions" on each section shows the older text, who or what wrote it, and when. The other sections stay as they are.
3. **Restore a whole draft:** from the History tab, with a preview first.

The first two share one restore action, so they are built together.

**Rules**

- Restoring copies the old text into a new version. Nothing is deleted, it is logged, and it can be undone too.
- Prices and timeline are never restored. They always come from the current form.
- Only the owner can restore, and only while the text can be edited. On an approved proposal it cancels the approval, so the app warns first.
- An "I've checked this" tick counts only if it matches the restored text.

**Not covered by restoring text**

- Form details are overwritten in place, so undoing a saved change would need a history table. Start with "Discard unsaved changes".
- A sent email can't be recalled. A 10-second delay with "Cancel" would catch mistakes, and revoking the link covers the rest.
- Submitting already has "Take it back to edit".
- Removing a file deletes its text. Ask for confirmation instead of keeping it for an undo.
