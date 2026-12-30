import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { FailureNotice, Notice } from "@/components/ui/notice";
import { api, type Proposal, type ProposalOutline, type Submission } from "@/lib/api";
import { formatDate, formatTime } from "@/lib/labels";
import { DeliveryPanel } from "./delivery-panel";
import { OutcomePanel } from "./outcome-panel";
import { useProposalAction } from "./use-proposal-action";

/** What happens next: submitting, deciding, sending, and what came of it. */
export function WorkflowPanel({ proposal, unsaved }: { proposal: Proposal; unsaved: boolean }) {
  const { submission } = proposal;
  const can = (action: Proposal["actions"][number]) => proposal.actions.includes(action);
  return (
    <>
      {submission?.state === "REJECTED" && proposal.status === "IN_REVIEW" && (
        <Notice tone="warn" title={`${submission.decided_by ?? "The approver"} asked for changes`}>
          <p className="whitespace-pre-wrap break-words">{submission.comment}</p>
        </Notice>
      )}
      {can("submit") && <SubmitPanel proposal={proposal} unsaved={unsaved} />}
      {proposal.status === "PENDING_APPROVAL" && submission && (
        <PendingPanel proposal={proposal} submission={submission} />
      )}
      {proposal.status === "SENT" && <OutcomePanel proposal={proposal} />}
      {submission?.state === "APPROVED" && <DeliveryPanel proposal={proposal} submission={submission} />}
    </>
  );
}

function SubmitPanel({ proposal, unsaved }: { proposal: Proposal; unsaved: boolean }) {
  const [checked, setChecked] = useState(false);
  const action = useProposalAction();
  const outdated = proposal.content?.may_be_outdated ?? false;
  const blocked = proposal.blockers.length > 0;
  return (
    <section aria-label="Submit for approval" className="space-y-3 rounded-md border border-line bg-surface px-5 py-4">
      {blocked ? (
        <>
          <p className="font-medium">Finish these before submitting</p>
          <ul className="list-disc pl-5 text-sm">
            {proposal.blockers.map((item) => (
              <li key={item}>{item}</li>
            ))}
          </ul>
        </>
      ) : (
        <p className="text-sm">
          Submitting locks the text the client will see until an approver decides. The offer will be open for{" "}
          {proposal.intake.valid_days} days from today.
        </p>
      )}
      {outdated && !blocked && (
        <label className="flex items-start gap-2 text-sm">
          <input
            type="checkbox"
            className="mt-0.5 size-4"
            checked={checked}
            onChange={(event) => setChecked(event.target.checked)}
          />
          The details changed after this was written. I&apos;ve checked that the text still matches.
        </label>
      )}
      {proposal.no_approver && !blocked && (
        <NoApprover>You can still submit it. Managers will be told, so they can arrange another approver.</NoApprover>
      )}
      {action.error && <FailureNotice title="It wasn't submitted" error={action.error} />}
      <div className="flex flex-wrap items-center gap-3">
        <Button
          disabled={blocked || unsaved || action.busy || (outdated && !checked)}
          onClick={() => action.run(() => api.submit(proposal.id, proposal.version, checked))}
        >
          {action.busy ? "Submitting…" : "Submit for approval"}
        </Button>
        {unsaved && <span className="text-sm text-muted">Save your changes in the Details tab first.</span>}
      </div>
    </section>
  );
}

function NoApprover({ children }: { children: string }) {
  return (
    <Notice tone="warn" title="Nobody can approve this right now">
      <p>Every active approver has owned or submitted it, or there are none. {children}</p>
    </Notice>
  );
}

function PendingPanel({ proposal, submission }: { proposal: Proposal; submission: Submission }) {
  const [comment, setComment] = useState("");
  const [needsComment, setNeedsComment] = useState(false);
  // Once sent back, the proposal is private to the salesperson again, and an approver gets its outline.
  const action = useProposalAction<Proposal | ProposalOutline>();
  const deciding = proposal.actions.includes("decide");

  function decide(decision: "approve" | "reject") {
    if (decision === "reject" && !comment.trim()) {
      setNeedsComment(true);
      return;
    }
    action.run(() => api.decide(proposal.id, proposal.version, submission.id, decision, comment));
  }

  return (
    <section aria-label="Approval" className="space-y-4 rounded-md border border-line bg-surface px-5 py-4">
      <p>
          Submitted {(deciding || submission.submitted_by !== proposal.owner_name) && `by ${submission.submitted_by} `}on {formatTime(submission.submitted_at)}, for{" "}
          <span className="wrap-anywhere">{submission.recipient_email}</span>
          {submission.valid_until && `. The offer is open until ${formatDate(submission.valid_until)}.`}
      </p>
      {submission.contact_email && (
        <p className="text-sm">
          The client&apos;s replies go to <span className="wrap-anywhere">{submission.contact_email}</span>.
        </p>
      )}
      {proposal.no_approver && <NoApprover>It waits until a manager arranges another approver.</NoApprover>}
      {deciding && (
        <>
          <p className="text-sm text-muted">
            Read the text below: it&apos;s exactly what the client gets. Approving doesn&apos;t send it; {proposal.owner_name} does that next.
          </p>
          <Field
            label="Comment"
            hint="Needed if you ask for changes."
            error={needsComment ? "Say what needs to change." : undefined}
          >
            {(control) => (
              <textarea
                {...control}
                rows={3}
                maxLength={2000}
                value={comment}
                onChange={(event) => {
                  setComment(event.target.value);
                  setNeedsComment(false);
                }}
              />
            )}
          </Field>
        </>
      )}
      {action.error && <FailureNotice title="That didn't work" error={action.error} />}
      <div className="flex flex-wrap gap-3">
        {deciding && (
          <>
            <Button disabled={action.busy} onClick={() => decide("approve")}>
              Approve
            </Button>
            <Button variant="secondary" disabled={action.busy} onClick={() => decide("reject")}>
              Ask for changes
            </Button>
          </>
        )}
        {proposal.actions.includes("withdraw") && (
          <Button
            variant="secondary"
            disabled={action.busy}
            onClick={() => action.run(() => api.withdraw(proposal.id, proposal.version))}
          >
            Take it back to edit
          </Button>
        )}
      </div>
    </section>
  );
}
