import type { ReactNode } from "react";
import { Field } from "@/components/ui/field";
import { Button } from "@/components/ui/button";
import type { Extraction, Intake } from "@/lib/api";
import { formatDate, REQUIRED, type IntakeField, type TextField } from "@/lib/labels";
import { MAX_VALID_DAYS } from "@/lib/offer";
import { PriceFields, TimelineFields } from "./offer-fields";
import type { FieldErrors } from "./use-proposal-draft";

interface IntakeFormProps {
  intake: Intake;
  errors: FieldErrors;
  disabled: boolean;
  onChange: <Name extends IntakeField>(field: Name, value: Intake[Name]) => void;
  extraction: Extraction | null;
  /** Fields with unsaved typing: whoever is typing has already decided. */
  changed: (field: IntakeField) => boolean;
  onSettle: (field: IntakeField, use: "form" | "notes") => void;
  /** Shown after the client's details. */
  children: ReactNode;
}

export function IntakeForm({
  intake,
  errors,
  disabled,
  onChange,
  extraction,
  changed,
  onSettle,
  children,
}: IntakeFormProps) {
  function field(name: TextField, label: string, options: { type?: string; rows?: number; hint?: string } = {}) {
    const { type = "text", rows } = options;
    const fromNotes = extraction?.filled.includes(name) && !changed(name);
    const hint = fromNotes ? "From your call notes. Check it." : options.hint;
    const conflict = changed(name) ? undefined : extraction?.conflicts.find((c) => c.field === name);
    const input = (
      <Field label={label} required={REQUIRED.includes(name)} hint={hint} error={errors[name]}>
        {(control) =>
          rows ? (
            <textarea
              {...control}
              name={name}
              rows={rows}
              maxLength={10_000}
              value={intake[name] ?? ""}
              onChange={(e) => onChange(name, e.target.value)}
            />
          ) : (
            <input
              {...control}
              name={name}
              type={type}
              maxLength={type === "date" ? undefined : 200}
              autoComplete="off"
              value={intake[name] ?? ""}
              onChange={(e) => onChange(name, name === "date_of_call" ? e.target.value || null : e.target.value)}
            />
          )
        }
      </Field>
    );
    if (!conflict) return input;
    return (
      <div className="space-y-3">
        {input}
        <div className="space-y-2 rounded-md border border-warn bg-warn-soft px-4 py-3 text-sm">
          <p className="font-medium">Your call notes say something different:</p>
          <p className="whitespace-pre-wrap break-words">
            {name === "date_of_call" ? formatDate(conflict.suggested) : conflict.suggested}
          </p>
          <div className="flex flex-wrap gap-3">
            <Button variant="secondary" onClick={() => onSettle(name, "form")}>
              Keep mine
            </Button>
            <Button variant="secondary" onClick={() => onSettle(name, "notes")}>
              Use the notes
            </Button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <fieldset disabled={disabled} className="space-y-8">
      <Group title="Client">
        <div className="grid gap-4 sm:grid-cols-2">
          {field("client_name", "Client name")}
          {field("client_email", "Client email", { type: "email" })}
          {field("company_name", "Company")}
          {field("date_of_call", "Date of call", { type: "date" })}
          {field("salesperson_name", "Salesperson")}
        </div>
      </Group>
      {children}
      <Group title="What they need">
        {field("client_needs_summary", "Summary of needs", {
          rows: 5,
          hint: "The problem the client wants to solve, in your own words.",
        })}
        {field("goals_and_objectives", "Goals", { rows: 3 })}
      </Group>
      <Group title="What we're offering">
        {field("project_scope", "Project scope", { rows: 4 })}
        {field("recommended_services", "Services and deliverables", { rows: 4 })}
      </Group>
      <Group title="Timeline">
        <TimelineFields intake={intake} errors={errors} onChange={onChange} quote={extraction?.quotes.proposed_timeline} />
        {field("proposed_timeline", "Timeline notes", { rows: 2, hint: "Printed under the milestones, exactly as typed." })}
      </Group>
      <Group title="Pricing">
        <PriceFields intake={intake} errors={errors} onChange={onChange} quote={extraction?.quotes.estimated_pricing} />
        {field("estimated_pricing", "Pricing notes", {
          rows: 2,
          hint: "Printed under the prices, exactly as typed. For tax, or for a price range if there is no fixed price.",
        })}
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
              onChange={(e) => onChange("valid_days", Number(e.target.value))}
            />
          )}
        </Field>
      </Group>
    </fieldset>
  );
}

export function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-4">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}
