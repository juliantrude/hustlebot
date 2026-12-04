"""Several subscriptions feed one hustlemaster (ADR 0017): the token file, the sign-in in a hidden pty, which
subscription a session goes to, and what happens when one is signed out or removed."""

from __future__ import annotations

import os
import stat
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from conftest import FAKE_TOKEN, registered
from hustlemaster.budget import Pool
from hustlemaster.model import POINTS, Hustle, Increment
from hustlemaster.runner import Outcome
from hustlemaster.scheduler import Session, choose
from hustlemaster.service import Service
from hustlemaster.store import Store
from hustlemaster.subscriptions import (TOKEN_ENV, Secrets, Signup, Subscription, session_env, signin_error)
from hustlemaster.usage import SESSION, WEEK, Reading, Window
from test_service import commits, plan, repo, states, step, submit, until  # noqa: F401 - fixtures

BERLIN = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 12, 4, 13, 0, tzinfo=BERLIN)
FAKE_SETUP = [sys.executable, str(Path(__file__).resolve().parent / "fake_setup_token.py")]


def hustle(id, models="haiku " * 10, weight=1) -> Hustle:
    incs = [Increment(id=f"{id}{n}", title="x", model=m, instructions=[]) for n, m in enumerate(models.split())]
    return Hustle(id=id, project="p", title=id, active=True, weight=weight, increments=incs)


def sub(id, points=4, position=0, **kw) -> Subscription:
    return Subscription(id, id, points=points, position=position, **kw)


def read(pool: Pool, sub_id: str, session=10.0, week=10.0, session_resets=None, week_resets=None) -> None:
    windows = {SESSION: Window(session, session_resets), WEEK: Window(week, week_resets)}
    pool.usage(sub_id).observe(Reading(NOW, windows, "screen"))


def where(decision) -> list[tuple[str, str | None]]:
    return [(s.increment, s.subscription) for s in decision.starts]


# --- the token file and the session's environment ------------------------------------------------------------


def test_tokens_live_in_a_file_only_the_user_may_read(tmp_path):
    secrets = Secrets(tmp_path / "home" / "tokens.json")
    assert secrets.get("a") is None
    secrets.set("a", "tok-a")
    secrets.set("b", "tok-b")
    assert stat.S_IMODE(os.stat(secrets.path).st_mode) == 0o600
    secrets.delete("a")
    assert (secrets.get("a"), Secrets(secrets.path).get("b")) == (None, "tok-b")


def test_a_session_gets_its_token_and_nothing_that_would_outrank_it():
    base = {"PATH": "/bin", "ANTHROPIC_API_KEY": "key", "ANTHROPIC_AUTH_TOKEN": "bearer", TOKEN_ENV: "old"}
    assert session_env(base, "new") == {"PATH": "/bin", TOKEN_ENV: "new"}


def test_a_refused_sign_in_is_told_apart_from_other_failures():
    def ended(error, status=None, session="s"):
        return Outcome("failed", None, error, 1, {}, 0, session_id=session, api_error_status=status)

    assert signin_error(ended("session ended with an error (success): Invalid API key · Please run /login"))
    assert signin_error(ended("session ended with an error (success): x", status=401))
    assert signin_error(ended("no result (exit 1)", session=None)) is None
    assert signin_error(ended("no report block")) is None
    assert signin_error(ended("session ended with an error (success): usage limit reached", status=429)) is None


# --- which subscription a session goes to -------------------------------------------------------------------


def test_an_open_window_is_used_before_a_fresh_one_is_opened():
    pool = Pool()
    read(pool, "fresh")  # no reset: its window has not started
    read(pool, "open", session_resets=NOW + timedelta(hours=3))
    d = choose([hustle("a", "haiku")], [sub("fresh"), sub("open", position=1)], budget=pool, now=NOW)
    assert where(d) == [("a0", "open")]


def test_of_two_open_windows_the_one_that_resets_soonest_goes_first_and_the_rest_spills_over():
    pool = Pool()
    read(pool, "late", session_resets=NOW + timedelta(hours=4))
    read(pool, "soon", session_resets=NOW + timedelta(hours=1))
    d = choose([hustle("a", "sonnet " * 4)], [sub("late"), sub("soon", position=1)], budget=pool, now=NOW)
    assert where(d) == [("a0", "soon"), ("a1", "soon"), ("a2", "late"), ("a3", "late")]


def test_ties_go_to_the_week_that_resets_soonest_then_to_the_users_order():
    pool = Pool()
    for name, week in (("a", 3), ("b", 1), ("c", 1)):
        read(pool, name, week_resets=NOW + timedelta(days=week))
    subs = [sub("a", points=1), sub("b", points=1, position=1), sub("c", points=1, position=2)]
    assert where(choose([hustle("h", "haiku " * 3)], subs, budget=pool, now=NOW)) == [
        ("h0", "b"), ("h1", "c"), ("h2", "a")]


def test_a_session_must_fit_into_one_subscription():
    pool = Pool()
    d = choose([hustle("a", "opus")], [sub("x", points=2), sub("y", points=2, position=1)], budget=pool, now=NOW)
    assert d.starts == [] and d.waiting.increment == "a0"


def test_fable_goes_to_a_subscription_that_allows_it():
    pool = Pool()
    subs = [sub("plain", points=10), sub("fable", points=10, position=1, allow_fable=True)]
    assert where(choose([hustle("a", "fable")], subs, budget=pool, now=NOW)) == [("a0", "fable")]
    d = choose([hustle("a", "fable haiku")], subs[:1], budget=pool, now=NOW)
    assert where(d) == [("a1", "plain")] and d.holds["a"].detail == "no subscription allows Fable"


def test_a_held_subscription_leaves_the_work_to_the_others_and_only_all_held_stops_everything():
    pool = Pool()
    read(pool, "full", session=90, session_resets=NOW + timedelta(hours=1))
    read(pool, "room", session=10)
    subs = [sub("full"), sub("room", position=1)]
    assert where(choose([hustle("a", "haiku")], subs, budget=pool, now=NOW)) == [("a0", "room")]
    pool = Pool()  # a reading as old as the last one is ignored; start over with both full
    read(pool, "full", session=90, session_resets=NOW + timedelta(hours=1))
    read(pool, "room", session=95, session_resets=NOW + timedelta(hours=2))
    d = choose([hustle("a", "haiku")], subs, budget=pool, now=NOW)
    assert d.starts == [] and d.held.reason == "session" and d.held.until == NOW + timedelta(hours=1)


def test_points_in_use_count_on_their_own_subscription():
    pool = Pool()
    running = [Session("b", "b0", "opus", "x")]
    d = choose([hustle("a", "sonnet sonnet"), hustle("b", "opus opus")], [sub("x"), sub("y", position=1)],
               sessions=running, budget=pool, now=NOW)
    assert where(d) == [("a0", "y"), ("a1", "y")]


def test_signed_out_or_leaving_subscriptions_take_nothing_new():
    pool = Pool()
    subs = [sub("out", signed_out="token expired"), sub("leaving", position=1, removing=True)]
    assert choose([hustle("a", "haiku")], subs, budget=pool, now=NOW).starts == []


# --- signing in from the dashboard --------------------------------------------------------------------------


def test_a_sign_in_shows_the_link_types_the_code_and_hands_over_the_token(tmp_path):
    got = []
    log = tmp_path / "typed"
    env = {**os.environ, "FAKE_SETUP_LOG": str(log), "ANTHROPIC_API_KEY": "must-not-pass"}
    signup = Signup("s1", "second", command=tuple(FAKE_SETUP), env=env,
                    on_token=lambda s, token: got.append(token)).start()
    wait_for(lambda: signup.state == "link")
    assert signup.link == "https://claude.ai/oauth/authorize?Abc123state"
    with pytest.raises(ValueError):
        signup.submit("two words")
    signup.submit("code123#Abc123state")
    signup.wait(15)
    assert signup.state == "done" and got == ["sk-ant-oat01-" + "k" * 60]
    assert log.read_text().splitlines() == ["code123#Abc123state", "true", "None"]  # no browser, no API key
    assert "sk-ant" not in str(signup.view())


@pytest.mark.parametrize("mode, error", [("nolink", "no login link"), ("refuse", "not accepted")])
def test_a_failed_sign_in_says_why(mode, error):
    signup = Signup("s1", "x", command=tuple(FAKE_SETUP), env={**os.environ, "FAKE_SETUP_MODE": mode}).start()
    if mode == "refuse":
        wait_for(lambda: signup.state == "link")
        signup.submit("abc#def")
    signup.wait(70)
    assert signup.state == "failed" and error in signup.error


def wait_for(done, timeout: float = 15) -> None:
    deadline = time.monotonic() + timeout
    while not done():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)


# --- the service ---------------------------------------------------------------------------------------------


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "hustles.db")


@pytest.fixture
def service(fake_claude, tmp_path, store):
    svc = Service(store, tmp_path / "home", env={**fake_claude.env(), "ANTHROPIC_API_KEY": "never"},
                  plugin_dir=tmp_path)
    yield svc
    svc.stop()


def test_nothing_starts_without_a_subscription(service, fake_claude, store, repo):
    submit(store, repo, "C")
    assert service.step().starts == [] and fake_claude.calls() == []


def test_a_signed_in_subscription_is_registered_and_its_sessions_run_on_its_token(service, fake_claude, store,
                                                                                    repo, tmp_path):
    signup = service.start_signup("second")
    wait_for(lambda: signup.state == "link")
    service.submit_code(signup.id, "code#state")
    signup.wait(15)
    [sub] = store.subscriptions()
    assert (sub.name, sub.points, sub.session_threshold, sub.allow_fable) == ("second", 20, 85, False)
    token = service.secrets.get(sub.id)
    assert token.startswith("sk-ant-oat01-") and token not in (tmp_path / "hustles.db").read_bytes().decode(
        errors="replace")
    hid = submit(store, repo, "C")
    fake_claude.script([step(), step()])
    until(service, lambda: store.hustle(hid).status() == "done")
    assert all(c["auth"] == {"CLAUDE_CODE_OAUTH_TOKEN": token, "ANTHROPIC_API_KEY": None,
                             "ANTHROPIC_AUTH_TOKEN": None} for c in fake_claude.calls())


def test_a_refused_token_signs_its_subscription_out_and_the_increment_goes_on_elsewhere(service, fake_claude,
                                                                                          store, repo):
    first = service.add_subscription("first", "tok-first")
    service.add_subscription("second", "tok-second")
    hid = submit(store, repo, "C")
    refused = {"result": {"type": "result", "subtype": "success", "is_error": True, "session_id": "x",
                          "result": "Invalid API key · Please run /login", "api_error_status": 401}, "exit": 1}
    fake_claude.script([refused, step(), step()])
    until(service, lambda: store.hustle(hid).status() == "done")
    assert store.subscription(first.id).signed_out
    assert states(store, hid)["C"] == ("done", 0)  # the refusal cost no attempt
    tokens = [c["auth"]["CLAUDE_CODE_OAUTH_TOKEN"] for c in fake_claude.calls()]
    assert tokens == ["tok-first", "tok-second", "tok-second"]
    assert "sign-in failed" in fake_claude.calls()[1]["argv"][1]


def test_signing_in_again_brings_a_subscription_back(service, store):
    sub = service.add_subscription("first", "old")
    store.update_subscription(sub.id, signed_out="token expired")
    signup = service.start_signup(subscription=sub.id)
    wait_for(lambda: signup.state == "link")
    service.submit_code(signup.id, "code#state")
    signup.wait(15)
    assert store.subscription(sub.id).signed_out is None and service.secrets.get(sub.id) != "old"
    assert len(store.subscriptions()) == 1


def test_a_removed_subscription_waits_for_its_sessions_then_goes_with_its_token(service, fake_claude, store, repo):
    sub = service.add_subscription("only", "tok")
    hid = submit(store, repo, "SLOW")
    fake_claude.script([step(), step()])
    service.step()
    service.remove_subscription(sub.id)
    assert store.subscription(sub.id).removing and service.secrets.get(sub.id) == "tok"
    deadline = time.monotonic() + 30
    while service.jobs and time.monotonic() < deadline:
        service.step()
        service.drain()
        time.sleep(0.05)
    service.step()
    assert store.subscriptions() == [] and service.secrets.get(sub.id) is None
    assert states(store, hid)["SLOW"] == ("done", 0) and states(store, hid)["accept"] == ("open", 0)
