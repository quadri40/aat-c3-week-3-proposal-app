import type { Status } from "@/lib/api";
import { STATUS } from "@/lib/labels";

const TONES = {
  neutral: "bg-canvas text-ink border-line",
  busy: "bg-brand-soft text-brand-strong border-brand",
  warn: "bg-warn-soft text-warn border-warn",
  danger: "bg-danger-soft text-danger border-danger",
  good: "bg-brand text-white border-brand",
} as const;

export function StatusBadge({ status }: { status: Status }) {
  const { label, tone } = STATUS[status];
  return (
    <span className={`inline-block whitespace-nowrap rounded-full border px-2.5 py-0.5 text-xs font-medium ${TONES[tone]}`}>
      {label}
    </span>
  );
}
