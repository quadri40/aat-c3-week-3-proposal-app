export type Role = "SALESPERSON" | "APPROVER" | "ADMIN";

export interface User {
  id: string;
  email: string;
  name: string;
  role: Role;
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
  proposed_timeline: string;
  estimated_pricing: string;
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

export interface Section {
  key: string;
  title: string;
  body: string;
  origin: Origin;
}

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
  | "generate"
  | "edit_sections"
  | "submit"
  | "withdraw"
  | "decide"
  | "send"
  | "resolve"
  | "revise";

export interface Submission {
  id: string;
  state: "PENDING" | "APPROVED" | "REJECTED";
  recipient_email: string;
  submitted_at: string;
  decided_by: string | null;
  decided_at: string | null;
  comment: string | null;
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
  sections: { key: string; title: string; body: string; verbatim: boolean }[];
  expires_at: string;
}

export interface Proposal {
  id: string;
  status: Status;
  version: number;
  intake: Intake;
  failure: FailureDetail | null;
  content: {
    number: number;
    sections: Section[];
    missing_information: string[];
    provider: string;
    model: string;
    used_fallback: boolean;
    created_at: string;
    may_be_outdated: boolean;
  } | null;
  owner_name: string;
  revision: number;
  actions: Action[];
  blockers: string[];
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
  }[];
  next_offset: number | null;
}

export interface HistoryEntry {
  id: number;
  at: string;
  event: string;
  actor_name: string | null;
  from_status: Status | null;
  to_status: Status | null;
  correlation_id: string;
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

async function send(method: "GET" | "POST" | "PUT", path: string, body?: unknown): Promise<Response> {
  try {
    return await fetch(`/api${path}`, {
      method,
      headers: { "Content-Type": "application/json", "X-Requested-With": "proposal-app" },
      body: body === undefined ? undefined : JSON.stringify(body),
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

async function request<T>(method: "GET" | "POST" | "PUT", path: string, body?: unknown): Promise<T> {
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

export const api = {
  file,
  me: () => request<User>("GET", "/auth/me"),
  login: (email: string, password: string) => request<User>("POST", "/auth/login", { email, password }),
  logout: () => request<void>("POST", "/auth/logout"),
  proposals: (offset: number) => request<ProposalPage>("GET", `/proposals?offset=${offset}`),
  proposal: (id: string) => request<Proposal>("GET", `/proposals/${id}`),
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
  submit: (id: string, version: number, confirmOutdated: boolean) =>
    request<Proposal>("POST", `/proposals/${id}/submit`, { version, confirm_outdated: confirmOutdated }),
  withdraw: (id: string, version: number) =>
    request<Proposal>("POST", `/proposals/${id}/withdraw`, { version }),
  decide: (id: string, version: number, submissionId: string, decision: "approve" | "reject", comment: string) =>
    request<Proposal>("POST", `/proposals/${id}/decision`, {
      version,
      submission_id: submissionId,
      decision,
      comment,
    }),
  send: (id: string, version: number) => request<Proposal>("POST", `/proposals/${id}/send`, { version }),
  resolveDelivery: (id: string, version: number, outcome: "sent" | "resend") =>
    request<Proposal>("POST", `/proposals/${id}/resolve-delivery`, { version, outcome }),
  revokeLink: (id: string, version: number, deliveryId: string) =>
    request<Proposal>("POST", `/proposals/${id}/deliveries/${deliveryId}/revoke-link`, { version }),
  revise: (id: string, version: number) => request<Proposal>("POST", `/proposals/${id}/revise`, { version }),
  accesses: (id: string) => request<LinkAccess[]>("GET", `/proposals/${id}/accesses`),
  submission: (id: string, submissionId: string) =>
    request<LockedDocument>("GET", `/proposals/${id}/submissions/${submissionId}`),
  submissionPdf: (id: string, submissionId: string) => `/proposals/${id}/submissions/${submissionId}/pdf`,
  clientProposal: (token: string) => request<PublicProposal>("GET", `/public/proposals/${token}`),
  clientPdf: (token: string) => `/public/proposals/${token}/pdf`,
};

export const keys = {
  me: ["me"] as const,
  proposals: ["proposals"] as const,
  proposal: (id: string) => ["proposal", id] as const,
  history: (id: string) => ["history", id] as const,
  accesses: (id: string) => ["accesses", id] as const,
  submission: (id: string) => ["submission", id] as const,
};
