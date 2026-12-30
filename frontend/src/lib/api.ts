export type Role = "SALESPERSON" | "APPROVER" | "MANAGER" | "ADMIN";

export interface User {
  id: string;
  email: string;
  name: string;
  roles: Role[];
}

export type Currency = "" | "USD" | "GBP" | "EUR" | "NGN";

export interface Price {
  description: string;
  amount: string;
}

export interface Payment {
  percent: number | null;
  trigger: string;
}

export interface Milestone {
  period: string;
  name: string;
  outcome: string;
}

export interface Intake {
  client_name: string;
  client_email: string;
  company_name: string;
  date_of_call: string | null;
  salesperson_name: string;
  client_needs_summary: string;
  project_scope: string;
  goals_and_objectives: string;
  recommended_services: string;
  milestones: Milestone[];
  /** Notes printed under the milestones, and under the prices. */
  proposed_timeline: string;
  currency: Currency;
  price_items: Price[];
  payments: Payment[];
  support_items: Price[];
  estimated_pricing: string;
  valid_days: number;
}

export type Status =
  | "DRAFT"
  | "EXTRACTING"
  | "AWAITING_VERIFICATION"
  | "GENERATING"
  | "GENERATION_FAILED"
  | "IN_REVIEW"
  | "PENDING_APPROVAL"
  | "APPROVED"
  | "DELIVERING"
  | "DELIVERY_FAILED"
  | "DELIVERY_UNCERTAIN"
  | "SENT";

export type Origin = "ai" | "ai_proposed" | "entered" | "template" | "missing" | "edited";

/** With "Price" or "Amount" as its last heading, the last column holds money. */
export interface Table {
  title: string;
  columns: string[];
  rows: string[][];
  total: string[] | null;
}

export interface Section {
  key: string;
  title: string;
  body: string;
  origin: Origin;
  tables: Table[];
}

export type Outcome = "WON" | "LOST" | "NO_DECISION";

export interface FailureDetail {
  code: string;
  stage: string;
  message: string;
  correlation_id: string;
  retryable: boolean;
  fields?: { field: string; message: string }[];
}

/** What the server says this user may do right now. */
export type Action =
  | "edit_details"
  | "extract"
  | "edit_files"
  | "generate"
  | "edit_sections"
  | "submit"
  | "withdraw"
  | "decide"
  | "send"
  | "resolve"
  | "revise"
  | "record_outcome"
  | "revoke_link";

export interface SourceFile {
  id: string;
  name: string;
  size: number;
  state: "PROCESSING" | "READY" | "FAILED";
  note: string | null;
  /** Usable, but only found by shared words until its vectors are made. */
  words_only: boolean;
  created_at: string;
}

export interface FileList {
  items: SourceFile[];
  enabled: boolean;
  limit: number;
  /** Too much text to give the AI whole, so it gets the parts that match the form. */
  searched: boolean;
}

/** What came from the call notes and still needs a look. */
export interface Extraction {
  filled: (keyof Intake)[];
  conflicts: { field: keyof Intake; suggested: string }[];
  questions: string[];
  /** Price and timeline, word for word. A person turns them into figures. */
  quotes: Partial<Record<"proposed_timeline" | "estimated_pricing", string>>;
}

export interface Submission {
  id: string;
  state: "PENDING" | "APPROVED" | "REJECTED" | "CANCELLED";
  recipient_email: string;
  /** Where the client's replies go. Empty on ones submitted before this was a business setting. */
  contact_email: string | null;
  /** Not always the owner: the proposal may have moved since. */
  submitted_by: string;
  submitted_at: string;
  decided_by: string | null;
  decided_at: string | null;
  comment: string | null;
  valid_until: string | null;
}

export interface Delivery {
  id: string;
  state: "SENDING" | "ACCEPTED" | "FAILED" | "UNCERTAIN";
  provider: string;
  recipient_email: string;
  created_at: string;
  accepted_at: string | null;
  error_code: string | null;
  last_event: string | null;
  last_event_at: string | null;
  link_active: boolean;
  link_expires_at: string;
  link_revoked_at: string | null;
}

export interface LinkAccess {
  id: number;
  at: string;
  kind: string;
  browser: string;
  ip: string;
}

/** The version locked at submission, as staff see it. */
export interface LockedDocument {
  company_name: string;
  salesperson_name: string;
  document_date: string;
  sections: Section[];
}

export interface PublicProposal {
  company_name: string;
  salesperson_name: string;
  document_date: string;
  sections: { key: string; title: string; body: string; verbatim: boolean; tables: Table[] }[];
  expires_at: string;
}

/** What a manager or approver gets while the owner is working on it. */
export interface ProposalOutline {
  outline: true;
  id: string;
  status: Status;
  version: number;
  company_name: string;
  client_name: string;
  owner_name: string;
  revision: number;
  updated_at: string;
  /** The version that was decided on before it went back to the owner. */
  submission: Submission | null;
}

export interface Proposal {
  outline: false;
  id: string;
  status: Status;
  version: number;
  intake: Intake;
  failure: FailureDetail | null;
  extraction: Extraction | null;
  content: {
    number: number;
    sections: Section[];
    missing_information: string[];
    provider: string;
    model: string;
    used_fallback: boolean;
    created_at: string;
    may_be_outdated: boolean;
    sources: { name: string; library: boolean }[];
    search_limited: boolean;
  } | null;
  owner_name: string;
  /** Whether it is this user's. They may also see others' as an approver. */
  own: boolean;
  revision: number;
  actions: Action[];
  /** For the owner and managers: nobody who could approve this is free of a part in it. */
  no_approver: boolean;
  blockers: string[];
  /** Who confirmed each part the AI suggested. */
  checks: Record<string, { name: string; at: string }>;
  outcome: { outcome: Outcome; reason: string | null; at: string } | null;
  submission: Submission | null;
  deliveries: Delivery[];
  created_at: string;
  updated_at: string;
}

export interface ProposalPage {
  items: {
    id: string;
    status: Status;
    client_name: string;
    company_name: string;
    updated_at: string;
    owner_name: string;
    revision: number;
    /** Still being worked on by someone else, so there is no price or end date here. */
    outline: boolean;
    value: string | null;
    valid_until: string | null;
    outcome: Outcome | null;
  }[];
  next_offset: number | null;
}

export type ListView = "all" | "active" | "sent" | "won" | "lost";

export interface Attention {
  proposal_id: string;
  company_name: string;
  client_name: string;
  owner_name: string;
  reason: string;
  since: string;
  valid_until: string | null;
}

export interface Dashboard {
  attention: Attention[];
  sales: {
    open_values: { currency: Currency; text: string; count: number }[];
    open_without_value: number;
    won: number;
    lost: number;
    hours_to_send: number | null;
  } | null;
  approvals: { waiting: number; hours_to_decide: number | null } | null;
}

export interface HistoryEntry {
  id: number;
  at: string;
  event: string;
  actor_name: string | null;
  from_status: Status | null;
  to_status: Status | null;
  correlation_id: string;
  moved_from: string | null;
  moved_to: string | null;
}

export interface ModelChoice {
  model: string;
  effort: string;
  fallback_model: string | null;
  fallback_effort: string | null;
}

export type AiTask = "extraction" | "generation" | "regeneration";

export interface AiSettings {
  tasks: (ModelChoice & { task: AiTask; updated_at: string })[];
  models: { id: string; provider: string; input_price: number; output_price: number; efforts: string[] }[];
  providers: {
    name: string;
    has_key: boolean;
    failures: number;
    last_error: string | null;
    paused_until: string | null;
  }[];
  spend: {
    today_usd: number;
    daily_cap_usd: number;
    total_usd: number;
    total_cap_usd: number;
    /** Part of the total: calls that never answered, counted at a high estimate. */
    estimated_usd: number;
  };
  simulated: boolean;
}

/** Suspended is immediate. Off means nothing was left open. Neither can sign in. */
export type AccountState = "ACTIVE" | "SUSPENDED" | "OFF";

export interface Person extends User {
  state: AccountState;
  created_at: string;
  /** Roles a manager must confirm first, or declined lately. */
  requests: {
    role: Role;
    state: "PENDING" | "DECLINED";
    expires_at: string;
    decided_by: string | null;
    reason: string | null;
  }[];
}

export interface RoleRequest {
  id: string;
  role: Role;
  person_name: string;
  person_email: string;
  roles: Role[];
  requested_by: string;
  created_at: string;
  expires_at: string;
  /** Not for a role they asked for, or their own. */
  can_decide: boolean;
}

/** The password can't be seen again after this. */
export interface NewPassword {
  person: Person;
  password: string;
}

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: FailureDetail,
  ) {
    super(detail.message);
    this.name = "ApiError";
  }
}

function isEnvelope(value: unknown): value is { error: FailureDetail } {
  return (
    typeof value === "object" &&
    value !== null &&
    "error" in value &&
    typeof (value as { error: unknown }).error === "object"
  );
}

function offline(): ApiError {
  return new ApiError(0, {
    code: "NETWORK_ERROR",
    stage: "browser",
    message: "You seem to be offline. Nothing you typed is lost. Check your connection and try again.",
    correlation_id: "",
    retryable: true,
  });
}

type Method = "GET" | "POST" | "PUT" | "DELETE";

async function send(method: Method, path: string, body?: unknown): Promise<Response> {
  const upload = body instanceof File;
  const headers: Record<string, string> = { "X-Requested-With": "proposal-app" };
  if (upload) {
    headers["Content-Type"] = "application/octet-stream";
    // Headers can't hold every letter, and an address would end up in logs.
    headers["X-File-Name"] = encodeURIComponent(body.name.toWellFormed());
  } else {
    headers["Content-Type"] = "application/json";
  }
  try {
    return await fetch(`/api${path}`, {
      method,
      headers,
      body: body === undefined ? undefined : upload ? body : JSON.stringify(body),
    });
  } catch {
    throw offline();
  }
}

function failed(response: Response, data: unknown): ApiError {
  if (isEnvelope(data)) return new ApiError(response.status, data.error);
  return new ApiError(response.status, {
    code: "UNEXPECTED_RESPONSE",
    stage: "browser",
    message: "Something went wrong. Try again.",
    correlation_id: response.headers.get("x-correlation-id") ?? "",
    retryable: true,
  });
}

async function request<T>(method: Method, path: string, body?: unknown): Promise<T> {
  const response = await send(method, path, body);
  if (response.status === 204) return undefined as T;
  const data: unknown = await response.json().catch(() => null);
  if (response.ok && data !== null) return data as T;
  throw failed(response, data);
}

async function file(path: string): Promise<Blob> {
  const response = await send("GET", path);
  if (response.ok) {
    return response.blob().catch(() => {
      throw offline();
    });
  }
  throw failed(response, await response.json().catch(() => null));
}

const MAX_FILE_BYTES = 10 * 1024 * 1024;

async function upload(path: string, chosen: File): Promise<FileList> {
  if (chosen.size > MAX_FILE_BYTES) throw new Error("Files can be up to 10 MB.");
  return request<FileList>("POST", path, chosen);
}

export const api = {
  file,
  upload,
  files: (path: string) => request<FileList>("GET", path),
  removeFile: (path: string, id: string) => request<FileList>("DELETE", `${path}/${id}`),
  callNotes: (id: string) => request<{ notes: string }>("GET", `/proposals/${id}/call-notes`),
  extract: (id: string, version: number, notes: string) =>
    request<Proposal>("POST", `/proposals/${id}/extract`, { version, notes }),
  settleConflict: (id: string, version: number, field: string, use: "form" | "notes") =>
    request<Proposal>("POST", `/proposals/${id}/conflicts/${field}`, { version, use }),
  me: () => request<User>("GET", "/auth/me"),
  login: (email: string, password: string) => request<User>("POST", "/auth/login", { email, password }),
  logout: () => request<void>("POST", "/auth/logout"),
  proposals: (offset: number, view: ListView, words: string) =>
    request<ProposalPage>("GET", `/proposals?${new URLSearchParams({ offset: String(offset), view, q: words })}`),
  dashboard: () => request<Dashboard>("GET", "/proposals/dashboard"),
  proposal: (id: string) => request<Proposal | ProposalOutline>("GET", `/proposals/${id}`),
  history: (id: string) => request<HistoryEntry[]>("GET", `/proposals/${id}/history`),
  create: (intake: Intake) => request<Proposal>("POST", "/proposals", { intake }),
  saveIntake: (id: string, version: number, intake: Intake) =>
    request<Proposal>("PUT", `/proposals/${id}/intake`, { version, intake }),
  generate: (id: string, version: number) =>
    request<Proposal>("POST", `/proposals/${id}/generate`, { version }),
  editSection: (id: string, version: number, key: string, body: string) =>
    request<Proposal>("PUT", `/proposals/${id}/sections/${key}`, { version, body }),
  rewriteSection: (id: string, version: number, key: string, instructions: string) =>
    request<Proposal>("POST", `/proposals/${id}/sections/${key}/rewrite`, { version, request: instructions }),
  checkSection: (id: string, version: number, key: string, checked: boolean) =>
    request<Proposal>("PUT", `/proposals/${id}/sections/${key}/check`, { version, checked }),
  recordOutcome: (id: string, version: number, outcome: Outcome | null, reason: string) =>
    request<Proposal>("PUT", `/proposals/${id}/outcome`, { version, outcome, reason }),
  submit: (id: string, version: number, confirmOutdated: boolean) =>
    request<Proposal>("POST", `/proposals/${id}/submit`, { version, confirm_outdated: confirmOutdated }),
  withdraw: (id: string, version: number) =>
    request<Proposal>("POST", `/proposals/${id}/withdraw`, { version }),
  decide: (id: string, version: number, submissionId: string, decision: "approve" | "reject", comment: string) =>
    request<Proposal | ProposalOutline>("POST", `/proposals/${id}/decision`, {
      version,
      submission_id: submissionId,
      decision,
      comment,
    }),
  send: (id: string, version: number) => request<Proposal>("POST", `/proposals/${id}/send`, { version }),
  resolveDelivery: (id: string, version: number, outcome: "sent" | "resend") =>
    request<Proposal>("POST", `/proposals/${id}/resolve-delivery`, { version, outcome }),
  revokeLink: (id: string, version: number, deliveryId: string) =>
    request<Proposal | ProposalOutline>("POST", `/proposals/${id}/deliveries/${deliveryId}/revoke-link`, { version }),
  newOwners: (id: string) =>
    request<Pick<Person, "id" | "name" | "email">[]>("GET", `/manager/proposals/${id}/new-owners`),
  transfer: (id: string, version: number, to: string) =>
    request<Proposal | ProposalOutline>("POST", `/manager/proposals/${id}/transfer`, { version, to }),
  revise: (id: string, version: number) => request<Proposal>("POST", `/proposals/${id}/revise`, { version }),
  accesses: (id: string) => request<LinkAccess[]>("GET", `/proposals/${id}/accesses`),
  submission: (id: string, submissionId: string) =>
    request<LockedDocument>("GET", `/proposals/${id}/submissions/${submissionId}`),
  submissionPdf: (id: string, submissionId: string) => `/proposals/${id}/submissions/${submissionId}/pdf`,
  clientProposal: (token: string) => request<PublicProposal>("GET", `/public/proposals/${token}`),
  aiSettings: () => request<AiSettings>("GET", "/admin/ai"),
  changeModel: (task: AiTask, choice: ModelChoice) => request<AiSettings>("PUT", `/admin/ai/${task}`, choice),
  people: () => request<Person[]>("GET", "/admin/people"),
  addPerson: (details: Pick<Person, "email" | "name" | "roles">) =>
    request<NewPassword>("POST", "/admin/people", details),
  updatePerson: ({ id, name, roles, state }: Pick<Person, "id" | "name" | "roles" | "state">) =>
    request<Person>("PUT", `/admin/people/${id}`, { name, roles, state }),
  roleRequests: () => request<RoleRequest[]>("GET", "/manager/role-requests"),
  decideRole: (id: string, decision: "confirm" | "decline", reason: string) =>
    request<RoleRequest[]>("POST", `/manager/role-requests/${id}/decision`, { decision, reason }),
  resetPassword: (id: string) => request<NewPassword>("POST", `/admin/people/${id}/password`),
  clientPdf: (token: string) => `/public/proposals/${token}/pdf`,
};

export const keys = {
  me: ["me"] as const,
  /** Also the start of every list's key, and the dashboard's, so one change refreshes them all. */
  proposals: ["proposals"] as const,
  proposalList: (view: ListView, words: string, offset: number) => ["proposals", "list", view, words, offset] as const,
  dashboard: ["proposals", "dashboard"] as const,
  /** The start of every single proposal's key. */
  anyProposal: ["proposal"] as const,
  proposal: (id: string) => ["proposal", id] as const,
  newOwners: (id: string, owner: string) => ["new-owners", id, owner] as const,
  history: (id: string) => ["history", id] as const,
  accesses: (id: string) => ["accesses", id] as const,
  files: (path: string) => ["files", path] as const,
  callNotes: (id: string) => ["call-notes", id] as const,
  aiSettings: ["ai-settings"] as const,
  people: ["people"] as const,
  roleRequests: ["role-requests"] as const,
  submission: (id: string) => ["submission", id] as const,
};
