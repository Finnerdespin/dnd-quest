"""Databasekoppeling voor de DnD-site.

Standaard gebruikt de app SQLite: data/dnd.sql. Zet ``DATABASE_URL`` (of
``SUPABASE_DB_URL``) op een Postgres-URL om op Supabase/Postgres te draaien.
De tests zetten ``DND_DB`` en blijven daardoor bewust op SQLite.

De rest van de app schrijft SQLite-SQL met ``?``-placeholders. Voor Postgres
vertaalt de dunne wrapper hieronder die naar ``%s``, zodat de queries op één
plek kunnen blijven staan.
"""

from __future__ import annotations

import os
import sqlite3

from flask import g

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SCHEMA_PATH = os.path.join(BASE_DIR, "schema.sql")
PG_SCHEMA_PATH = os.path.join(BASE_DIR, "schema_postgres.sql")

DB_PATH = os.environ.get("DND_DB") or os.path.join(BASE_DIR, "data", "dnd.sql")
DATABASE_URL = (
    os.environ.get("DATABASE_URL") or os.environ.get("SUPABASE_DB_URL") or ""
).strip()

# DND_DB is expliciet: dat houdt de tests en lokale SQLite op SQLite.
BACKEND = "postgres" if (DATABASE_URL and not os.environ.get("DND_DB")) else "sqlite"


# --------------------------------------------------------------------------
# Postgres (Supabase)
# --------------------------------------------------------------------------

def _postgres_url(url: str) -> str:
    """Supabase eist SSL; voeg sslmode=require toe als het ontbreekt."""
    if "sslmode=" in url:
        return url
    separator = "&" if "?" in url else "?"
    return f"{url}{separator}sslmode=require"


def _postgres_connect_kwargs(url: str) -> dict:
    """Zet een Postgres-URL om naar expliciete connectie-parameters.

    Zo gaat de verbinding via libpq-keyword's lopen in plaats van een
    conninfo-string; dat is robuuster tegen afwijkingen in de URI-syntax.
    """
    from urllib.parse import parse_qs, unquote, urlsplit

    parts = urlsplit(_postgres_url(url))
    kwargs: dict = {
        "host": parts.hostname or "localhost",
        "port": int(parts.port or 5432),
        "user": unquote(parts.username or "postgres"),
        "password": unquote(parts.password or ""),
        "dbname": parts.path.lstrip("/") or "postgres",
        "sslmode": "require",
        "connect_timeout": 10,
    }
    query = parse_qs(parts.query)
    if "sslmode" in query:
        kwargs["sslmode"] = query["sslmode"][-1]
    return kwargs


def _connect_postgres():
    try:
        import psycopg
        from psycopg.rows import dict_row
    except ImportError as exc:  # pragma: no cover - alleen bij ontbrekende dep
        raise RuntimeError(
            "psycopg ontbreekt. Installeer met: pip install 'psycopg[binary]'"
        ) from exc

    connect_kwargs = _postgres_connect_kwargs(DATABASE_URL)
    connect_kwargs["row_factory"] = dict_row
    if ":6543" in _postgres_url(DATABASE_URL):
        # De transaction pooler (poort 6543) ondersteunt geen prepared statements.
        connect_kwargs["prepare_threshold"] = None
    return _PgConnection(psycopg.connect(**connect_kwargs))


class _PgCursor:
    """Kleine cursor-wrapper met SQLite-achtige ``lastrowid``."""

    def __init__(self, cursor, lastrowid=None):
        self._cursor = cursor
        self.lastrowid = lastrowid

    @property
    def rowcount(self):
        return self._cursor.rowcount

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()

    def __iter__(self):
        return iter(self._cursor)

    def close(self):
        return self._cursor.close()


class _PgConnection:
    """Wrapper die ``?``-placeholders en ``lastrowid`` nabootst."""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, params=()):
        sql = sql.replace("?", "%s")
        insert = sql.lstrip().upper().startswith("INSERT")
        if insert and "RETURNING" not in sql.upper():
            sql = sql.rstrip().rstrip(";") + " RETURNING id"
        cursor = self._conn.execute(sql, params or None)
        lastrowid = None
        if insert:
            row = cursor.fetchone()
            if row is not None:
                lastrowid = row["id"] if isinstance(row, dict) else row[0]
        return _PgCursor(cursor, lastrowid)

    def executemany(self, sql, seq):
        cursor = self._conn.executemany(sql.replace("?", "%s"), seq)
        return _PgCursor(cursor)

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()


# --------------------------------------------------------------------------
# Initialisatie en request-koppeling
# --------------------------------------------------------------------------

def init_db() -> None:
    if BACKEND == "postgres":
        conn = _connect_postgres()
        try:
            with open(PG_SCHEMA_PATH, encoding="utf-8") as handle:
                # Commentaar mag puntkomma's bevatten; strip -- eerst.
                lines = [line.split("--", 1)[0] for line in handle]
                for statement in "\n".join(lines).split(";"):
                    if statement.strip():
                        conn.execute(statement)
            conn.commit()
        finally:
            conn.close()
        return

    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    with open(SCHEMA_PATH, encoding="utf-8") as handle:
        conn.executescript(handle.read())
    conn.commit()
    conn.close()


def get_db():
    if "db" not in g:
        if BACKEND == "postgres":
            g.db = _connect_postgres()
        else:
            os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
            conn = sqlite3.connect(DB_PATH)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA journal_mode = WAL")
            g.db = conn
    return g.db


def describe_backend() -> str:
    """Korte, veilige omschrijving voor /api/health (zonder wachtwoord)."""
    if BACKEND == "postgres":
        from urllib.parse import urlsplit

        try:
            host = urlsplit(_postgres_url(DATABASE_URL)).hostname or "postgres"
        except ValueError:
            host = "postgres"
        return f"postgres:{host}"
    return DB_PATH


def close_db(_error=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()
