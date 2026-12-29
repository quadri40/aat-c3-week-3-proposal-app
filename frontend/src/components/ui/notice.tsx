import type { ReactNode } from "react";
import { ApiError, type FailureDetail } from "@/lib/api";

const TONES = {
  info: "border-brand bg-brand-soft",
  warn: "border-warn bg-warn-soft",
  danger: "border-danger bg-danger-soft",
} as const;

interface NoticeProps {
  tone: keyof typeof TONES;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}

export function Notice({ tone, title, children, action }: NoticeProps) {
  return (
    <div
      role={tone === "danger" ? "alert" : "status"}
      className={`flex flex-wrap items-center justify-between gap-4 rounded-md border px-4 py-3 text-sm ${TONES[tone]}`}
    >
      <div className="min-w-0 space-y-1">
        <p className="font-medium">{title}</p>
        {children}
      </div>
      {action}
    </div>
  );
}

interface FailureNoticeProps {
  title: string;
  error: Error | FailureDetail;
  action?: ReactNode;
}

export function FailureNotice({ title, error, action }: FailureNoticeProps) {
  const detail = error instanceof ApiError ? error.detail : error;
  const reference = "correlation_id" in detail ? detail.correlation_id : "";
  const signedOut = "code" in detail && detail.code === "NOT_SIGNED_IN";
  return (
    <Notice tone="danger" title={title} action={action}>
      <p>{signedOut ? "Your session ended. What you typed is still here." : detail.message}</p>
      {signedOut && (
        <p>
          <a href="/login" target="_blank" className="underline">
            Sign in in a new tab
          </a>
          , then come back and try again.
        </p>
      )}
      {reference && <p className="break-all text-muted">Reference: {reference}</p>}
    </Notice>
  );
}
