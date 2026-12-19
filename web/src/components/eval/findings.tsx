// The five findings: one plain claim each, the numbers behind it, what is wrong with it, and one
// chart. Shared by the Overview and Results pages so the two can never disagree. Numbers are read
// from the evaluation files at runtime. Because a claim is a sentence about those numbers, each has
// a `holds` test: if a new evaluation no longer supports it, a neutral title and text are shown.

import type { ReactNode } from "react";
import Term from "../Term";
import { Bars, DotIntervalChart, Hundred, SignedColumns, UnitRows, type DotRow, type Tone } from "./charts";
import type { EvalData } from "./useEvalData";
import { fint, fmult, fpct, fsigned, fx, list, num } from "./evalutil";

export interface Finding {
  id: string;
  /** the detector, e.g. "Price moves" */
  area: string;
  question: string;
  claim: string;
  verdict: string;
  /** how far it works: a full, half-full or empty circle; "off" draws none (no data) */
  mark: "full" | "half" | "none" | "off";
  body: ReactNode;
  catch: ReactNode;
  to: string;
  toLabel: string;
  figure: { title: string; sub: ReactNode; chart: ReactNode };
  loading: boolean;
}

/** A finding as written, with the test that says whether the numbers still support its words. */
type Draft = Finding & { holds: boolean; neutral: string };

const div = (a: number | null, b: number | null): number | null => (a === null || b === null || b === 0 ? null : a / b);
const times = (a: number | null, k: number): number | null => (a === null ? null : a * k);
const test = (...c: (boolean | null)[]) => c.every((x) => x === true);

export function findings(d: EvalData): Finding[] {
  const m = d.moves.data;
  const t = d.trade.data;
  const r = d.traders.data;
  const w = d.wash.data;
  const e = d.explainer.data;

  // 1. Moves: false alarms per 100 market-days on data where nothing happened.
  const days = num(m, "alarm_rates.null.market_days");
  const base100 = times(num(m, "alarm_rates.null.baseline_per_market_day"), 100);
  const all100 = times(num(m, "alarm_rates.null.ours_per_market_day"), 100);
  const info100 = times(div(num(m, "alarm_rates.null.ours_by_kind.information"), days), 100);
  const found = num(m, "injection.recall_overall.ours.recall");
  const foundBase = num(m, "injection.recall_overall.baseline.recall");

  const mid = num(m, "injection.recall_by_realised_pp.10-20pp.ours.recall");
  const midBase = num(m, "injection.recall_by_realised_pp.10-20pp.baseline.recall");
  const midGap = mid === null || midBase === null ? null : midBase - mid;

  // 2. Orders: how many times better than chance each way of ranking orders is.
  const rate = num(t, "test.metrics.base_rate.pr_auc.value");
  const lift = (k: string) => num(t, `test.metrics.${k}.lift_pr_auc.value`);
  const liftRow = (k: string, label: string, tone: Tone): DotRow => ({
    label,
    tone,
    value: lift(k),
    lo: div(num(t, `test.metrics.${k}.pr_auc.ci_low`), rate),
    hi: div(num(t, `test.metrics.${k}.pr_auc.ci_high`), rate),
  });
  const full = lift("model_b");
  const marketOnly = lift("market_state_only");
  const roc = num(t, "test.metrics.model_a.roc_auc.value");

  // 3. Traders: rank on one period, look at the next.
  const P = "persistence.primary_broad";
  const deciles = list(r, `${P}.rankings.shrunk.deciles`).map((x) => num(x, "mean_p2_markout"));
  const gap = (k: string) => num(r, `${P}.rankings.${k}.top_decile_minus_rest`);

  // 4. Wash-like volume.
  const washAll = num(w, "real_data.by_group.all.wash_share");
  const wash24 = num(w, "real_data.wash_share_by_window.election_2024");
  const wash26 = num(w, "real_data.wash_share_by_window.recent_2026");
  const decoy = num(w, "injection.decoys_false_positive.decoy_mm_pair_inventory.rate");

  // 5. Explanations.
  const nMoves = num(e, "universe.n_moves");
  const share = (k: string) => div(num(e, `driver_distribution.all.${k}`), nMoves);
  const near = num(e, "placebo_news_rate.report_split.same_frame_week_earlier.real_strong");
  const weekBefore = num(e, "placebo_news_rate.report_split.same_frame_week_earlier.week_earlier_strong");

  const drafts: Draft[] = [
    {
      id: "moves",
      area: "Price moves",
      question: "Can we spot real jumps without crying wolf?",
      holds: test(base100 !== null && all100 !== null && base100 > 2 * all100, found !== null && foundBase !== null && Math.abs(found - foundBase) < 0.05, midGap !== null && midGap > 0),
      claim: "The move detector is quieter than a simple rule, not sharper",
      neutral: "The move detector against a simple rule",
      verdict: "Useful",
      mark: "full",
      body: (
        <>
          We ran it on data where nothing happened, so every alarm is false. A fixed rule (10 points in 30 minutes) went off {fx(base100, 0)} times per 100
          market-days. Ours went off {fx(all100, 0)} times, and only {fx(info100, 1)} of those were labelled lasting. On planted jumps the two are about equal: {fpct(found, 0)} and{" "}
          {fpct(foundBase, 0)} found.
        </>
      ),
      catch: `It is no better at finding jumps overall, and worse than the simple rule on mid-sized ones: ${fpct(mid, 0)} against ${fpct(midBase, 0)} of jumps of 10 to 20 points.`,
      to: "/moves",
      toLabel: "See the price moves",
      loading: d.moves.loading,
      figure: {
        title: "False alarms in 100 market-days when nothing happened",
        sub: "Each square is one false alarm. Fewer is better.",
        chart: (
          <UnitRows
            title="False alarms per 100 market-days on data with no jumps"
            desc={`Simple rule ${fx(base100, 0)}, our detector ${fx(all100, 0)}, of which labelled lasting ${fx(info100, 1)}.`}
            rows={[
              { label: "Simple rule", value: base100, tone: "base" },
              { label: "Our detector, all alarms", value: all100, tone: "dim" },
              { label: "Our detector, labelled lasting", value: info100, tone: "ours", fmt: fx(info100, 1) },
            ]}
          />
        ),
      },
    },
    {
      id: "trade-anomaly",
      area: "Unusual orders",
      question: "Does an odd-looking order mean the price is about to move?",
      holds: test(full !== null && marketOnly !== null && marketOnly >= full * 0.9, roc !== null && roc < 0.5),
      claim: "Unusual orders do not predict price moves",
      neutral: "Do unusual orders predict price moves?",
      verdict: "No signal",
      mark: "none",
      body: (
        <>
          A model that sees each order's size, price and wallet picks out orders before a move {fmult(full)} better than chance. That looked like a result. Then we
          hid the order from it and left only how busy the market was, and it did just as well: {fmult(marketOnly)}. The signal is the market, not the order.
        </>
      ),
      catch: (
        <>
          The plain "unusual" score is worse than guessing (<Term k="rocauc">ROC-AUC</Term> {fx(roc)}, where 0.50 is a coin flip). It describes orders; it does not predict anything.
        </>
      ),
      to: "/unusual",
      toLabel: "See the unusual orders",
      loading: d.trade.loading,
      figure: {
        title: "How much better than chance each model finds orders before a move",
        sub: (
          <>
            On a later test period. Lines are <Term k="ci">95% intervals</Term>.
          </>
        ),
        chart: (
          <DotIntervalChart
            title="Ranking quality as a multiple of chance"
            desc={`Full model ${fmult(full)}, market activity only ${fmult(marketOnly)}, big-trade rule ${fmult(lift("big_trade_rule"))}, unusual score ${fmult(lift("model_a"))}. Chance is 1.`}
            rows={[
              liftRow("model_b", "Order, wallet and market", "ours"),
              liftRow("market_state_only", "Market activity only", "dim"),
              liftRow("big_trade_rule", "Rule: big orders first", "base"),
              liftRow("model_a", "\"Unusual\" score", "ours"),
            ]}
            xLabel="Times better than chance (PR-AUC divided by the base rate)"
            fmt={(x) => `${x.toFixed(1)}×`}
            ref={{ value: rate === null ? null : 1, label: "chance" }}
          />
        ),
      },
    },
    {
      id: "traders",
      area: "Traders",
      question: "Are some wallets good, or just lucky?",
      holds: test(
        deciles.length > 1,
        (deciles[0] ?? -1) > 0,
        deciles.slice(1).every((v, i) => v !== null && v < 0 && v < (deciles[i] ?? -Infinity)),
        (gap("hit") ?? -1) >= (gap("shrunk") ?? 0),
      ),
      claim: "Only the best tenth of traders stayed ahead later",
      neutral: "Do good traders stay good?",
      verdict: "Real, but small",
      mark: "full",
      body: (
        <>
          We ranked {fint(num(r, `${P}.n_wallets`))} wallets on one period, then looked at the next. The price kept moving the way of the top tenth, and against
          every other tenth, in order. Of the wallets that passed the luck check, {fpct(num(r, `${P}.significant_q_lt_0.1.share_positive_in_p2`), 0)} stayed positive, against{" "}
          {fpct(num(r, `${P}.significant_q_lt_0.1.share_positive_in_p2_all_evaluated`), 0)} of all wallets.
        </>
      ),
      catch: (
        <>
          Our score is not the best way to rank: simply counting how often the price moved a wallet's way separates the top tenth at least as well ({fsigned(gap("hit"))} against {fsigned(gap("shrunk"))}). And the edge is in
          log-odds, not dollars.
        </>
      ),
      to: "/wallets",
      toLabel: "See the traders",
      loading: d.traders.loading,
      figure: {
        title: "What happened next to traders ranked on the past",
        sub: (
          <>
            Average <Term k="markout">6 h markout</Term> in the later period, for ten equal groups of wallets.
          </>
        ),
        chart: (
          <SignedColumns
            title="Later-period markout by rank in the earlier period"
            desc={`Ten groups from best to worst: ${deciles.map((v) => fsigned(v)).join(", ")}.`}
            categories={deciles.map((_, i) => String(i + 1))}
            values={deciles}
            emphasis={[0, deciles.length - 1]}
            xLabel="Rank group"
            yLabel="Price moved their way (+) or against them (−), log-odds"
            fmt={(x) => (x === 0 ? "0" : fsigned(x))}
            ends={["Best in the past", "Worst in the past"]}
          />
        ),
      },
    },
    {
      id: "wash",
      area: "Wash-like volume",
      question: "How much volume changes nobody's position?",
      holds: test(washAll !== null, wash24 !== null && wash26 !== null && wash24 > 5 * wash26),
      claim: `${fpct(washAll)} of all volume looks wash-like, concentrated around the 2024 election`,
      neutral: "How much volume looks wash-like",
      verdict: "Useful, not proven",
      mark: "half",
      body: (
        <>
          In these trades the same tokens go back and forth between a few wallets and nobody ends up with anything new. The rule finds{" "}
          {fpct(num(w, "injection.recall.ring.rate"), 0)} of the rings and {fpct(num(w, "injection.recall.pair_round_trip.rate"), 0)} of the round trips we planted to test it.
        </>
      ),
      catch: (
        <>
          It also flags {fpct(decoy)} of the planted look-alikes that behave like two ordinary market makers, and nobody has yet checked how often it is right on real data. The two windows hold different markets, so this is not a
          trend.
        </>
      ),
      to: "/wash",
      toLabel: "See the wash-like volume",
      loading: d.wash.loading,
      figure: {
        title: "Share of reported volume that is wash-like",
        sub: "By our rule, in each of the two time windows.",
        chart: (
          <Bars
            title="Wash-like share of reported volume by window"
            desc={`Election 2024 window ${fpct(wash24)}, recent 2026 window ${fpct(wash26, 2)}.`}
            rows={[
              { label: "Election window, October and November 2024", value: wash24, tone: "hatch" },
              { label: "Recent window, October to December 2026", value: wash26, tone: "hatch" },
            ]}
            fmt={(x) => fpct(x, x < 0.01 ? 2 : 1)}
            max={0.2}
          />
        ),
      },
    },
    {
      id: "explainer",
      area: "Explanations",
      question: "Can we say why a price moved?",
      holds: test((share("unclear") ?? 0) > 0.5, near !== null && weekBefore !== null && weekBefore > near / 2),
      claim: "Most price moves stay unexplained",
      neutral: "Explaining price moves",
      verdict: "Weak",
      mark: "none",
      body: (
        <>
          For each of {fint(nMoves)} moves we put the trades and the news headlines on one timeline. Simple rules then name news, order flow, or neither. For{" "}
          {fpct(share("unclear"), 0)} the answer is "unclear".
        </>
      ),
      catch: (
        <>
          Even the matches are shaky. A fitting headline appeared around {fpct(near, 0)} of moves, but also around {fpct(weekBefore, 0)} of the same times one week earlier, so many matches are coincidence.
        </>
      ),
      to: "/moves",
      toLabel: "Open a move to see its timeline",
      loading: d.explainer.loading,
      figure: {
        title: "What the rules say about 100 typical moves",
        sub: "Each square is one move in a hundred.",
        chart: (
          <Hundred
            title="Explanation given, per 100 moves"
            desc={`Unclear ${fpct(share("unclear"))}, news ${fpct(share("news"))}, order flow ${fpct(share("flow"))}.`}
            parts={[
              { label: "A matching headline", share: share("news"), tone: "ours" },
              { label: "Unusual order flow", share: share("flow"), tone: "dim" },
              { label: "Unclear", share: share("unclear"), tone: "base" },
            ]}
          />
        ),
      },
    },
  ];
  const state: Record<string, EvalData[keyof EvalData]> = { moves: d.moves, "trade-anomaly": d.trade, traders: d.traders, wash: d.wash, explainer: d.explainer };
  return drafts.map((f) => settle(f, state[f.id]));
}

// A finding may only speak when its numbers are loaded and still support it. Otherwise it keeps its
// question and says what is missing, instead of showing a verdict over "n/a".
function settle({ holds, neutral, ...f }: Draft, state: EvalData[keyof EvalData]): Finding {
  if (state.data && holds) return f;
  if (state.data)
    return { ...f, claim: neutral, verdict: "See the numbers", mark: "half", body: "The latest evaluation no longer fits the summary written here. The full test has the current numbers.", catch: null };
  const note = state.loading ? "Loading the evaluation…" : "This evaluation could not be loaded. It may not have been run yet, or the API is not running.";
  return {
    ...f,
    claim: neutral,
    verdict: state.loading ? "Loading" : "Not available",
    mark: "off",
    body: note,
    catch: null,
    figure: { ...f.figure, chart: <p className="state">{state.loading ? "Loading chart…" : "No data to draw."}</p> },
  };
}

/** The short verdict beside a finding. The mark repeats the word, for scanning. */
export function Verdict({ f }: { f: Pick<Finding, "verdict" | "mark"> }) {
  return (
    <span className="verdict-tag">
      {f.mark !== "off" && <i className={`ball ${f.mark}`} aria-hidden="true" />}
      {f.verdict}
    </span>
  );
}

