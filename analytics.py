"""Daily homepage totals and date-only search records. All dates are UTC."""

import os
import sqlite3
import sys
from contextlib import closing

DB_PATH = os.path.join(os.environ.get("STATE_DIRECTORY", "."), "analytics.db")

SEARCHES = """
    CREATE TABLE IF NOT EXISTS searches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at DATE NOT NULL,
        term TEXT NOT NULL,
        lang TEXT,
        total_occurrences INTEGER,
        total_homilies INTEGER,
        elapsed REAL
    )
"""

PAGE_LOADS = """
    CREATE TABLE IF NOT EXISTS page_loads (
        day DATE PRIMARY KEY,
        loads INTEGER NOT NULL
    )
"""


def _record(schema, statement, values=()):
    # A busy or unwritable analytics database shouldn't hold up the site.
    try:
        with closing(sqlite3.connect(DB_PATH, timeout=0.1)) as conn, conn:
            conn.execute(schema)
            conn.execute(statement, values)
    except sqlite3.Error as exc:
        print(f'analytics: could not record activity: {exc}', file=sys.stderr)


def log_page_load():
    _record(PAGE_LOADS, """
        INSERT INTO page_loads (day, loads) VALUES (date('now'), 1)
        ON CONFLICT(day) DO UPDATE SET loads = loads + 1
    """)


def log_search(term, lang, result):
    # Explicit date overrides the old schema's CURRENT_TIMESTAMP default.
    # Legacy ip and user_agent columns are nullable and left empty.
    _record(SEARCHES, """
        INSERT INTO searches
            (created_at, term, lang, total_occurrences, total_homilies, elapsed)
        VALUES (date('now'), ?, ?, ?, ?, ?)
    """, (term, lang, result.get('total_count'), result.get('total_homilies'),
          result.get('elapsed')))
