import { keepPreviousData, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { FailureNotice } from "@/components/ui/notice";
import { StatusBadge } from "@/components/ui/status-badge";
import { api, keys, type ListView, type ProposalPage } from "@/lib/api";
import { formatDay } from "@/lib/labels";

const VIEWS: Record<ListView, { label: string; empty: string }> = {
  active: { label: "Active", empty: "Nothing in progress." },
  sent: { label: "Sent", empty: "No sent proposals are waiting for the client." },
  won: { label: "Won", empty: "None won yet." },
  lost: { label: "Lost", empty: "None lost." },
  all: { label: "All", empty: "No proposals yet." },
};
const TYPING_PAUSE_MS = 300;
/** How many the server sends at a time. */
const PAGE = 25;

/** Finds proposals. The words stay out of the page's address, because they are often a client's name. */
export function ProposalList({ showOwner }: { showOwner: boolean }) {
  const [view, setView] = useState<ListView>("active");
  const [typed, setTyped] = useState("");
  const [words, setWords] = useState("");
  const [offset, setOffset] = useState(0);
  const top = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (typed.trim() === words) return;
    const timer = setTimeout(() => {
      setWords(typed.trim());
      setOffset(0);
    }, TYPING_PAUSE_MS);
    return () => clearTimeout(timer);
  }, [typed, words]);

  // One page at a time, so neither the page nor a refresh grows with the number of proposals.
  const list = useQuery({
    queryKey: keys.proposalList(view, words, offset),
    queryFn: () => api.proposals(offset, view, words),
    refetchOnMount: "always",
    placeholderData: keepPreviousData,
  });
  const items = list.data?.items ?? [];
  const next = list.data?.next_offset ?? null;
  // The last page can empty while someone is on it, when its proposals move to another view.
  if (offset > 0 && list.data && !list.isPlaceholderData && items.length === 0) setOffset(0);

  function turnTo(start: number) {
    setOffset(start);
    top.current?.scrollIntoView();
    top.current?.focus({ preventScroll: true });
  }

  return (
    <section aria-labelledby="find" className="space-y-3">
      <h2 id="find" ref={top} tabIndex={-1} className="scroll-mt-4 text-lg font-semibold">
        Find a proposal
      </h2>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div role="group" aria-label="Show" className="flex flex-wrap gap-1">
          {(Object.keys(VIEWS) as ListView[]).map((name) => (
            <button
              key={name}
              type="button"
              aria-pressed={view === name}
              onClick={() => {
                setView(name);
                setOffset(0);
              }}
              className={`min-h-10 rounded-md border px-3 text-sm font-medium ${
                view === name ? "border-brand bg-brand-soft text-brand-strong" : "border-transparent text-muted hover:text-ink"
              }`}
            >
              {VIEWS[name].label}
            </button>
          ))}
        </div>
        <input
          type="search"
          aria-label="Search by client or company"
          placeholder="Search client or company"
          autoComplete="off"
          maxLength={200}
          value={typed}
          onChange={(event) => setTyped(event.target.value)}
          className="w-full rounded-md border border-field bg-surface px-3 py-2 text-base sm:w-72"
        />
      </div>
      {list.error && (
        <FailureNotice
          title="Your proposals didn't load"
          error={list.error}
          action={<Button onClick={() => list.refetch()}>Try again</Button>}
        />
      )}
      {list.isPending && <p className="text-muted">Loading…</p>}
      {list.data && items.length === 0 && (
        <p role="status" className="rounded-md border border-line bg-surface px-4 py-10 text-center text-muted">
          {words ? `Nothing here matches “${words}”.` : VIEWS[view].empty}
        </p>
      )}
      {items.length > 0 && (
        <table
          className={`w-full border-separate border-spacing-0 rounded-md border border-line bg-surface text-sm ${
            list.isPlaceholderData ? "opacity-60" : ""
          }`}
        >
          <thead>
            <tr>
              <Heading>Company</Heading>
              <Heading className="hidden md:table-cell">Client</Heading>
              {showOwner && <Heading className="hidden lg:table-cell">Salesperson</Heading>}
              <Heading className="hidden text-right sm:table-cell">Price</Heading>
              <Heading className="hidden md:table-cell">Offer ends</Heading>
              <Heading className="hidden lg:table-cell">Changed</Heading>
              <Heading className="text-right sm:text-left">Status</Heading>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <Row key={item.id} item={item} showOwner={showOwner} />
            ))}
          </tbody>
        </table>
      )}
      {(offset > 0 || next !== null) && items.length > 0 && (
        <nav aria-label="Pages" className="flex flex-wrap items-center justify-between gap-3">
          <p role="status" className="text-sm text-muted tabular-nums">
            Showing {offset + 1}–{offset + items.length}
            {next === null ? ` of ${offset + items.length}` : ", most recently changed first"}
          </p>
          <div className="flex gap-2">
            <Button
              variant="secondary"
              disabled={offset === 0 || list.isPlaceholderData}
              onClick={() => turnTo(Math.max(0, offset - PAGE))}
            >
              Previous
            </Button>
            <Button
              variant="secondary"
              disabled={next === null || list.isPlaceholderData}
              onClick={() => next !== null && turnTo(next)}
            >
              Next
            </Button>
          </div>
        </nav>
      )}
    </section>
  );
}

/** Stays in sight while the rows scroll. */
function Heading({ className = "", children }: { className?: string; children: string }) {
  return (
    <th
      scope="col"
      className={`sticky top-0 z-10 border-b border-line bg-canvas px-3 py-2 text-left font-medium text-muted first:rounded-tl-md first:pl-4 last:rounded-tr-md last:pr-4 ${className}`}
    >
      {children}
    </th>
  );
}

const CELL = "border-b border-line px-3 py-2.5 group-last:border-b-0 first:pl-4 last:pr-4";

function Row({ item, showOwner }: { item: ProposalPage["items"][number]; showOwner: boolean }) {
  const client = item.client_name || "No client name yet";
  const ends = item.valid_until && !item.outcome ? formatDay(item.valid_until) : null;
  const noPrice = item.outline ? "–" : "No fixed price";
  return (
    // The link covers the whole row, so it can be clicked anywhere.
    <tr className="group relative hover:bg-canvas">
      <td className={`${CELL} w-full max-w-0`}>
        <Link href={`/proposals/${item.id}`} className="block truncate font-medium after:absolute after:inset-0">
          {item.company_name || "Untitled proposal"}
          {item.revision > 1 && <span className="font-normal text-muted"> (revision {item.revision})</span>}
        </Link>
        {/* What the hidden columns would say. */}
        <span className="block truncate text-muted md:hidden">{client}</span>
        {ends && <span className="block truncate text-muted md:hidden">Ends {ends}</span>}
      </td>
      <td className={`${CELL} hidden max-w-48 truncate md:table-cell`}>{client}</td>
      {showOwner && <td className={`${CELL} hidden max-w-40 truncate lg:table-cell`}>{item.owner_name}</td>}
      <td className={`${CELL} hidden whitespace-nowrap text-right tabular-nums sm:table-cell`}>
        {item.value ?? <span className="text-muted">{noPrice}</span>}
      </td>
      <td className={`${CELL} hidden whitespace-nowrap tabular-nums md:table-cell`}>
        {ends ?? <span className="text-muted">–</span>}
      </td>
      <td className={`${CELL} hidden whitespace-nowrap tabular-nums text-muted lg:table-cell`}>{formatDay(item.updated_at)}</td>
      <td className={`${CELL} whitespace-nowrap text-right sm:text-left`}>
        <StatusBadge status={item.status} outcome={item.outcome} />
        <span className="mt-1 block tabular-nums text-muted sm:hidden">{item.value ?? noPrice}</span>
      </td>
    </tr>
  );
}
