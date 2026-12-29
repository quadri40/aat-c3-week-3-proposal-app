"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useUser } from "@/components/signed-in";
import { Button, buttonClass } from "@/components/ui/button";
import { FailureNotice } from "@/components/ui/notice";
import { StatusBadge } from "@/components/ui/status-badge";
import { api, keys, type Role } from "@/lib/api";
import { formatTime } from "@/lib/labels";

const EMPTY: Record<Role, string> = {
  SALESPERSON: "No proposals yet. Start one with the details from your discovery call.",
  APPROVER: "Nothing is waiting for approval.",
  ADMIN: "Admins don't see proposals. Use the links above to manage the app.",
};

export function ProposalList() {
  const user = useUser();
  const list = useInfiniteQuery({
    queryKey: keys.proposals,
    queryFn: ({ pageParam }) => api.proposals(pageParam),
    initialPageParam: 0,
    getNextPageParam: (page) => page.next_offset,
    refetchOnMount: "always",
  });
  const items = list.data?.pages.flatMap((page) => page.items) ?? [];

  return (
    <>
      <div className="flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-2xl font-semibold">Proposals</h1>
        {user.role === "SALESPERSON" && (
          <Link href="/proposals/new" className={buttonClass()}>
            New proposal
          </Link>
        )}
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
        <p className="rounded-md border border-line bg-surface px-4 py-10 text-center text-muted">
          {EMPTY[user.role]}
        </p>
      )}
      {items.length > 0 && (
        <ul className="divide-y divide-line rounded-md border border-line bg-surface">
          {items.map((item) => (
            <li key={item.id}>
              <Link
                href={`/proposals/${item.id}`}
                className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-3 hover:bg-canvas"
              >
                <span className="min-w-0">
                  <span className="block truncate font-medium">{item.company_name || "Untitled proposal"}</span>
                  <span className="block truncate text-sm text-muted">
                    {item.client_name || "No client name yet"}
                  </span>
                </span>
                <span className="flex items-center gap-4 text-sm text-muted">
                  {formatTime(item.updated_at)}
                  <StatusBadge status={item.status} />
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {list.hasNextPage && (
        <Button variant="secondary" disabled={list.isFetchingNextPage} onClick={() => list.fetchNextPage()}>
          Show more
        </Button>
      )}
    </>
  );
}
