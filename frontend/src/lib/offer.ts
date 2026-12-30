import type { Currency, Intake, Milestone, Payment, Price } from "./api";

export const CURRENCIES: Record<Exclude<Currency, "">, { label: string; symbol: string }> = {
  USD: { label: "US dollar ($)", symbol: "$" },
  GBP: { label: "British pound (£)", symbol: "£" },
  EUR: { label: "Euro (€)", symbol: "€" },
  NGN: { label: "Nigerian naira (₦)", symbol: "₦" },
};

export const MAX_VALID_DAYS = 30;

export const BLANK = {
  milestones: { period: "", name: "", outcome: "" } satisfies Milestone,
  price_items: { description: "", amount: "" } satisfies Price,
  payments: { percent: null, trigger: "" } satisfies Payment,
  support_items: { description: "", amount: "" } satisfies Price,
};
export type RowField = keyof typeof BLANK;

const PLAIN = /^[0-9]{1,9}(\.[0-9]{1,2})?$/;
const GROUPED = /^[0-9]{1,3}(,[0-9]{3})+(\.[0-9]{1,2})?$/;

/** In pence, cents or kobo. Null when it can't be read; the server applies the same rule. */
export function minorUnits(typed: string): number | null {
  const text = typed.trim();
  const plain = GROUPED.test(text) ? text.replaceAll(",", "") : text;
  return PLAIN.test(plain) ? Math.round(Number(plain) * 100) : null;
}

export const badAmount = (typed: string) => typed.trim() !== "" && minorUnits(typed) === null;

function money(currency: Currency, minor: number): string {
  const digits = minor % 100 === 0 ? 0 : 2;
  const amount = (minor / 100).toLocaleString("en-GB", { minimumFractionDigits: digits, maximumFractionDigits: 2 });
  return `${currency ? CURRENCIES[currency].symbol : ""}${amount}`;
}

/** A preview while typing. The server works out what the client sees. */
export function previewTotal({ currency, price_items }: Intake): string | null {
  const amounts = price_items.filter((row) => row.description || row.amount).map((row) => minorUnits(row.amount));
  if (amounts.length === 0 || amounts.includes(null)) return null;
  return money(currency, amounts.reduce<number>((sum, amount) => sum + (amount ?? 0), 0));
}

export const totalPercent = (payments: Payment[]) => payments.reduce((sum, row) => sum + (row.percent ?? 0), 0);

/** Rows somebody has typed in. An untouched one is not a gap. The server applies the same rules. */
const filled = <R extends object>(rows: R[]) => rows.filter((row) => Object.values(row).some(Boolean));
const complete = (rows: object[]) => rows.every((row) => Object.values(row).every(Boolean));

export const filledMilestones = (intake: Intake) => filled(intake.milestones);
export const filledPayments = (intake: Intake) => filled(intake.payments);

export function timelineReady({ milestones }: Intake): boolean {
  const rows = filled(milestones);
  return rows.length > 0 && complete(rows);
}

export function pricingReady(intake: Intake): boolean {
  const [items, support, payments] = [filled(intake.price_items), filled(intake.support_items), filled(intake.payments)];
  if (!intake.currency && (items.length > 0 || support.length > 0)) return false;
  if (items.length === 0 && !intake.estimated_pricing.trim()) return false;
  if (!complete(items) || !complete(support)) return false;
  return payments.length > 0 && complete(payments) && totalPercent(payments) === 100;
}

/** Never saved: price rows mean a fixed price, and only a note means a range. */
export type PriceType = "fixed" | "range";

export const priceType = ({ price_items, estimated_pricing }: Intake): PriceType =>
  price_items.length === 0 && estimated_pricing.trim() ? "range" : "fixed";

/** How the payments are split. Also never saved, but recognised from the rows. */
export type PaymentPlan = "upfront" | "deposit" | "milestones" | "custom";

export const MAX_PAYMENTS = 12;

const namedMilestones = (milestones: Milestone[]) => milestones.filter((row) => row.name.trim());

/** Why payments can't follow the milestones, or null when they can. */
export function milestonePlanProblem(milestones: Milestone[]): string | null {
  const count = namedMilestones(milestones).length;
  if (count === 0) return "Add milestones first";
  return count > MAX_PAYMENTS ? `Only for up to ${MAX_PAYMENTS} milestones` : null;
}

export function planPayments(plan: Exclude<PaymentPlan, "custom">, milestones: Milestone[]): Payment[] {
  if (plan === "upfront") return [{ percent: 100, trigger: "On signing" }];
  if (plan === "deposit") {
    return [
      { percent: 40, trigger: "On signing" },
      { percent: 60, trigger: "On handover" },
    ];
  }
  const named = namedMilestones(milestones);
  const share = Math.floor(100 / named.length);
  return named.map(({ name }, index) => ({
    // The last one takes what rounding leaves over.
    percent: index === named.length - 1 ? 100 - share * index : share,
    // A payment's text may be 200 characters, the same as a milestone's name.
    trigger: `When ${name.trim().slice(0, 180)} is complete`,
  }));
}

/** Changing only the shares keeps the plan. Null when there are no payments yet. */
export function paymentPlan(payments: Payment[], milestones: Milestone[]): PaymentPlan | null {
  if (filled(payments).length === 0) return null;
  const triggers = (rows: Payment[]) => JSON.stringify(rows.map((row) => row.trigger));
  const plans = ["upfront", "deposit", "milestones"] as const;
  return plans.find((plan) => triggers(planPayments(plan, milestones)) === triggers(payments)) ?? "custom";
}
