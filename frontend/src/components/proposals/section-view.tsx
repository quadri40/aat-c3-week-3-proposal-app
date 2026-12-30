import { useEffect, useState } from "react";
import { SectionBody } from "@/components/proposal-document";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { FailureNotice } from "@/components/ui/notice";
import { api, type Proposal, type Section } from "@/lib/api";
import { formatTime, NEEDS_CHECK, OPTIONAL_SECTIONS, ORIGIN } from "@/lib/labels";
import { useProposalAction } from "./use-proposal-action";

const FROM_DETAILS = ["timeline", "pricing"];
const NO_REWRITE = [...FROM_DETAILS, "next_steps"];

interface SectionViewProps {
  proposal: Proposal;
  section: Section;
  editable: boolean;
}

type Work = {
  kind: "edit" | "rewrite";
  text: string;
  original: string;
  // Kept from when typing began, so saving over someone else's change is refused.
  version: number;
};

export function SectionView({ proposal, section, editable }: SectionViewProps) {
  const [work, setWork] = useState<Work | null>(null);
  const action = useProposalAction(() => setWork(null));
  const unsaved = work !== null && work.text !== work.original;

  useEffect(() => {
    if (!unsaved) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [unsaved]);

  function begin(kind: Work["kind"]) {
    const text = kind === "edit" ? section.body : "";
    setWork({ kind, text, original: text, version: proposal.version });
  }

  function save(current: Work) {
    const change = current.kind === "edit" ? api.editSection : api.rewriteSection;
    action.run(() => change(proposal.id, current.version, section.key, current.text.trim()));
  }

  const optional = OPTIONAL_SECTIONS.includes(section.key);
  const leftOut = optional && !section.body;
  const check = proposal.checks[section.key];
  // Drafts from before this part existed must be written again, so a tick there would be lost.
  const oldLayout = !proposal.content?.sections.some(({ key }) => key === "client_needs");
  const checkable = NEEDS_CHECK.includes(section.key) && !oldLayout;
  const shortest = work?.kind === "rewrite" ? 3 : optional ? 0 : 1;
  const attention = section.origin === "missing" || section.origin === "ai_proposed";
  return (
    <section aria-label={section.title} className="space-y-3 py-6">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h2 className="text-lg font-semibold">{section.title}</h2>
        <span className={`text-sm ${attention ? "text-warn" : "text-muted"}`}>{leftOut ? "Left out" : ORIGIN[section.origin]}</span>
      </div>

      {work?.kind !== "edit" && (
        <SectionBody
          body={section.body}
          verbatim={["entered", "missing"].includes(section.origin)}
          tables={section.tables}
        />
      )}
      {leftOut && !work && (
        <p className="text-sm text-muted">The client won&apos;t see this section. Write something to include it.</p>
      )}

      {work && (
        <form
          className="space-y-3"
          onSubmit={(event) => {
            event.preventDefault();
            save(work);
          }}
        >
          <Field
            label={work.kind === "edit" ? `Edit ${section.title.toLowerCase()}` : "What should change?"}
            hint={
              work.kind === "edit"
                ? `Use **bold** for bold, and start a line with - for a bullet.${optional ? " Leave it blank to leave this section out." : ""}`
                : "Only this section is rewritten. For example: make it shorter, or explain the training."
            }
          >
            {(control) => (
              <textarea
                {...control}
                autoFocus
                rows={work.kind === "edit" ? 12 : 3}
                maxLength={work.kind === "edit" ? 10_000 : 2000}
                value={work.text}
                disabled={action.busy}
                onChange={(event) => setWork({ ...work, text: event.target.value })}
              />
            )}
          </Field>
          {action.error && <FailureNotice title="That didn't work" error={action.error} />}
          <div className="flex gap-3">
            <Button type="submit" disabled={action.busy || !editable || work.text.trim().length < shortest}>
              {work.kind === "edit" ? "Save section" : "Rewrite section"}
            </Button>
            <Button variant="secondary" disabled={action.busy} onClick={() => setWork(null)}>
              Cancel
            </Button>
          </div>
        </form>
      )}

      {action.error && !work && <FailureNotice title="That didn't work" error={action.error} />}
      {checkable && editable && !work && section.origin !== "missing" && (
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            className="mt-0.5 size-4"
            checked={check !== undefined}
            disabled={action.busy}
            onChange={(event) => {
              const { checked } = event.target;
              action.run(() => api.checkSection(proposal.id, proposal.version, section.key, checked));
            }}
          />
          <span>
            I&apos;ve checked this, and we can stand by it.
            {check && <span className="text-muted"> Checked by {check.name}, {formatTime(check.at)}.</span>}
          </span>
        </label>
      )}

      {editable && !work && (
        <div className="-ml-4 flex flex-wrap">
          {FROM_DETAILS.includes(section.key) ? (
            <p className="ml-4 text-sm text-muted">Change this in the Details tab.</p>
          ) : (
            <Button variant="quiet" onClick={() => begin("edit")} aria-label={`Edit ${section.title}`}>
              Edit
            </Button>
          )}
          {!NO_REWRITE.includes(section.key) && (
            <Button variant="quiet" onClick={() => begin("rewrite")} aria-label={`Rewrite ${section.title} with AI`}>
              Rewrite with AI
            </Button>
          )}
        </div>
      )}
    </section>
  );
}
