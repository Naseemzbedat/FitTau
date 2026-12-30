"""Tutorial 6 helpers. Each request shares one connection and one transaction."""
from contextlib import contextmanager

import mysql.connector
from flask import current_app, g


def get_db():
    if "db" not in g:
        settings = current_app.config["DB_CONFIG"]
        if not settings["user"] or not settings["password"]:
            raise mysql.connector.Error("Database settings missing")
        g.db = mysql.connector.connect(**settings, autocommit=False, connection_timeout=5)
        # After waiting for another booking, see its committed seat and quota counts.
        g.db.start_transaction(isolation_level="READ COMMITTED")
    return g.db


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        try:
            if db.in_transaction:
                db.rollback()
        finally:
            db.close()


@contextmanager
def get_cursor():
    cursor = get_db().cursor(dictionary=True, buffered=True)
    try:
        yield cursor
    finally:
        cursor.close()


def query(sql, params=()):
    with get_cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def query_one(sql, params=()):
    with get_cursor() as cur:
        cur.execute(sql, params)
        return cur.fetchone()


def execute(sql, params=()):
    with get_cursor() as cur:
        cur.execute(sql, params)
        return cur.rowcount


def insert(sql, params=()):
    with get_cursor() as cur:
        cur.execute(sql, params)
        return cur.lastrowid
