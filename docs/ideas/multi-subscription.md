# Multi-subscription support — decisions so far (grilling, 2026-12-04)

Status: grilling done; the decisions are in ADR 0017 (proposed). This file keeps the trail.

## Settled

1. **One Linux user, account per session.** No extra OS users, no git collaboration between
   accounts. Each session gets its subscription's long-lived OAuth token (`claude setup-token`)
   as `CLAUDE_CODE_OAUTH_TOKEN` in the child's environment. One shared `CLAUDE_CONFIG_DIR`
   (plugins, settings, CLAUDE.md, trust, auto memory stay shared). `ANTHROPIC_API_KEY`,
   `ANTHROPIC_AUTH_TOKEN` and `apiKeyHelper` are removed from the child's environment (they
   outrank the token). Fallback only if the prototype fails: one config dir per subscription.
2. **No binding.** A session cut off by a limit (or an auth error) resumes at once in the same
   worktree on any subscription with room; it waits only if none has room.
3. **Choosing a subscription:** prefer an already open 5h window, the one that resets soonest;
   open a fresh window only when no open one has room. Tie-break: the week that resets soonest.
   More parallel work than one subscription holds spills onto the next.
4. **Per subscription:** session points, 5h threshold, weekly stop, Fable switch, usage reading,
   learned percent per dollar. **Global:** hustle weights, auto-approve, approvals.
5. **Machine total = sum** of the subscriptions' points, no extra machine cap.
6. **One shared pool** for the weights; no hustle-to-subscription binding.
7. **Model routing:** an increment needing Fable goes to a subscription that allows Fable;
   blocked only if none does.
8. **Usage reading:** primary source is the stream's `rate_limit_event` per session; the screen
   is read per token only if the prototype shows it reports the token's account.
9. **Adding a subscription in the dashboard:** the hustlemaster runs `claude setup-token` in a
   pty, shows the login link, the user logs in in any browser and pastes the code back; the
   token is captured and stored, never shown. Must work locally and on a VM. Hint in the UI:
   use a private window / switch account in the browser for a second account. Free validation
   via auth status, show the account, warn on duplicates.
10. **Token storage:** a separate secrets file, mode 0600, not in the database; never leaves the
    hustle host, never reaches MCP or planning machines.
11. **Everything is registered anew** — the existing `~/.claude` login is never used by
    sessions. Every session always runs on a known token.
12. **Expired/revoked token:** subscription shown as signed out, leaves the pool; a session
    failing on it costs no attempt and resumes elsewhere. Warning 10 days before expiry.
13. **No pause switch** — a 5h threshold of 0 does the same; the dashboard shows it as resting.
14. **Dashboard:** one bubble per subscription on the left (own energy core, rings, sliders,
    points, Fable switch); each hustlebot shows its subscription; cinema view shows all
    compactly. Penpot optional.
15. **Defaults:** each new subscription starts with fixed defaults.
16. **No subscription registered:** nothing starts; hustles still shown on the right, the
    "add a subscription" hint only on the left where the bubbles go. Sessions running at the
    update finish on the old login.
17. **Removing:** running sessions finish, no new starts, token deleted; UI says to revoke it
    in the Claude account settings too.
19. **Version 3.0.0**, with a short migration note.
20. **Order:** prototype first, then ADR 0017, then build. The prototype runs on the dev
    machine, not on the hustle host (its subscription has no usage left).

## Prototype results (2026-12-04, `master/prototypes/token_probe.py`, Claude Code 2.1.336)

- **The token runs on its own account.** Screen with the stored login: 5h 5 %, resets 17:00; week 1 %,
  resets Dec 8 13:00. Screen with the token: 0 %, resets 18:10; 0 %, resets Dec 7 07:00. The Haiku session
  with the token (`apiKeySource: none`) streamed a `rate_limit_event` with exactly the token's windows
  (resetsAt 18:10 and Dec 7 07:00, utilization 0). Its $0.003 did not move a whole percent.
- **The `/usage` screen works per token** (question 18 is settled: keep the screen per subscription). With a
  token it adds "Other limits and usage credits aren't shown for this sign-in", so per-model weekly windows are
  not visible; the stream and the safety net cover them.
- **`claude auth status` does not name the token's account** (only `authMethod: oauth_token`). The dashboard
  cannot show the account or detect duplicates from it; the user names each subscription. Two tokens of one
  account would show identical reset times, a possible duplicate hint.
- **Both accounts are Claude Team seats** of the organisation trude.net (overage disabled at org level).
- **setup-token flow (by hand):** opens the default browser, shows a link; the link works in another (private)
  window; after confirming, claude.ai shows a code that is pasted back into the terminal, which prints the
  token. Not yet tested: driving it in a pty from the dashboard (suppress the browser locally, e.g. `BROWSER`).

## Settled after the prototype

- 21: the user names each subscription; identical reset times give a duplicate hint.
- 22: the pty flow works (`setup_token_pty.py`): BROWSER=true, link read off the screen, code `<code>#<state>`.
- 23: the user checks the Team plan's terms themselves.

## Notes

- Terms of use: the accounts are Team seats, so the commercial terms of the Team plan apply (not checked yet).
  The consumer terms and usage policy checked earlier forbid nothing explicit; the user decides.
