import { useState } from "react";
import { Choice } from "@/components/ui/choice";
import { Field } from "@/components/ui/field";
import { Reveal } from "@/components/ui/reveal";
import type { Currency, Intake, Payment } from "@/lib/api";
import {
  BLANK,
  CURRENCIES,
  MAX_PAYMENTS,
  MAX_VALID_DAYS,
  milestonePlanProblem,
  paymentPlan,
  planPayments,
  previewTotal,
  priceType,
  totalPercent,
  type PaymentPlan,
  type PriceType,
} from "@/lib/offer";
import { Quote, Rows, type Column, type OfferFieldsProps } from "./offer-fields";

const PRICE_COLUMNS: Column[] = [
  { part: "description", label: "Item", width: "sm:w-auto sm:flex-1" },
  { part: "amount", label: "Amount", width: "sm:w-40" },
];

type PriceEntry = Pick<Intake, "price_items" | "estimated_pricing">;

const hasError = (errors: OfferFieldsProps["errors"], field: string) =>
  Object.keys(errors).some((name) => errors[name] && name.split(".")[0] === field);

export function PricingFields(props: OfferFieldsProps) {
  const { intake, errors, onChange, quote } = props;
  const [chosen, setChosen] = useState<PriceType | null>(null);
  // What was entered for the type not in use. It must leave the form, or the client would see it.
  const [aside, setAside] = useState<Partial<Record<PriceType, PriceEntry>>>({});

  const type = chosen ?? priceType(intake);
  const other: PriceType = type === "fixed" ? "range" : "fixed";
  const kept = aside[other];

  function chooseType(next: PriceType) {
    setAside({ [type]: { price_items: intake.price_items, estimated_pricing: intake.estimated_pricing } });
    setChosen(next);
    onChange("price_items", aside[next]?.price_items ?? []);
    onChange("estimated_pricing", aside[next]?.estimated_pricing ?? "");
  }

  const currency = (
    <Field label="Currency" error={errors.currency}>
      {(control) => (
        <select
          {...control}
          name="currency"
          value={intake.currency}
          onChange={(event) => onChange("currency", event.target.value as Currency)}
        >
          <option value="">Choose a currency</option>
          {Object.entries(CURRENCIES).map(([code, { label }]) => (
            <option key={code} value={code}>
              {label}
            </option>
          ))}
        </select>
      )}
    </Field>
  );
  const notes = (label: string, hint: string) => (
    <Field label={label} hint={hint} error={errors.estimated_pricing}>
      {(control) => (
        <textarea
          {...control}
          name="estimated_pricing"
          rows={2}
          maxLength={10_000}
          value={intake.estimated_pricing}
          onChange={(event) => onChange("estimated_pricing", event.target.value)}
        />
      )}
    </Field>
  );
  const total = previewTotal(intake);

  return (
    <>
      <Quote quote={quote} ask="Enter the figures below. We don't do that for you, so nothing is misread." />
      <Choice
        legend="Pricing type"
        value={type}
        onChoose={chooseType}
        options={[
          { value: "fixed", label: "Fixed price", hint: "Priced items that add up to a total." },
          { value: "range", label: "Price range or not fixed yet", hint: "Described in words, with no total." },
        ]}
      />
      {kept && (kept.price_items.length > 0 || kept.estimated_pricing.trim()) && (
        <p className="break-words text-sm text-muted">
          {other === "fixed"
            ? "Your fixed prices and notes are set aside until you leave this page. Choose “Fixed price” to use them again."
            : `Set aside until you leave this page: “${kept.estimated_pricing.trim()}”. Choose “Price range or not fixed yet” to use it again.`}
        </p>
      )}

      {type === "fixed" ? (
        <>
          {currency}
          <Rows {...props} field="price_items" title="Prices" noun="price" max={30} columns={PRICE_COLUMNS}>
            {total && (
              <p className="text-sm" aria-live="polite">
                Total: <span className="font-semibold tabular-nums">{total}</span>
              </p>
            )}
          </Rows>
          <Reveal
            key="notes"
            label="Add pricing notes"
            needed={!!intake.estimated_pricing.trim() || hasError(errors, "estimated_pricing")}
          >
            {notes("Pricing notes", "Printed under the prices, exactly as typed. For example, about tax.")}
          </Reveal>
        </>
      ) : (
        notes("Price range", "Printed exactly as typed. Say what would settle the final price.")
      )}

      <PaymentFields {...props} />

      <Reveal
        label="Add optional support"
        needed={intake.support_items.length > 0 || hasError(errors, "support_items")}
        onReveal={() => onChange("support_items", [{ ...BLANK.support_items }])}
      >
        <div className="space-y-4">
          {type === "range" && currency}
          <Rows
            {...props}
            field="support_items"
            title="Optional support (not in the total)"
            noun="option"
            max={10}
            columns={PRICE_COLUMNS}
          />
        </div>
      </Reveal>

      <Reveal
        label="Change offer length"
        current={`Offer open for ${intake.valid_days} days`}
        needed={intake.valid_days !== MAX_VALID_DAYS || hasError(errors, "valid_days")}
      >
        <Field
          label="Offer open for (days)"
          hint="Counted from the day you submit it. The client's link works for 30 days, so that is the most."
          error={errors.valid_days}
        >
          {(control) => (
            <input
              {...control}
              name="valid_days"
              type="number"
              min={1}
              max={MAX_VALID_DAYS}
              value={intake.valid_days || ""}
              onChange={(event) => onChange("valid_days", Number(event.target.value))}
            />
          )}
        </Field>
      </Reveal>
    </>
  );
}

const sameRows = (a: Payment[], b: Payment[]) => JSON.stringify(a) === JSON.stringify(b);

function PaymentFields(props: OfferFieldsProps) {
  const { payments, milestones } = props.intake;
  const [custom, setCustom] = useState(false);
  // The rows we last filled in. While they are unchanged, nobody's typing can be lost.
  const [preset, setPreset] = useState<{ plan: PaymentPlan; rows: Payment[] } | null>(null);

  const untouched = preset && sameRows(preset.rows, payments) ? preset.plan : null;
  const plan = custom ? "custom" : (untouched ?? paymentPlan(payments, milestones));
  const percent = totalPercent(payments);
  const problem = milestonePlanProblem(milestones);

  function choose(next: PaymentPlan) {
    if (next === "custom") {
      setCustom(true);
      if (payments.length === 0) props.onChange("payments", [{ ...BLANK.payments }]);
      return;
    }
    const typed = payments.some((row) => row.percent !== null || row.trigger.trim());
    const known = plan && plan !== "custom" && sameRows(planPayments(plan, milestones), payments);
    if (typed && !untouched && !known && !window.confirm("This replaces the payments you entered. Continue?")) return;
    const rows = planPayments(next, milestones);
    setCustom(false);
    setPreset({ plan: next, rows });
    props.onChange("payments", rows);
  }

  return (
    <>
      <Choice
        legend="Payment structure"
        value={plan}
        onChoose={choose}
        options={[
          { value: "upfront", label: "All upfront", hint: "100% on signing." },
          { value: "deposit", label: "Deposit and balance", hint: "40% on signing, 60% on handover." },
          {
            value: "milestones",
            label: "By milestone",
            hint: problem ?? "Split evenly. Later milestone changes don't alter it.",
            disabled: problem !== null,
          },
          { value: "custom", label: "Custom", hint: "Your own shares and dates." },
        ]}
      />
      {payments.length > 0 && (
        <Rows
          {...props}
          field="payments"
          title="Payments"
          noun="payment"
          max={MAX_PAYMENTS}
          columns={[
            { part: "percent", label: "Percent", width: "sm:w-28", numeric: true },
            {
              part: "trigger",
              label: "When it's due",
              width: "sm:w-auto sm:flex-1",
              placeholder: "When it's due, such as on signing",
            },
          ]}
        >
          <p className={`text-sm ${percent === 100 ? "" : "text-warn"}`} aria-live="polite">
            {percent === 100 ? "Adds up to 100%" : `Adds up to ${percent}%. It needs to be 100%.`}
          </p>
        </Rows>
      )}
    </>
  );
}
