import { SavedProposal } from "@/components/proposals/saved-proposal";

export default async function ProposalPage({ params }: PageProps<"/proposals/[id]">) {
  const { id } = await params;
  return <SavedProposal key={id} id={id} />;
}
