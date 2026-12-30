import { useRef, useState, type ReactNode } from "react";

interface RevealProps {
  /** On the button, such as "Add pricing notes". */
  label: string;
  /** Shown beside the button, such as the value now in use. */
  current?: string;
  /** There is something in it, or something wrong with it, so it can't stay hidden. */
  needed: boolean;
  onReveal?: () => void;
  children: ReactNode;
}

/** A rarely used field, behind a button until it's wanted. Once shown it stays, so clearing it doesn't remove it. */
export function Reveal({ label, current, needed, onReveal, children }: RevealProps) {
  const [shown, setShown] = useState(needed);
  const box = useRef<HTMLDivElement>(null);
  if (needed && !shown) setShown(true);

  function reveal() {
    setShown(true);
    onReveal?.();
    // The button that had focus is gone, so carry on in the field that replaced it.
    requestAnimationFrame(() => box.current?.querySelector<HTMLElement>("input, textarea, select")?.focus());
  }

  return (
    <div ref={box}>
      {shown ? (
        children
      ) : (
        <div className="flex flex-wrap items-center gap-x-3 text-sm">
          {current && <span className="min-w-0 break-words">{current}</span>}
          <button
            type="button"
            onClick={reveal}
            className="min-h-10 font-medium text-brand underline-offset-4 hover:underline disabled:cursor-not-allowed disabled:opacity-55"
          >
            {label}
          </button>
        </div>
      )}
    </div>
  );
}
