"""Dropped-connection retry in app.db (copied from Spin Rate, with its tests).

A database restart kills every idle pooled connection at once. Before the
retry, the first page load after one came up empty and /ready reported 503.
"""

from unittest.mock import patch

import psycopg2
import pytest

from app import db


class _FakeCursor:
    def __init__(self, conn):
        self._conn = conn
        self.description = [("x",)]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        if self._conn.error:
            raise self._conn.error

    def fetchall(self):
        return [(1,)]


class _FakeConn:
    def __init__(self, error=None):
        self.error = error

    def cursor(self):
        return _FakeCursor(self)

    def rollback(self):
        pass


def _dead():
    return _FakeConn(psycopg2.OperationalError("server closed the connection unexpectedly"))


class _FakePool:
    """Hands out connections in order; records how each was returned."""

    def __init__(self, conns):
        self._conns = list(conns)
        self.returned = []

    def getconn(self):
        item = self._conns.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def putconn(self, conn, close=False):
        self.returned.append((conn, close))


def _run(conns, call):
    fake = _FakePool(conns)
    # patch.object: the app-shell tests re-import app.*, so "app.db" may be another copy.
    with patch.object(db, "_get_pool", return_value=fake):
        return call(), fake.returned


def _query():
    return db._execute_query("SELECT 1")


@pytest.mark.parametrize("stale_count", [1, db._POOL_MAXCONN])
def test_stale_connections_are_discarded_and_query_retried(stale_count):
    stale, fresh = [_dead() for _ in range(stale_count)], _FakeConn()
    df, returned = _run([*stale, fresh], _query)
    assert df["x"].tolist() == [1]
    assert returned == [*[(c, True) for c in stale], (fresh, False)]


def test_gives_up_when_the_database_stays_unreachable():
    dead = [_dead() for _ in range(db._POOL_MAXCONN + 1)]
    df, returned = _run(dead, _query)
    assert df.empty
    assert returned == [(c, True) for c in dead]


def test_returns_empty_when_a_new_connection_cannot_be_opened():
    stale = _dead()
    df, returned = _run([stale, psycopg2.OperationalError("connection refused")], _query)
    assert df.empty
    assert returned == [(stale, True)]


def test_query_timeout_is_not_retried():
    """QueryCanceledError subclasses OperationalError; it must not retry."""
    conn = _FakeConn(psycopg2.extensions.QueryCanceledError("statement timeout"))
    df, returned = _run([conn, _FakeConn()], _query)
    assert df.empty
    assert returned == [(conn, False)]


def test_db_ready_survives_stale_connections():
    """/ready must not report the database down because of a dead pooled connection."""
    ready, _ = _run([*[_dead() for _ in range(db._POOL_MAXCONN)], _FakeConn()], db.db_ready)
    assert ready is True


def test_db_ready_is_false_when_the_database_is_down():
    ready, _ = _run([_dead() for _ in range(db._POOL_MAXCONN + 1)], db.db_ready)
    assert ready is False
