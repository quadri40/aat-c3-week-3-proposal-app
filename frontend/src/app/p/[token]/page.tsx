import type { Metadata } from "next";
import { ClientProposal } from "@/components/client-proposal";

export const metadata: Metadata = {
  title: "Your proposal",
  description: "A private proposal.",
  robots: { index: false, follow: false },
};

export default async function ClientProposalPage({ params }: PageProps<"/p/[token]">) {
  const { token } = await params;
  return <ClientProposal token={token} />;
}
