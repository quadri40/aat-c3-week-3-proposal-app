import type { Intake, Origin, Status } from "./api";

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

export const ORIGIN: Record<Origin, string> = {
  ai: "Written by AI",
  ai_proposed: "Suggested by AI, check closely",
  entered: "Exactly as you entered it",
  template: "Standard text",
  missing: "Missing",
};

const EVENTS: Record<string, string> = {
  "proposal.created": "Proposal created",
  "proposal.details_changed": "Details changed",
  "generation.requested": "Draft requested",
  "generation.succeeded": "Draft generated",
  "generation.failed": "Generation failed",
};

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

export const formatTime = (iso: string) =>
  new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso));
