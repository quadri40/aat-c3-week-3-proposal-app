import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { api, ApiError, keys, type Intake, type Proposal, type Status } from "@/lib/api";
import { EMPTY_INTAKE, IDENTITY, REQUIRED, type IntakeField, type TextField } from "@/lib/labels";
import { badAmount } from "@/lib/offer";
import { useUnsavedWarning } from "@/lib/use-unsaved-warning";

/** By field name. For a row, also which one and which part: price_items.0.amount. */
export type FieldErrors = Record<string, string | undefined>;

const POLL_MS = 1500;
const BUSY: Status[] = ["EXTRACTING", "GENERATING", "DELIVERING"];

function sameIntake(a: Intake, b: Intake) {
  return (Object.keys(EMPTY_INTAKE) as IntakeField[]).every((key) => same(a[key], b[key]));
}

/** Rows are lists of plain values, always with their parts in the same order. */
function same(a: Intake[IntakeField], b: Intake[IntakeField]) {
  return typeof a === "object" && a !== null ? JSON.stringify(a) === JSON.stringify(b) : a === b;
}

function amountErrors(intake: Intake): FieldErrors {
  const errors: FieldErrors = {};
  for (const field of ["price_items", "support_items"] as const) {
    intake[field].forEach((row, index) => {
      if (badAmount(row.amount)) errors[`${field}.${index}.amount`] = "Use a plain number, such as 18,500.00";
    });
  }
  return errors;
}

function missingFields(intake: Intake, needed: readonly TextField[], message: string): FieldErrors {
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
  // An outline has no form. The page shows it another way as soon as this becomes one.
  const proposal = query.data?.outline ? undefined : query.data;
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
  function ready(needed: readonly TextField[], message: string): boolean {
    all.forEach((mutation) => mutation.reset());
    const wrong = { ...missingFields(intake, needed, message), ...amountErrors(intake) };
    setLocalErrors(wrong);
    return Object.keys(wrong).length === 0;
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
    change<Name extends IntakeField>(field: Name, value: Intake[Name]) {
      setIntake((current) => ({ ...current, [field]: value }));
      setLocalErrors((current) =>
        // Removing a row moves the ones after it, so none of a table's messages can be trusted.
        Object.fromEntries(Object.entries(current).filter(([name]) => name.split(".")[0] !== field)),
      );
    },
    /** True while this field holds typing that isn't saved yet. */
    changed: (field: IntakeField) => !same(intake[field], base.intake[field]),
    /** Returns false when something can't be saved as typed. */
    save(): boolean {
      if (!ready([], "")) return false;
      save.mutate();
      return true;
    },
    settle(field: IntakeField, use: "form" | "notes") {
      if (ready([], "")) settle.mutate({ field, use });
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
