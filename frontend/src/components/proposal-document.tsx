import type { ReactNode } from "react";
import Markdown from "react-markdown";
import { formatDate } from "@/lib/labels";

/** Formatted text, or text shown exactly as it was typed. */
export function SectionBody({ body, verbatim }: { body: string; verbatim: boolean }) {
  if (verbatim) return <p className="whitespace-pre-wrap break-words">{body}</p>;
  return (
    <div className="prose-proposal max-w-prose break-words leading-relaxed">
      <Markdown disallowedElements={["img"]}>{body}</Markdown>
    </div>
  );
}

interface ProposalDocumentProps {
  titleAs: "h1" | "h2";
  document: {
    company_name: string;
    salesperson_name: string;
    document_date: string;
    sections: { key: string; title: string; body: string; verbatim: boolean; note?: ReactNode }[];
  };
}

/** A locked proposal as a page. The approver and the client see the same words through this. */
export function ProposalDocument({ document, titleAs: Title }: ProposalDocumentProps) {
  const SectionTitle = Title === "h1" ? "h2" : "h3";
  return (
    <article className="rounded-md border border-line bg-surface px-5 py-8 sm:px-10">
      <header className="space-y-1 pb-2">
        <Title className="break-words text-2xl font-semibold">Proposal for {document.company_name}</Title>
        <p className="text-sm text-muted">
          Prepared by {document.salesperson_name}, Koya Talent
          <br />
          {formatDate(document.document_date)}
        </p>
      </header>
      {document.sections.map((section) => (
        <section key={section.key} className="space-y-3 pt-6">
          <div className="flex flex-wrap items-baseline justify-between gap-x-4">
            <SectionTitle className="text-lg font-semibold">{section.title}</SectionTitle>
            {section.note}
          </div>
          <SectionBody body={section.body} verbatim={section.verbatim} />
        </section>
      ))}
    </article>
  );
}
