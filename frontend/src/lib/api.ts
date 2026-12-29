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

export type Origin = "ai" | "ai_proposed" | "entered" | "template" | "missing";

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
    is_stale: boolean;
  } | null;
  can_edit: boolean;
  can_generate: boolean;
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

async function request<T>(method: "GET" | "POST" | "PUT", path: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: { "Content-Type": "application/json", "X-Requested-With": "proposal-app" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw offline();
  }
  if (response.status === 204) return undefined as T;
  const data: unknown = await response.json().catch(() => null);
  if (response.ok && data !== null) return data as T;
  if (isEnvelope(data)) throw new ApiError(response.status, data.error);
  throw new ApiError(response.status, {
    code: "UNEXPECTED_RESPONSE",
    stage: "browser",
    message: "Something went wrong. Try again.",
    correlation_id: response.headers.get("x-correlation-id") ?? "",
    retryable: true,
  });
}

export const api = {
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
};

export const keys = {
  me: ["me"] as const,
  proposals: ["proposals"] as const,
  proposal: (id: string) => ["proposal", id] as const,
  history: (id: string) => ["history", id] as const,
};
