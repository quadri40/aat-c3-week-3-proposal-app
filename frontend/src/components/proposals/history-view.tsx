import { useQuery } from "@tanstack/react-query";
import { Button } from "@/components/ui/button";
import { FailureNotice } from "@/components/ui/notice";
import { api, keys } from "@/lib/api";
import { eventLabel, formatTime } from "@/lib/labels";

export function HistoryView({ id, version }: { id: string; version: number }) {
  const history = useQuery({ queryKey: [...keys.history(id), version], queryFn: () => api.history(id) });
  if (history.error) {
    return (
      <FailureNotice
        title="The history didn't load"
        error={history.error}
        action={<Button onClick={() => history.refetch()}>Try again</Button>}
      />
    );
  }
  if (!history.data) return <p className="text-muted">Loading…</p>;
  return (
    <ol className="divide-y divide-line rounded-md border border-line bg-surface">
      {history.data.map((entry) => (
        <li key={entry.id} className="flex flex-wrap justify-between gap-x-6 gap-y-1 px-4 py-3 text-sm">
          <span>
            <span className="font-medium">
              {entry.moved_to ? `Moved from ${entry.moved_from} to ${entry.moved_to}` : eventLabel(entry.event)}
            </span>
            {entry.actor_name && <span className="text-muted">, {entry.actor_name}</span>}
          </span>
          <time dateTime={entry.at} className="text-muted">
            {formatTime(entry.at)}
          </time>
        </li>
      ))}
    </ol>
  );
}
