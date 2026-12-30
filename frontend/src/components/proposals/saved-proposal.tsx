"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { TransferPanel } from "@/components/manager/transfer-panel";
import { useUser } from "@/components/signed-in";
import { FailureNotice } from "@/components/ui/notice";
import { api, keys } from "@/lib/api";
import { OutlineView } from "./outline-view";
import { ProposalEditor } from "./proposal-editor";

/** A saved proposal: whole, or only in outline while someone else is working on it. */
export function SavedProposal({ id }: { id: string }) {
  const user = useUser();
  const proposal = useQuery({ queryKey: keys.proposal(id), queryFn: () => api.proposal(id) });
  if (proposal.error && !proposal.data) {
    return (
      <FailureNotice
        title="This proposal didn't open"
        error={proposal.error}
        action={
          <Link href="/" className="underline">
            Back to proposals
          </Link>
        }
      />
    );
  }
  if (!proposal.data) return <p className="text-muted">Loading…</p>;
  const manages = user.roles.includes("MANAGER");
  return (
    <>
      {proposal.data.outline ? (
        <OutlineView proposal={proposal.data} withHistory={manages} />
      ) : (
        // Starts afresh when a manager moves it to or from themselves.
        <ProposalEditor key={String(proposal.data.own)} id={id} />
      )}
      {manages && <TransferPanel proposal={proposal.data} />}
    </>
  );
}
