import { useState, type ReactNode } from "react";
import { Field } from "@/components/ui/field";
import { Button } from "@/components/ui/button";
import { Reveal } from "@/components/ui/reveal";
import type { Extraction, Intake } from "@/lib/api";
import { formatDate, REQUIRED, type IntakeField, type TextField } from "@/lib/labels";
import { readiness, SECTIONS, sectionOf, sectionsToCheck, summary, type SectionKey } from "@/lib/sections";
import { FormSection } from "./form-section";
import { TimelineFields } from "./offer-fields";
import { PricingFields } from "./pricing-fields";
import type { FieldErrors } from "./use-proposal-draft";

interface IntakeFormProps {
  intake: Intake;
  errors: FieldErrors;
  /** False when this person can't change the details at all. */
  editable: boolean;
  /** Also true for a moment while saving. */
  disabled: boolean;
  /** Not saved yet. */
  isNew: boolean;
  /** The call notes were just read, and a person must look at what was found. */
  checking: boolean;
  onChange: <Name extends IntakeField>(field: Name, value: Intake[Name]) => void;
  extraction: Extraction | null;
  /** Fields with unsaved typing: whoever is typing has already decided. */
  changed: (field: IntakeField) => boolean;
  onSettle: (field: IntakeField, use: "form" | "notes") => void;
  /** Shown after the client's details, in the same section. */
  children: ReactNode;
}

export function IntakeForm({
  intake,
  errors,
  editable,
  disabled,
  isNew,
  checking,
  onChange,
  extraction,
  changed,
  onSettle,
  children,
}: IntakeFormProps) {
  const [open, setOpen] = useState<SectionKey[]>(() => {
    if (isNew) return ["client"];
    const first = SECTIONS.find((key) => readiness(key, intake, extraction) !== "complete");
    return first ? [first] : [];
  });
  const [wasChecking, setWasChecking] = useState(false);

  // A section is opened for the person when it needs them: it has an error, or details from the call notes.
  const refused = Object.keys(errors).flatMap((name) => (errors[name] ? (sectionOf(name) ?? []) : []));
  const wanted = [...refused];
  if (checking !== wasChecking) {
    setWasChecking(checking);
    if (checking && extraction) wanted.push(...sectionsToCheck(extraction));
  }
  if (wanted.some((key) => !open.includes(key))) setOpen([...new Set([...open, ...wanted])]);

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

  const section = (key: SectionKey, title: string, content: ReactNode) => (
    <FormSection
      title={title}
      summary={summary(key, intake)}
      readiness={!editable ? null : refused.includes(key) ? "generate" : readiness(key, intake, extraction)}
      open={open.includes(key)}
      disabled={disabled}
      onToggle={() =>
        setOpen((now) => (now.includes(key) ? now.filter((other) => other !== key) : [...now, key]))
      }
    >
      {content}
    </FormSection>
  );

  return (
    <div className="space-y-4">
      {section(
        "client",
        "Client and call",
        <>
          <div className="grid gap-4 sm:grid-cols-2">
            {field("client_name", "Client name")}
            {field("client_email", "Client email", { type: "email" })}
            {field("company_name", "Company")}
            {field("date_of_call", "Date of call", { type: "date" })}
          </div>
          <Reveal
            label="Change salesperson"
            current={`Salesperson: ${intake.salesperson_name}`}
            needed={!intake.salesperson_name.trim() || !!errors.salesperson_name}
          >
            {field("salesperson_name", "Salesperson")}
          </Reveal>
          {children}
        </>,
      )}
      {section(
        "solution",
        "Needs and solution",
        <>
          {field("client_needs_summary", "Summary of needs", {
            rows: 4,
            hint: "The problem the client wants to solve, in your own words.",
          })}
          {field("goals_and_objectives", "Goals", { rows: 3 })}
          {field("project_scope", "Project scope", { rows: 3 })}
          {field("recommended_services", "Services and deliverables", { rows: 3 })}
        </>,
      )}
      {section(
        "timeline",
        "Timeline",
        <>
          <TimelineFields intake={intake} errors={errors} onChange={onChange} quote={extraction?.quotes.proposed_timeline} />
          <Reveal label="Add timeline notes" needed={!!intake.proposed_timeline.trim() || !!errors.proposed_timeline}>
            {field("proposed_timeline", "Timeline notes", {
              rows: 2,
              hint: "Printed under the milestones, exactly as typed.",
            })}
          </Reveal>
        </>,
      )}
      {section(
        "pricing",
        "Pricing",
        <PricingFields intake={intake} errors={errors} onChange={onChange} quote={extraction?.quotes.estimated_pricing} />,
      )}
    </div>
  );
}
