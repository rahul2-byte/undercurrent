// The evaluation files and the findings written from them, shared by several pages.
import type { ReactNode } from "react";
import type { Buoyancy } from "../Boat";
import { Bars, DotIntervalChart, Hundred, SignedColumns, UnitRows, type DotRow, type Tone } from "./charts";
import { fday, fint, fmult, fpct, fsigned, fx, list, num, str } from "./evalutil";
import Term from "../Term";
import { type ApiState, useApi } from "../../useApi";

// The evaluation JSONs are large and loosely typed on purpose: every read goes through the
// safe helpers in evalutil.ts, so a missing field is "n/a" and never a crash.
export type Json = Record<string, unknown>;

export interface EvalData {
  moves: ApiState<Json>;
  trade: ApiState<Json>;
  traders: ApiState<Json>;
  wash: ApiState<Json>;
  /** From the move explainer; a 404 until it has been run, and the page shows "pending". */
  explainer: ApiState<Json>;
  /** The locked recipes on six weeks nobody had looked at (decision 0016). */
  unseen: ApiState<Json>;
  /** What the move forecast knows beyond the timetable. */
  coming: ApiState<Json>;
  /** Trader scores with the price level taken out (decision 0018). */
  adjusted: ApiState<Json>;
  /** The source's clock against the chain's (decision 0020). */
  clock: ApiState<Json>;
  /** The live forecast on later orders, and the whole board on replayed days (decision 0021). */
  predictions: ApiState<Json>;
  record: ApiState<Json>;
}

export function useEvalData(): EvalData {
  return {
    moves: useApi<Json>("/api/eval/moves"),
    trade: useApi<Json>("/api/eval/trade-anomaly"),
    traders: useApi<Json>("/api/eval/traders"),
    wash: useApi<Json>("/api/eval/wash"),
    explainer: useApi<Json>("/api/eval/explainer"),
    unseen: useApi<Json>("/api/eval/unseen"),
    coming: useApi<Json>("/api/eval/move-coming"),
    adjusted: useApi<Json>("/api/eval/traders-adjusted"),
    clock: useApi<Json>("/api/eval/block-times"),
    predictions: useApi<Json>("/api/eval/live-forecast"),
    record: useApi<Json>("/api/eval/live-record"),
  };
}

// The six findings: one plain claim each, the numbers behind it, what is wrong with it, and one
// chart. Shared by the Overview and Results pages so the two can never disagree. Numbers are read
// from the evaluation files at runtime. Because a claim is a sentence about those numbers, each has
// a `holds` test: if a new evaluation no longer supports it, a neutral title and text are shown.


export interface Finding {
  id: string;
  /** the detector, e.g. "Price moves" */
  area: string;
  question: string;
  claim: string;
  /** the answer to the question, in a word or two */
  verdict: string;
  /** how well the idea held up, for the boat and the colour of the answer; null without a result */
  floats: Buoyancy | null;
  /** the finding as a small card: what is measured, two or three bars, one sentence */
  card: { measure: string; rows: CardRow[]; line: string };
  body: ReactNode;
  catch: ReactNode;
  to: string;
  toLabel: string;
  figure: { title: string; sub: ReactNode; chart: ReactNode };
  loading: boolean;
}

interface CardRow {
  label: string;
  value: string;
  /** length of the bar, 0 to 1 */
  share: number | null;
  tone: "ours" | "base" | "wash";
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
  const u = d.unseen.data;
  const c = d.coming.data;
  const a = d.adjusted.data;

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
  // The rebuilt model, on weeks nobody had looked at (decision 0016). Without that file the finding
  // falls back to the first model's own test.
  const uRate = num(u, "frozen.all.base_rate");
  const uAp = (k: string) => num(u, `frozen.all.scores.${k}.pr_auc`);
  const uLift = (k: string) => div(uAp(k), uRate);
  const uRow = (k: string, label: string, tone: Tone): DotRow => ({
    label,
    tone,
    value: uLift(k),
    lo: div(num(u, `frozen.all.scores.${k}.pr_auc_ci95.0`), uRate),
    hi: div(num(u, `frozen.all.scores.${k}.pr_auc_ci95.1`), uRate),
  });
  const v2 = uLift("v2");
  const v2Market = uLift("v2_market_only");
  const v2First = uLift("original");

  // 3. The forecast: will a move of any kind start within six hours?
  const right = num(u, "frozen.move_coming.v2_alarm.precision");
  const caught = num(u, "frozen.move_coming.v2_alarm.recall");
  const anyRate = num(u, "frozen.move_coming.all.base_rate");
  const comingRow = (k: string, label: string, tone: Tone): DotRow => ({
    label,
    tone,
    value: num(c, `any_move.scores.${k}.pr_auc`),
    lo: num(c, `any_move.scores.${k}.pr_auc_ci95.0`),
    hi: num(c, `any_move.scores.${k}.pr_auc_ci95.1`),
  });
  const full6 = num(c, "any_move.scores.v2.pr_auc");
  const clock6 = num(c, "any_move.scores.timetable.pr_auc");
  const jump = num(c, "not_the_ending.scores.v2.pr_auc");
  const jumpRate = num(c, "not_the_ending.base_rate");
  const byKind = ["resolution", "reverted", "information"].map((k) => num(c, `moves_by_kind.${k}`));
  const endings = byKind.some((x) => x === null) ? null : byKind[0]! / (byKind[0]! + byKind[1]! + byKind[2]!);

  // 4. Traders: rank on one period, look at the next.
  const P = "persistence.primary_broad";
  const deciles = list(r, `${P}.rankings.shrunk.deciles`).map((x) => num(x, "mean_p2_markout"));
  const gap = (k: string) => num(r, `${P}.rankings.${k}.top_decile_minus_rest`);

  const stayed = num(r, `${P}.significant_q_lt_0.1.share_positive_in_p2`);
  const stayedAll = num(r, `${P}.significant_q_lt_0.1.share_positive_in_p2_all_evaluated`);

  // The same wallets with the price level taken out of every order (decision 0018).
  const later = (group: string, when: "before" | "after") => num(a, `persistence.groups.${group}.positive_${when}.value`);
  const laterRow = (group: string, when: "before" | "after", label: string, tone: Tone): DotRow => ({
    label,
    tone,
    value: later(group, when),
    lo: num(a, `persistence.groups.${group}.positive_${when}.ci95.0`),
    hi: num(a, `persistence.groups.${group}.positive_${when}.ci95.1`),
  });
  const kept = later("before", "after");
  const keptAll = later("all", "after");
  const lead0 = stayed === null || stayedAll === null ? null : stayed - stayedAll;
  const lead1 = kept === null || keptAll === null ? null : kept - keptAll;

  // 5. Wash-like volume.
  const washAll = num(w, "real_data.by_group.all.wash_share");
  const wash24 = num(w, "real_data.wash_share_by_window.election_2024");
  const wash26 = num(w, "real_data.wash_share_by_window.recent_2026");
  const decoy = num(w, "injection.decoys_false_positive.decoy_mm_pair_inventory.rate");

  const ring = num(w, "injection.recall.ring.rate");
  const pair = num(w, "injection.recall.pair_round_trip.rate");

  // 6. Explanations.
  const nMoves = num(e, "universe.n_moves");
  const share = (k: string) => div(num(e, `driver_distribution.all.${k}`), nMoves);
  const near = num(e, "placebo_news_rate.report_split.same_frame_week_earlier.real_strong");
  const weekBefore = num(e, "placebo_news_rate.report_split.same_frame_week_earlier.week_earlier_strong");

  const drafts: Draft[] = [
    {
      id: "moves",
      area: "Price moves",
      question: "Can price moves be flagged without crying wolf?",
      holds: test(base100 !== null && all100 !== null && base100 > 2 * all100, found !== null && foundBase !== null && Math.abs(found - foundBase) < 0.05, midGap !== null && midGap > 0),
      claim: "The move detector is quieter than a simple rule, not sharper",
      neutral: "The move detector against a simple rule",
      verdict: "Yes",
      floats: 4,
      card: {
        measure: "False alarms per 100 quiet market-days, lower is better",
        rows: [
          { label: "Undercurrent", value: fx(all100, 0), share: div(all100, base100), tone: "ours" },
          { label: "10-point rule", value: fx(base100, 0), share: base100 === null ? null : 1, tone: "base" },
        ],
        line: `Far fewer false alarms, while finding about as many planted jumps: ${fpct(found, 0)} against ${fpct(foundBase, 0)}.`,
      },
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
      question: "Does an odd order predict the next move?",
      holds: test(full !== null && marketOnly !== null && marketOnly >= full * 0.9, roc !== null && roc < 0.5),
      claim: "Unusual orders do not predict price moves",
      neutral: "Unusual orders and price moves",
      verdict: "No",
      floats: 0,
      card: {
        measure: "Orders before a move, times better than chance",
        rows: [
          { label: "Order and market activity", value: fmult(full), share: div(full, 3), tone: "ours" },
          { label: "Market activity only", value: fmult(marketOnly), share: div(marketOnly, 3), tone: "base" },
        ],
        line: "The signal is in how busy the market is. The order itself adds nothing.",
      },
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
      id: "move-coming",
      area: "Move forecast",
      question: "Can a price move be seen coming?",
      holds: test(right !== null && right > 0.7, caught !== null && caught > 0.7, jump !== null && jumpRate !== null && jump > 2 * jumpRate && jump < 0.7, full6 !== null && clock6 !== null && clock6 < full6 * 0.8),
      claim: "A coming move can often be seen, but hardly which way it goes",
      neutral: "Forecasting that a move is near",
      verdict: "Mostly",
      floats: 3,
      card: {
        measure: "How often a move followed within 6 hours",
        rows: [
          { label: "After an alarm", value: fpct(right, 0), share: right, tone: "ours" },
          { label: "At any time", value: fpct(anyRate, 0), share: anyRate, tone: "base" },
        ],
        line: `Tested on six weeks nobody had looked at. It caught ${fpct(caught, 0)} of the orders placed before a move.`,
      },
      body: (
        <>
          We asked an easier question than before: will this market's price move at all in the next six hours, in either direction? On six untouched weeks the
          alarm was right {fpct(right, 0)} of the time and caught {fpct(caught, 0)} of the orders that came before a move. Going by the timetable alone does much worse.
        </>
      ),
      catch: (
        <>
          {fpct(endings, 0)} of the moves are simply a market reaching its end. For the others the forecast is much weaker (<Term k="prauc">PR-AUC</Term>{" "}
          {fx(jump)}, where guessing gives {fx(jumpRate)}). And it never says which way the price will go.
        </>
      ),
      to: "/markets/7676434",
      toLabel: "See the forecast on one match",
      loading: d.coming.loading || d.unseen.loading,
      figure: {
        title: "The model against simpler ways to see a move coming",
        sub: (
          <>
            Ranking quality on the untouched weeks, 1 is perfect. Lines are <Term k="ci">95% intervals</Term>.
          </>
        ),
        chart: (
          <DotIntervalChart
            title="Ranking quality of ways to forecast a move"
            desc={`Full model ${fx(num(c, "any_move.scores.v2.pr_auc"))}, without the timetable ${fx(num(c, "any_move.scores.without_timetable.pr_auc"))}, timetable and price ${fx(num(c, "any_move.scores.timetable_and_price.pr_auc"))}, timetable only ${fx(num(c, "any_move.scores.timetable.pr_auc"))}, guessing ${fx(num(c, "any_move.base_rate"))}.`}
            rows={[
              comingRow("v2", "Full model", "ours"),
              comingRow("without_timetable", "Model without the timetable", "dim"),
              comingRow("timetable_and_price", "Timetable and price only", "base"),
              comingRow("timetable", "Timetable only", "base"),
            ]}
            xLabel="Ranking quality (PR-AUC)"
            fmt={(x) => x.toFixed(2)}
            ref={{ value: num(c, "any_move.base_rate"), label: "guessing" }}
            xMax={1}
          />
        ),
      },
    },
    {
      id: "traders",
      area: "Traders",
      question: "Do good traders stay good?",
      holds: test(
        deciles.length > 1,
        (deciles[0] ?? -1) > 0,
        deciles.slice(1).every((v, i) => v !== null && v < 0 && v < (deciles[i] ?? -Infinity)),
        (gap("hit") ?? -1) >= (gap("shrunk") ?? 0),
        stayed !== null && stayedAll !== null && stayed > stayedAll,
      ),
      claim: "Only the best tenth of traders stayed ahead later",
      neutral: "Ranking traders on the past",
      verdict: "A little",
      floats: 2,
      card: {
        measure: "Wallets still ahead in the later period",
        rows: [
          { label: "Passed the luck check", value: fpct(stayed, 0), share: stayed, tone: "ours" },
          { label: "All wallets", value: fpct(stayedAll, 0), share: stayedAll, tone: "base" },
        ],
        line: "Some skill lasts, but ranking wallets by plain hit rate works at least as well.",
      },
      body: (
        <>
          We ranked {fint(num(r, `${P}.n_wallets`))} wallets on one period, then looked at the next. The price kept moving the way of the top tenth, and against
          every other tenth, in order. Of the wallets that passed the luck check, {fpct(stayed, 0)} stayed positive, against{" "}
          {fpct(stayedAll, 0)} of all wallets.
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
      question: "Can wash-like volume be found?",
      holds: test(washAll !== null, wash24 !== null && wash26 !== null && wash24 > 5 * wash26, ring !== null && ring > 0.8, pair !== null && pair > 0.5, decoy !== null && decoy < 0.2),
      claim: `${fpct(washAll)} of all volume looks wash-like, concentrated around the 2024 election`,
      neutral: "How much volume looks wash-like",
      verdict: "Mostly",
      floats: 3,
      card: {
        measure: "Share of planted patterns flagged",
        rows: [
          { label: "Trading rings", value: fpct(ring, 0), share: ring, tone: "ours" },
          { label: "Round trips", value: fpct(pair, 0), share: pair, tone: "ours" },
          { label: "Innocent look-alikes", value: fpct(decoy, 0), share: decoy, tone: "wash" },
        ],
        line: `${fpct(washAll)} of all volume looks wash-like. It is a pattern, not proof.`,
      },
      body: (
        <>
          In these trades the same tokens go back and forth between a few wallets and nobody ends up with anything new. The rule finds{" "}
          {fpct(ring, 0)} of the rings and {fpct(pair, 0)} of the round trips we planted to test it.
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
              { label: "Election window, October and November 2024", value: wash24, tone: "wash" },
              { label: "Recent window, October to December 2026", value: wash26, tone: "wash" },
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
      question: "Does news explain the moves?",
      holds: test((share("unclear") ?? 0) > 0.5, near !== null && weekBefore !== null && weekBefore > near / 2, near !== null && near < 0.33),
      claim: "Most price moves stay unexplained",
      neutral: "Explaining price moves",
      verdict: "Rarely",
      floats: 1,
      card: {
        measure: "Moves with a fitting headline",
        rows: [
          { label: "Around the move", value: fpct(near, 0), share: near, tone: "ours" },
          { label: "One week earlier", value: fpct(weekBefore, 0), share: weekBefore, tone: "base" },
        ],
        line: `Out of 100 moves, ${share("unclear") === null ? "most" : Math.round(share("unclear")! * 100)} stay unexplained.`,
      },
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
  if (u) {
    const orders = drafts.find((f) => f.id === "trade-anomaly")!;
    Object.assign(orders, {
      holds: test(v2 !== null && v2Market !== null && v2Market >= v2 * 0.95, v2 !== null && v2First !== null && v2 > v2First, roc !== null && roc < 0.5),
      claim: "The market gives a coming move away, the order does not",
      card: {
        measure: "Orders before a lasting move, times better than chance",
        rows: [
          { label: "Order, wallet and market", value: fmult(v2), share: div(v2, 7), tone: "ours" },
          { label: "Market only", value: fmult(v2Market), share: div(v2Market, 7), tone: "base" },
        ],
        line: "Leave out everything about the order and the wallet, and nothing is lost.",
      },
      body: (
        <>
          We rebuilt the model that looks for orders before a lasting move and tested it once, on six weeks nobody had looked at. It finds them {fmult(v2)} better
          than chance; the first version managed {fmult(v2First)}. Then we hid the order and the wallet from it, and it did just as well: {fmult(v2Market)}. The
          signal is the market, not the order.
        </>
      ),
      catch: (
        <>
          Better than chance is still weak: only about one alarm in {fint(div(1, num(u, "frozen.v2_alarm.precision")))} is right. And the plain "unusual" score is worse than guessing (
          <Term k="rocauc">ROC-AUC</Term> {fx(roc)}, where 0.50 is a coin flip): it describes orders, it does not predict anything.
        </>
      ),
      figure: {
        title: "How much better than chance each model finds orders before a lasting move",
        sub: (
          <>
            {fday(str(u, "frozen.from"))} to {fday(str(u, "frozen.to"))}, weeks kept untouched until the end. Lines are <Term k="ci">95% intervals</Term>.
          </>
        ),
        chart: (
          <DotIntervalChart
            title="Ranking quality as a multiple of chance, on untouched weeks"
            desc={`Rebuilt model ${fmult(v2)}, the same without order and wallet ${fmult(v2Market)}, neural network ${fmult(uLift("network"))}, first model ${fmult(v2First)}. Chance is 1.`}
            rows={[
              uRow("v2", "Rebuilt model", "ours"),
              uRow("v2_market_only", "Without order and wallet", "dim"),
              ...(uLift("network") === null ? [] : [uRow("network", "Neural network", "dim")]),
              uRow("original", "First model", "base"),
            ]}
            xLabel="Times better than chance (PR-AUC divided by the base rate)"
            fmt={(x) => `${x.toFixed(1)}×`}
            ref={{ value: uRate === null ? null : 1, label: "chance" }}
          />
        ),
      },
    } satisfies Partial<Draft>);
  }
  if (a) {
    const traders = drafts.find((f) => f.id === "traders")!;
    Object.assign(traders, {
      holds: test(lead0 !== null && lead1 !== null && lead1 > 0.1 && lead1 < lead0 * 0.7),
      claim: "Good traders stay a little ahead, but half of that lead was the price they buy at",
      card: {
        measure: "Still better than their buying prices suggest, later on",
        rows: [
          { label: "Passed the luck check", value: fpct(kept, 0), share: kept, tone: "ours" },
          { label: "All wallets", value: fpct(keptAll, 0), share: keptAll, tone: "base" },
        ],
        line: `With the price left in, it looked like ${fpct(stayed, 0)} against ${fpct(stayedAll, 0)}.`,
      },
      body: (
        <>
          We picked the wallets that did better than luck in one period and followed them into the next. {fpct(stayed, 0)} were ahead again, against{" "}
          {fpct(stayedAll, 0)} of all wallets. Then we found a flaw: a wallet that always buys favourites looks good in every period, because their price tends to
          drift up by itself. Compared with other orders at the same price, {fpct(kept, 0)} stay ahead, against {fpct(keptAll, 0)} of all.
        </>
      ),
      catch: (
        <>
          Only {fint(num(a, "periods.p1.both"))} of the {fint(num(a, "periods.p1.before.q_lt_0.1"))} wallets that passed the luck check still pass once the price is taken out. Wallets
          we made up, with the same prices but no skill, pass the old check about {fint(num(a, "calibration.p1.placebo_unadjusted.n_q_lt_0.1"))} times. And being ahead is not profit.
        </>
      ),
      figure: {
        title: "Take the buying price out, and the lead halves",
        sub: (
          <>
            Share of wallets ahead in the later period. Lines are <Term k="ci">95% intervals</Term>.
          </>
        ),
        chart: (
          <DotIntervalChart
            title="Share of wallets ahead in the later period"
            desc={`Price left in: passed the luck check ${fpct(stayed, 0)}, all wallets ${fpct(stayedAll, 0)}. Price taken out: passed ${fpct(kept, 0)}, all ${fpct(keptAll, 0)}.`}
            rows={[
              laterRow("before", "before", "Passed, price left in", "dim"),
              laterRow("all", "before", "All, price left in", "base"),
              laterRow("before", "after", "Passed, price taken out", "ours"),
              laterRow("all", "after", "All, price taken out", "base"),
            ]}
            xLabel="Share ahead in the later period"
            fmt={(x) => fpct(x, 0)}
            xMax={1}
          />
        ),
      },
    } satisfies Partial<Draft>);
  }
  const state: Record<string, EvalData[keyof EvalData]> = { moves: d.moves, "move-coming": d.coming, "trade-anomaly": d.trade, traders: d.traders, wash: d.wash, explainer: d.explainer };
  return drafts.map((f) => settle(f, state[f.id]));
}

// A finding may only speak when its numbers are loaded and still support it. Otherwise it keeps its
// question and says what is missing, instead of showing a verdict over "n/a".
function settle({ holds, neutral, ...f }: Draft, state: EvalData[keyof EvalData]): Finding {
  if (state.data && holds) return f;
  if (state.data)
    return { ...f, claim: neutral, verdict: "See the numbers", floats: null, card: { ...f.card, line: "The latest evaluation no longer fits the summary written here." }, body: "The latest evaluation no longer fits the summary written here. The full test has the current numbers.", catch: null };
  const note = state.loading ? "Loading the evaluation…" : "This evaluation could not be loaded. It may not have been run yet, or the API is not running.";
  return {
    ...f,
    claim: neutral,
    verdict: state.loading ? "Loading" : "Not available",
    floats: null,
    card: { measure: note, rows: [], line: "" },
    body: note,
    catch: null,
    figure: { ...f.figure, chart: <p className="state">{state.loading ? "Loading chart…" : "No data to draw."}</p> },
  };
}

/** The short answer to a finding's question. The colour repeats the word. */
export function Verdict({ f }: { f: Pick<Finding, "verdict" | "floats"> }) {
  const tone = f.floats === null ? "" : f.floats >= 3 ? " yes" : f.floats === 2 ? " so-so" : " no";
  return <span className={`answer${tone}`}>{f.verdict}</span>;
}
