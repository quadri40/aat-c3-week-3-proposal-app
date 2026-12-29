import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, ApiError, keys, type Intake, type Proposal, type Status } from "@/lib/api";
import { EMPTY_INTAKE, IDENTITY, REQUIRED, type IntakeField } from "@/lib/labels";
import { useUnsavedWarning } from "@/lib/use-unsaved-warning";

export type FieldErrors = Partial<Record<IntakeField, string>>;

const POLL_MS = 1500;
const BUSY: Status[] = ["EXTRACTING", "GENERATING", "DELIVERING"];

function sameIntake(a: Intake, b: Intake) {
  return (Object.keys(EMPTY_INTAKE) as IntakeField[]).every((key) => a[key] === b[key]);
}

function missingFields(intake: Intake, needed: readonly IntakeField[], message: string): FieldErrors {
  const blank = needed.filter((field) => !intake[field]?.trim());
  return Object.fromEntries(blank.map((field) => [field, message]));
}

/** The proposal on the server, the unsaved form on top of it, and the ways to change either. */
export function useProposalDraft(initialId: string | undefined, salesperson: string) {
  const queryClient = useQueryClient();
  const [id, setId] = useState(initialId);
  const [base, setBase] = useState<{ version: number; intake: Intake }>({
    version: 0,
    intake: { ...EMPTY_INTAKE, salesperson_name: salesperson },
  });
  const [intake, setIntake] = useState(base.intake);
  const [localErrors, setLocalErrors] = useState<FieldErrors>({});

  const query = useQuery({
    queryKey: keys.proposal(id ?? "new"),
    queryFn: () => api.proposal(id!),
    enabled: id !== undefined,
    refetchInterval: (q) => (BUSY.includes(q.state.data?.status ?? "DRAFT") ? POLL_MS : false),
  });
  const proposal = query.data;
  const dirty = !sameIntake(intake, base.intake);

  // Follow the server only while nothing is unsaved. With unsaved typing we keep the old
  // version number, so saving over someone else's change is refused rather than silent.
  // A change elsewhere in the proposal, such as a section edit, doesn't clash with these fields.
  if (proposal && proposal.version > base.version && (!dirty || sameIntake(proposal.intake, base.intake))) {
    setBase({ version: proposal.version, intake: proposal.intake });
    if (!dirty) setIntake(proposal.intake);
  }

  function accept(saved: Proposal) {
    setBase({ version: saved.version, intake: saved.intake });
    setIntake(saved.intake);
    queryClient.setQueryData(keys.proposal(saved.id), saved);
    void queryClient.invalidateQueries({ queryKey: keys.history(saved.id) });
    if (!id) {
      setId(saved.id);
      window.history.replaceState(null, "", `/proposals/${saved.id}`);
    }
    return saved;
  }

  async function saveIfNeeded(): Promise<{ id: string; version: number }> {
    if (!id) return accept(await api.create(intake));
    if (dirty) return accept(await api.saveIntake(id, base.version, intake));
    return { id, version: base.version };
  }

  const save = useMutation({ mutationFn: saveIfNeeded });
  const generate = useMutation({
    mutationFn: async () => {
      const saved = await saveIfNeeded();
      return accept(await api.generate(saved.id, saved.version));
    },
  });

  const extract = useMutation({
    mutationFn: async (notes: string) => {
      const saved = await saveIfNeeded();
      const started = accept(await api.extract(saved.id, saved.version, notes));
      queryClient.setQueryData(keys.callNotes(saved.id), { notes });
      return started;
    },
  });
  const settle = useMutation({
    mutationFn: async ({ field, use }: { field: IntakeField; use: "form" | "notes" }) => {
      const saved = await saveIfNeeded();
      return accept(await api.settleConflict(saved.id, saved.version, field, use));
    },
  });

  useUnsavedWarning(dirty);

  const all = [generate, save, extract, settle];
  const error = all.find((mutation) => mutation.error)?.error ?? null;

  /** Clears old messages, and marks what is blank. False means nothing should be sent. */
  function ready(needed: readonly IntakeField[], message: string): boolean {
    all.forEach((mutation) => mutation.reset());
    const missing = missingFields(intake, needed, message);
    setLocalErrors(missing);
    return Object.keys(missing).length === 0;
  }
  const serverErrors: FieldErrors =
    error instanceof ApiError
      ? Object.fromEntries((error.detail.fields ?? []).map((f) => [f.field, f.message]))
      : {};

  return {
    query,
    proposal,
    intake,
    dirty,
    error,
    fieldErrors: { ...serverErrors, ...localErrors },
    busy: all.some((mutation) => mutation.isPending),
    saved: save.isSuccess && !dirty,
    change(field: IntakeField, value: string) {
      setIntake((current) => ({ ...current, [field]: field === "date_of_call" ? value || null : value }));
      setLocalErrors((current) => ({ ...current, [field]: undefined }));
    },
    /** True while this field holds typing that isn't saved yet. */
    changed: (field: IntakeField) => intake[field] !== base.intake[field],
    save() {
      ready([], "");
      save.mutate();
    },
    settle(field: IntakeField, use: "form" | "notes") {
      ready([], "");
      settle.mutate({ field, use });
    },
    extract(notes: string): boolean {
      if (!ready(IDENTITY, "We need this first, so we can hide it from the AI.")) return false;
      extract.mutate(notes);
      return true;
    },
    /** Saves if needed and returns the proposal's ID, or null when something must be filled in first. */
    async prepareFiles(): Promise<string | null> {
      if (!ready(IDENTITY, "We need this first, so we can hide it from the AI.")) return null;
      return save.mutateAsync().then(
        (saved) => saved.id,
        () => null, // The save's own error is already on the page.
      );
    },
    /** Returns false when required details are blank and nothing was sent. */
    generate(): boolean {
      if (!ready(REQUIRED, "Fill this in before generating.")) return false;
      generate.mutate();
      return true;
    },
  };
}
