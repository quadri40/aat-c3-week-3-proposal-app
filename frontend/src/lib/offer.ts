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
