"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, type ChangeEvent } from "react";
import { Button } from "@/components/ui/button";
import { FailureNotice } from "@/components/ui/notice";
import { api, keys, type SourceFile } from "@/lib/api";

const ACCEPT = ".pdf,.docx,.txt,.md,.markdown";
const POLL_MS = 1500;

interface FilesProps {
  /** Null until the proposal has been saved for the first time. */
  path: string | null;
  editable: boolean;
  /** Runs before an upload. Returns where to send it, or null when something must be fixed first. */
  prepare?: () => Promise<string | null>;
}

export function Files({ path, editable, prepare }: FilesProps) {
  const queryClient = useQueryClient();
  const input = useRef<HTMLInputElement>(null);
  const files = useQuery({
    queryKey: keys.files(path ?? "new"),
    queryFn: () => api.files(path!),
    enabled: path !== null,
    refetchInterval: (q) => (q.state.data?.items.some((file) => file.state === "PROCESSING") ? POLL_MS : false),
  });

  const upload = useMutation({
    mutationFn: async (chosen: File[]) => {
      const target = prepare ? await prepare() : path;
      const failures: { name: string; error: Error }[] = [];
      if (!target) return failures;
      // One at a time, so one bad file doesn't stop the rest.
      for (const file of chosen) {
        try {
          queryClient.setQueryData(keys.files(target), await api.upload(target, file));
        } catch (error) {
          failures.push({ name: file.name, error: error instanceof Error ? error : new Error("Try again.") });
        }
      }
      return failures;
    },
  });
  const remove = useMutation({
    mutationFn: (file: SourceFile) => api.removeFile(path!, file.id),
    onSuccess: (list) => queryClient.setQueryData(keys.files(path!), list),
  });

  function choose(event: ChangeEvent<HTMLInputElement>) {
    const chosen = Array.from(event.target.files ?? []);
    event.target.value = ""; // So choosing the same file again still counts as a change.
    if (chosen.length > 0) upload.mutate(chosen);
  }

  const items = files.data?.items ?? [];
  if (files.data && !files.data.enabled) {
    return <p className="text-sm text-muted">Supporting files aren&apos;t set up yet. Ask an admin.</p>;
  }
  return (
    <div className="space-y-4">
      {items.length > 0 && (
        <ul className="divide-y divide-line rounded-md border border-line bg-surface">
          {items.map((file) => (
            <li key={file.id} className="flex flex-wrap items-center justify-between gap-x-6 gap-y-1 px-4 py-3">
              <div className="min-w-0 flex-1">
                <p className="break-words font-medium">{file.name}</p>
                <FileStatus file={file} />
              </div>
              {editable && (
                <Button
                  variant="quiet"
                  aria-label={`Remove ${file.name}`}
                  disabled={remove.isPending}
                  onClick={() => remove.mutate(file)}
                >
                  Remove
                </Button>
              )}
            </li>
          ))}
        </ul>
      )}
      {files.error && <FailureNotice title="The files didn't load" error={files.error} />}
      {upload.error && <FailureNotice title="Nothing was uploaded" error={upload.error} />}
      {upload.data?.map(({ name, error }) => (
        <FailureNotice key={name} title={`${name} wasn't added`} error={error} />
      ))}
      {remove.error && <FailureNotice title="The file wasn't removed" error={remove.error} />}
      {editable && (
        <div className="flex flex-wrap items-center gap-3">
          <input ref={input} type="file" multiple accept={ACCEPT} hidden onChange={choose} aria-label="Choose files" />
          <Button
            variant="secondary"
            disabled={upload.isPending || (files.data && items.length >= files.data.limit)}
            onClick={() => input.current?.click()}
          >
            {upload.isPending ? "Uploading…" : "Add files"}
          </Button>
          <span className="text-sm text-muted">
            PDF, Word, text or Markdown, up to 10 MB each{files.data ? `, ${files.data.limit} at most` : ""}.
          </span>
        </div>
      )}
      {editable && files.data?.searched && (
        <p className="text-sm">
          These files are too long for the AI to read in full. Specific details in the sections below help us find the
          right parts.
        </p>
      )}
      {!editable && items.length === 0 && files.data && <p className="text-sm text-muted">No files.</p>}
    </div>
  );
}

function FileStatus({ file }: { file: SourceFile }) {
  if (file.state === "PROCESSING") return <p className="text-sm text-muted">Reading…</p>;
  if (file.state === "FAILED") return <p className="text-sm text-danger">Not used. {file.note}</p>;
  return (
    <>
      <p className={`text-sm ${file.note ? "text-warn" : "text-muted"}`}>{file.note ?? "Ready"}</p>
      {file.words_only && (
        <p className="text-sm text-muted">Search is limited for now. You can use this file, and we&apos;ll keep trying.</p>
      )}
    </>
  );
}
