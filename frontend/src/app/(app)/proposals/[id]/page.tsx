import { ProposalEditor } from "@/components/proposals/proposal-editor";

export default async function ProposalPage({ params }: PageProps<"/proposals/[id]">) {
  const { id } = await params;
  return <ProposalEditor key={id} id={id} />;
}
