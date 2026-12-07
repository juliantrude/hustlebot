"""Keeping the dashboard tidy: retrying a blocked increment as it is, archiving a hustle, dismissing the notices
of automatic approvals."""

from __future__ import annotations

import threading

import pytest

from conftest import auto_approve, seed
from hustlemaster import editing
from hustlemaster.graph import graph_doc
from hustlemaster.live import Live
from hustlemaster.server import serve
from hustlemaster.store import RETRY_NOTE, Store

from test_editing import inc, post


@pytest.fixture
def store():
    store = Store()
    yield store
    store.close()


@pytest.fixture
def ids(store):
    return seed(store)


# retry


def test_retry_starts_a_blocked_increment_over_as_it_is(store, ids):
    sync = ids["sync"]
    store.count_attempt(sync, "B")
    store.count_attempt(sync, "B")
    store.leave_note(sync, "B", "could not start: no .env")
    version = store.hustle(sync).version
    assert store.retry(sync) == ["B"]
    b = inc(store, sync, "B")
    assert (b.state, b.attempts) == ("open", 0) and b in store.hustle(sync).ready()
    assert store.hustle(sync).version == version  # the plan is untouched
    note = store.take_note(sync, "B")
    assert note.startswith(RETRY_NOTE) and note.endswith("could not start: no .env")


def test_retry_names_what_it_cannot_retry(store, ids):
    sync = ids["sync"]
    with pytest.raises(ValueError, match="A is not blocked"):
        store.retry(sync, "A")
    with pytest.raises(KeyError):
        store.retry(sync, "nope")
    assert store.retry(ids["docs"]) == []  # nothing blocked, nothing to do


def test_retrying_a_rejected_change_asks_the_user_again(store, ids):
    master = ids["master"]
    [pending] = store.approvals(master, states=("pending",))
    store.reject(pending.id)
    assert inc(store, master, "E").state == "blocked"
    store.update_settings(auto_approve="all")  # the user said no once: no automatic yes behind their back
    assert store.retry(master, "E") == ["E"]
    [again] = store.approvals(master, states=("pending",))
    assert not again.automatic and inc(store, master, "E").held == "provisional"


def test_the_graph_offers_retry_on_a_blocked_increment_and_it_works(store, ids):
    sync = ids["sync"]
    nodes = {n["id"]: n for n in graph_doc(store.hustle(sync))["nodes"]}
    assert [a["id"] for a in nodes["B"]["actions"]] == ["retry", "pause", "delete"]
    assert "retry" not in [a["id"] for a in nodes["ok"]["actions"]]
    editing.apply(store, sync, {"node": "B", "action": "retry"})
    assert inc(store, sync, "B").state == "open"


# archive


def test_archiving_switches_a_hustle_off_and_restoring_leaves_it_off(store, ids):
    sync = ids["sync"]
    store.set_archived(sync, True)
    hustle = store.hustle(sync)
    assert hustle.archived and not hustle.active
    with pytest.raises(ValueError, match="archived"):
        store.set_active(sync, True)
    store.set_archived(sync, False)
    assert not store.hustle(sync).archived and not store.hustle(sync).active
    store.set_active(sync, True)
    assert store.hustle(sync).active


def test_an_archived_hustle_leaves_the_cards_and_its_notices(store, ids):
    master = ids["master"]
    auto_approve(store, master, ("X",))
    live = Live(store)
    assert live.summary()["auto_approved"]
    store.set_archived(master, True)
    state = live.summary()
    assert master not in {h["id"] for h in state["hustles"]}
    assert state["archived"] == [{"id": master, "project": "hustlebot", "title": "Hustlemaster v2",
                                  "done": 1, "total": 7}]
    assert state["auto_approved"] == [] and state["approvals"] == []


# dismiss


def test_dismissed_notices_go_away_and_stay_revocable(store, ids):
    sync = ids["sync"]
    auto_approve(store, sync, ("X",), ("Y",))
    live = Live(store)
    first, second = sorted(live.summary()["auto_approved"], key=lambda a: int(a["id"]))
    store.dismiss(int(second["id"]))
    assert [a["id"] for a in live.summary()["auto_approved"]] == [first["id"]]
    store.revoke(int(second["id"]))  # dismissing only hides the notice
    assert store.approval(int(second["id"])).state == "revoked"
    store.dismiss()
    assert live.summary()["auto_approved"] == []
    [pending] = store.approvals(ids["master"], states=("pending",))
    with pytest.raises(ValueError):
        store.dismiss(pending.id)


def test_an_older_database_gains_the_new_columns(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE hustles (id TEXT PRIMARY KEY, project TEXT NOT NULL, title TEXT NOT NULL, brief TEXT NOT NULL,
            active INTEGER NOT NULL DEFAULT 0, weight INTEGER NOT NULL DEFAULT 1, confirmed_version INTEGER,
            created REAL NOT NULL);
        CREATE TABLE approvals (id INTEGER PRIMARY KEY, hustle TEXT NOT NULL, version INTEGER NOT NULL,
            baseline INTEGER NOT NULL, reasons TEXT NOT NULL, waiting TEXT NOT NULL,
            state TEXT NOT NULL DEFAULT 'pending', automatic INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL,
            decided REAL);
        INSERT INTO hustles VALUES ('h1', '/repo', 'Old', 'b', 1, 1, NULL, 0);
    """)
    db.close()
    store = Store(path)
    assert {r["name"] for r in store.db.execute("PRAGMA table_info(hustles)")} >= {"archived"}
    assert {r["name"] for r in store.db.execute("PRAGMA table_info(approvals)")} >= {"dismissed"}
    store.close()


# the routes


def test_the_dashboard_routes_retry_archive_and_dismiss(store, ids):
    sync, master = ids["sync"], ids["master"]
    auto_approve(store, master, ("X",))
    httpd, _ = serve(store, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_port}/api"
    try:
        status, state = post(f"{url}/hustles/{sync}/retry", {})
        assert status == 200 and next(h for h in state["hustles"] if h["id"] == sync)["blocked"] == 0
        status, state = post(f"{url}/hustles/{sync}/retry", {"increment": "A"})
        assert status == 409 and "not blocked" in state["error"]
        status, state = post(f"{url}/hustles/{sync}", {"archived": True})
        assert status == 200 and [h["id"] for h in state["archived"]] == [sync]
        assert post(f"{url}/hustles/{sync}", {"archived": "no"})[0] == 409  # a JSON boolean only
        status, state = post(f"{url}/approvals/dismiss", {})
        assert status == 200 and state["auto_approved"] == []
    finally:
        httpd.shutdown()
        httpd.server_close()
