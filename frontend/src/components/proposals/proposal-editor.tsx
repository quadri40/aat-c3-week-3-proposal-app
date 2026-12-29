"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { useUser } from "@/components/signed-in";
import { Button } from "@/components/ui/button";
import { FailureNotice, Notice } from "@/components/ui/notice";
import { StatusBadge } from "@/components/ui/status-badge";
import { DraftView } from "./draft-view";
import { HistoryView } from "./history-view";
import { IntakeForm } from "./intake-form";
import { useProposalDraft } from "./use-proposal-draft";

type View = "details" | "draft" | "history";
const VIEW_LABEL: Record<View, string> = { details: "Details", draft: "Draft", history: "History" };

export function ProposalEditor({ id }: { id?: string }) {
  const user = useUser();
  const draft = useProposalDraft(id, user.name);
  const { proposal, query } = draft;
  const formRef = useRef<HTMLFormElement>(null);
  const [chosenView, setChosenView] = useState<View | null>(null);

  if (id && query.error && !proposal) {
    return (
      <FailureNotice
        title="This proposal didn't open"
        error={query.error}
        action={
          <Link href="/" className="underline">
            Back to proposals
          </Link>
        }
      />
    );
  }
  if (id && !proposal) return <p className="text-muted">Loading…</p>;
  if (!proposal && user.role !== "SALESPERSON") {
    return <Notice tone="warn" title="Only salespeople can create proposals" />;
  }

  const views: View[] = !proposal
    ? ["details"]
    : proposal.content
      ? ["draft", "details", "history"]
      : ["details", "history"];
  const view = chosenView && views.includes(chosenView) ? chosenView : views[0];
  const generating = proposal?.status === "GENERATING";
  const editable = !proposal || proposal.can_edit;
  const canGenerate = !proposal || proposal.can_generate;
  const locked = !editable || draft.busy;

  function generate() {
    if (draft.generate()) {
      setChosenView(null);
      return;
    }
    setChosenView("details");
    // Wait for the errors to render, then take the user to the first one.
    requestAnimationFrame(() => formRef.current?.querySelector<HTMLElement>("[aria-invalid]")?.focus());
  }

  return (
    <>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <h1 className="min-w-0 break-words text-2xl font-semibold">
          {proposal ? proposal.intake.company_name || "Untitled proposal" : "New proposal"}
        </h1>
        {proposal && <StatusBadge status={proposal.status} />}
      </div>

      {views.length > 1 && (
        <nav aria-label="Proposal" className="flex gap-6 border-b border-line">
          {views.map((name) => (
            <button
              key={name}
              type="button"
              aria-current={view === name ? "page" : undefined}
              onClick={() => setChosenView(name)}
              className={`-mb-px min-h-10 border-b-2 text-sm font-medium ${
                view === name ? "border-brand text-ink" : "border-transparent text-muted hover:text-ink"
              }`}
            >
              {VIEW_LABEL[name]}
            </button>
          ))}
        </nav>
      )}

      {generating && (
        <Notice tone="info" title="Writing your draft…">
          <p>You can leave this page. The draft will be here when it&apos;s ready.</p>
        </Notice>
      )}
      {query.error && proposal && <FailureNotice title="This page may be out of date" error={query.error} />}
      {draft.error && <FailureNotice title="That didn't work" error={draft.error} />}
      {proposal?.status === "GENERATION_FAILED" && proposal.failure && !draft.error && (
        <FailureNotice
          title="The draft wasn't generated"
          error={proposal.failure}
          action={
            canGenerate && (
              <Button onClick={generate} disabled={draft.busy}>
                Try again
              </Button>
            )
          }
        />
      )}

      {view === "draft" && proposal?.content && <DraftView content={proposal.content} />}
      {view === "history" && proposal && <HistoryView id={proposal.id} version={proposal.version} />}

      <form
        ref={formRef}
        noValidate
        hidden={view !== "details"}
        className="space-y-8"
        onSubmit={(event) => {
          event.preventDefault();
          generate();
        }}
      >
        <p className="text-sm text-muted">Use made-up client details only. This version isn&apos;t cleared for real data.</p>
        <IntakeForm
          intake={draft.intake}
          errors={draft.fieldErrors}
          disabled={locked}
          onChange={draft.change}
        />
        {editable && (
          <div className="flex flex-wrap items-center gap-3 border-t border-line pt-6">
            {canGenerate && (
              <Button type="submit" disabled={locked}>
                {proposal?.content ? "Save and generate again" : "Save and generate"}
              </Button>
            )}
            <Button variant="secondary" disabled={locked || (!!proposal && !draft.dirty)} onClick={draft.save}>
              Save
            </Button>
            <span role="status" className="text-sm text-muted">
              {draft.busy ? "Saving…" : draft.dirty ? "Unsaved changes" : draft.saved ? "Saved" : ""}
            </span>
          </div>
        )}
      </form>
    </>
  );
}
