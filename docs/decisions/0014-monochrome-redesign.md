# 0014: A black and white site that leads with what was found

> Replaced by [0015](0015-paper-water-and-a-boat.md) on 2026-12-22. Kept for the reasoning.

## Context
A first-time visitor could not tell what the site was about. The overview opened with counts and
tables, pages defined metrics instead of stating results, the same thing had several names, terms
were explained only on mouse hover, and colour carried meaning that nothing on the page explained.

## Decisions
1. **Findings first.** The overview shows one real market as the detectors see it, then five
   questions, each with its answer, one chart, a verdict and "the catch". Negative results get the
   same space as positive ones.
2. **Claims are tied to the data.** Titles such as "Unusual orders do not predict price moves" come
   from `web/src/components/eval/findings.tsx`, which reads the evaluation files. If a rerun no
   longer supports a claim, the title and text fall back to neutral ones; if a file is missing the
   page says so and shows no verdict.
3. **Black, white and grey only; fill carries meaning.** Solid is our method, hollow the simple
   alternative, grey a variant of ours, hatched a look-alike or wash-like volume. This reads the
   same in print, in both themes and for colour-blind readers. Red is kept for errors.
4. **Two themes from one set of variables.** The first visit follows the system setting; the switch
   in the header is remembered. The time-series library draws on a canvas and cannot read CSS, so
   `theme.ts` hands it the same values and charts are redrawn on a switch.
5. **Plain names.** Price moves, Unusual orders, Traders, Wash-like volume. The "information" move
   kind is shown as "lasting", because the detector measures persistence, not cause. API names and
   routes did not change.
6. **Terms open on click, touch or keyboard** (browser popover), and the same texts make up the
   glossary on the Guide page.
7. **Detail is folded, not removed.** Full result tables, limits and raw trades sit behind
   disclosures.
8. **Traders are ranked by edge, with at least 30 orders, by default.** The old default was the
   unusual score, which does not predict anything in our own test.
9. **No new dependencies.** Charts with intervals are small hand-written SVG components.

## How it was reviewed
Eight models criticised the old site before the redesign: Gemini, GPT-6 Luna, Mistral Large 4,
Mistral 5 Flash, Mistral 5 Nano, GLM 5.3, GLM 5.3 Flash and DeepSeek V4.1 Flash.
Gemini Helium reviewed the final diff.

## Not chosen
- *A serif face on a warm background* (suggested by several): the brief was black and white, and
  one family keeps tables and text in the same voice.
- *One accent colour*: three things would compete for it (kind, rank, significance).
- *"Trading usually comes before the news" as a headline*: the data does not support it.
