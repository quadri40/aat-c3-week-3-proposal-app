import { useQuery } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { Button } from "@/components/ui/button";
import { FailureNotice, Notice } from "@/components/ui/notice";
import { api, keys, type Delivery, type Proposal, type Submission } from "@/lib/api";
import { accessLabel, DELIVERY_PROBLEMS, deliveryLabel, formatDate, formatTime } from "@/lib/labels";
import { useProposalAction } from "./use-proposal-action";

export function DeliveryPanel({ proposal, submission }: { proposal: Proposal; submission: Submission }) {
  const router = useRouter();
  const action = useProposalAction((result) => {
    if (result.id !== proposal.id) router.push(`/proposals/${result.id}`);
  });
  const { id, version, status, failure } = proposal;
  const can = (name: Proposal["actions"][number]) => proposal.actions.includes(name);
  const latest = proposal.deliveries.at(0);
  const trouble = status === "SENT" && DELIVERY_PROBLEMS.includes(latest?.last_event ?? "");

  return (
    <section aria-label="Delivery" className="space-y-4 rounded-md border border-line bg-surface px-5 py-4">
      <p>
        Approved by {submission.decided_by}
        {submission.decided_at && ` on ${formatTime(submission.decided_at)}`}
      </p>
      {submission.comment && <p className="whitespace-pre-wrap break-words text-sm">{submission.comment}</p>}

      {status === "DELIVERING" && (
        <Notice tone="info" title="Sending…">
          <p>
            {latest?.error_code
              ? "The email service isn't answering properly. We keep trying, and the client won't get it twice."
              : "You can leave this page."}
          </p>
        </Notice>
      )}
      {failure && (status === "DELIVERY_FAILED" || status === "DELIVERY_UNCERTAIN") && (
        <FailureNotice title={status === "DELIVERY_FAILED" ? "It wasn't sent" : "We're not sure it arrived"} error={failure} />
      )}
      {status === "SENT" && latest && (
        <Notice tone={trouble ? "danger" : "info"} title={`Sent to ${latest.recipient_email}`}>
          <p>{deliveryLabel(latest.last_event)}</p>
          {latest.provider === "simulated" && <p>This is a simulated email. Nothing really left the app.</p>}
        </Notice>
      )}
      {action.error && <FailureNotice title="That didn't work" error={action.error} />}

      {can("send") && (
        <div className="space-y-3">
          <p className="text-sm">
            We&apos;ll email <span className="wrap-anywhere font-medium">{submission.recipient_email}</span> a private link to
            the approved proposal.{" "}
            {submission.valid_until && `The offer is open until ${formatDate(submission.valid_until)}. `}
            Editing the proposal now cancels the approval.
          </p>
          <div className="flex flex-wrap gap-3">
            <Button disabled={action.busy} onClick={() => action.run(() => api.send(id, version))}>
              {status === "DELIVERY_FAILED" ? "Try sending again" : "Send to client"}
            </Button>
            {can("withdraw") && (
              <Button
                variant="secondary"
                disabled={action.busy}
                onClick={() => {
                  if (window.confirm("Take this back? That cancels the approval, and it needs approving again.")) {
                    action.run(() => api.withdraw(id, version));
                  }
                }}
              >
                Take it back to edit
              </Button>
            )}
          </div>
        </div>
      )}
      {can("resolve") && (
        <div className="flex flex-wrap gap-3">
          <Button disabled={action.busy} onClick={() => action.run(() => api.resolveDelivery(id, version, "sent"))}>
            The client has it
          </Button>
          <Button
            variant="secondary"
            disabled={action.busy}
            onClick={() => action.run(() => api.resolveDelivery(id, version, "resend"))}
          >
            They don&apos;t, send it again
          </Button>
        </div>
      )}
      {can("revise") && (
        <div className="flex flex-wrap items-center gap-3">
          <Button variant="secondary" disabled={action.busy} onClick={() => action.run(() => api.revise(id, version))}>
            Make a revision
          </Button>
          <span className="text-sm text-muted">What was sent stays as it is. A revision needs its own approval.</span>
        </div>
      )}

      {proposal.deliveries.some((delivery) => delivery.state !== "FAILED") && (
        <ClientLinks
          proposal={proposal}
          busy={action.busy}
          onRevoke={(delivery) => action.run(() => api.revokeLink(id, version, delivery.id))}
        />
      )}
    </section>
  );
}

interface ClientLinksProps {
  proposal: Proposal;
  busy: boolean;
  onRevoke: (delivery: Delivery) => void;
}

function ClientLinks({ proposal, busy, onRevoke }: ClientLinksProps) {
  const accesses = useQuery({
    queryKey: keys.accesses(proposal.id),
    queryFn: () => api.accesses(proposal.id),
    refetchOnMount: "always",
  });
  // Only the owner may turn a link off, and only the owner ever has one of these actions.
  const owner = proposal.actions.length > 0;
  const live = proposal.deliveries.filter((delivery) => delivery.state !== "FAILED");
  return (
    <div className="space-y-3 border-t border-line pt-4 text-sm">
      <h2 className="font-medium">Client link</h2>
      {live.map((delivery) => (
        <div key={delivery.id} className="flex flex-wrap items-center justify-between gap-x-4">
          <p>
            {delivery.link_active
              ? `Works until ${formatDate(delivery.link_expires_at)}`
              : delivery.link_revoked_at
                ? `Turned off ${formatTime(delivery.link_revoked_at)}`
                : `Expired ${formatDate(delivery.link_expires_at)}`}
          </p>
          {delivery.link_active && owner && (
            <Button
              variant="quiet"
              disabled={busy}
              onClick={() => {
                if (window.confirm("Turn off this link? The client won't be able to open the proposal with it again.")) {
                  onRevoke(delivery);
                }
              }}
            >
              Turn off link
            </Button>
          )}
        </div>
      ))}
      {accesses.error && <FailureNotice title="The visits didn't load" error={accesses.error} />}
      {accesses.data?.length === 0 && <p className="text-muted">Not opened yet.</p>}
      {accesses.data && accesses.data.length > 0 && (
        <>
          <ul className="space-y-1">
            {accesses.data.map((visit) => (
              <li key={visit.id} className="flex flex-wrap justify-between gap-x-4">
                <span>{accessLabel(visit.kind)}</span>
                <span className="text-muted">
                  {visit.browser}, {visit.ip}, {formatTime(visit.at)}
                </span>
              </li>
            ))}
          </ul>
          <p className="text-muted">Email security scanners also open links, so a visit may not be the client.</p>
        </>
      )}
    </div>
  );
}
