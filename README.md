<div align="center">

<img src="assets/working.svg" alt="The hustlebot sits at a screen and types; code scrolls past and the cursor blinks." width="220">

# hustlebot

**Pool your Claude subscriptions into one. hustlebot plans your goals, works them in parallel headless sessions on whichever subscription has room, and merges only verified results — across usage limits.**

Several subscriptions, one pool · dependency plans · parallel increments within a hustle · parallel hustles by weight · local or on a VM

</div>

<img src="assets/readme/overview.svg" alt="Plan with /hustle into a dependency graph, two subscriptions pool their session points and the hustlemaster shares them, hustlebots work in parallel worktrees, verified results land on main." width="100%">

<img src="assets/readme/cinema.png" alt="The cinema view: three hustles flow as beams of light out of the core into their plans; 15 points are burning, and two small gauges under the core show the two subscriptions feeding it." width="100%">

## What makes it different

### 1 · Several subscriptions, one pool
Pro too small, Max more than you need? Sign in a second Pro next to the first — or a third. The dashboard does it with one link and a pasted code. Each gets its own points, 5-hour and weekly stop; together they are one pool. A session runs on whichever has room — the window that resets soonest first — and one cut off by a limit goes on elsewhere at once.

<img src="assets/readme/subscriptions.png" alt="The control view: two subscriptions, claude1 with 12 points and claude2 with 8 and Fable allowed, each a glowing core whose stream joins the other's and fans out into three running hustles." width="100%">

### 2 · Plans, not loops
`/hustle` interviews you, then cuts the goal into **increments**: one task each, dependencies only where one needs another, and a **model per increment** picked by how hard it is. Every plan ends with an overseer that checks the Definition of Done.

<img src="assets/readme/plan.svg" alt="A plan: schema, then cart, payment and mails at once, then client, then the acceptance overseer. Haiku costs 1 point, Sonnet 2, Opus 4, Fable 8." width="100%">

### 3 · Parallel inside one hustle
Independent increments run **at the same time**, each as its own session in its own git worktree with a fresh context. Same work, same tokens — finished sooner.

<img src="assets/readme/parallel.svg" alt="The same five increments in one long session versus as hustlebots with three of them at once: the hustlebots finish much earlier." width="100%">

### 4 · Many hustles, weighted
Run several goals at once, across repositories. Each active hustle gets a share of the pool's **session points** by its weight; points one cannot use go to the others.

<img src="assets/readme/weights.svg" alt="20 points shared 10/5/5 by weights 2/1/1; web login uses only 2, so 12/2/6 are in use." width="100%">

### 5 · hustlemaster and hustlebots
The **hustlemaster** is a plain service, not an agent: it stores the plans, reads `/usage`, schedules and merges. **hustlebots** are headless Claude Code sessions: workers implement one increment, overseers reshape the plan. The budget stays with you.

<img src="assets/readme/roles.svg" alt="You submit and steer; the hustlemaster stores, schedules, reads usage and merges; it starts workers and overseers, who report back or change the plan." width="100%">

### 6 · Client and server
Your interactive Claude Code sessions are **clients**: they plan, read and change hustles over MCP, from any machine. The hustlebots are **internal sessions** on the host, each with its own token and only its own rights.

<img src="assets/readme/client-server.svg" alt="Client machine with Claude Code and browser, through a TLS proxy to the hustle host's external MCP endpoint and dashboard; internal worker and overseer sessions use the local MCP endpoint." width="100%">

### 7 · Local or on a VM
Run everything on your workstation, or put the hustlemaster on a VM and plan from your laptop. The host never connects back: you push the starting commit and fetch the results.

<img src="assets/readme/setups.svg" alt="Local: Claude Code, hustlemaster and repos on one machine. VM: the laptop pushes to the hustle host and fetches results; the host may push to an optional remote." width="100%">

## Quick start

Linux with systemd, [`uv`](https://docs.astral.sh/uv/), Claude Code and at least one Claude subscription.

```sh
git clone https://github.com/juliantrude/hustlebot
git clone https://github.com/juliantrude/graph-engine   # the graph view, beside it
cd hustlebot && uv run --project master --no-dev python -m hustlemaster.install
loginctl enable-linger "$USER"                           # keep running after logout
```

Then open the dashboard at `http://127.0.0.1:8770`, click **+ Subscription**, open the link in a private window, sign in and paste the code. Add more the same way. Run **`/hustle`** in any project and activate the hustle in the dashboard.

**Upgrading from 2.x:** sessions no longer use your stored `claude` login; sign each subscription in once in the dashboard.

**On a VM:** the same install on the VM (with `--bind`, `--mcp-bind` and `--mcp-name` behind a TLS proxy), then on your laptop:

```sh
uv run --project master --no-dev python -m hustlemaster.install \
  --client https://<host>/mcp --token <interactive-token>
```

## More

- [`master/README.md`](master/README.md) — install flags, the dashboard, scheduling, approvals, rights, security
- [`docs/adr/`](docs/adr/) — the design decisions (ADR 0008–0016 for v2, 0017 for several subscriptions)
- [`CONTEXT.md`](CONTEXT.md) — the glossary
- [`docs/v1-loop.md`](docs/v1-loop.md) — the old single-chain loop and how to migrate from it

> ⚠️ hustlebots run unattended with full tool access in their worktrees. Point the hustlemaster only at projects where you accept that.

The grilling interview behind `/hustle` is adapted from [Matt Pocock](https://github.com/mattpocock)'s grilling skill. MIT licensed.
