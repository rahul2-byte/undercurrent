# 0022: One of everything

Date: 2026-12-22. Status: accepted.

## Problem

Three weeks of research had left the repository with every experiment it ever ran: rejected models, tools used once, a language-model layer that never ran on real data, two news clients, and one API route per result file. Hard to read, hard to explain.

## Decision

The main branch keeps what the site shows or a headline number needs, once. The version with everything is the git tag `full-research`.

Removed:
- experiments that were turned down: the second move trigger (0017), the learned trader ranking (0018), a sequence network over the trade tape (0016)
- the language-model explanations and the hand-label sheets, never filled in
- the drift check, the retraining job, and the tools that compared the live engine with the batch jobs and the chain with the dataset. Their findings stay in the docs; the tests keep comparing live with batch on small data
- the first news client (a search API); the raw-file title index covers every move
- the "All alerts" page: the board shows what the engine predicts, and each market page shows its moves and unusual orders

Merged: 17 evaluation routes into one, the news and evidence commands into `explain`, both trader-score commands into `score-wallets`, the live docs into one file, the site's type files and fetch hooks into one each.

## Check

The answers of 108 API requests on the full data were compared before and after: only the removed parts differ. A three-hour replay with the old and the new code wrote the same alerts and posts.

## Cost

Repeating a turned-down experiment means checking out the tag. The live run no longer stores one order in ten, so a future drift check would have to start by storing them again.
