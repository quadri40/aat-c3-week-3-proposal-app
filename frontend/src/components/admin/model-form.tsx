import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { FailureNotice } from "@/components/ui/notice";
import { api, ApiError, keys, type AiSettings, type AiTask, type ModelChoice } from "@/lib/api";
import { useUnsavedWarning } from "@/lib/use-unsaved-warning";

const TASK: Record<AiTask, string> = {
  extraction: "Reading call notes",
  generation: "Writing drafts",
  regeneration: "Rewriting one section",
};
const NONE = "";

interface ModelFormProps {
  setting: AiSettings["tasks"][number];
  settings: AiSettings;
}

export function ModelForm({ setting, settings }: ModelFormProps) {
  const queryClient = useQueryClient();
  const saved: ModelChoice = {
    model: setting.model,
    effort: setting.effort,
    fallback_model: setting.fallback_model,
    fallback_effort: setting.fallback_effort,
  };
  const [choice, setChoice] = useState(saved);
  const dirty = (Object.keys(saved) as (keyof ModelChoice)[]).some((key) => saved[key] !== choice[key]);
  useUnsavedWarning(dirty);

  const save = useMutation({
    mutationFn: () => api.changeModel(setting.task, choice),
    onSuccess: (result) => queryClient.setQueryData(keys.aiSettings, result),
  });
  const wrong = save.error instanceof ApiError ? (save.error.detail.fields ?? []) : [];
  const errorFor = (field: keyof ModelChoice) => wrong.find((item) => item.field === field)?.message;

  const find = (id: string | null) => settings.models.find((model) => model.id === id);
  const provider = find(choice.model)?.provider;
  const hasKey = (name: string) => settings.providers.some((item) => item.name === name && item.has_key);
  const backups = settings.models.filter((model) => model.provider !== provider);

  function change(next: Partial<ModelChoice>) {
    save.reset();
    setChoice((current) => {
      const merged = { ...current, ...next };
      // A backup from the same provider would go down with it.
      if (find(merged.fallback_model)?.provider === find(merged.model)?.provider) merged.fallback_model = null;
      merged.fallback_effort = merged.fallback_model ? (merged.fallback_effort ?? "medium") : null;
      return merged;
    });
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    save.mutate();
  }

  const option = (model: AiSettings["models"][number]) =>
    `${model.id} ($${model.input_price} in, $${model.output_price} out per million tokens)`;

  return (
    <form onSubmit={submit} className="space-y-4 rounded-md border border-line bg-surface p-4">
      <h3 className="font-semibold">{TASK[setting.task]}</h3>
      <div className="grid gap-4 sm:grid-cols-[3fr_1fr]">
        <Field label="Model" error={errorFor("model")}>
          {(control) => (
            <select {...control} value={choice.model} onChange={(event) => change({ model: event.target.value })}>
              {settings.models.map((model) => (
                <option key={model.id} value={model.id} disabled={!hasKey(model.provider)}>
                  {option(model)}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Effort
          value={choice.effort}
          options={find(choice.model)?.efforts}
          error={errorFor("effort")}
          onChange={(effort) => change({ effort })}
        />
        <Field
          label="Backup model"
          error={errorFor("fallback_model")}
          hint={
            choice.fallback_model && !hasKey(find(choice.fallback_model)?.provider ?? "")
              ? "Not in use until its provider has an API key."
              : undefined
          }
        >
          {(control) => (
            <select
              {...control}
              value={choice.fallback_model ?? NONE}
              onChange={(event) => change({ fallback_model: event.target.value || null })}
            >
              <option value={NONE}>No backup</option>
              {backups.map((model) => (
                <option key={model.id} value={model.id}>
                  {option(model)}
                </option>
              ))}
            </select>
          )}
        </Field>
        {choice.fallback_model && (
          <Effort
            label="Backup effort"
            value={choice.fallback_effort ?? "medium"}
            options={find(choice.fallback_model)?.efforts}
            error={errorFor("fallback_effort")}
            onChange={(fallback_effort) => change({ fallback_effort })}
          />
        )}
      </div>
      {save.error && <FailureNotice title="This wasn't saved" error={save.error} />}
      <Button type="submit" disabled={!dirty || save.isPending}>
        {save.isPending ? "Saving…" : "Save"}
      </Button>
    </form>
  );
}

interface EffortProps {
  label?: string;
  value: string;
  options: string[] | undefined;
  error?: string;
  onChange: (value: string) => void;
}

function Effort({ label = "Effort", value, options = [], error, onChange }: EffortProps) {
  return (
    <Field label={label} error={error}>
      {(control) => (
        <select {...control} value={value} onChange={(event) => onChange(event.target.value)}>
          {options.map((effort) => (
            <option key={effort}>{effort}</option>
          ))}
        </select>
      )}
    </Field>
  );
}
