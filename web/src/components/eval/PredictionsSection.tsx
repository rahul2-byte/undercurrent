import { Link } from "react-router";
import type { ApiState } from "../../useApi";
import { span } from "../board/words";
import { Bars, Figure, ReliabilityChart } from "./charts";
import { fci, fdate, fint, fpct, fx, list, num, pair } from "./evalutil";
import { Limits, ResultTable, Section } from "./Section";
import type { Json } from "./useEvalData";

// The test of the live board (decision 0021), twice: the model alone on orders after its training
// period, then the whole loop on five replayed days, posting rules and referee included.

const pct = (x: number) => `${Math.round(x * 100)}%`;

export default function PredictionsSection({ state, record }: { state: ApiState<Json>; record: Json | null }) {
  const m = state.data;
  const r = record;
  const share = (k: string) => `${fpct(num(r, `${k}.share`), 0)}${fci(pair(r, `${k}.ci95`), (x) => fpct(x, 0))}`;
  const bins = (list(m, "later.bins") as { said: number; happened: number; n: number }[]).map((b) => ({ pred: b.said, obs: b.happened, n: b.n }));
  const days = list(r, "days") as { day: string; true: number; false: number; missed: number }[];
  const lead = num(r, "lead_s.p50");
  return (
    <Section
      id="predictions"
      question="Do the live predictions come true?"
      title={`On weeks it had never seen, ${fpct(num(m, "later.first_times_right"), 0)} of the first warnings were followed by a sudden move within 6 hours`}
      verdict={{ verdict: "Yes", floats: 4 }}
      state={state}
      command="fit-live-forecast"
      intro={
        <p>
          The <Link to="/">live board</Link> speaks when the chance of a sudden move reaches 80%. We checked the model on orders after 26 November 2026, which it was
          not trained on, and then replayed five December days through the whole system.
          {r && ` In the replay ${share("forecasts")} of ${fint(num(r, "forecasts.n"))} predictions came true, against ${share("controls")} of markets drawn at random.`}
        </p>
      }
      figures={
        <>
          <Figure
            caption="Followed by a sudden move within 6 hours"
            sub="Orders after 26 November 2026. Each simple rule was allowed to speak about as often as the model."
            note="The first bar counts only the first warning in a market, as on the board."
          >
            <Bars
              title="How often a warning was right"
              desc="The model against three simple rules and the share of all market hours."
              fmt={pct}
              max={1}
              rows={[
                { label: "Our model, first warning", value: num(m, "later.first_times_right") },
                { label: "Most money in the last hour", value: num(m, "later.rules.log_usd_1h.right"), tone: "base" },
                { label: "Most trades in the last 10 minutes", value: num(m, "later.rules.log_n_10m.right"), tone: "base" },
                { label: "Any active market, any hour", value: num(m, "later.base_rate"), tone: "base" },
              ]}
            />
          </Figure>
          <Figure caption="When it says 80%, does it happen 80% of the time?" sub="Each point is a group of market hours after 26 November 2026.">
            <ReliabilityChart title="Stated chance against what happened" desc="Points close to the dashed line mean the stated chances can be taken at face value." bins={bins} linear unit="market hours" />
          </Figure>
        </>
      }
      detail={
        <>
          <p className="eval-text">
            One order per market and hour, outside moves, is a chance to speak: {fint(num(m, "later.market_hours"))} of them after 26 November. The model ranks them with a PR-AUC of{" "}
            {fx(num(m, "later.pr_auc"), 3)} where chance gives {fx(num(m, "later.base_rate"), 3)}.
          </p>
          {r && (
            <ResultTable
              caption={`Five days through the whole system, ${fdate(new Date((num(r, "from_ts") ?? 0) * 1000).toISOString())} to ${fdate(new Date(((num(r, "to_ts") ?? 1) - 1) * 1000).toISOString())}. Brackets hold 95% intervals that treat markets of one event as one.`}
              cols={[{ h: "What was counted" }, { h: "Result", num: true }]}
              rows={[
                ["Predictions that came true", share("forecasts")],
                ["Random markets that moved in the same time", share("controls")],
                ["Sudden moves that had a prediction", fpct(num(r, "recall"), 0)],
                ["Typical time between prediction and move", lead === null ? "n/a" : span(lead)],
                ["Hits at least 15 minutes ahead", fpct(num(r, "ahead_15_min"), 0)],
                ["Predictions set aside because the move had already begun", fint(num(r, "too_late"))],
              ]}
            />
          )}
          {days.length > 0 && (
            <ResultTable
              caption="Day by day"
              cols={[{ h: "Day" }, { h: "Came true", num: true }, { h: "Did not happen", num: true }, { h: "Missed moves", num: true }]}
              rows={days.map((d) => [d.day, fint(d.true), fint(d.false), fint(d.missed)])}
            />
          )}
        </>
      }
      limits={
        <Limits
          doc="docs/decisions/0021-live-predictions.md"
          items={[
            ...(r
              ? [
                  `In the replay the model was too sure of itself: it said ${fpct(num(r, "said_mean"), 0)} on average, and ${fpct(num(r, "forecasts.share"), 0)} came true. There a move also has to stand for ten minutes before it counts.`,
                ]
              : []),
            "It says that the price will jump, not in which direction. That is a warning, not a way to make money.",
            "Many hits are markets ending, such as a match being decided, and the model knows that sports markets jump during play.",
            "Most sudden moves come without a prediction. The bar is set at 80%, so the board prefers silence to a guess.",
            "The posting rules were adjusted after a first look at 8 December: results wait ten minutes, and the stated chance is corrected per market. The correction itself was learned on November.",
          ]}
        />
      }
    />
  );
}
