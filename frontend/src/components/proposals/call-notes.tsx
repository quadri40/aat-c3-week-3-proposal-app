import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { FailureNotice } from "@/components/ui/notice";
import { api, keys } from "@/lib/api";
import { useUnsavedWarning } from "@/lib/use-unsaved-warning";

const MAX = 100_000;
const MIN = 20;

interface CallNotesProps {
  id: string | undefined;
  /** False once there is a draft: the notes can still be read here, but no longer fill in the form. */
  editable: boolean;
  onRead: (notes: string) => void;
}

/** Notes or a transcript, which the AI uses to fill in the form. */
export function CallNotes({ id, editable, onRead }: CallNotesProps) {
  const [typed, setTyped] = useState<string | null>(null);
  const stored = useQuery({
    queryKey: keys.callNotes(id ?? "new"),
    queryFn: () => api.callNotes(id!),
    enabled: id !== undefined,
  });
  const saved = stored.data?.notes ?? "";
  const notes = typed ?? saved;
  useUnsavedWarning(typed !== null && typed.trim() !== saved);

  if (!editable && !saved) return <p className="text-sm text-muted">No call notes were added.</p>;
  return (
    <div className="space-y-3">
      {stored.error && <FailureNotice title="Your notes didn't load" error={stored.error} />}
      <Field
        label="Notes or transcript"
        hint={
          editable
            ? "We'll fill in the empty fields for you to check. Nothing you typed is replaced."
            : "Approvers and clients can't see these."
        }
      >
        {(control) => (
          <textarea
            {...control}
            rows={6}
            maxLength={MAX}
            readOnly={!editable}
            value={notes}
            onChange={(event) => setTyped(event.target.value)}
          />
        )}
      </Field>
      {editable && (
        <Button variant="secondary" disabled={notes.trim().length < MIN} onClick={() => onRead(notes.trim())}>
          Fill in from notes
        </Button>
      )}
    </div>
  );
}
