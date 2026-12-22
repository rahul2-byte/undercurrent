import { useState, type ReactNode } from "react";
import { Link } from "react-router";
import type { BarsResponse, MarketDetail } from "../api";
import { Calm, FloatScene } from "../components/Boat";
import { MarkKey } from "../components/eval/charts";
import { type Finding, Verdict } from "../components/eval/findings";
import JumpNav from "../components/eval/JumpNav";
import MarketPicture from "../components/MarketPicture";
import { PageHead } from "../components/Page";
import Term from "../components/Term";
import { GLOSSARY, type Entry } from "../glossary";
import { useApi } from "../useApi";
import "../board.css";
import "../eval.css";

// The project explained without assuming any background: what each detector does, why that method,
// how something can be tested without answers, what the pictures and colours mean, and every
// technical word in plain language. It holds no results on purpose; those live on the Results page,
// read from the evaluation files. Its two pictures are the site's own: one real market, and the boat.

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
    name: "See a move coming",
    to: "/markets/7676434",
    result: "move-coming",
    question: "Will this market's price move in the next six hours?",
    how: (
      <>
        A model looks at the market's last day, at related markets and at the clock, and gives a chance between 0 and 100%. It never says which way.
      </>
    ),
    why: "Asking for the direction as well is close to asking for a coin flip. Asking only \"when\" is a question the trades can often answer.",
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
  ["Keep some weeks locked away", "Fix the model first, then open weeks nobody has looked at, and test it on them once."],
  ["Compare with something simple", "A detector only counts as useful if it beats a rule anyone could write in a few lines."],
];

// The boat at each height, with the answer it goes with on the Results page.
const BOATS: (Pick<Finding, "verdict" | "floats"> & { say: string })[] = [
  { floats: 4, verdict: "Yes", say: "Floats" },
  { floats: 3, verdict: "Mostly", say: "Rides a little low" },
  { floats: 2, verdict: "A little", say: "Half under water" },
  { floats: 1, verdict: "Rarely", say: "Going down" },
  { floats: 0, verdict: "No", say: "Sunk" },
];

// The markers on the live board, in the order a prediction meets them.
const MARKERS: [string, string, string][] = [
  ["Open", "open", "The 6 hours are still running. The thread shows how much time is left."],
  ["Came true", "yes", "A sudden move started after the prediction and before its time was up. Which way the price went does not matter."],
  ["Did not happen", "no", "The time ran out without a sudden move. It counts as wrong, however close it was."],
  ["We missed this", "no", "A sudden move started in a market with no open prediction. Missed moves are listed like the others."],
  ["Not counted", "plain", "The move had already begun when the prediction was written, so it counts neither for nor against."],
];

/** The market the overview leads with: the one with the most money traded. */
const EXAMPLE = "253591";

function PictureKey() {
  const market = useApi<MarketDetail>(`/api/markets/${EXAMPLE}`);
  const bars = useApi<BarsResponse>(`/api/markets/${EXAMPLE}/bars?interval=1h`);
  return (
    <figure className="guide-picture">
      <figcaption>
        <strong>What the picture of a market shows</strong>
        <span>
          Each one is that market's own history, from its first trade to its last.
          {market.data && (
            <>
              {" "}
              This is <Link to={`/markets/${EXAMPLE}`}>{market.data.question}</Link>
            </>
          )}
        </span>
      </figcaption>
      <span className="guide-picture-art">
        <MarketPicture bars={bars.data?.bars} detail={60} w={420} h={140} />
      </span>
      <ul className="guide-layers">
        <li>
          <i className="sky" /> Sky: nothing, only the background
        </li>
        <li>
          <i className="water" /> Water: the price of Yes
        </li>
        <li>
          <i className="ground" /> Ground: money traded, on a compressed (square-root) scale
        </li>
        <li>
          <i className="wash" /> Amber instead of blue: most of the volume is wash-like
        </li>
      </ul>
      {bars.error && <p className="state error">Could not load the picture: {bars.error}</p>}
    </figure>
  );
}

function Words() {
  const [q, setQ] = useState("");
  const terms = (Object.entries(GLOSSARY) as [string, Entry][]).sort((a, b) => a[1].name.localeCompare(b[1].name));
  const want = q.trim().toLowerCase();
  const shown = want ? terms.filter(([, e]) => `${e.name} ${e.plain}`.toLowerCase().includes(want)) : terms;
  return (
    <section id="words" className="guide-part" aria-labelledby="words-h">
      <div className="guide-side guide-find">
        <h2 id="words-h">The words</h2>
        <p>Words with a dotted underline anywhere on the site open these same notes.</p>
        <input type="search" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Find a word" aria-label="Find a word" />
        <p className="guide-count" aria-live="polite">
          {want ? `${shown.length} of ${terms.length} words` : `${terms.length} words, A to Z`}
        </p>
      </div>
      {shown.length === 0 ? (
        <Calm title="No word matches">Try a shorter word, or clear the box to see them all.</Calm>
      ) : (
        <dl className="glossary">
          {shown.map(([k, e]) => (
            <div key={k} id={`word-${k}`}>
              <dt>{e.name}</dt>
              <dd>
                {e.plain}
                {e.example && <span className="muted"> {e.example}</span>}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </section>
  );
}

export default function GuidePage() {
  return (
    <>
      <PageHead title="How to read this project" side={<PictureKey />}>
        Polymarket is a site where people bet on yes/no questions, and every trade is public. Undercurrent searches those trades for unusual activity in
        six steps, and then checks how far each one can be trusted.
      </PageHead>

      <JumpNav
        label="Parts of this page"
        items={[
          ["steps", "Six steps"],
          ["predictions", "Live predictions"],
          ["testing", "Testing without answers"],
          ["charts", "Charts and boats"],
          ["words", "The words"],
        ]}
      />

      <section id="steps" className="guide-part" aria-labelledby="steps-h">
        <div className="guide-side">
          <h2 id="steps-h">Six steps</h2>
          <p>Each one asks a question of the trades, and each is then put to a test.</p>
        </div>
        <ol className="steps">
          {STEPS.map((s) => (
            <li key={s.name}>
              <h3>{s.name}</h3>
              <p className="step-q">{s.question}</p>
              <dl className="key-list">
                <dt>How</dt>
                <dd>{s.how}</dd>
                <dt>Why this way</dt>
                <dd>{s.why}</dd>
              </dl>
              <p className="step-links">
                <Link className="go" to={`/evaluation#${s.result}`}>
                  Does it work?
                </Link>
                <Link className="go" to={s.to}>
                  See the data
                </Link>
              </p>
            </li>
          ))}
        </ol>
      </section>

      <section id="predictions" className="guide-part" aria-labelledby="predictions-h">
        <div className="guide-side">
          <h2 id="predictions-h">How to read a prediction</h2>
          <p>
            <Link className="go" to="/">
              Open the live board
            </Link>
          </p>
        </div>
        <div>
          <p>
            A prediction says one thing: a sudden move is likely in this market within 6 hours. "Sudden" is measured by the detector of step one, which
            compares a change with the market's own recent wobble. Every prediction is a thread: the first post gives the chance and the reasons, later posts say what changed, and the last one says what happened.
          </p>
          <dl className="guide-markers">
            {MARKERS.map(([name, tone, text]) => (
              <div key={name}>
                <dt>
                  <span className={`marker ${tone}`}>{name}</span>
                </dt>
                <dd>{text}</dd>
              </div>
            ))}
          </dl>
          <p>
            The score waits until a prediction's time is up, because hits show up within minutes and failures only after 6 hours. Next to it stands the score of
            markets drawn at random at the same moments. Without that number, a high share could just mean that prices jump all the time.
          </p>
        </div>
      </section>

      <section id="testing" className="guide-part" aria-labelledby="testing-h">
        <div className="guide-side">
          <h2 id="testing-h">How do you test a search when nobody knows the answers?</h2>
        </div>
        <div>
          <p>
            There is no public list of truly unusual orders or wash trades, so nothing here can be marked right or wrong directly. Four indirect tests stand in
            for that list.
          </p>
          <dl className="checks">
            {CHECKS.map(([k, v]) => (
              <div key={k} className="card">
                <dt>{k}</dt>
                <dd>{v}</dd>
              </div>
            ))}
          </dl>
          <p className="muted">
            The full write-up is in the repository at <code>docs/WRITEUP.md</code>, and each design choice has a short note in <code>docs/decisions/</code>.
          </p>
        </div>
      </section>

      <section id="charts" className="guide-part" aria-labelledby="charts-h">
        <div className="guide-side">
          <h2 id="charts-h">How to read the charts and the boat</h2>
        </div>
        <div>
          <h3>One colour code</h3>
          <p>The same colour means the same thing wherever methods are compared.</p>
          <MarkKey />
          <p>Every mark also has its label and value in words. Green, brown and red only colour short answers such as Yes, A little and No.</p>
          <h3>What the boat means</h3>
          <p>On a finding, the paper boat shows how well the idea held up when tested.</p>
          <ul className="guide-boats">
            {BOATS.map((b) => (
              <li key={b.verdict}>
                <span>
                  <FloatScene level={b.floats} />
                </span>
                <Verdict f={b} />
                {b.say}
              </li>
            ))}
          </ul>
          <p>On a price chart it rides the price under your pointer, and on an empty page it waits.</p>
        </div>
      </section>

      <Words />
    </>
  );
}
