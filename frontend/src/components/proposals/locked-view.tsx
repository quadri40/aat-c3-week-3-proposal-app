import { useQuery } from "@tanstack/react-query";
import { PdfDownload } from "@/components/pdf-download";
import { ProposalDocument } from "@/components/proposal-document";
import { Button } from "@/components/ui/button";
import { FailureNotice } from "@/components/ui/notice";
import { api, keys, type Proposal, type Submission } from "@/lib/api";
import { ORIGIN } from "@/lib/labels";

/** The version locked at submission, with notes on how each part was written. */
export function LockedView({ proposal, submission }: { proposal: Proposal; submission: Submission }) {
  const locked = useQuery({
    queryKey: keys.submission(submission.id),
    queryFn: () => api.submission(proposal.id, submission.id),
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
      <span className={`text-sm ${section.origin === "ai_proposed" ? "text-warn" : "text-muted"}`}>
        {ORIGIN[section.origin]}
      </span>
    ),
  }));
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <p className="text-sm text-muted">The client sees exactly this text, but not the notes on who wrote each part.</p>
        <PdfDownload path={api.submissionPdf(proposal.id, submission.id)} company={locked.data.company_name} />
      </div>
      <ProposalDocument titleAs="h2" document={{ ...locked.data, sections }} />
      {proposal.content && (
        <p className="text-sm text-muted">
          {proposal.content.provider === "simulated"
            ? "Simulated text, not written by an AI model."
            : `AI parts written with ${proposal.content.model}.`}
        </p>
      )}
    </div>
  );
}
