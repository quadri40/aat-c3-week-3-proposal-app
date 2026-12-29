import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { api, ApiError, keys, type Intake, type Proposal, type Status } from "@/lib/api";
import { EMPTY_INTAKE, REQUIRED, type IntakeField } from "@/lib/labels";

export type FieldErrors = Partial<Record<IntakeField, string>>;

const POLL_MS = 1500;
const BUSY: Status[] = ["GENERATING", "DELIVERING"];

function sameIntake(a: Intake, b: Intake) {
  return (Object.keys(EMPTY_INTAKE) as IntakeField[]).every((key) => a[key] === b[key]);
}

function missingFields(intake: Intake): FieldErrors {
  const blank = REQUIRED.filter((field) => !intake[field]?.trim());
  return Object.fromEntries(blank.map((field) => [field, "Fill this in before generating."]));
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

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  const error = generate.error ?? save.error;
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
    busy: save.isPending || generate.isPending,
    saved: save.isSuccess && !dirty,
    change(field: IntakeField, value: string) {
      setIntake((current) => ({ ...current, [field]: field === "date_of_call" ? value || null : value }));
      setLocalErrors((current) => ({ ...current, [field]: undefined }));
    },
    save() {
      setLocalErrors({});
      generate.reset();
      save.mutate();
    },
    /** Returns false when required details are blank and nothing was sent. */
    generate(): boolean {
      const missing = missingFields(intake);
      setLocalErrors(missing);
      save.reset();
      generate.reset();
      if (Object.keys(missing).length > 0) return false;
      generate.mutate();
      return true;
    },
  };
}
