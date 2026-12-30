import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useProposalAction } from "@/components/proposals/use-proposal-action";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { FailureNotice, Notice } from "@/components/ui/notice";
import { api, keys, type Proposal, type ProposalOutline } from "@/lib/api";

/** A manager gives a proposal to another salesperson. */
export function TransferPanel({ proposal }: { proposal: Proposal | ProposalOutline }) {
  const queryClient = useQueryClient();
  const [to, setTo] = useState("");
  const [needsChoice, setNeedsChoice] = useState(false);
  const people = useQuery({
    // By owner too, so the list is right again straight after a move.
    queryKey: keys.newOwners(proposal.id, proposal.owner_name),
    queryFn: () => api.newOwners(proposal.id),
    refetchOnMount: "always",
  });
  const action = useProposalAction<Proposal | ProposalOutline>(() => {
    setTo("");
    // Its other revisions moved as well.
    void queryClient.invalidateQueries({ queryKey: keys.anyProposal });
  });
  const chosen = people.data?.find((person) => person.id === to);

  function move() {
    if (!chosen) {
      setNeedsChoice(true);
      return;
    }
    if (window.confirm(`Move this proposal and all its revisions from ${proposal.owner_name} to ${chosen.name}?`)) {
      action.run(() => api.transfer(proposal.id, proposal.version, chosen.id));
    }
  }

  return (
    <section aria-labelledby="transfer" className="space-y-4 rounded-md border border-line bg-surface px-5 py-4">
      <h2 id="transfer" className="text-lg font-semibold">
        Move to another salesperson
      </h2>
      <ul className="list-disc space-y-1 pl-5 text-sm">
        <li>They get everything, including the call notes and supporting files. {proposal.owner_name} loses access.</li>
        <li>All revisions move together. Client links and a request waiting for approval carry on as they are.</li>
        <li>The text can still name {proposal.owner_name}. To change that, the new owner takes it back and edits it.</li>
        <li>Neither of them can ever approve it. Both are told about the move.</li>
      </ul>
      {people.error && (
        <FailureNotice
          title="The salespeople didn't load"
          error={people.error}
          action={<Button onClick={() => people.refetch()}>Try again</Button>}
        />
      )}
      {people.data?.length === 0 && <Notice tone="info" title="There is no other active salesperson" />}
      {people.data && people.data.length > 0 && (
        <>
          <Field label="New owner" error={needsChoice ? "Choose who gets it." : undefined}>
            {(control) => (
              <select
                {...control}
                value={chosen ? to : ""}
                disabled={action.busy}
                onChange={(event) => {
                  setTo(event.target.value);
                  setNeedsChoice(false);
                }}
              >
                <option value="">Choose a salesperson</option>
                {people.data.map((person) => (
                  <option key={person.id} value={person.id}>
                    {person.name} ({person.email})
                  </option>
                ))}
              </select>
            )}
          </Field>
          <Button variant="secondary" disabled={action.busy} onClick={move}>
            {action.busy ? "Moving…" : "Move proposal"}
          </Button>
        </>
      )}
      {action.error && <FailureNotice title="It wasn't moved" error={action.error} />}
    </section>
  );
}
