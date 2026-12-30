import type { ReactNode } from "react";
import Markdown from "react-markdown";
import type { Table } from "@/lib/api";
import { formatDate } from "@/lib/labels";

/** Prices, payments and milestones, as our own code laid them out. */
function SectionTable({ table }: { table: Table }) {
  const money = ["Price", "Amount"].includes(table.columns.at(-1) ?? "");
  const cell = (index: number) =>
    `py-2 align-top break-words ${money && index === table.columns.length - 1 ? "whitespace-nowrap pl-4 text-right tabular-nums" : "pr-4"}`;
  return (
    <table className="w-full border-collapse text-left">
      {table.title && <caption className="pb-1 text-left font-medium">{table.title}</caption>}
      <thead>
        <tr className="border-b border-line text-sm text-muted">
          {table.columns.map((name, index) => (
            <th key={name} scope="col" className={`font-medium ${cell(index)}`}>
              {name}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {table.rows.map((row, line) => (
          <tr key={line} className="border-b border-line">
            {row.map((text, index) => (
              <td key={index} className={cell(index)}>
                {text}
              </td>
            ))}
          </tr>
        ))}
        {table.total && (
          <tr className="border-t-2 border-ink font-semibold">
            {table.total.map((text, index) => (
              <td key={index} className={cell(index)}>
                {text}
              </td>
            ))}
          </tr>
        )}
      </tbody>
    </table>
  );
}

/** Tables first, then formatted text, or text shown exactly as it was typed. */
export function SectionBody({ body, verbatim, tables = [] }: { body: string; verbatim: boolean; tables?: Table[] }) {
  return (
    <>
      {tables.map((table, index) => (
        <SectionTable key={index} table={table} />
      ))}
      {body && <SectionText body={body} verbatim={verbatim} />}
    </>
  );
}

function SectionText({ body, verbatim }: { body: string; verbatim: boolean }) {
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
    sections: { key: string; title: string; body: string; verbatim: boolean; tables?: Table[]; note?: ReactNode }[];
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
          <SectionBody body={section.body} verbatim={section.verbatim} tables={section.tables} />
        </section>
      ))}
    </article>
  );
}
