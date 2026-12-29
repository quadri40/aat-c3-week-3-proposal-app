import type { ReactNode } from "react";
import { Field } from "@/components/ui/field";
import type { Intake } from "@/lib/api";
import { REQUIRED, type IntakeField } from "@/lib/labels";
import type { FieldErrors } from "./use-proposal-draft";

interface IntakeFormProps {
  intake: Intake;
  errors: FieldErrors;
  disabled: boolean;
  onChange: (field: IntakeField, value: string) => void;
}

export function IntakeForm({ intake, errors, disabled, onChange }: IntakeFormProps) {
  function field(name: IntakeField, label: string, options: { type?: string; rows?: number; hint?: string } = {}) {
    const { type = "text", rows, hint } = options;
    return (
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
              onChange={(e) => onChange(name, e.target.value)}
            />
          )
        }
      </Field>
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
        <div className="grid gap-4 sm:grid-cols-2">
          {field("proposed_timeline", "Timeline", { rows: 3, hint: "Goes into the proposal exactly as typed." })}
          {field("estimated_pricing", "Pricing", { rows: 3, hint: "Goes into the proposal exactly as typed." })}
        </div>
      </Group>
    </fieldset>
  );
}

function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-4">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}
