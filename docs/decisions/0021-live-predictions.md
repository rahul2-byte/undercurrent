# 0021: Predictions with a thread each, and a score that counts the failures

## Context
The live page listed alerts: things that had already happened. A reader could not see whether the
system knows anything before it happens, or how often it is wrong. The goal is a board that says
"a sudden move is likely here", keeps that sentence, and comes back with the result.

## Decision
1. **What is predicted.** That the move detector will date the start of a sudden move within the
   next 6 hours. Any move counts, in either direction, market endings included. The detector that
   the research tested is also the referee.
2. **The model** (`live/forecast.py`): boosted trees on 21 inputs from the market's own last day.
   Only what the engine has in memory is used, so live and research inputs are the same numbers; a
   test holds them together.
3. **When it speaks.** At a probability of 80%, fixed before any result was seen, in a market that is
   not already moving and has no open prediction. One hour of silence follows a result.
4. **One thread per event** (`live/threads.py`), told like an e-mail conversation: opened, updates,
   result. Statuses: open, came true, did not happen, not counted. Moves without a prediction get a
   thread too and are marked as missed.
5. **A result waits ten minutes.** The detector often takes a fresh move back within minutes.
6. **The score waits for the time to be up.** Hits are known within minutes, failures after almost 7
   hours. A running share would start near 100% and sink.
7. **Every prediction draws a control**: another active market, picked by hash at the same moment and
   judged by the same rules. It gives the score something to be compared with.
8. **The log only grows.** Each post stores the SHA-256 of itself and the post before it. Changing an
   old post breaks every later fingerprint; the page checks the whole chain once a minute. This shows
   edits, not a log rewritten from start to end: that would need the newest fingerprint to be
   published somewhere else.
9. **Late does not count.** While the engine catches up on old blocks it writes the same threads, but
   a forecast written more than five minutes after its trades is left out of the score.

## What the first run changed
The first replay of 8 December showed two faults. Threads flapped as moves were raised and taken
back (rule 5 is the answer). And predictions of "80% or more" came true 74% of the time.

The second had a clear cause. The step that turns scores into probabilities was fitted on orders,
and a few busy markets supply most orders. The board speaks once per market. The correction now
learns from the first order of each market and hour, outside moves, still on 9 to 25 November only.
On later orders the first warning in a market is right 83% of the time (78% before), and the stated
chance matches what happened in every band. The threshold was not touched.

So 8 December was seen once before the final rules. The other replayed days were not.

A third fault showed only at the end of the replay. It was asked to run to 14 December, the data
stops at midnight after 12 December, and the clock ran on: predictions from the last seven hours
were closed as "did not happen" without a trade to judge them by (67% instead of 70%). A replay
now ends where its data ends, and those predictions stay open and uncounted.

## Result
Replay of all trades, 8 to 12 December (no predictions in crypto "Up or Down" markets), `scripts/live_record.py`:

| | Predictions | Random control markets |
|---|---|---|
| Judged | 327, in 198 events | 328 |
| Came true | **70.0%** (95% range 64 to 76) | 3.4% (1.5 to 5.5) |

- Without 8 December, the day seen before: 167 of 250, 67%.
- The model said 83% on average. It is too sure of itself in the live loop, where a move must also
  stand for ten minutes. The threshold and the correction were not adjusted afterwards.
- It announced 21% of the moves and missed 981.
- Half of the hits came at least 49 minutes ahead, 83% at least 15 minutes.
- Of the 229 hits, 137 were a market being decided, 18 a lasting new price, 3 were not settled when
  the data ended, and in 71 the price
  came back later. This is a forecast of sudden moves, not of profit.

## Alternatives turned down
- **The 65-input model of decision 0016.** Some of its inputs need tables the live engine does not
  have. Using it live would mean different numbers live and in research.
- **Predict the direction.** The research found almost nothing there. The site says so.
- **Only show hits, or a share of all closed threads.** Both flatter the model.
- **A lower threshold.** At 60% there would be about twice as many predictions, right 65% of the time.

## Consequences
- The store has four new tables: `threads`, `posts`, `pulse`, `ticks`. Old runs still open; their
  board is empty.
- `undercurrent live --quick --history-hours 24` starts a day back, so that inputs that look at the
  last 24 hours are complete when the engine reaches the present.
- The front page is the board. The research overview moved to `/research`.
