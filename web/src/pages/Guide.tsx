import type { ReactNode } from "react";
import { Link } from "react-router";
import { MarkKey } from "../components/eval/charts";
import { PageHead } from "../components/Page";
import Term from "../components/Term";
import { GLOSSARY, type Entry } from "../glossary";
import "../eval.css";

// The project explained without assuming any background: what each detector does, why that method,
// how something can be tested without answers, and every technical word in plain language.
// It holds no results on purpose; those live on the Results page, read from the evaluation files.

const STEPS: { name: string; to: string; result: string; question: string; how: ReactNode; why: string }[] = [
  {
    name: "Find price moves",
    to: "/moves",
    result: "moves",
    question: "When did a price change more than is normal for this market?",
    how: (
      <>
        Compare each change with the market's own recent wobble (a <Term k="z">z-score</Term>), then walk back to the exact trade that started it.
      </>
    ),
    why: "A 10-point jump is normal in a football match and huge in a slow election market. A fixed rule cannot tell the two apart.",
  },
  {
    name: "Score every order",
    to: "/unusual",
    result: "trade-anomaly",
    question: "Which orders look least like the others?",
    how: (
      <>
        One model measures how far an order is from typical ones. A second estimates the chance that a <Term k="information">lasting move</Term> follows.
      </>
    ),
    why: "Two different questions need two scores: \"is it odd?\" and \"does it come before something?\". The test shows they are not the same thing.",
  },
  {
    name: "Score every trader",
    to: "/wallets",
    result: "traders",
    question: "Is this wallet good, or lucky?",
    how: (
      <>
        Take the <Term k="markout">6 h markout</Term> of every order, average it per wallet, pull short histories toward the average, and test against luck.
      </>
    ),
    why: "One good order proves nothing. Good orders again and again, in many separate markets, start to mean something.",
  },
  {
    name: "Find wash-like volume",
    to: "/wash",
    result: "wash",
    question: "How much volume changes nobody's position?",
    how: (
      <>
        Look for <Term k="roundtrip">round trips</Term> between two wallets and <Term k="ring">rings</Term> of three or more whose tokens come back to where they started.
      </>
    ),
    why: "It uses only who passed what to whom, so it needs no guess about anyone's reasons.",
  },
  {
    name: "Explain the moves",
    to: "/moves",
    result: "explainer",
    question: "Was there news, or unusual trading, around the move?",
    how: <>Put the trades and the news headlines on one timeline, then let simple written rules pick "news", "order flow" or "unclear".</>,
    why: "Rules can be checked line by line. \"Unclear\" is a valid answer, and the most common one.",
  },
];

const CHECKS: [string, ReactNode][] = [
  ["Plant known patterns", "Hide jumps and wash patterns of known size in real data, then count how many are found."],
  ["Remove the effect", "Rebuild the data so there is nothing to find. Every alarm on it is false."],
  ["Use later data", "Build the model on the past and judge it on a later period it never saw."],
  ["Compare with something simple", "A detector only counts as useful if it beats a rule anyone could write in a few lines."],
];

export default function GuidePage() {
  const terms = (Object.entries(GLOSSARY) as [string, Entry][]).sort((a, b) => a[1].name.localeCompare(b[1].name));
  return (
    <>
      <PageHead title="How to read this project">
        Polymarket is a site where people bet on yes/no questions, and every trade is public. Undercurrent searches those trades for five kinds of unusual
        activity, and then checks how far each search can be trusted.
      </PageHead>

      <h2>Five steps</h2>
      <ol className="steps">
        {STEPS.map((s) => (
          <li key={s.name}>
            <div>
              <h3>{s.name}</h3>
              <p>{s.question}</p>
            </div>
            <dl className="key-list">
              <dt>How</dt>
              <dd>{s.how}</dd>
              <dt>Why this way</dt>
              <dd>{s.why}</dd>
            </dl>
            <p className="step-links">
              <Link to={`/evaluation#${s.result}`}>Does it work?</Link>
              <Link to={s.to}>See the data</Link>
            </p>
          </li>
        ))}
      </ol>

      <h2>How do you test a search when nobody knows the answers?</h2>
      <p className="prose">
        There is no public list of suspicious orders or wash trades, so nothing here can be marked right or wrong directly. Four indirect tests stand in for
        that list.
      </p>
      <dl className="key-list checks">
        {CHECKS.map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>

      <p className="prose muted">
        The full write-up is in the repository at <code>docs/WRITEUP.md</code>, and each design choice has a short note in <code>docs/decisions/</code>.
      </p>

      <h2>How to read the charts</h2>
      <p className="prose">The site uses no colour. The fill of a mark tells you what it is, and it means the same thing wherever methods are compared.</p>
      <MarkKey />

      <h2 id="words">The words</h2>
      <p className="prose">Words with a dotted underline anywhere on the site open these same notes.</p>
      <dl className="glossary">
        {terms.map(([k, e]) => (
          <div key={k} id={`word-${k}`}>
            <dt>{e.name}</dt>
            <dd>
              {e.plain}
              {e.example && <span className="muted"> {e.example}</span>}
            </dd>
          </div>
        ))}
      </dl>
    </>
  );
}
