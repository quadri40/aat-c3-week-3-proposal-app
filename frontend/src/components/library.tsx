"use client";

import { Files } from "@/components/files";
import { useUser } from "@/components/signed-in";
import { Notice } from "@/components/ui/notice";

export function Library() {
  const user = useUser();
  if (user.role !== "ADMIN") return <Notice tone="warn" title="Only admins can open the company library" />;
  return (
    <>
      <h1 className="text-2xl font-semibold">Company library</h1>
      <p className="max-w-prose">
        The AI can use these files in any proposal, for any client. Add general material about how we work, and never
        anything about a particular client.
      </p>
      <Files path="/library" editable />
    </>
  );
}
