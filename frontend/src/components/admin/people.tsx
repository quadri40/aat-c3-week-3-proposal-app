"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { AdminOnly } from "@/components/admin/admin-only";
import { useUser } from "@/components/signed-in";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { FailureNotice, Notice } from "@/components/ui/notice";
import { api, ApiError, keys, type AccountState, type NewPassword, type Person, type Role } from "@/lib/api";
import { formatTime, ROLE, roleNames } from "@/lib/labels";

const ROLES = Object.keys(ROLE) as Role[];

export function People() {
  return (
    <AdminOnly>
      <h1 className="text-2xl font-semibold">People</h1>
      <Accounts />
    </AdminOnly>
  );
}

function Accounts() {
  const people = useQuery({ queryKey: keys.people, queryFn: api.people, refetchOnMount: "always" });
  const [shown, setShown] = useState<NewPassword | null>(null);
  if (people.error) {
    return (
      <FailureNotice
        title="The accounts didn't load"
        error={people.error}
        action={<Button onClick={() => people.refetch()}>Try again</Button>}
      />
    );
  }
  if (!people.data) return <p className="text-muted">Loading…</p>;
  return (
    <div className="space-y-8">
      {shown && (
        <Notice
          tone="info"
          title={`Password for ${shown.person.name}`}
          action={
            <Button variant="secondary" onClick={() => setShown(null)}>
              Done
            </Button>
          }
        >
          <p>
            <code className="select-all break-all text-base">{shown.password}</code>
          </p>
          <p>Pass it on privately. You can&apos;t see it again, but you can make a new one.</p>
        </Notice>
      )}
      <ul className="divide-y divide-line rounded-md border border-line bg-surface">
        {people.data.map((person) => (
          <PersonRow key={person.id} person={person} onPassword={setShown} />
        ))}
      </ul>
      <AddPerson onAdded={setShown} />
    </div>
  );
}

function PersonRow({ person, onPassword }: { person: Person; onPassword: (made: NewPassword) => void }) {
  const queryClient = useQueryClient();
  const own = useUser().id === person.id;
  const refresh = () => queryClient.invalidateQueries({ queryKey: keys.people });
  const update = useMutation({ mutationFn: api.updatePerson, onSettled: refresh });
  const reset = useMutation({ mutationFn: () => api.resetPassword(person.id), onSuccess: onPassword });
  const busy = update.isPending || reset.isPending;
  const waiting = person.requests.filter((request) => request.state === "PENDING");
  const declined = person.requests.filter((request) => request.state === "DECLINED");
  // A role that waits for a manager counts as ticked, so other changes don't take the request back.
  const ticked = [...person.roles, ...waiting.map((request) => request.role)];

  function change(state: AccountState) {
    const question = {
      ACTIVE: `Turn ${person.name}'s account back on? They can sign in again, with the roles ticked here.`,
      SUSPENDED: `Suspend ${person.name}? They will be signed out now and can't sign in. Links their clients have keep working.`,
      OFF: `Turn off ${person.name}'s account? They can't sign in after this.`,
    }[state];
    if (window.confirm(question)) update.mutate({ ...person, roles: ticked, state });
  }
  function newPassword() {
    if (window.confirm(`Make a new password for ${person.name}? The old one stops working now.`)) reset.mutate();
  }

  return (
    <li className="space-y-3 px-4 py-3">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-3">
        <div className="min-w-0">
          <p className="break-words font-medium">
            {person.name}
            {own && <span className="font-normal text-muted"> (you)</span>}
            {person.state === "SUSPENDED" && <span className="font-normal text-warn"> (suspended)</span>}
            {person.state === "OFF" && <span className="font-normal text-muted"> (turned off)</span>}
          </p>
          <p className="break-all text-sm text-muted">{person.email}</p>
        </div>
        {own ? (
          <span className="text-sm text-muted">{roleNames(person.roles) || "No role"}. Another admin can change your account.</span>
        ) : (
          <div className="flex flex-wrap items-center gap-2">
            <Roles
              legend={`Roles of ${person.name}`}
              legendHidden
              value={ticked}
              disabled={busy}
              onChange={(roles) => update.mutate({ ...person, roles })}
            />
            <Button variant="quiet" disabled={busy} onClick={newPassword}>
              New password
            </Button>
            {person.state === "ACTIVE" ? (
              <Button variant="quiet" disabled={busy} onClick={() => change("SUSPENDED")}>
                Suspend
              </Button>
            ) : (
              <Button variant="quiet" disabled={busy} onClick={() => change("ACTIVE")}>
                Turn on
              </Button>
            )}
            {person.state !== "OFF" && (
              <Button variant="quiet" disabled={busy} onClick={() => change("OFF")}>
                Turn off
              </Button>
            )}
          </div>
        )}
      </div>
      {waiting.map((request) => (
        <p key={request.role} className="text-sm text-warn">
          {ROLE[request.role]} is waiting for a manager to confirm, until {formatTime(request.expires_at)}.
        </p>
      ))}
      {declined.map((request) => (
        <p key={request.role} className="break-words text-sm text-muted">
          {ROLE[request.role]} was declined by {request.decided_by}: {request.reason}
        </p>
      ))}
      {update.error && <FailureNotice title="This wasn't changed" error={update.error} />}
      {reset.error && <FailureNotice title="The password wasn't changed" error={reset.error} />}
    </li>
  );
}

interface RolesProps {
  legend: string;
  legendHidden?: boolean;
  value: Role[];
  disabled?: boolean;
  onChange: (roles: Role[]) => void;
}

/** Any mix of roles, but never none: the last one ticked stays ticked. */
function Roles({ legend, legendHidden, value, disabled, onChange }: RolesProps) {
  return (
    <fieldset className="space-y-1">
      <legend className={legendHidden ? "sr-only" : "text-sm font-medium"}>{legend}</legend>
      <div className="flex flex-wrap gap-x-4">
        {ROLES.map((role) => {
          const held = value.includes(role);
          return (
            <label key={role} className="flex min-h-10 cursor-pointer items-center gap-2 text-sm">
              <input
                type="checkbox"
                className="size-4 accent-brand"
                checked={held}
                disabled={disabled || (held && value.length === 1)}
                onChange={() => onChange(held ? value.filter((other) => other !== role) : [...value, role])}
              />
              {ROLE[role]}
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}

const BLANK = { name: "", email: "", roles: ["SALESPERSON"] as Role[] };

function AddPerson({ onAdded }: { onAdded: (made: NewPassword) => void }) {
  const queryClient = useQueryClient();
  const [details, setDetails] = useState(BLANK);
  const add = useMutation({
    mutationFn: () => api.addPerson(details),
    onSuccess: (made) => {
      setDetails(BLANK);
      onAdded(made);
      void queryClient.invalidateQueries({ queryKey: keys.people });
    },
  });
  const wrong = add.error instanceof ApiError ? (add.error.detail.fields ?? []) : [];
  const errorFor = (field: string) => (wrong.some((item) => item.field === field) ? "Check this." : undefined);

  function submit(event: FormEvent) {
    event.preventDefault();
    add.mutate();
  }

  return (
    <form onSubmit={submit} className="space-y-4">
      <h2 className="text-lg font-semibold">Add a person</h2>
      <div className="grid gap-4 sm:grid-cols-3">
        <Field label="Name" error={errorFor("name")}>
          {(control) => (
            <input
              {...control}
              required
              maxLength={200}
              autoComplete="off"
              value={details.name}
              onChange={(event) => setDetails({ ...details, name: event.target.value })}
            />
          )}
        </Field>
        <Field label="Email" error={errorFor("email")}>
          {(control) => (
            <input
              {...control}
              type="email"
              required
              maxLength={254}
              autoComplete="off"
              value={details.email}
              onChange={(event) => setDetails({ ...details, email: event.target.value })}
            />
          )}
        </Field>
        <Roles legend="Roles" value={details.roles} onChange={(roles) => setDetails({ ...details, roles })} />
      </div>
      <p className="text-sm text-muted">Approver and Manager start once a manager confirms them. Taking a role away is immediate.</p>
      {add.error && <FailureNotice title="The account wasn't added" error={add.error} />}
      <Button type="submit" disabled={add.isPending}>
        {add.isPending ? "Adding…" : "Add person"}
      </Button>
    </form>
  );
}
