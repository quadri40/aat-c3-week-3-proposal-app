"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { useUser } from "@/components/signed-in";
import { Button, buttonClass } from "@/components/ui/button";
import { Chevron } from "@/components/ui/chevron";
import { FailureNotice } from "@/components/ui/notice";
import { Badge } from "@/components/ui/status-badge";
import { api, keys, type Attention, type Dashboard } from "@/lib/api";
import { formatDate, formatHours, formatTime, REASON } from "@/lib/labels";
import { ProposalList } from "./proposal-list";

export function Home() {
  const user = useUser();
  const sells = user.roles.includes("SALESPERSON");
  const reviews = user.roles.includes("APPROVER") || user.roles.includes("MANAGER");
  if (!sells && !reviews) {
    return (
      <>
        <h1 className="text-2xl font-semibold">Proposals</h1>
        <p className="rounded-md border border-line bg-surface px-4 py-10 text-center text-muted">
          {user.roles.length > 0
            ? "Admins don't see proposals. Use the links above to manage the app."
            : "Your account has no role yet. A manager needs to confirm it first."}
        </p>
      </>
    );
  }
  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold">Proposals</h1>
        {sells && (
          <Link href="/proposals/new" className={buttonClass()}>
            New proposal
          </Link>
        )}
      </div>
      {(sells || user.roles.includes("APPROVER")) && <Overview showOwner={reviews} />}
      <ProposalList showOwner={reviews} />
    </>
  );
}

function Overview({ showOwner }: { showOwner: boolean }) {
  const dashboard = useQuery({ queryKey: keys.dashboard, queryFn: api.dashboard, refetchOnMount: "always" });
  if (dashboard.error) {
    return (
      <FailureNotice
        title="What needs attention didn't load"
        error={dashboard.error}
        action={<Button onClick={() => dashboard.refetch()}>Try again</Button>}
      />
    );
  }
  if (!dashboard.data) return <p className="text-muted">Loading…</p>;
  const { attention, sales, approvals } = dashboard.data;
  return (
    <>
      <NeedsAttention items={attention} showOwner={showOwner} />
      {sales && <SalesNumbers numbers={sales} />}
      {approvals && (
        <Numbers>
          <Tile label="Waiting for a decision" value={String(approvals.waiting)} />
          <Tile
            label="Usual time to a decision"
            value={approvals.hours_to_decide === null ? "No data yet" : formatHours(approvals.hours_to_decide)}
            note="Half are decided faster"
          />
        </Numbers>
      )}
    </>
  );
}

const SHOWN = 6;
const CLOSED_KEY = "attention-closed";

/** Remembered in this browser. Storage can be blocked, and then the list just starts open. */
function useAttentionOpen() {
  // Read straight away: this only renders once the dashboard has loaded, so never on the server.
  const [open, setOpen] = useState(() => {
    try {
      return localStorage.getItem(CLOSED_KEY) === null;
    } catch {
      return true;
    }
  });
  function toggle() {
    setOpen(!open);
    try {
      if (open) localStorage.setItem(CLOSED_KEY, "1");
      else localStorage.removeItem(CLOSED_KEY);
    } catch {
      // Not remembered, but it still opens and closes.
    }
  }
  return [open, toggle] as const;
}

function NeedsAttention({ items, showOwner }: { items: Attention[]; showOwner: boolean }) {
  const [open, toggle] = useAttentionOpen();
  const row = (item: Attention) => {
    const reason = REASON[item.reason] ?? { label: "Needs a look", tone: "warn" as const };
    return (
      <li key={item.proposal_id}>
        <Link
          href={`/proposals/${item.proposal_id}`}
          className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-3 hover:bg-canvas"
        >
          <span className="min-w-0">
            <span className="block truncate font-medium">{item.company_name || "Untitled proposal"}</span>
            <span className="block truncate text-sm text-muted">
              {item.valid_until
                ? `Offer end date: ${formatDate(item.valid_until)}`
                : `${showOwner ? `From ${item.owner_name}, since` : "Since"} ${formatTime(item.since)}`}
            </span>
          </span>
          <Badge {...reason} />
        </Link>
      </li>
    );
  };
  const list = "divide-y divide-line rounded-md border border-line bg-surface";
  return (
    <section aria-labelledby="attention" className="space-y-3">
      <h2 id="attention" className="text-lg font-semibold">
        {items.length === 0 ? (
          "Needs attention"
        ) : (
          <button
            type="button"
            aria-expanded={open}
            aria-controls="attention-list"
            onClick={toggle}
            className="flex min-h-10 w-full items-center justify-between gap-3 text-left"
          >
            Needs attention ({items.length})
            <Chevron open={open} />
          </button>
        )}
      </h2>
      {items.length === 0 ? (
        <p className="text-sm text-muted">Nothing right now.</p>
      ) : (
        <div id="attention-list" hidden={!open} className="space-y-3">
          <ul className={list}>{items.slice(0, SHOWN).map(row)}</ul>
          {items.length > SHOWN && (
            <details>
              <summary className="cursor-pointer text-sm font-medium text-brand">Show {items.length - SHOWN} more</summary>
              <ul className={`mt-3 ${list}`}>{items.slice(SHOWN).map(row)}</ul>
            </details>
          )}
        </div>
      )}
    </section>
  );
}

function SalesNumbers({ numbers }: { numbers: NonNullable<Dashboard["sales"]> }) {
  const { open_values: open, open_without_value: ranges, won, lost, hours_to_send: hours } = numbers;
  const decided = won + lost;
  const priced = open.reduce((sum, value) => sum + value.count, 0);
  return (
    <Numbers>
      <Tile
        label="Open offers"
        value={open.length > 0 ? open.map((value) => value.text).join(" + ") : ranges > 0 ? "No fixed price" : "None"}
        note={[priced > 0 && `${priced} with a price`, ranges > 0 && `${ranges} without a fixed price`]
          .filter(Boolean)
          .join(", ")}
      />
      <Tile
        label="Won"
        value={decided > 0 ? `${won} of ${decided}` : "No data yet"}
        note={decided > 0 ? `${Math.round((won / decided) * 100)}% of those decided` : "Record what clients decide"}
      />
      <Tile
        label="Usual time to send"
        value={hours === null ? "No data yet" : formatHours(hours)}
        note="From creating it. Half are faster"
      />
    </Numbers>
  );
}

function Numbers({ children }: { children: ReactNode }) {
  return <dl className="grid gap-3 sm:grid-cols-3">{children}</dl>;
}

function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-md border border-line bg-surface px-4 py-3">
      <dt className="text-sm text-muted">{label}</dt>
      <dd className="break-words text-xl font-semibold">{value}</dd>
      {note && <dd className="text-sm text-muted">{note}</dd>}
    </div>
  );
}
