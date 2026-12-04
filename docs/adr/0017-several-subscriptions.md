# ADR 0017 — Several subscriptions feed one hustlemaster

Status: Accepted (2026-12-04, the code matches; deviations are recorded as built)
Date: 2026-12-04
Amends ADR 0008 (budget per subscription), ADR 0010 (points per subscription, one pool), ADR 0012 (a reading per
subscription), ADR 0013 (dashboard).

## Context

One subscription is too small for the hustles the user runs, and the next bigger plan does not pay off. Several
smaller subscriptions should feed the same hustles: hustles parallelise the work, subscriptions the sources. No
session may belong to a subscription for good. The hustlemaster already starts every increment as a fresh headless
session in its own worktree and merges itself, one fast-forward at a time (ADR 0011). So the only thing that has to
change per session is the account it runs on.

## Decision

### An account per session, chosen through the environment

- **One Linux user, one shared Claude Code configuration.** Plugins, settings, `CLAUDE.md`, trust and auto memory
  stay shared. Extra OS users and git collaboration between accounts were rejected: they would split worktrees,
  hooks and memory and gain nothing, since no session owns a worktree anyway.
- Each subscription is a **long-lived OAuth token** (`claude setup-token`, valid one year). The runner puts it into
  the child's environment as `CLAUDE_CODE_OAUTH_TOKEN` and removes `ANTHROPIC_API_KEY` and `ANTHROPIC_AUTH_TOKEN`,
  which outrank it (an `apiKeyHelper` in the settings would too; the hustlemaster warns when one is set). One
  `CLAUDE_CONFIG_DIR` per subscription was rejected: everything shared would have to be mirrored.
- **Every subscription is registered anew.** The stored `/login` is never used by a session, so every session runs on
  a token the hustlemaster knows. With no subscription registered nothing starts; sessions running at the update
  finish on the old login.

### Choosing a subscription

- **No binding.** Any session, worker or overseer, may run on any subscription; so may the next attempt of an
  increment. A session cut off by a limit or by a sign-in error is parked (no attempt counted) and resumes at once in
  the same worktree on another subscription with room; it waits only if none has room.
- **Order:** among the subscriptions that may start the session (below their 5h threshold and weekly stop, enough
  free points, the fit of ADR 0008, the model allowed), take the one whose **open 5h window resets soonest**; open a
  fresh window only when no open one has room; ties go to the week that resets soonest. With little work this drains
  one subscription before the next takes over and lets the windows start staggered; unlike a fixed order it never
  leaves a nearly expired window's rest unused.
- **Models:** an increment whose model a subscription does not allow (Fable) goes to one that allows it; it is blocked
  only if none does.

### What belongs to a subscription

| Per subscription | Global |
|---|---|
| name, token, session points, 5h threshold, weekly stop, Fable switch, usage reading, learned percent per dollar, limit block | hustle weights, shares, auto-approve, approvals |

- The machine's points are the **sum** of the subscriptions' points; there is no further machine cap. The weights
  share **one pool** (ADR 0010); there is no binding of a hustle to a subscription. A session must fit into **one**
  subscription's free points. When the neediest hustle's next increment fits on none, the free points are held
  across the whole pool, as ADR 0010 holds them for one subscription; see *As built*.
- A new subscription starts with fixed defaults (20 points, 85 %, 95 %, Fable off).
- **No pause switch:** a 5h threshold of 0 does the same; the dashboard shows such a subscription as resting.

### Reading the usage

- Per subscription, as ADR 0012: the `/usage` screen read with the subscription's token, the `rate_limit_event` of
  each session (it comes from the session's own account), the own accounting in dollars, and the safety net. The
  percent per dollar is learned per subscription, since it differs between plans.
- With a token the screen does not show per-model limits ("Other limits and usage credits aren't shown for this
  sign-in"); the stream and the safety net cover them.

### Adding, keeping and removing a subscription

- **In the dashboard**, locally and on a VM alike: the hustlemaster runs `claude setup-token` in a hidden pty with
  `BROWSER=true` (no browser opens on the host), shows the login link, and the user opens it in any browser. The
  dashboard advises a private window, since the browser otherwise confirms for the account it is signed in with.
  claude.ai then shows a code (`<code>#<state>`), which the user pastes into the dashboard; the hustlemaster types
  it, reads the token off the screen and stores it. The token is never shown. The user names the subscription.
- `claude auth status` does not name a token's account, so nothing is shown or checked about it. Two subscriptions
  whose windows reset at the same minutes get a cautious hint: probably the same account.
- **Tokens** live in a separate secrets file of the hustlemaster, mode 0600, not in the database. They never leave the
  hustle host and never reach MCP, the planning machines or the dashboard.
- **Signed out:** a sign-in error marks the subscription signed out and takes it out of the pool until a new token
  is set; the dashboard warns ten days before a token's year is up.
- **Removing:** its running sessions finish, nothing new starts there, then the token is deleted. The dashboard says
  it can also be revoked at claude.ai (settings → Claude Code).

### Dashboard

- Left: one bubble per subscription, each with its energy core, its two rings with sliders, its points and its Fable
  switch. Without any subscription the left side shows only "add a subscription"; the hustles stay on the right.
- Every hustlebot shows the subscription it runs on. The cinema view shows all subscriptions compactly.

## As built (2026-12-04)

- `subscriptions.py`: the `Subscription` record, `Secrets` (the token file, written atomically with mode 0600),
  `session_env` (sets the token, drops what outranks it), `signin_error` (a 401, or a session error naming an
  expired, revoked or invalid token or `/login`) and `Signup` (the hidden `setup-token`: states `starting`, `link`,
  `checking`, `done`, `failed`, `cancelled`; a code must be one word; the token is read off a 400-column screen and
  handed to a callback, kept nowhere else). The service registers a new subscription only once its token is in the
  file.
- The store keeps subscriptions in a table without the token. `total_points`, `largest_points` and `allow_fable` are
  no longer stored settings but derived from the subscriptions not on their way out: the pool's sum, the largest
  single subscription (what a plan's increment may cost at most, and what picks the overseer's model) and whether
  any allows Fable. Without any subscription the 2.x defaults stand, so a plan can be submitted before the first
  sign-in. The `/api/settings` route takes only auto-approve now; subscriptions have their own routes.
- `budget.Pool` holds a `Budget` per subscription over its own `Usage`; the cost history per model and the parked
  increments are shared. `scheduler.choose` takes the subscriptions and the pool (or, for the simulation and the
  older tests, a number of points as one pool). Points held for a waiting increment are held across the pool:
  holding them on one subscription would let other hustles fill the rest and the big increment could still never
  start.
- A run's directory keeps the subscription it ran on, so a session adopted after a restart counts there; a session
  started before 3.0.0 counts on none.
- The dashboard draws an orb per subscription; their feeders, as thick as their points, meet in a junction from
  which the beams flow to the hustles. The cinema view keeps one core for the pool with a small gauge per
  subscription; with one subscription the core's rings are that subscription's, as before.

## Consequences

- Released as **3.0.0**: an existing installation starts nothing until a subscription is registered. The release notes
  say how.
- The scheduler's question changes from "are points free?" to "on which subscription is there room?"; budget,
  usage reader and cost history become per-subscription objects.
- Verified on 2026-12-04 with Claude Code 2.1.336 and two Team seats (`master/prototypes/token_probe.py`,
  `master/prototypes/setup_token_pty.py`): the screen with the stored login and with the token showed different
  windows (5 % resetting 17:00 vs 0 % resetting 18:10); a Haiku session with the token (`apiKeySource: none`)
  streamed exactly the token's windows; the login link read off the hidden screen worked as shown, the pasted code
  produced a token, and that token read the second account's usage.
- Whether several seats or subscriptions may be combined this way is for the user to check against their plan's terms.
