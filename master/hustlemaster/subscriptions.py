"""Several subscriptions feed one hustlemaster (ADR 0017).

A subscription is a long-lived OAuth token (`claude setup-token`) with its own points, thresholds and Fable switch.
The runner hands a session its subscription's token as `CLAUDE_CODE_OAUTH_TOKEN`; everything else of Claude Code's
configuration stays shared. The tokens live in a secrets file of their own (mode 0600), never in the database, and
reach nothing but the sessions' environment and the hidden `/usage` reading.

A token is created in the dashboard: `Signup` runs `claude setup-token` in a hidden pty with the browser suppressed,
offers the login link it shows, types the code the user pastes back, and reads the token off the screen.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

TOKEN_ENV = "CLAUDE_CODE_OAUTH_TOKEN"
# these outrank the OAuth token in Claude Code's authentication order; a session must never fall back on them
OUTRANKING = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
TOKEN_LIFETIME = 365 * 24 * 3600
EXPIRY_WARNING = 10 * 24 * 3600

_SIGNIN = re.compile(r"oauth token (has )?(expired|been revoked|is invalid)|authentication[_ ]error|"
                     r"invalid (bearer token|api key|x-api-key|authentication)|please run /login|not logged in|"
                     r"token (has )?expired", re.IGNORECASE)


@dataclass
class Subscription:
    id: str
    name: str
    points: int = 20
    session_threshold: int = 85  # percent of the 5h window above which nothing new starts (ADR 0008)
    week_target: int = 95  # percent of the week at which nothing new starts until its reset
    allow_fable: bool = False
    position: int = 0
    created: float = 0.0
    token_at: float | None = None  # when its token was made; it lasts a year
    signed_out: str | None = None  # why its token was refused; it is out of the pool until a new one is set
    removing: bool = False  # nothing new starts; it goes once its sessions have finished

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex[:8]

    @property
    def usable(self) -> bool:
        return self.signed_out is None and not self.removing

    def expires(self) -> float | None:
        return self.token_at + TOKEN_LIFETIME if self.token_at else None


def session_env(base: dict[str, str], token: str) -> dict[str, str]:
    """`base` with the subscription's token and without what would outrank it."""
    env = {k: v for k, v in base.items() if k not in OUTRANKING and k != TOKEN_ENV}
    env[TOKEN_ENV] = token
    return env


def signin_error(outcome) -> str | None:
    """Why a finished session's subscription refused it, if it was its sign-in; None otherwise."""
    if outcome.api_error_status == 401:
        return outcome.error or "the token was refused (401)"
    text = outcome.error or ""
    if outcome.session_id is None or "ended with an error" in text:
        if m := _SIGNIN.search(text):
            return text[max(m.start() - 40, 0):m.end() + 80].strip()
    return None


class Secrets:
    """The subscriptions' tokens, by subscription id, in one JSON file only the user may read."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()

    def _read(self) -> dict[str, str]:
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def get(self, sub_id: str) -> str | None:
        with self._lock:
            return self._read().get(sub_id)

    def set(self, sub_id: str, token: str) -> None:
        with self._lock:
            data = self._read()
            data[sub_id] = token
            self._write(data)

    def delete(self, sub_id: str) -> None:
        with self._lock:
            data = self._read()
            if data.pop(sub_id, None) is not None:
                self._write(data)

    def _write(self, data: dict) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.path)


LINK = re.compile(r"https://\S+/oauth/authorize\?\S+")
TOKEN = re.compile(r"sk-ant-oat\d\d-[A-Za-z0-9_-]{20,}")
SIGNUP_COLS, SIGNUP_ROWS = 400, 60
LINK_TIMEOUT = 60.0
CODE_TIMEOUT = 20 * 60.0
TOKEN_TIMEOUT = 60.0


class Signup:
    """One `claude setup-token` run in a hidden pty, from the dashboard (ADR 0017).

    States: `starting`, `link` (the link is shown, the code awaited), `checking` (the code was typed), `done`,
    `failed`, `cancelled`. `on_token` gets the token once; it is kept nowhere else here."""

    def __init__(self, sid: str, name: str, *, command: tuple[str, ...] = ("claude", "setup-token"),
                 env: dict[str, str] | None = None, on_token=None, subscription: str | None = None) -> None:
        self.id = sid
        self.name = name
        self.subscription = subscription  # set when it signs an existing subscription in again
        self.command = command
        self.env = env
        self.on_token = on_token
        self.state = "starting"
        self.link: str | None = None
        self.error: str | None = None
        self.started = time.time()
        self._code: str | None = None
        self._wake = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"signup-{sid}")

    def start(self) -> Signup:
        self._thread.start()
        return self

    def submit(self, code: str) -> None:
        code = (code or "").strip()
        if self.state != "link":
            raise ValueError(f"this sign-in is {self.state}, it does not wait for a code")
        if not code or any(c.isspace() for c in code):
            raise ValueError("paste the code exactly as claude.ai shows it")
        self._code = code
        self._wake.set()

    def cancel(self) -> None:
        if self.state in ("starting", "link", "checking"):
            self.state = "cancelled"
            self._wake.set()

    def wait(self, timeout: float | None = None) -> None:
        self._thread.join(timeout)

    def view(self) -> dict:
        return {"id": self.id, "name": self.name, "state": self.state, "link": self.link, "error": self.error,
                "subscription": self.subscription}

    def _run(self) -> None:
        import pexpect
        import pyte

        env = {k: v for k, v in (self.env if self.env is not None else os.environ).items()
               if k not in OUTRANKING and k != TOKEN_ENV}
        # no browser opens on the hustle host: the user opens the link wherever they are
        env.update(TERM="xterm-256color", BROWSER="true")
        screen = pyte.Screen(SIGNUP_COLS, SIGNUP_ROWS)
        stream = pyte.ByteStream(screen)
        try:
            child = pexpect.spawn(self.command[0], list(self.command[1:]), env=env,
                                  dimensions=(SIGNUP_ROWS, SIGNUP_COLS))
        except Exception as err:  # noqa: BLE001 - a missing binary must show on the dashboard, not kill a thread
            self._fail(f"could not start {self.command[0]}: {err}")
            return

        def shown() -> str:
            return "\n".join(line.rstrip() for line in screen.display if line.strip())

        def pump(seconds: float) -> None:
            end = time.monotonic() + seconds
            while time.monotonic() < end and self.state != "cancelled":
                try:
                    stream.feed(child.read_nonblocking(65536, timeout=0.2))
                except pexpect.TIMEOUT:
                    pass
                except pexpect.EOF:
                    return

        def until(pattern: re.Pattern, timeout: float) -> re.Match | None:
            end = time.monotonic() + timeout
            while self.state != "cancelled" and time.monotonic() < end:
                if found := pattern.search(shown()):
                    return found
                if not child.isalive():
                    pump(0.3)
                    return pattern.search(shown())
                pump(0.3)
            return None

        try:
            link = until(LINK, LINK_TIMEOUT)
            if self.state == "cancelled":
                return
            if not link:
                return self._fail("claude setup-token showed no login link: " + _tail(shown()))
            pump(0.5)  # the rest of the link may follow the first paint
            self.link = LINK.search(shown()).group(0)
            self.state = "link"
            self._wake.wait(CODE_TIMEOUT)
            if self.state == "cancelled":
                return
            if self._code is None:
                return self._fail("no code arrived within 20 minutes; start again")
            self.state = "checking"
            child.send(self._code)
            pump(0.5)  # the input box takes the paste before Enter
            child.send("\r")
            found = until(TOKEN, TOKEN_TIMEOUT)
            if not found:
                return self._fail("the code was not accepted: " + _tail(shown()))
            token = found.group(0)
            try:
                if self.on_token:
                    self.on_token(self, token)
            except Exception as err:  # noqa: BLE001
                return self._fail(f"the token could not be stored: {err}")
            self.state = "done"
        finally:
            try:
                child.close(force=True)
            except Exception:  # noqa: BLE001
                pass

    def _fail(self, why: str) -> None:
        self.error = TOKEN.sub("<token>", why)
        self.state = "failed"


def _tail(text: str) -> str:
    lines = [line.strip() for line in TOKEN.sub("<token>", text).splitlines() if line.strip()]
    return " · ".join(lines[-4:])[:400] or "(empty screen)"
