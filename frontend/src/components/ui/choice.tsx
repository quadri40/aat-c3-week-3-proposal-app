import { useId } from "react";

interface Option<Value extends string> {
  value: Value;
  label: string;
  hint: string;
  disabled?: boolean;
}

interface ChoiceProps<Value extends string> {
  legend: string;
  value: Value | null;
  options: Option<Value>[];
  onChoose: (value: Value) => void;
}

/** Radio buttons drawn as cards, for a choice that changes what is asked next. */
export function Choice<Value extends string>({ legend, value, options, onChoose }: ChoiceProps<Value>) {
  const id = useId();
  return (
    <fieldset className="space-y-2">
      <legend className="text-sm font-medium">{legend}</legend>
      <div className="grid gap-2 sm:grid-cols-2">
        {options.map((option) => (
          <label
            key={option.value}
            className="flex cursor-pointer items-start gap-3 rounded-md border border-field bg-surface px-3 py-2.5 has-checked:border-brand has-checked:bg-brand-soft has-disabled:cursor-not-allowed has-disabled:bg-canvas has-disabled:text-muted"
          >
            <input
              type="radio"
              name={id}
              className="mt-1 accent-brand"
              checked={value === option.value}
              disabled={option.disabled}
              aria-describedby={`${id}-${option.value}`}
              onChange={() => onChoose(option.value)}
            />
            <span className="min-w-0 text-sm">
              <span className="block font-medium">{option.label}</span>
              <span id={`${id}-${option.value}`} className="block text-muted">
                {option.hint}
              </span>
            </span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
