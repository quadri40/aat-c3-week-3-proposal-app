import type { ReactNode } from "react";
import { useUser } from "@/components/signed-in";
import { Notice } from "@/components/ui/notice";

/** Explains the page to anyone else. The server refuses them on its own. */
export function AdminOnly({ children }: { children: ReactNode }) {
  return useUser().roles.includes("ADMIN") ? children : <Notice tone="warn" title="Only admins can open this page" />;
}
