import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { FailureNotice } from "@/components/ui/notice";
import { api, type Outcome, type Proposal } from "@/lib/api";
import { formatDate, OUTCOME } from "@/lib/labels";
import { useProposalAction } from "./use-proposal-action";

/** What the client decided, as the salesperson heard it. The client never sees this. */
export function OutcomePanel({ proposal }: { proposal: Proposal }) {
  const { id, version, outcome } = proposal;
  const [changing, setChanging] = useState(false);
  const [choice, setChoice] = useState<Outcome | null>(null);
  const [reason, setReason] = useState("");
  const [needsReason, setNeedsReason] = useState(false);
  const action = useProposalAction(() => {
    setChanging(false);
    setChoice(null);
    setReason("");
  });
  const owner = proposal.actions.includes("record_outcome");
  if (!outcome && !owner) return null;

  function save() {
    if (choice === "LOST" && !reason.trim()) {
      setNeedsReason(true);
      return;
    }
    action.run(() => api.recordOutcome(id, version, choice, reason));
  }

  return (
    <section aria-label="Outcome" className="space-y-4 rounded-md border border-line bg-surface px-5 py-4">
      {outcome && !changing ? (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="min-w-0 space-y-1">
            <p>
              <span className="font-medium">{OUTCOME[outcome.outcome].label}</span>, recorded {formatDate(outcome.at)}
            </p>
            {outcome.reason && <p className="whitespace-pre-wrap break-words text-sm">{outcome.reason}</p>}
          </div>
          {owner && (
            <Button
              variant="quiet"
              onClick={() => {
                setChoice(outcome.outcome);
                setReason(outcome.reason ?? "");
                setChanging(true);
              }}
            >
              Change
            </Button>
          )}
        </div>
      ) : (
        <form
          className="space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            save();
          }}
        >
          <fieldset className="space-y-2">
            <legend className="font-medium">What did the client decide?</legend>
            <div className="flex flex-wrap gap-x-6 gap-y-2">
              {(Object.keys(OUTCOME) as Outcome[]).map((value) => (
                <label key={value} className="flex min-h-10 items-center gap-2 text-sm">
                  <input
                    type="radio"
                    name="outcome"
                    className="size-4"
                    checked={choice === value}
                    onChange={() => setChoice(value)}
                  />
                  {OUTCOME[value].label}
                </label>
              ))}
            </div>
          </fieldset>
          {choice && (
            <Field
              label="Reason"
              required={choice === "LOST"}
              hint="Kept for the team. The client never sees it."
              error={needsReason ? "Say briefly why it was lost." : undefined}
            >
              {(control) => (
                <textarea
                  {...control}
                  rows={2}
                  maxLength={500}
                  value={reason}
                  onChange={(event) => {
                    setReason(event.target.value);
                    setNeedsReason(false);
                  }}
                />
              )}
            </Field>
          )}
          {action.error && <FailureNotice title="It wasn't recorded" error={action.error} />}
          <div className="flex flex-wrap gap-3">
            <Button type="submit" disabled={!choice || action.busy}>
              Record outcome
            </Button>
            {changing && (
              <>
                <Button
                  variant="secondary"
                  disabled={action.busy}
                  onClick={() => action.run(() => api.recordOutcome(id, version, null, ""))}
                >
                  They haven&apos;t decided yet
                </Button>
                <Button variant="quiet" disabled={action.busy} onClick={() => setChanging(false)}>
                  Cancel
                </Button>
              </>
            )}
          </div>
        </form>
      )}
    </section>
  );
}
