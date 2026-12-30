import { keepPreviousData, useInfiniteQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { FailureNotice } from "@/components/ui/notice";
import { StatusBadge } from "@/components/ui/status-badge";
import { api, keys, type ListView, type ProposalPage } from "@/lib/api";
import { formatDate, formatTime } from "@/lib/labels";

const VIEWS: Record<ListView, { label: string; empty: string }> = {
  active: { label: "Active", empty: "Nothing in progress." },
  sent: { label: "Sent", empty: "No sent proposals are waiting for the client." },
  won: { label: "Won", empty: "None won yet." },
  lost: { label: "Lost", empty: "None lost." },
  all: { label: "All", empty: "No proposals yet." },
};
const TYPING_PAUSE_MS = 300;

/** Finds proposals. The words stay out of the page's address, because they are often a client's name. */
export function ProposalList({ showOwner }: { showOwner: boolean }) {
  const [view, setView] = useState<ListView>("active");
  const [typed, setTyped] = useState("");
  const [words, setWords] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setWords(typed.trim()), TYPING_PAUSE_MS);
    return () => clearTimeout(timer);
  }, [typed]);

  const list = useInfiniteQuery({
    queryKey: keys.proposalList(view, words),
    queryFn: ({ pageParam }) => api.proposals(pageParam, view, words),
    initialPageParam: 0,
    getNextPageParam: (page) => page.next_offset,
    refetchOnMount: "always",
    placeholderData: keepPreviousData,
  });
  const items = list.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <section aria-labelledby="find" className="space-y-3">
      <h2 id="find" className="text-lg font-semibold">
        Find a proposal
      </h2>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div role="group" aria-label="Show" className="flex flex-wrap gap-1">
          {(Object.keys(VIEWS) as ListView[]).map((name) => (
            <button
              key={name}
              type="button"
              aria-pressed={view === name}
              onClick={() => setView(name)}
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
        <ul className={`divide-y divide-line rounded-md border border-line bg-surface ${list.isPlaceholderData ? "opacity-60" : ""}`}>
          {items.map((item) => (
            <Row key={item.id} item={item} showOwner={showOwner} />
          ))}
        </ul>
      )}
      {list.hasNextPage && (
        <Button variant="secondary" disabled={list.isFetchingNextPage} onClick={() => list.fetchNextPage()}>
          Show more
        </Button>
      )}
    </section>
  );
}

function Row({ item, showOwner }: { item: ProposalPage["items"][number]; showOwner: boolean }) {
  const about = [
    item.client_name || "No client name yet",
    showOwner && `from ${item.owner_name}`,
    item.revision > 1 && `revision ${item.revision}`,
  ];
  return (
    <li>
      <Link
        href={`/proposals/${item.id}`}
        className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-3 hover:bg-canvas"
      >
        <span className="min-w-0 sm:flex-1">
          <span className="block truncate font-medium">{item.company_name || "Untitled proposal"}</span>
          <span className="block truncate text-sm text-muted">{about.filter(Boolean).join(", ")}</span>
        </span>
        <span className="text-sm sm:text-right">
          <span className="block font-medium tabular-nums">{item.value ?? "No fixed price"}</span>
          <span className="block text-muted">
            {item.valid_until && !item.outcome
              ? `Offer end date: ${formatDate(item.valid_until)}`
              : `Changed ${formatTime(item.updated_at)}`}
          </span>
        </span>
        <span className="sm:w-40 sm:text-right">
          <StatusBadge status={item.status} outcome={item.outcome} />
        </span>
      </Link>
    </li>
  );
}
