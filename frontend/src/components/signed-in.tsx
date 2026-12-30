"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { createContext, use, useEffect, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { FailureNotice } from "@/components/ui/notice";
import { api, ApiError, keys, type Role, type User } from "@/lib/api";
import { roleNames } from "@/lib/labels";

const UserContext = createContext<User | null>(null);

export function useUser(): User {
  const user = use(UserContext);
  if (!user) throw new Error("useUser must be used inside SignedIn");
  return user;
}

const PAGES: { href: string; label: string; role: Role }[] = [
  { href: "/role-requests", label: "Role requests", role: "MANAGER" },
  { href: "/library", label: "Company library", role: "ADMIN" },
  { href: "/ai-settings", label: "AI settings", role: "ADMIN" },
  { href: "/people", label: "People", role: "ADMIN" },
];

export function SignedIn({ children }: { children: ReactNode }) {
  // Checked once per load. Re-checking later could redirect away from unsaved typing.
  const me = useQuery({ queryKey: keys.me, queryFn: api.me, staleTime: Infinity, refetchOnReconnect: false });
  const [signOutError, setSignOutError] = useState<Error | null>(null);
  const signedOut = me.error instanceof ApiError && me.error.status === 401;

  useEffect(() => {
    if (signedOut) window.location.replace("/login");
  }, [signedOut]);

  async function signOut() {
    try {
      await api.logout();
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 401)) {
        setSignOutError(error instanceof Error ? error : new Error("Try again."));
        return;
      }
    }
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- drops all in-memory data
    window.location.assign("/login");
  }

  if (me.error && !signedOut) {
    return (
      <main className="mx-auto max-w-2xl p-6">
        <FailureNotice
          title="The app didn't load"
          error={me.error}
          action={<Button onClick={() => me.refetch()}>Try again</Button>}
        />
      </main>
    );
  }
  if (!me.data) return <p className="p-6 text-muted">Loading…</p>;
  const { roles } = me.data;
  const pages = PAGES.filter((page) => roles.includes(page.role));

  return (
    <UserContext value={me.data}>
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-x-6 gap-y-2 px-4 py-3">
          <Link href="/" className="font-semibold">
            Koya Talent <span className="font-normal text-muted">Proposals</span>
          </Link>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
            {pages.length > 0 && (
              <nav aria-label="Manage" className="flex flex-wrap gap-x-4 gap-y-1">
                {pages.map(({ href, label }) => (
                  <Link key={href} href={href} className="text-brand underline-offset-4 hover:underline">
                    {label}
                  </Link>
                ))}
              </nav>
            )}
            <span className="text-muted">
              {me.data.name}
              {me.data.roles.length > 0 && `, ${roleNames(me.data.roles)}`}
            </span>
            <Button variant="quiet" onClick={signOut}>
              Sign out
            </Button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-5xl space-y-6 px-4 py-8">
        {signOutError && <FailureNotice title="You're still signed in" error={signOutError} />}
        {children}
      </main>
    </UserContext>
  );
}
