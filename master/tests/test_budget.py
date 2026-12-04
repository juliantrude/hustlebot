"""The start gate (ADR 0008): the 5h stop, the weekly target line, the fit of one more session, and parking an
increment the limit cut off until the next window."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from hustlemaster import budget
from hustlemaster.budget import PARKED_NOTE, Budget, Verdict
from hustlemaster.runner import Outcome
from hustlemaster.subscriptions import Subscription


def Settings(**kw):
    return Subscription("s", "s", **kw)
from hustlemaster.usage import RESET_GRACE, SESSION, WEEK, Reading, Usage, Window

BERLIN = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 11, 7, 4, 30, tzinfo=BERLIN)
SESSION_RESETS = datetime(2026, 11, 7, 6, 30, tzinfo=BERLIN)
WEEK_RESETS = datetime(2026, 11, 10, 22, 0, tzinfo=BERLIN)  # the week started Nov 3, 22:00
WEEK_START = WEEK_RESETS - timedelta(days=7)
DEFAULTS = Settings()  # threshold 85 %, week target 95 %


def outcome(cost=0.0, error=None, api_error_status=None, rate_limit=None, session_id="s"):
    return Outcome("failed" if error else "done", None, error, 1 if error else 0, {}, 0, session_id=session_id,
                   api_error_status=api_error_status, cost_usd=cost, rate_limit=rate_limit)


def gate(session, week, at=NOW, rates=None, extra=None) -> Budget:
    windows = {SESSION: Window(session, SESSION_RESETS), WEEK: Window(week, WEEK_RESETS), **(extra or {})}
    return Budget(Usage(reading=Reading(at, windows, "screen"), rates=dict(rates or {})))


# --- the checks ------------------------------------------------------------------------------------------------


def test_room_in_both_windows_starts():
    v = gate(50, 30).check("opus", DEFAULTS, now=NOW)
    assert (v.ok, v.reason) == (True, "ok")


def test_the_5h_threshold_stops_new_starts_until_the_window_resets():
    v = gate(85, 30).check("haiku", DEFAULTS, now=NOW)
    assert (v.ok, v.reason, v.until) == (False, "session", SESSION_RESETS)
    assert gate(84, 30).check("haiku", DEFAULTS, now=NOW).ok
    assert gate(84, 30).check("haiku", Settings(session_threshold=80), now=NOW).reason == "session"


def test_the_5h_estimate_counts_what_finished_since_the_reading():
    b = gate(80, 30, rates={SESSION: 2.0})
    b.usage.record(outcome(cost=2.5), NOW + timedelta(minutes=1))  # 80 + 2 × 2.5 = 85
    assert b.check("haiku", DEFAULTS, now=NOW + timedelta(minutes=2)).reason == "session"


def test_after_the_5h_reset_starts_resume_from_zero():
    b = gate(95, 30)
    assert b.check("haiku", DEFAULTS, now=SESSION_RESETS - timedelta(minutes=1)).reason == "session"
    assert b.check("haiku", DEFAULTS, now=SESSION_RESETS + timedelta(minutes=1)).ok


def test_at_the_weekly_target_nothing_starts_until_the_week_resets():
    v = gate(10, 95).check("haiku", DEFAULTS, now=NOW)
    assert (v.ok, v.reason, v.until) == (False, "week", WEEK_RESETS)
    assert gate(10, 94).check("haiku", DEFAULTS, now=NOW).ok
    assert gate(10, 60).check("haiku", Settings(week_target=60), now=NOW).reason == "week"


def test_early_in_the_week_usage_ahead_of_a_straight_line_does_not_hold_back():
    # issue #1: 9 % used 15 h after the reset, far ahead of a straight line at about 0.9 %, with plenty of room
    at = WEEK_START + timedelta(hours=15)
    v = gate(6, 9, at=at).check("opus", Settings(week_target=100), now=at)
    assert (v.ok, v.reason) == (True, "ok")
    # and late in the week nothing is held back for being below such a line either
    late = WEEK_RESETS - timedelta(hours=1)
    assert gate(6, 99, at=late).check("haiku", Settings(week_target=100), now=late).ok


def test_a_hold_shows_its_reason_and_until():
    v = Verdict(False, "week", WEEK_RESETS, "week at 95 %, target 95 %")
    assert v.view() == {"reason": "week", "until": WEEK_RESETS.isoformat(), "detail": "week at 95 %, target 95 %"}
    assert Verdict(False, "fit").view()["until"] is None


def test_a_usage_limit_blocks_before_anything_else():
    b = gate(10, 10)
    b.usage.record(outcome(error="usage limit reached · resets 6:30am (Europe/Berlin)"), NOW)
    v = b.check("haiku", DEFAULTS, now=NOW)
    assert (v.ok, v.reason, v.until) == (False, "limit", SESSION_RESETS + RESET_GRACE)


def test_without_any_reading_only_the_safety_net_holds_back():
    b = Budget()
    assert b.check("opus", DEFAULTS, now=NOW).ok
    b.usage.record(outcome(error="429", api_error_status=429), NOW)
    assert b.check("opus", DEFAULTS, now=NOW).reason == "limit"


# --- the fit ---------------------------------------------------------------------------------------------------


def test_expected_cost_is_the_models_recent_mean_else_scaled_by_points_else_unknown():
    b = Budget()
    assert b.expected_cost("opus") is None
    for cost in (0.2, 0.4):
        b.finished("h", "a", "haiku", outcome(cost=cost), NOW)
    assert b.expected_cost("haiku") == pytest.approx(0.3)
    assert b.expected_cost("opus") == pytest.approx(1.2)  # 0.3 per point × 4 points
    b.finished("h", "b", "opus", outcome(cost=2.0), NOW)
    assert b.expected_cost("opus") == pytest.approx(2.0)
    for _ in range(budget.HISTORY):
        b.finished("h", "c", "haiku", outcome(cost=1.0), NOW)
    assert b.expected_cost("haiku") == pytest.approx(1.0)  # only the recent sessions count


def test_a_session_that_would_cross_the_limit_waits_for_the_reset():
    b = gate(70, 30, rates={SESSION: 5.0, WEEK: 0.5})
    b.finished("h", "a", "opus", outcome(cost=4.0), NOW - timedelta(hours=1))  # before the reading: history only
    v = b.check("opus", DEFAULTS, now=NOW)  # 70 + 4 × 5 = 90: fits
    assert v.ok
    v = b.check("opus", DEFAULTS, running=["opus", "opus"], now=NOW)  # 70 + 12 × 5 = 130
    assert (v.ok, v.reason, v.until) == (False, "fit", SESSION_RESETS)
    assert "130" in v.detail


def test_the_fit_also_applies_to_the_week():
    b = gate(10, 20, rates={SESSION: 0.1, WEEK: 10.0})
    b.finished("h", "a", "opus", outcome(cost=9.0), NOW - timedelta(hours=1))
    v = b.check("opus", Settings(week_target=100), now=NOW)  # week 20 + 90 = 110
    assert (v.ok, v.reason, v.until) == (False, "fit", WEEK_RESETS)


def test_without_a_learned_rate_or_cost_history_a_session_may_start():
    assert gate(80, 30).check("fable", DEFAULTS, running=["fable"] * 5, now=NOW).ok
    b = gate(80, 30, rates={SESSION: 50.0})
    assert b.check("fable", DEFAULTS, now=NOW).ok  # no session finished yet, nothing to multiply


def test_a_used_up_model_week_holds_back_that_model_only():
    extra = {"week (Sonnet)": Window(100.0, WEEK_RESETS)}
    b = gate(10, 10, extra=extra)
    v = b.check("sonnet", DEFAULTS, now=NOW)
    assert (v.ok, v.reason, v.until) == (False, "fit", WEEK_RESETS)
    assert b.check("opus", DEFAULTS, now=NOW).ok
    assert gate(10, 10, extra={"week (Sonnet)": Window(99.0, WEEK_RESETS)}).check("sonnet", DEFAULTS, now=NOW).ok
    assert b.check("sonnet", DEFAULTS, now=WEEK_RESETS + timedelta(minutes=1)).ok  # reset, reading not yet renewed


# --- parking ---------------------------------------------------------------------------------------------------


def test_a_session_cut_off_at_the_limit_is_parked_and_resumed_with_a_note_after_the_reset():
    b = gate(84, 30)
    until = b.finished("h", "a", "opus", outcome(cost=3.0, error="You've hit your session limit · resets 6:30am "
                                                                   "(Europe/Berlin)"), NOW)
    assert until == SESSION_RESETS + RESET_GRACE
    assert b.is_parked("h", "a") and not b.is_parked("h", "b")
    assert b.costs == {}  # a cut-off session says nothing about what a whole one costs
    assert b.check("opus", DEFAULTS, now=NOW + timedelta(minutes=30)).reason == "limit"
    assert b.check("opus", DEFAULTS, now=until + timedelta(minutes=1)).ok  # the next window
    assert b.resume("h", "a") == PARKED_NOTE
    assert not b.is_parked("h", "a") and b.resume("h", "a") is None


def test_a_normal_failure_is_not_parked():
    b = gate(10, 10)
    assert b.finished("h", "a", "haiku", outcome(cost=0.3, error="no report block"), NOW) is None
    assert not b.is_parked("h", "a") and b.resume("h", "a") is None
    assert b.expected_cost("haiku") == pytest.approx(0.3)


def test_a_limit_without_a_named_reset_parks_until_the_backoff_ends():
    b = Budget()
    until = b.finished("h", "a", "haiku", outcome(error="API Error: 429", api_error_status=429), NOW)
    assert until == NOW + timedelta(minutes=15) and b.is_parked("h", "a")
