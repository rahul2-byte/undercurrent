# 0013: Live runner: catch up by default, one resume point

## Context
The warehouse ends 2026-12-12 23:59:59 UTC. The engine's state (wallet history, recent fills and
orders) is built from it, so a run started later lacks every block since then: about 57,600
blocks a day at the chain's 1.5 s pace.

## Decisions
1. **Catch-up is the default for a new run; `--quick` is the option.** A first version started at
   the head. A 7-minute trial of the real source and engine showed why that is wrong: of 6,708
   orders only 101 were scored and no detector ran, because most markets trading now have no
   history in the archive. A quick start shows an almost empty page for hours. `--quick` stays for
   looking at the plumbing, and marks its alerts **limited history** for 5 days.
2. **The price of the default is stated.** Reading the gap is slow: 5 to 10 blocks a second on
   the free public nodes, against a chain that adds 0.67. Six days of gap are about 11 to 22 hours. The
   runner prints and shows the pace it measures and the time left.
3. **Stay polite instead of fast.** The follower asks for 500 blocks at once (100 before), which
   cuts the number of requests; the client still sends one request at a time to a node and no
   further node or connection was added. Fetching and checking could be overlapped; not done.
4. **The engine is fed 5 blocks at a time,** whatever the source delivers, so that it decides at
   the same times as in the replay that was checked against the batch jobs.
5. **The engine's checkpoint is the only resume point.** The runner passes `engine.next_block` to
   the source. Its status file records where a run began, so a process killed before the first
   checkpoint starts again from the same block.
6. **Checkpoint every 15 minutes and on Ctrl-C,** never in the middle of a piece.
7. **One follower per machine** (a lock under `data/live/`) and one process per run. The lock is
   also how the API knows the engine is alive.
8. **Gaps are shown, not repaired.** A delivered batch is never rewritten. A later check that
   finds missing fills, and ranges only one node has confirmed, appear in the status file, the
   API and the page.
9. **Trade files are kept 30 days** (`--retention-days`): about 100 MB a day, 3 GB a month. They
   also feed the drift check and retraining. The engine stops under 25 GB free disk.
10. **One scored order in ten is recorded** with its features for the drift check.

## Not chosen
- *Start at the head by default*: see decision 1.
- *Holding alerts until history fills*: the site would stay empty for days.
