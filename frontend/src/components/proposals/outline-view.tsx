import { Notice } from "@/components/ui/notice";
import { StatusBadge } from "@/components/ui/status-badge";
import type { ProposalOutline, Submission } from "@/lib/api";
import { formatTime } from "@/lib/labels";
import { HistoryView } from "./history-view";
import { LockedView } from "./locked-view";

function decision({ state, decided_by, decided_at }: Submission) {
  const when = decided_at ? ` on ${formatTime(decided_at)}` : "";
  return state === "REJECTED"
    ? `${decided_by} asked for changes${when}`
    : `${decided_by} approved this${when}, and it was then taken back to edit`;
}

/** What a manager or approver may see while the salesperson is working on it. */
export function OutlineView({ proposal, withHistory }: { proposal: ProposalOutline; withHistory: boolean }) {
  const { submission } = proposal;
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <h1 className="min-w-0 break-words text-2xl font-semibold">{proposal.company_name || "Untitled proposal"}</h1>
        <StatusBadge status={proposal.status} />
        {proposal.revision > 1 && <span className="text-sm text-muted">Revision {proposal.revision}</span>}
      </div>
      <Notice tone="info" title={`${proposal.owner_name} is working on this`}>
        <p>You can read it once it&apos;s submitted for approval.</p>
      </Notice>
      <dl className="grid gap-3 sm:grid-cols-3">
        <Fact label="Client" value={proposal.client_name || "No client name yet"} />
        <Fact label="Salesperson" value={proposal.owner_name} />
        <Fact label={withHistory ? "Last changed" : "Sent back"} value={formatTime(proposal.updated_at)} />
      </dl>
      {submission && (
        <section aria-labelledby="decided" className="space-y-4">
          <h2 id="decided" className="text-lg font-semibold">
            The version that was decided on
          </h2>
          <Notice tone="warn" title={decision(submission)}>
            {submission.comment && <p className="whitespace-pre-wrap break-words">{submission.comment}</p>}
          </Notice>
          <LockedView id={proposal.id} submission={submission} replaced />
        </section>
      )}
      {withHistory && (
        <section aria-labelledby="history" className="space-y-3">
          <h2 id="history" className="text-lg font-semibold">
            History
          </h2>
          <HistoryView id={proposal.id} version={proposal.version} />
        </section>
      )}
    </>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-md border border-line bg-surface px-4 py-3">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="break-words font-medium">{value}</dd>
    </div>
  );
}
