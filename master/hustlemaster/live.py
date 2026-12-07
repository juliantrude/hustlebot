"""What the views read: the stored hustles, the sessions running right now, and a short memory of both.

The store knows plans and progress; which hustlebot runs since when, and what ran in the last hour, only the
running process knows. The service loop reports every start and finish here (`started`, `finished`); a clock
samples the running sessions once per tick into each hustle's history, which the load strips and the cinema lanes
draw. Nothing here is persisted: after a restart the history starts empty.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import PurePath

from .budget import Pool
from .model import POINTS
from .scheduler import Session, in_use, shares
from .store import AUTO_APPROVE, Store
from .subscriptions import EXPIRY_WARNING
from .usage import SESSION, WEEK, Usage

TICK_SECONDS = 2.0
HISTORY = 60  # ticks of history per hustle
EVENTS = 5  # ticks a started/done event stays in the state
AUTO_APPROVED = 10  # automatic approvals listed, newest first, until the user dismisses them


@dataclass(frozen=True)
class Running:
    session: Session
    started: int  # tick


class Live:
    def __init__(self, store: Store, pool: Pool | None = None) -> None:
        self.store = store
        self.pool = pool or Pool()
        self.control = None  # the service, for the dashboard's subscription actions; None without one
        self.tick = 0
        self.running: dict[tuple[str, str], Running] = {}
        self.history: dict[str, list[list[dict]]] = {}
        self.events: list[dict] = []
        self.lock = threading.Lock()
        self.push_now = None  # the service's, for the dashboard's Push button; without a service nothing pushes

    def started(self, hustle: str, increment: str, model: str, subscription: str | None = None) -> None:
        with self.lock:
            self.running[(hustle, increment)] = Running(Session(hustle, increment, model, subscription), self.tick)
            self.events.append({"tick": self.tick, "kind": "started", "hustle": hustle, "increment": increment,
                                "model": model, "subscription": subscription})

    def finished(self, hustle: str, increment: str, kind: str = "done") -> None:
        with self.lock:
            run = self.running.pop((hustle, increment), None)
            if run is not None:
                self.events.append({"tick": self.tick, "kind": kind, "hustle": hustle, "increment": increment,
                                    "model": run.session.model})

    def sessions(self) -> list[Session]:
        with self.lock:
            return [r.session for r in self.running.values()]

    def step(self) -> None:
        with self.lock:
            self.tick += 1
            columns: dict[str, list[dict]] = {}
            for r in self.running.values():
                s = r.session
                columns.setdefault(s.hustle, []).append({"model": s.model, "points": POINTS[s.model],
                                                         "increment": s.increment})
            for hustle in set(self.history) | set(columns):
                self.history[hustle] = (self.history.get(hustle, []) + [columns.get(hustle, [])])[-HISTORY:]
            self.events = [e for e in self.events if e["tick"] > self.tick - EVENTS]

    def run_forever(self) -> None:
        def loop() -> None:
            while True:
                time.sleep(TICK_SECONDS)
                self.step()

        threading.Thread(target=loop, daemon=True).start()

    def summary(self) -> dict:
        hustles = self.store.hustles()
        settings = self.store.settings()
        with self.lock:
            running = list(self.running.values())
            sessions = [r.session for r in running]
            history = {h: list(cols) for h, cols in self.history.items()}
            events = list(self.events)
            tick = self.tick
        subs = self.store.subscriptions()
        names = {s.id: s.name for s in subs}
        total = sum(s.points for s in subs if s.usable)
        share = shares(hustles, total, sessions)
        # an archived hustle is out of sight: no card, no notices; it is listed apart to look at or bring back
        archived = [h for h in hustles if h.archived]
        hustles = [h for h in hustles if not h.archived]
        titles = {h.id: h for h in hustles}
        order = sorted(hustles, key=lambda h: (not h.active, -h.weight, h.title))
        return {
            "total_points": total,
            "points_in_use": in_use(sessions),
            "model_points": POINTS,
            "tick": tick,
            "tick_seconds": TICK_SECONDS,
            "events": events,
            "subscriptions": self._subscriptions(subs, sessions),
            "signups": self.control.signup_views() if self.control is not None else [],
            "settings": {"allow_fable": settings.allow_fable, "auto_approve": settings.auto_approve,
                         "auto_approve_growth": settings.auto_approve_growth, "auto_approve_modes": list(AUTO_APPROVE)},
            "approvals": [
                {"id": str(a.id), "hustle": a.hustle, "text": "; ".join(a.reasons)}
                for a in self.store.approvals(states=("pending",)) if a.hustle in titles
            ],
            "auto_approved": self._auto_approved(titles),
            "hustles": [
                {
                    "id": h.id,
                    "project": project_name(h.project),
                    "path": h.project,
                    "title": h.title,
                    "active": h.active,
                    "weight": h.weight,
                    **_status(h, in_use(sessions, h.id), self.store.holds.get(h.id)),
                    "done": sum(i.state == "done" for i in h.increments),
                    "total": len(h.increments),
                    "blocked": sum(i.state == "blocked" for i in h.increments),
                    "share": round(share.get(h.id, 0), 1),
                    "points_in_use": in_use(sessions, h.id),
                    "sessions": [
                        {"increment": r.session.increment, "model": r.session.model,
                         "points": POINTS[r.session.model], "started": r.started,
                         "subscription": names.get(r.session.subscription)}
                        for r in running if r.session.hustle == h.id
                    ],
                    "history": history.get(h.id, []),
                    # the card reloads its preview when this changes: on a new plan version or any state change
                    "graph_version": f"{h.version}:" + "".join(i.state[0] for i in h.increments),
                    "increments": [{"id": i.id, "after": i.after, "state": i.state, "model": i.model}
                                   for i in h.increments],
                    "push": self._push(h),
                }
                for h in order
            ],
            "archived": [
                {"id": h.id, "project": project_name(h.project), "title": h.title,
                 "done": sum(i.state == "done" for i in h.increments), "total": len(h.increments)}
                for h in sorted(archived, key=lambda h: h.title)
            ],
        }

    def _push(self, hustle) -> dict | None:
        """What the card says about pushing (ADR 0016); None if the project does not push."""
        project = self.store.project(hustle.project)
        if project is None or not project.remote or project.push == "off":
            return None
        state = self.store.push_state(hustle.id)
        return {"mode": project.push, "remote": project.remote, "pending": state.pending is not None,
                "error": state.error, "last_ok": state.last_ok}

    def _auto_approved(self, hustles: dict) -> list[dict]:
        # Every automatic approval stays visible until revoked or dismissed (ADR 0015); only the one the plan is confirmed on
        # can be taken back, since a later confirmation built on it. Revoking that one makes the one before it
        # the latest again.
        found = [a for a in self.store.approvals(states=("approved",))
                 if a.automatic and not a.dismissed and a.hustle in hustles]
        return [
            {"id": str(a.id), "hustle": a.hustle, "text": "; ".join(a.reasons), "when": _when(datetime.fromtimestamp(a.created, timezone.utc)),
             "revocable": hustles[a.hustle].confirmed_version == a.version}
            for a in sorted(found, key=lambda a: -a.id)[:AUTO_APPROVED]
        ]

    def _subscriptions(self, subs, sessions) -> list[dict]:
        """One bubble per subscription (ADR 0017): its points, thresholds, usage and whether it is signed in."""
        now = datetime.now(timezone.utc)
        resets = {s.id: self._resets(self.pool.usage(s.id), now) for s in subs}
        views = []
        for s in subs:
            usage = self.pool.usage(s.id)
            expires = s.expires()
            same = [o.name for o in subs if o.id != s.id and resets[s.id] and resets[s.id] == resets[o.id]]
            state = ("removing" if s.removing else "signed_out" if s.signed_out else
                     "resting" if s.session_threshold == 0 else "ok")
            views.append({
                "id": s.id,
                "name": s.name,
                "state": state,
                "signed_out": s.signed_out,
                "points": s.points,
                "points_in_use": in_use(sessions, subscription=s.id),
                "allow_fable": s.allow_fable,
                "thresholds": {"session": s.session_threshold, "week": s.week_target},
                "usage": {SESSION: _window(usage, SESSION), WEEK: _window(usage, WEEK)},
                "usage_screen_error": usage.screen_error,
                "blocked_until": _when(b) if (b := usage.blocked_until(now)) else None,
                "expires": _when(datetime.fromtimestamp(expires, timezone.utc)) if expires else None,
                "expiring": bool(expires and expires - now.timestamp() < EXPIRY_WARNING),
                # two tokens of one account see the same windows, to the minute
                "same_account_as": same,
            })
        return views

    @staticmethod
    def _resets(usage: Usage, now: datetime) -> tuple | None:
        session, week = usage.estimate(SESSION, now), usage.estimate(WEEK, now)
        if not (session and week and session.resets and week.resets):
            return None
        return (session.resets.astimezone(timezone.utc).strftime("%Y%m%d%H%M"),
                week.resets.astimezone(timezone.utc).strftime("%Y%m%d%H%M"))


def _window(usage: Usage, name: str) -> dict:
    estimate = usage.estimate(name)
    if estimate is None:
        return {"percent": 0, "resets": "unknown", "known": False}
    return {"percent": round(estimate.percent, 1), "resets": _when(estimate.resets), "known": True}


def project_name(path: str) -> str:
    # the store keys projects by their repository path; the views show its name
    return PurePath(path).name or path


def _status(hustle, points_in_use: int, hold=None) -> dict:
    # An event overseer is not in the plan, so the plan alone would call its hustle waiting.
    status = hustle.status(held=hold is not None)
    if points_in_use and status in ("waiting", "held", "blocked", "paused"):
        return {"status": "running" if hustle.active else "stopping"}
    if status == "held":
        return {"status": status, "hold": {**hold.view(), "until": _when(hold.until)}}
    return {"status": status}


def _when(at: datetime | None) -> str:
    return at.astimezone().strftime("%a %d %b %H:%M") if at else "unknown"
