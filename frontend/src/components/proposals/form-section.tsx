import { useId, type ReactNode } from "react";
import { Chevron } from "@/components/ui/chevron";
import { Badge } from "@/components/ui/status-badge";
import type { Readiness } from "@/lib/sections";

const READINESS = {
  generate: { label: "Needed to generate", tone: "warn" },
  approval: { label: "Needed before approval", tone: "neutral" },
  complete: { label: "Complete", tone: "busy" },
} as const;

interface FormSectionProps {
  title: string;
  /** Shown while closed. */
  summary: string;
  /** Null when the form can't be edited, so nothing is asked for. */
  readiness: Readiness | null;
  open: boolean;
  disabled: boolean;
  onToggle: () => void;
  children: ReactNode;
}

export function FormSection({ title, summary, readiness, open, disabled, onToggle, children }: FormSectionProps) {
  const id = useId();
  return (
    <section className="rounded-md border border-line bg-surface">
      <h2>
        <button
          type="button"
          aria-expanded={open}
          aria-controls={id}
          onClick={onToggle}
          className="flex w-full items-center gap-3 rounded-md px-4 py-4 text-left hover:bg-canvas sm:px-5"
        >
          <span className="min-w-0 flex-1">
            <span className="flex flex-wrap items-center gap-x-3 gap-y-1">
              <span className="text-lg font-semibold">{title}</span>
              {readiness && <Badge {...READINESS[readiness]} />}
            </span>
            {!open && summary && <span className="mt-0.5 block truncate text-sm text-muted">{summary}</span>}
          </span>
          <Chevron open={open} />
        </button>
      </h2>
      {/* Hidden rather than removed, so closing a section never loses typing. The fieldset leaves the
          heading out, so a form that can't be edited can still be opened and read. */}
      <div id={id} hidden={!open}>
        <fieldset disabled={disabled} className="space-y-5 border-t border-line px-4 py-5 sm:px-5">
          {children}
        </fieldset>
      </div>
    </section>
  );
}

export function Group({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="space-y-3 border-t border-line pt-5">
      <h3 className="font-semibold">{title}</h3>
      {children}
    </section>
  );
}
