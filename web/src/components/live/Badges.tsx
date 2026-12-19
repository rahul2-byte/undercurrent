import type { LiveAlert } from "../../liveApi";

const HELP: Record<string, string> = {
  pending: "Less than 6 hours have passed: too early to say whether the move held",
  information: "Most of the move was still there 6 hours later",
  reverted: "Less than 30% of the move was left 6 hours later",
  resolution: "The market finishing: price went past 95¢ or 5¢ near its end and stayed",
  pair: "Two wallets passing the same tokens back and forth",
  ring: "Several wallets passing the same tokens around",
};

function Badge({ tone, title, children }: { tone: string; title: string; children: string }) {
  return (
    <span className={`kind ${tone}`} title={title}>
      {children}
    </span>
  );
}

export default function Badges({ a }: { a: LiveAlert }) {
  return (
    <span className="live-badges">
      {a.status === "withdrawn" && (
        <Badge tone="kind-reverted" title={a.withdrawn_reason ?? "Later data no longer supports this alert"}>
          withdrawn
        </Badge>
      )}
      {a.kind && (
        <Badge
          tone={a.kind === "information" ? "kind-information" : a.kind === "reverted" ? "kind-reverted" : "kind-resolution"}
          title={HELP[a.kind]}
        >
          {a.kind}
        </Badge>
      )}
      {a.restarted && (
        <Badge tone="kind-news" title="The detector moved the start of this move to a later swing">
          restarted
        </Badge>
      )}
      {a.limited_history && (
        <Badge tone="kind-reverted" title="Raised before the engine had its full history of recent trades">
          limited history
        </Badge>
      )}
      {a.caught_up && (
        <Badge tone="kind-resolution" title="Found while reading old blocks: nobody could have seen it at that time">
          caught up
        </Badge>
      )}
      {a.unnamed && (
        <Badge tone="kind-resolution" title="The market's question has not been found yet">
          unnamed
        </Badge>
      )}
    </span>
  );
}
