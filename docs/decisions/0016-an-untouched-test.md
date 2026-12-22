# 0016: A test period nobody has looked at, and the rules for using it

## Context
The weeks from 26 November 2026 were our test set. By now they have been looked at many times: for
the first evaluation, for the notebook, for the "improved" settings. Every number on them is
therefore exploratory. A model chosen after many looks tends to score better on those weeks than it
would on new ones. The archive has no data after 12 December, so the only trades never seen are
older ones.

## Decision
- **New window `autumn_2026`: 1 September to 14 October 2026** (about 105 million trades), the six
  weeks just before our recent window. It sits in its own data folder (`data/unseen`), so it cannot
  leak into development by accident.
- **These rules were written, and committed, before any model result on that window was computed.**
  The recipes (inputs, settings, thresholds) are chosen on the old windows only, committed, and then
  run once. Whatever comes out is reported, including a loss.

### Order model
Two questions, because the new window lies *before* the training period:
1. **Frozen test.** Fit on the original training period only (election 2024 and 15 October to
   8 November 2026), score every order of the new window (first three days left out, because wallet
   history is still empty). This is data nobody looked at, but it is not a forecast: the model is
   trained on later days. Markets that were open in both periods could be recognised, so the result
   is also given for markets that are not in the training data.
2. **Forward test.** Fit on election 2024 and 1 to 22 September, choose nothing, calibrate on 23 to 30
   September, test on 1 to 14 October, with 6-hour gaps. This is a real forecast by a recipe that
   was fixed in advance.

Compared on the same orders: the original recipe (what the website uses), the new recipe, a
market-only version of the new recipe, and guessing. Main measure: PR-AUC, with a 95% range from
resampling markets. **The new recipe counts as better only if the range of its gain over the original
is above zero in both tests.**

Two more contestants, chosen on the old weeks before the test. A small neural network
(`scripts/tape_net.py`) reads the market's last 128 orders one by one, next to the same inputs. The
**blend** is the plain average of its log-odds and those of the new recipe. On the old weeks the
network alone equalled the trees and the blend was about 7% ahead of both, so the blend is expected
to come first.

### A question the data may be able to answer: is a move coming?
The order model has to know that a move comes, that it lasts, and which way it goes. The second and
third are close to coin flips. So the same recipe is also asked the first part alone: *will a price
move of any kind start in this market within 6 hours?* It is compared with the same recipe on the
original 20 inputs, and with a plain rule, "the more orders in the last hour, the more likely",
because a live match explains a lot of it.

### Trader ranking
A learned ranking is fitted on the pair part 1 → part 2 (already seen) and tested on the pair
autumn → part 1. It must beat ranking by hit rate and by the shrunken edge. Measure: average 6-hour
edge of the top tenth in the later period, minus the rest, with a bootstrap range over wallets.

### Move detector
The same planted-jump test as decision 0006, on markets of the new window: the current detector, the
simple rule, and at most one new variant tuned on the old tuning markets. The variant replaces the
current one only if it finds clearly more planted jumps without more lasting false alarms.

### The new recipe, as locked
`src/undercurrent/trades/recipe.py`: 65 inputs, scikit-learn boosting with 400 trees of 15 leaves,
learning rate 0.04, each order weighted by 1/sqrt(orders in its market), average of three seeds. On
the two choosing periods (31 October to 8 November, 9 to 25 November) the average PR-AUC went from
0.046 with the original 20 inputs to 0.071 with the market context, and to 0.075 with the related
markets' direction and the wallet's record. XGBoost, LightGBM and random forests scored the same
within noise. One warning was already visible there: leaving out everything about the order and the
wallet costs nothing.

## Result (22 December 2026, one run)
**The new recipe counts as better.** PR-AUC, with 95% ranges from resampling markets:

| | Frozen, 4 Sep to 14 Oct | Forward, 1 to 14 Oct |
|---|---|---|
| Orders (markets) | 871,895 (17,047) | 308,682 |
| Guessing | 0.0127 | 0.0109 |
| Original recipe | 0.0390 | 0.0308 |
| **New recipe** | **0.0678** (0.059 to 0.077) | **0.0660** (0.048 to 0.085) |
| New, market inputs only | 0.0684 | 0.0656 |
| Neural network | 0.0629 | 0.0678 |
| Blend of trees and network | 0.0681 | 0.0749 |
| Lead of the new recipe over the original | +0.029 (+0.023 to +0.035) | +0.035 (+0.020 to +0.051) |

- The lead is as large in markets that were not in the training data (+75% and +123%).
- **The expected winner did not win.** The blend was ahead only in the forward test (by 0.009, range 0.002 to 0.017), so it is not adopted.
- **The order and the wallet add nothing**: the market-only version is level in both tests. An earlier note in this project said they might add a little; on clean data they do not.
- As an alarm it is still weak: 10% of alarms are right, 20% of positives are found (F1 0.14).
- **A move is coming:** PR-AUC 0.919 frozen and 0.914 forward (guessing 0.28 and 0.27; original inputs 0.76 and 0.70). At the cut-off chosen in advance: precision 84% and 81%, recall 82% and 84%. The plain "busy market" rule is worse than guessing (0.22), so that expectation was wrong too.
- **Move detector:** the variant found more planted jumps but raised lasting false alarms, so it is not adopted ([0017](0017-second-trigger-for-moves.md)).
- **Trader ranking:** the learned ranking beat both rivals, but mostly through the price level at which wallets buy. It is not shipped, and the project's older claim about lasting skill had to be cut back ([0018](0018-trader-ranking.md)).

### Second run, for the corrected 2024 clock
The training data held 2024 trades with wrong times ([0020](0020-real-block-times.md)). Same recipe,
same rules and same weeks, trained again on the corrected data (22 December 2026):

| PR-AUC | Frozen | Forward |
|---|---|---|
| Original recipe | 0.0379 | 0.0288 |
| **New recipe** | **0.0659** (0.057 to 0.074) | **0.0640** (0.047 to 0.082) |
| New, market inputs only | 0.0660 | 0.0612 |
| Neural network | 0.0626 | 0.0608 |
| Blend of trees and network | 0.0670 | 0.0675 |
| Any move coming | 0.919 | 0.913 |

All verdicts stay. The blend's small lead in the forward test is now within noise. This is a repair,
not a second look: nothing was chosen from it. The site shows this run.

### Checked afterwards (not part of the locked test)
These checks were also run again on the corrected data; no answer changed by more than 0.008.

`scripts/move_coming_check.py`, on the same frozen weeks. It explains the result; it chose nothing.

- **Does the planned end time leak?** It comes from a later snapshot and is only used when it fits the date in the market's name. Without it the order model scores 0.067 instead of 0.068, and the move forecast 0.903 instead of 0.919. The results do not rest on it.
- **And without anything from the later market list?** A reviewer pointed out that `neg_risk` (is this one of several linked outcomes?) comes from the same list. `move_coming_check.py snapshot` trains again without both inputs. PR-AUC with → without:

  | Test | Orders before a lasting move | Is any move coming? |
  |---|---|---|
  | Frozen | 0.068 → 0.067 | 0.919 → 0.902 |
  | Forward | 0.066 → 0.063 | 0.914 → 0.905 |

  The inputs help a little: only the frozen order result is within noise. But the order model without them is still far ahead of the first model (0.039 frozen, 0.031 forward). The published models keep both inputs, so read their scores as up to 0.02 too high in the worst case.
- **Is the forecast only a timetable?** No: trees that see only the planned end reach 0.61, with the price 0.70.
- **What does it foresee?** About half of all moves are a market ending. Asked about the other moves only, the same inputs reach 0.55 (guessing 0.13); about lasting moves in either direction, 0.12 (guessing 0.026).
- **Would more data help?** Hardly. Adding the six new weeks to the training data (2.8 instead of 1.8 million orders) moves PR-AUC on the weeks from 26 November from 0.075 to 0.078 (range of the gain -0.005 to +0.009). The inputs are the limit, not the number of rows.

## Consequences
- After this the window is used up. The next clean test needs newer data.
- The numbers from 26 November on stay in the docs, marked as exploratory.
