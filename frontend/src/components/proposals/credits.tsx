import type { Proposal } from "@/lib/api";

/** Which model wrote the AI's parts, and which files it was given. */
export function Credits({ content }: { content: NonNullable<Proposal["content"]> }) {
  const own = content.sources.filter((source) => !source.library).map((source) => source.name);
  const library = content.sources.filter((source) => source.library).map((source) => source.name);
  return (
    <div className="space-y-1 break-words text-sm text-muted">
      <p>
        {content.provider === "simulated"
          ? "Simulated text, not written by an AI model."
          : `AI parts written with ${content.model}.`}
      </p>
      {content.used_fallback && (
        <p className="text-warn">
          Our backup AI model wrote some of this, because the usual one wasn&apos;t available. Read it closely.
        </p>
      )}
      {own.length > 0 && <p>The AI was given parts of: {own.join(", ")}.</p>}
      {library.length > 0 && <p>From the company library: {library.join(", ")}.</p>}
      {content.search_limited && (
        <p className="text-warn">
          File search was limited when this was written, so the AI may have missed something useful in the files.
        </p>
      )}
    </div>
  );
}
