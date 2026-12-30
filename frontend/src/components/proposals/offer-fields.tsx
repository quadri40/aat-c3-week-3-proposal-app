import type { ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Notice } from "@/components/ui/notice";
import type { Intake } from "@/lib/api";
import type { IntakeField } from "@/lib/labels";
import { BLANK, type RowField } from "@/lib/offer";
import type { FieldErrors } from "./use-proposal-draft";

export interface OfferFieldsProps {
  intake: Intake;
  errors: FieldErrors;
  onChange: <Name extends IntakeField>(field: Name, value: Intake[Name]) => void;
  /** The words used in the call notes. */
  quote?: string;
}

export function Quote({ quote, ask }: { quote?: string; ask: string }) {
  if (!quote) return null;
  return (
    <Notice tone="info" title="Your call notes say:">
      <p className="whitespace-pre-wrap break-words">“{quote}”</p>
      <p>{ask}</p>
    </Notice>
  );
}

export interface Column {
  part: string;
  label: string;
  width: string;
  placeholder?: string;
  numeric?: boolean;
}

interface RowsProps {
  field: RowField;
  title: string;
  /** For one row, such as "price". */
  noun: string;
  max: number;
  columns: Column[];
  intake: Intake;
  errors: FieldErrors;
  onChange: OfferFieldsProps["onChange"];
  children?: ReactNode;
}

/** A small table of inputs. Wraps to one input per line on a phone. */
export function Rows({ field, title, noun, max, columns, intake, errors, onChange, children }: RowsProps) {
  // Every kind of row is a set of named texts and numbers, so one editor serves them all.
  const rows = intake[field] as unknown as Record<string, string | number | null>[];
  const save = (next: Record<string, string | number | null>[]) => onChange(field, next as unknown as Intake[RowField]);

  return (
    <fieldset className="space-y-3">
      <legend className="text-sm font-medium">{title}</legend>
      {rows.map((row, index) => (
        <div key={index} className="flex flex-wrap items-start gap-2 border-b border-line pb-3 sm:border-0 sm:pb-0">
          {columns.map(({ part, label, width, placeholder, numeric }) => {
            const name = `${field}.${index}.${part}`;
            const error = errors[name];
            return (
              <div key={part} className={`w-full space-y-1 ${width}`}>
                <input
                  name={name}
                  aria-label={`${label}, ${noun} ${index + 1}`}
                  aria-invalid={error ? true : undefined}
                  aria-describedby={error ? `${name}-error` : undefined}
                  type={numeric ? "number" : "text"}
                  min={numeric ? 1 : undefined}
                  max={numeric ? 100 : undefined}
                  inputMode={part === "amount" ? "decimal" : undefined}
                  maxLength={numeric ? undefined : 200}
                  autoComplete="off"
                  placeholder={placeholder ?? label}
                  value={row[part] ?? ""}
                  onChange={(event) => {
                    const typed = event.target.value;
                    const value = numeric ? (typed === "" ? null : Number(typed)) : typed;
                    save(rows.map((other, at) => (at === index ? { ...other, [part]: value } : other)));
                  }}
                  className={`w-full rounded-md border bg-surface px-3 py-2 text-base disabled:bg-canvas disabled:text-muted ${
                    error ? "border-danger" : "border-field"
                  }`}
                />
                {error && (
                  <p id={`${name}-error`} className="text-sm text-danger">
                    {error}
                  </p>
                )}
              </div>
            );
          })}
          <Button
            variant="quiet"
            aria-label={`Remove ${noun} ${index + 1}`}
            onClick={() => save(rows.filter((_, at) => at !== index))}
          >
            Remove
          </Button>
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Button variant="secondary" disabled={rows.length >= max} onClick={() => save([...rows, { ...BLANK[field] }])}>
          Add {/^[aeiou]/.test(noun) ? "an" : "a"} {noun}
        </Button>
        {children}
      </div>
    </fieldset>
  );
}

export function TimelineFields({ intake, errors, onChange, quote }: OfferFieldsProps) {
  return (
    <>
      <Quote quote={quote} ask="Enter it as milestones below. We don't do that for you, so nothing is misread." />
      <p className="text-sm text-muted">
        Count from the start of the work, not calendar dates. Those go wrong if signing is late.
      </p>
      <Rows
        field="milestones"
        title="Milestones"
        noun="milestone"
        max={20}
        columns={[
          { part: "period", label: "When", width: "sm:w-36", placeholder: "Weeks 1–2" },
          { part: "name", label: "Stage", width: "sm:w-52", placeholder: "Discovery" },
          { part: "outcome", label: "Ends with", width: "sm:w-auto sm:flex-1", placeholder: "Ends with, such as an agreed plan" },
        ]}
        intake={intake}
        errors={errors}
        onChange={onChange}
      />
    </>
  );
}
