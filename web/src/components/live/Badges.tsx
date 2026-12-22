import type { LiveAlert } from "../../liveApi";

// Short tags on an alert row: what became of it and why to read it with care. A tag that every
// listed alert would carry is left out here and said once above the list instead.

const HELP: Record<string, string> = {
  pending: "Less than 6 hours have passed: too early to say whether the move held",
  information: "At least 30% of the move was still there 6 hours later",
  reverted: "Less than 30% of the move was left 6 hours later",
  resolution: "The market finishing: price went past 95¢ or 5¢ near its end and stayed",
  pair: "Two wallets passing the same tokens back and forth",
  ring: "Several wallets passing the same tokens around",
};

function Badge({ tone = "", title, children }: { tone?: string; title: string; children: string }) {
  return (
    <span className={`kind ${tone}`} title={title}>
      {children}
    </span>
  );
}

/** Which tags the list already explains once for all its rows. */
export interface SharedTags {
  caughtUp: boolean;
  limited: boolean;
}

export default function Badges({ a, shared }: { a: LiveAlert; shared: SharedTags }) {
  return (
    <span className="live-badges">
      {a.status === "withdrawn" && <Badge title={a.withdrawn_reason ?? "Later data no longer supports this alert"}>withdrawn</Badge>}
      {a.kind && (
        <Badge tone={a.kind === "information" ? "kind-information" : ""} title={HELP[a.kind]}>
          {a.kind === "information" ? "lasting" : a.kind}
        </Badge>
      )}
      {a.restarted && <Badge title="The detector moved the start of this move to a later swing">restarted</Badge>}
      {a.limited_history && !shared.limited && <Badge title="Raised before the engine had its full history of recent trades">limited history</Badge>}
      {a.caught_up && !shared.caughtUp && <Badge title="Found later, while reading old blocks, not as it happened">caught up</Badge>}
    </span>
  );
}
