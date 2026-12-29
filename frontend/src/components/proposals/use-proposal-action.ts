import { useMutation, useQueryClient } from "@tanstack/react-query";
import { keys, type Proposal } from "@/lib/api";

/** Runs one change to a saved proposal and shows the result everywhere it appears. */
export function useProposalAction(onDone?: (result: Proposal) => void) {
  const queryClient = useQueryClient();
  const mutation = useMutation({
    mutationFn: (change: () => Promise<Proposal>) => change(),
    onSuccess: (result) => {
      queryClient.setQueryData(keys.proposal(result.id), result);
      void queryClient.invalidateQueries({ queryKey: keys.proposals });
      onDone?.(result);
    },
  });
  return { run: mutation.mutate, busy: mutation.isPending, error: mutation.error };
}
