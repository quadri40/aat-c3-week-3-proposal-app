"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useUser } from "@/components/signed-in";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { FailureNotice, Notice } from "@/components/ui/notice";
import { api, keys, type RoleRequest } from "@/lib/api";
import { formatTime, ROLE, roleNames } from "@/lib/labels";

/** Becoming an approver or a manager takes two people. This is the second one's part. */
export function RoleRequests() {
  // Explains the page to anyone else. The server refuses them on its own.
  if (!useUser().roles.includes("MANAGER")) return <Notice tone="warn" title="Only managers can open this page" />;
  return (
    <>
      <h1 className="text-2xl font-semibold">Role requests</h1>
      <p className="text-muted">
        Approvers decide what goes to clients. Managers see every submitted proposal and confirm these requests.
      </p>
      <Waiting />
    </>
  );
}

function Waiting() {
  const requests = useQuery({ queryKey: keys.roleRequests, queryFn: api.roleRequests, refetchOnMount: "always" });
  if (requests.error) {
    return (
      <FailureNotice
        title="The requests didn't load"
        error={requests.error}
        action={<Button onClick={() => requests.refetch()}>Try again</Button>}
      />
    );
  }
  if (!requests.data) return <p className="text-muted">Loading…</p>;
  if (requests.data.length === 0) {
    return (
      <p className="rounded-md border border-line bg-surface px-4 py-10 text-center text-muted">Nothing is waiting.</p>
    );
  }
  return (
    <ul className="space-y-4">
      {requests.data.map((request) => (
        <Request key={request.id} request={request} />
      ))}
    </ul>
  );
}

function Request({ request }: { request: RoleRequest }) {
  const queryClient = useQueryClient();
  const [reason, setReason] = useState("");
  const [needsReason, setNeedsReason] = useState(false);
  const decide = useMutation({
    mutationFn: (decision: "confirm" | "decline") => api.decideRole(request.id, decision, reason),
    onSuccess: (left) => queryClient.setQueryData(keys.roleRequests, left),
  });

  return (
    <li className="space-y-4 rounded-md border border-line bg-surface px-5 py-4">
      <div>
        <p className="break-words font-medium">
          {request.person_name}: {ROLE[request.role]}
        </p>
        <p className="break-all text-sm text-muted">{request.person_email}</p>
        <p className="text-sm text-muted">
          Now: {roleNames(request.roles) || "no role"}. Asked for by {request.requested_by} on{" "}
          {formatTime(request.created_at)}. Runs out {formatTime(request.expires_at)}.
        </p>
      </div>
      {request.can_decide ? (
        <>
          <Field label="Reason" hint="Needed if you decline." error={needsReason ? "Say why." : undefined}>
            {(control) => (
              <textarea
                {...control}
                rows={2}
                maxLength={2000}
                value={reason}
                onChange={(event) => {
                  setReason(event.target.value);
                  setNeedsReason(false);
                }}
              />
            )}
          </Field>
          {decide.error && <FailureNotice title="That didn't work" error={decide.error} />}
          <div className="flex flex-wrap gap-3">
            <Button disabled={decide.isPending} onClick={() => decide.mutate("confirm")}>
              Confirm
            </Button>
            <Button
              variant="secondary"
              disabled={decide.isPending}
              onClick={() => (reason.trim() ? decide.mutate("decline") : setNeedsReason(true))}
            >
              Decline
            </Button>
          </div>
        </>
      ) : (
        <p className="text-sm">Another manager has to decide this one, because you asked for it or it&apos;s your own.</p>
      )}
    </li>
  );
}
