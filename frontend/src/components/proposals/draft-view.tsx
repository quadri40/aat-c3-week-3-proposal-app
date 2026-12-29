import { Notice } from "@/components/ui/notice";
import type { Proposal } from "@/lib/api";
import { formatTime } from "@/lib/labels";
import { SectionView } from "./section-view";

interface DraftViewProps {
  proposal: Proposal;
  content: NonNullable<Proposal["content"]>;
}

export function DraftView({ proposal, content }: DraftViewProps) {
  const editable = proposal.actions.includes("edit_sections");
  return (
    <div className="space-y-6">
      {content.may_be_outdated && editable && (
        <Notice tone="warn" title="The details have changed since this was written">
          <p>Check that the text still matches, or generate it again from the Details tab.</p>
        </Notice>
      )}
      {content.missing_information.length > 0 && (
        <Notice tone="warn" title="Missing information">
          <ul className="list-disc pl-5">
            {content.missing_information.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </Notice>
      )}
      <article className="divide-y divide-line rounded-md border border-line bg-surface px-5 sm:px-8">
        {content.sections.map((section) => (
          <SectionView key={section.key} proposal={proposal} section={section} editable={editable} />
        ))}
      </article>
      <p className="text-sm text-muted">
        Draft {content.number}, {formatTime(content.created_at)}.{" "}
        {content.provider === "simulated"
          ? "Simulated text, not written by an AI model."
          : `Written with ${content.model}.`}
      </p>
    </div>
  );
}
