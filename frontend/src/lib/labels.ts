import type { Intake, Origin, Role, Status } from "./api";

type Tone = "neutral" | "busy" | "warn" | "danger" | "good";

export const STATUS: Record<Status, { label: string; tone: Tone }> = {
  DRAFT: { label: "Draft", tone: "neutral" },
  EXTRACTING: { label: "Reading notes", tone: "busy" },
  AWAITING_VERIFICATION: { label: "Check details", tone: "warn" },
  GENERATING: { label: "Generating", tone: "busy" },
  GENERATION_FAILED: { label: "Generation failed", tone: "danger" },
  IN_REVIEW: { label: "In review", tone: "neutral" },
  PENDING_APPROVAL: { label: "Waiting for approval", tone: "warn" },
  APPROVED: { label: "Approved", tone: "good" },
  DELIVERING: { label: "Sending", tone: "busy" },
  DELIVERY_FAILED: { label: "Sending failed", tone: "danger" },
  DELIVERY_UNCERTAIN: { label: "Check delivery", tone: "warn" },
  SENT: { label: "Sent", tone: "good" },
};

export const ROLE: Record<Role, string> = {
  SALESPERSON: "Salesperson",
  APPROVER: "Approver",
  ADMIN: "Admin",
};

export const PROVIDER: Record<string, string> = { anthropic: "Anthropic (Claude)", openai: "OpenAI" };

export const ORIGIN: Record<Origin, string> = {
  ai: "Written by AI",
  ai_proposed: "Suggested by AI, check closely",
  entered: "Exactly as you entered it",
  template: "Standard text",
  missing: "Missing",
  edited: "Edited by hand",
};

const EVENTS: Record<string, string> = {
  "proposal.created": "Proposal created",
  "proposal.received": "Created from a call transcript",
  "proposal.details_changed": "Details changed",
  "file.added": "File added",
  "file.removed": "File removed",
  "extraction.requested": "Reading call notes started",
  "extraction.succeeded": "Details filled in from call notes",
  "extraction.failed": "Call notes weren't read",
  "extraction.conflict_resolved": "Difference with call notes settled",
  "generation.requested": "Draft requested",
  "generation.succeeded": "Draft generated",
  "generation.failed": "Generation failed",
  "content.section_edited": "Section edited",
  "content.section_rewritten": "Section rewritten by AI",
  "content.details_synced": "Price or timeline updated in the draft",
  "rewrite.requested": "Section rewrite requested",
  "rewrite.succeeded": "Section rewrite finished",
  "rewrite.failed": "Section rewrite failed",
  "approval.requested": "Submitted for approval",
  "approval.withdrawn": "Taken back from approval",
  "approval.approved": "Approved",
  "approval.rejected": "Changes requested",
  "approval.cancelled": "Approval cancelled by an edit",
  "delivery.requested": "Sending started",
  "delivery.resent_by_person": "Sent again after checking",
  "delivery.accepted": "Email accepted for delivery",
  "delivery.confirmed_by_person": "Confirmed as received",
  "delivery.failed": "Sending failed",
  "delivery.uncertain": "Delivery unclear",
  "email.accepted": "Email on its way",
  "email.delivered": "Email delivered",
  "email.delayed": "Email delayed",
  "email.bounced": "Email bounced",
  "email.complained": "Email marked as spam",
  "email.failed": "Email failed",
  "link.revoked": "Client link turned off",
  "revision.created": "Revision started",
};

const LAST_EVENT: Record<string, string> = {
  accepted: "On its way to the client's inbox.",
  delivered: "Delivered to the client's inbox.",
  delayed: "Delayed. The client's mail server hasn't taken it yet.",
  bounced: "Bounced. It didn't reach the client, so check the address.",
  complained: "The client marked it as spam.",
  failed: "It didn't reach the client.",
};
export const DELIVERY_PROBLEMS = ["bounced", "complained", "failed"];

export const deliveryLabel = (event: string | null) =>
  (event && LAST_EVENT[event]) || "Accepted for delivery. We don't know yet whether it arrived.";

const ACCESS: Record<string, string> = { page: "Opened the page", pdf: "Loaded the PDF", download: "Downloaded the PDF" };
export const accessLabel = (kind: string) => ACCESS[kind] ?? kind;

export const eventLabel = (event: string) => EVENTS[event] ?? event;

export const EMPTY_INTAKE: Intake = {
  client_name: "",
  client_email: "",
  company_name: "",
  date_of_call: null,
  salesperson_name: "",
  client_needs_summary: "",
  project_scope: "",
  goals_and_objectives: "",
  recommended_services: "",
  proposed_timeline: "",
  estimated_pricing: "",
};

export type IntakeField = keyof Intake;

export const REQUIRED: readonly IntakeField[] = [
  "client_name",
  "client_email",
  "company_name",
  "salesperson_name",
  "client_needs_summary",
];

/** What must be known before any text goes to a provider, so it can be hidden. */
export const IDENTITY: readonly IntakeField[] = ["client_name", "client_email", "company_name", "salesperson_name"];

export const formatTime = (iso: string) =>
  new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));

export const formatDate = (iso: string) =>
  new Intl.DateTimeFormat("en-GB", { dateStyle: "long" }).format(new Date(iso));
