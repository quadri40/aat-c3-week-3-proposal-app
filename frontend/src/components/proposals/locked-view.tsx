import { useQuery } from "@tanstack/react-query";
import { PdfDownload } from "@/components/pdf-download";
import { ProposalDocument } from "@/components/proposal-document";
import { Button } from "@/components/ui/button";
import { FailureNotice } from "@/components/ui/notice";
import { api, keys, type Proposal, type Submission } from "@/lib/api";
import { ORIGIN } from "@/lib/labels";
import { Credits } from "./credits";

interface LockedViewProps {
  id: string;
  submission: Submission;
  checks?: Proposal["checks"];
  content?: Proposal["content"];
  /** True once the salesperson has it back, so this isn't what the client will get. */
  replaced?: boolean;
}

/** The version locked at submission, with notes on how each part was written. */
export function LockedView({ id, submission, checks = {}, content, replaced }: LockedViewProps) {
  const locked = useQuery({
    queryKey: keys.submission(submission.id),
    queryFn: () => api.submission(id, submission.id),
    staleTime: Infinity,
  });
  if (locked.error) {
    return (
      <FailureNotice
        title="The proposal text didn't load"
        error={locked.error}
        action={<Button onClick={() => locked.refetch()}>Try again</Button>}
      />
    );
  }
  if (!locked.data) return <p className="text-muted">Loading…</p>;
  const sections = locked.data.sections.map((section) => ({
    ...section,
    verbatim: section.origin === "entered",
    note: (
      <span className={`text-sm ${section.origin === "ai_proposed" && !checks[section.key] ? "text-warn" : "text-muted"}`}>
        {ORIGIN[section.origin]}
        {checks[section.key] && `. Checked by ${checks[section.key].name}`}
      </span>
    ),
  }));
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <p className="text-sm text-muted">
          {replaced
            ? "The salesperson is changing this, so the client will get a newer version."
            : "The client sees exactly this text, but not the notes on who wrote each part."}
        </p>
        <PdfDownload path={api.submissionPdf(id, submission.id)} company={locked.data.company_name} />
      </div>
      <ProposalDocument titleAs="h2" document={{ ...locked.data, sections }} />
      {content && <Credits content={content} />}
    </div>
  );
}
