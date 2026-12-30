import type { Extraction, Intake } from "./api";
import { formatDate, REQUIRED, type IntakeField } from "./labels";
import { filledMilestones, filledPayments, previewTotal, priceType, pricingReady, timelineReady } from "./offer";

export type SectionKey = "client" | "solution" | "timeline" | "pricing";
export const SECTIONS: readonly SectionKey[] = ["client", "solution", "timeline", "pricing"];

const SECTION_OF: Record<IntakeField, SectionKey> = {
  client_name: "client",
  client_email: "client",
  company_name: "client",
  date_of_call: "client",
  salesperson_name: "client",
  client_needs_summary: "solution",
  goals_and_objectives: "solution",
  project_scope: "solution",
  recommended_services: "solution",
  milestones: "timeline",
  proposed_timeline: "timeline",
  currency: "pricing",
  price_items: "pricing",
  payments: "pricing",
  support_items: "pricing",
  estimated_pricing: "pricing",
  valid_days: "pricing",
};

/** Accepts a part of a row too, such as price_items.0.amount. */
export const sectionOf = (field: string): SectionKey | undefined => SECTION_OF[field.split(".")[0] as IntakeField];

export type Readiness = "generate" | "approval" | "complete";

/** What the section still needs, most pressing first. The server has the final say. */
export function readiness(section: SectionKey, intake: Intake, extraction: Extraction | null): Readiness {
  const blank = REQUIRED.some((field) => SECTION_OF[field] === section && !intake[field]?.trim());
  const conflict = extraction?.conflicts.some(({ field }) => SECTION_OF[field] === section);
  if (blank || conflict) return "generate";
  const ready = {
    client: true,
    solution: [intake.goals_and_objectives, intake.project_scope, intake.recommended_services].every((text) => text.trim()),
    timeline: timelineReady(intake),
    pricing: pricingReady(intake),
  };
  return ready[section] ? "complete" : "approval";
}

/** Sections with something from the call notes to check or type in. */
export function sectionsToCheck({ filled, conflicts, quotes }: Extraction): SectionKey[] {
  const quoted = (Object.keys(quotes) as IntakeField[]).filter((field) => quotes[field as keyof typeof quotes]);
  const fields = [...filled, ...conflicts.map(({ field }) => field), ...quoted];
  return SECTIONS.filter((section) => fields.some((field) => SECTION_OF[field] === section));
}

const count = (amount: number, noun: string) => (amount > 0 ? `${amount} ${noun}${amount === 1 ? "" : "s"}` : "");

/** One line for a closed section. Empty when nothing has been entered. */
export function summary(section: SectionKey, intake: Intake): string {
  const price = priceType(intake) === "range" ? "No fixed price" : previewTotal(intake);
  const payments = count(filledPayments(intake).length, "payment");
  const parts = {
    client: [intake.company_name, intake.client_name, intake.date_of_call && formatDate(intake.date_of_call)],
    solution: [intake.client_needs_summary || intake.project_scope],
    timeline: [count(filledMilestones(intake).length, "milestone")],
    pricing: price || payments ? [price, payments, `open ${count(intake.valid_days, "day")}`] : [],
  };
  return parts[section].filter(Boolean).join(" · ");
}
