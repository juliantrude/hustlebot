# ADR 0008 — The hustlemaster owns scheduling and the budget

Status: Accepted (2026-11-07, the code matches; deviations are recorded as built). Revised 2026-11-29: the weekly
target line is replaced by a weekly stop (see *Revision*).
Date: 2026-11-06

## Context

Today one project runs one chain, and each chain arms its own one-shot timer and checks
the budget itself between increments (ADR 0003). With several hustles running at once,
possibly several per project, self-arming cannot work: each would see the same
subscription and decide alone, nobody would weigh one against another, and the budget
guard would race. The headless `/usage` report is also unreliable inside a session (see
`scripts/hustle-session.sh`, section 6b), so the in-skill budget check never saw the
limit reliably.

## Decision

- A single background service per machine, the **hustlemaster**, owns every timer and the
  Claude Code resources. It is a normal program, not an agent (ADR 0013).
- The hustlemaster polls the subscription usage on its own schedule (ADR 0012). Sessions
  never check usage, and increments never start themselves. No session starts another
  session; that includes the overseer (ADR 0015).
- When an increment finishes, the hustlemaster learns it from the child process ending
  (ADR 0011) and decides what starts next, by readiness, free session points and weight
  (ADR 0010).
- **Thresholds are set by the user** in the control view, as two curved sliders on the
  energy core's rings (ADR 0013):
  - inner ring, 5h window: the hustlemaster starts nothing new above this usage
    (default 85 %);
  - outer ring, week: the weekly target (default 95 %). At or above it the hustlemaster
    starts nothing new until the week resets. *(Until 2026-11-29 this was the end of a
    linear target line; see Revision.)*
  Before a start it also estimates, from its own accounting (ADR 0012), whether the
  session fits the remaining window. A session that still runs into the limit is parked
  and resumed in the same worktree in the next window.
- Deactivating a hustle stops new sessions; running ones finish cleanly.
- No notifications for now: the hustlemaster is expected to run on a VM. Phone
  notifications come once a general channel between the user and the agents exists.

### As built (2026-11-07, `master/hustlemaster/budget.py`)

- `Budget.check(model, settings, running)` asks, in order: the safety net (a limit turned a
  session away), the 5h threshold (at or above it, like the old loop's `≥ 85 %`), the weekly
  stop (originally the target line, see Revision), and the fit. A refusal names when it
  should lift: the 5h reset, the weekly reset, or the reset the limit named.
- **The fit** is in dollars, the unit of ADR 0012: the mean `total_cost_usd` of the model's
  last ten finished sessions (else the mean per point of all models × its points), plus the
  same for every running session, times the learned percent per dollar of each window. The
  session waits if that would carry either window past 100 %. With no learned rate or no
  finished session there is nothing to estimate from and it may start; the safety net
  catches a miss. A per-model weekly window shown at 100 % holds back that model only.
- **Parking:** a session cut off by a limit does **not** count as an attempt (ADR 0015's
  two resumes are for the increment's own failures). Its worktree stays, the block holds
  every start until the next window, and the increment's next session gets a note to
  continue from what is in the worktree. Its cost is accounted for the usage but kept out
  of the cost history: a cut-off session says nothing about what a whole one costs.
- Cost history and parked increments live in memory. After a restart the orphan scan
  (ADR 0011) finds the worktree and resumes it; only the note is lost.

### Revision (2026-11-29): a weekly stop instead of a target line

**What went wrong.** The line ran from 0 at the start of the week to the target at the
reset, and nothing started while the usage was above it. After the reset of Sat 28 Nov
22:00, two overnight sessions used 9 % of the week. The line stood at 7.8 %, so ready
work waited about seven hours with the 5h window at 6 % and no session points in use.
The hustle only said `waiting`, which reads like "no free points" (issue #1).

**Why the line was wrong.** Hustles are to be done as soon as possible within the
subscription. Spending the week early does the same work sooner; it does not waste
anything. The line throttled early in the week and protected against nothing: the real
limits are the 5h window and the weekly 100 %, and the 5h stop and the fit already guard
both.

**Decision.**

- The week check is a stop like the 5h one: at or above `week_target` nothing new starts
  until the weekly reset. Below it the week holds nothing back. The setting keeps its
  name and its knob on the outer ring.
- Rejected: a projection (hold when the current pace would pass the target at the reset).
  Early in the week the pace is noisy, and the case of the issue (9 % after 15 h) projects
  to about 100 % — it would have held back the same work. The fit check already refuses a
  session that would carry the week past 100 %.
- **A hold is visible.** The scheduler records, per hustle, the budget refusal that kept
  its ready work back (`Decision.holds`). Such a hustle's status is `held`, not `waiting`,
  and carries `hold: {reason, until, detail}` in `/api/state` (shown on its card) and in
  the MCP answers of `list_hustles` and `read_hustle`. `waiting` now only means waiting
  for free points or for dependencies. The holds live in memory; each pass sets them anew.
- `/api/state` no longer carries `usage.week.line`; the dashboard and the cinema drop the
  white tick that showed it.

## Consequences

- Supersedes the self-arming timer and the in-skill budget guard of ADR 0003 for the new
  loop. The "done only after verification" bar stays.
- The executor skill no longer picks its increment, checks the budget or arms the next
  run. The hustlemaster hands it exactly one increment and its context (ADR 0011).
- `hustle-scheduler.sh` and the per-project systemd timers go away once the hustlemaster
  runs.
- Charter mode stays out of scope. When it comes, it reads a `VISION.md` in the repo, and
  overseer increments write the new increments (ADR 0015).
