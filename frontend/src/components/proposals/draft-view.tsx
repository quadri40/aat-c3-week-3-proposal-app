import Markdown from "react-markdown";
import { Notice } from "@/components/ui/notice";
import type { Proposal, Section } from "@/lib/api";
import { formatTime, ORIGIN } from "@/lib/labels";

const AI_ELEMENTS = ["p", "ul", "ol", "li", "strong", "em"];

export function DraftView({ content }: { content: NonNullable<Proposal["content"]> }) {
  return (
    <div className="space-y-6">
      {content.is_stale && (
        <Notice tone="warn" title="The details have changed since this draft">
          <p>Generate it again from the Details tab to bring it up to date.</p>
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
          <SectionView key={section.key} section={section} />
        ))}
      </article>
      <p className="text-sm text-muted">
        Draft {content.number}, {formatTime(content.created_at)}.{" "}
        {content.provider === "simulated" ? "Simulated text, not written by an AI model." : `Written with ${content.model}.`}
      </p>
    </div>
  );
}

function SectionView({ section }: { section: Section }) {
  const verbatim = section.origin === "entered" || section.origin === "missing";
  const attention = section.origin === "missing" || section.origin === "ai_proposed";
  return (
    <section className="space-y-3 py-6">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4">
        <h2 className="text-lg font-semibold">{section.title}</h2>
        <span className={`text-sm ${attention ? "text-warn" : "text-muted"}`}>{ORIGIN[section.origin]}</span>
      </div>
      {verbatim ? (
        <p className="whitespace-pre-wrap break-words">{section.body}</p>
      ) : (
        <div className="prose-proposal max-w-prose break-words leading-relaxed">
          <Markdown allowedElements={AI_ELEMENTS} unwrapDisallowed>
            {section.body}
          </Markdown>
        </div>
      )}
    </section>
  );
}
