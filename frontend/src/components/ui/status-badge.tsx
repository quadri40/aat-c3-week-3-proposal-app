import type { Outcome, Status } from "@/lib/api";
import { OUTCOME, STATUS } from "@/lib/labels";

const TONES = {
  neutral: "bg-canvas text-ink border-line",
  busy: "bg-brand-soft text-brand-strong border-brand",
  warn: "bg-warn-soft text-warn border-warn",
  danger: "bg-danger-soft text-danger border-danger",
  good: "bg-brand text-white border-brand",
} as const;

interface BadgeProps {
  label: string;
  tone: keyof typeof TONES;
}

export function Badge({ label, tone }: BadgeProps) {
  return (
    <span className={`inline-block whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-medium ${TONES[tone]}`}>
      {label}
    </span>
  );
}

/** Once the client has decided, that says more than "Sent". */
export function StatusBadge({ status, outcome }: { status: Status; outcome?: Outcome | null }) {
  return <Badge {...(outcome ? OUTCOME[outcome] : STATUS[status])} />;
}
