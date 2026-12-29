"use client";

import { useQuery } from "@tanstack/react-query";
import { PdfDownload } from "@/components/pdf-download";
import { ProposalDocument } from "@/components/proposal-document";
import { Button } from "@/components/ui/button";
import { FailureNotice, Notice } from "@/components/ui/notice";
import { api, ApiError } from "@/lib/api";
import { formatDate } from "@/lib/labels";

/** What the client sees: the approved proposal and a way to save it. */
export function ClientProposal({ token }: { token: string }) {
  const proposal = useQuery({
    queryKey: ["client", token],
    queryFn: () => api.clientProposal(token),
    staleTime: Infinity,
  });
  const { error } = proposal;
  const closed = error instanceof ApiError && [404, 410].includes(error.status) ? error.message : null;

  return (
    <main className="mx-auto max-w-3xl space-y-6 px-4 py-8">
      {proposal.isPending && <p className="text-muted">Loading…</p>}
      {closed && (
        <Notice tone="warn" title={closed}>
          <p>Ask the person who sent it to you for a new one.</p>
        </Notice>
      )}
      {error && !closed && (
        <FailureNotice
          title="The proposal didn't load"
          error={error}
          action={<Button onClick={() => proposal.refetch()}>Try again</Button>}
        />
      )}
      {proposal.data && (
        <>
          <div className="flex flex-wrap items-center justify-between gap-4">
            <p className="text-sm text-muted">This link works until {formatDate(proposal.data.expires_at)}.</p>
            <PdfDownload path={api.clientPdf(token)} company={proposal.data.company_name} variant="primary" />
          </div>
          <ProposalDocument titleAs="h1" document={proposal.data} />
        </>
      )}
    </main>
  );
}
