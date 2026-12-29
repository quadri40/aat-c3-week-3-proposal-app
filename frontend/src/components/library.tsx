"use client";

import { AdminOnly } from "@/components/admin/admin-only";
import { Files } from "@/components/files";

export function Library() {
  return (
    <AdminOnly>
      <h1 className="text-2xl font-semibold">Company library</h1>
      <p className="max-w-prose">
        The AI can use these files in any proposal, for any client. Add general material about how we work, and never
        anything about a particular client.
      </p>
      <Files path="/library" editable />
    </AdminOnly>
  );
}
