"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { Files } from "@/components/files";
import { useUser } from "@/components/signed-in";
import { Button } from "@/components/ui/button";
import { FailureNotice, Notice } from "@/components/ui/notice";
import { StatusBadge } from "@/components/ui/status-badge";
import { ApiError } from "@/lib/api";
import { DraftView } from "./draft-view";
import { HistoryView } from "./history-view";
import { CallNotes } from "./call-notes";
import { Group } from "./form-section";
import { IntakeForm } from "./intake-form";
import { LockedView } from "./locked-view";
import { useProposalDraft } from "./use-proposal-draft";
import { WorkflowPanel } from "./workflow-panel";

type View = "details" | "draft" | "history";
const VIEW_LABEL: Record<View, string> = { details: "Details", draft: "Draft", history: "History" };

export function ProposalEditor({ id }: { id?: string }) {
  const user = useUser();
  const draft = useProposalDraft(id, user.name);
  const { proposal, query } = draft;
  const formRef = useRef<HTMLFormElement>(null);
  const [chosenView, setChosenView] = useState<View | null>(null);

  // The server refused a field. Its section is open by now, so take the user there.
  const refused = draft.error instanceof ApiError && draft.error.detail.fields?.length ? draft.error : null;
  useEffect(() => {
    if (refused) formRef.current?.querySelector<HTMLElement>("[aria-invalid]")?.focus();
  }, [refused]);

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
  if (!proposal && !user.roles.includes("SALESPERSON")) {
    return <Notice tone="warn" title="Only salespeople can create proposals" />;
  }

  const views: View[] = !proposal
    ? ["details"]
    : proposal.content
      ? ["draft", "details", "history"]
      : ["details", "history"];
  const view = chosenView && views.includes(chosenView) ? chosenView : views[0];
  const generating = proposal?.status === "GENERATING";
  const editable = !proposal || proposal.actions.includes("edit_details");
  const canGenerate = !proposal || proposal.actions.includes("generate");
  const formLocked = !editable || draft.busy;
  // While the text can't be edited, everyone reads the submitted version itself.
  const locked =
    proposal?.submission && proposal.submission.state !== "REJECTED" && !proposal.actions.includes("edit_sections")
      ? proposal.submission
      : null;

  const extraction = proposal?.extraction ?? null;
  // Once a draft exists only the quotes are left, and those are shown beside the prices.
  const toCheck = extraction && proposal?.status === "AWAITING_VERIFICATION" ? extraction : null;
  const filesPath = (proposalId: string) => `/proposals/${proposalId}/files`;

  /** Wait for the errors to render, then take the user to the first one. */
  function showErrors() {
    setChosenView("details");
    requestAnimationFrame(() => formRef.current?.querySelector<HTMLElement>("[aria-invalid]")?.focus());
  }

  async function prepareFiles() {
    const saved = await draft.prepareFiles();
    if (saved) return filesPath(saved);
    showErrors();
    return null;
  }

  function generate() {
    const edited = proposal?.content?.sections.some((section) => section.origin === "edited");
    if (edited && !window.confirm("This replaces the whole draft, including the sections you edited by hand. Continue?")) {
      return;
    }
    if (draft.generate()) {
      setChosenView(null);
      return;
    }
    showErrors();
  }

  return (
    <>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <h1 className="min-w-0 break-words text-2xl font-semibold">
          {proposal ? proposal.intake.company_name || "Untitled proposal" : "New proposal"}
        </h1>
        {proposal && <StatusBadge status={proposal.status} outcome={proposal.outcome?.outcome} />}
        {proposal && proposal.revision > 1 && <span className="text-sm text-muted">Revision {proposal.revision}</span>}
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
        <Notice tone="info" title={proposal.content ? "Rewriting…" : "Writing your draft…"}>
          <p>You can leave this page. It will be here when it&apos;s ready.</p>
        </Notice>
      )}
      {proposal?.status === "EXTRACTING" && (
        <Notice tone="info" title="Reading your notes…">
          <p>You can leave this page. The form will be filled in when it&apos;s ready.</p>
        </Notice>
      )}
      {toCheck && view === "details" && (
        <Notice tone="warn" title="Check the details we took from your notes">
          <p>
            {toCheck.conflicts.length > 0
              ? "Some differ from what you typed. Choose which is right for each one, then generate."
              : "Correct anything that's wrong, then generate."}
          </p>
          {toCheck.questions.length > 0 && (
            <>
              <p>The notes left these unclear:</p>
              <ul className="list-disc pl-5">
                {toCheck.questions.map((question) => (
                  <li key={question}>{question}</li>
                ))}
              </ul>
            </>
          )}
        </Notice>
      )}
      {proposal?.status === "DRAFT" && proposal.failure && !draft.error && (
        <FailureNotice title="The form wasn't filled in" error={proposal.failure} />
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

      {proposal?.status === "IN_REVIEW" && proposal.failure && (
        <FailureNotice title="The section wasn't rewritten" error={proposal.failure} />
      )}

      {/* Hidden rather than removed, so switching tabs never loses typing. */}
      {proposal?.content && (
        <div hidden={view !== "draft"} className="space-y-6">
          <WorkflowPanel proposal={proposal} unsaved={draft.dirty} />
          {locked ? (
            <LockedView id={proposal.id} submission={locked} checks={proposal.checks} content={proposal.content} />
          ) : (
            <DraftView proposal={proposal} content={proposal.content} />
          )}
        </div>
      )}
      {view === "history" && proposal && <HistoryView id={proposal.id} version={proposal.version} />}

      <form
        ref={formRef}
        noValidate
        hidden={view !== "details"}
        className="space-y-6"
        onSubmit={(event) => {
          event.preventDefault();
          generate();
        }}
      >
        <p className="text-sm text-muted">Use made-up client details only. This version isn&apos;t cleared for real data.</p>
        <IntakeForm
          intake={draft.intake}
          errors={draft.fieldErrors}
          editable={editable}
          disabled={formLocked}
          isNew={!proposal}
          checking={toCheck !== null}
          onChange={draft.change}
          extraction={extraction}
          changed={draft.changed}
          onSettle={draft.settle}
        >
          {(!proposal || proposal.own) && (
            <>
              <Group title="Call notes (optional)">
                <CallNotes
                  id={proposal?.id}
                  editable={!proposal || proposal.actions.includes("extract")}
                  onRead={(notes) => {
                    if (!draft.extract(notes)) showErrors();
                  }}
                />
              </Group>
              <Group title="Supporting files (optional)">
                <p className="text-sm text-muted">
                  Background on this client, such as their brief. The AI uses it when it writes. Price and timeline only
                  ever come from the form.
                </p>
                <Files
                  path={proposal ? filesPath(proposal.id) : null}
                  editable={!proposal || proposal.actions.includes("edit_files")}
                  prepare={prepareFiles}
                />
              </Group>
            </>
          )}
        </IntakeForm>
        {proposal && ["APPROVED", "DELIVERY_FAILED"].includes(proposal.status) && editable && (
          <Notice tone="warn" title="Changing these details cancels the approval" />
        )}
        {editable && (
          <div className="flex flex-wrap items-center gap-3 border-t border-line pt-6">
            {canGenerate && (
              <Button type="submit" disabled={formLocked}>
                {proposal?.content ? "Save and generate again" : "Save and generate"}
              </Button>
            )}
            <Button variant="secondary" disabled={formLocked || (!!proposal && !draft.dirty)} onClick={() => draft.save() || showErrors()}>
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
