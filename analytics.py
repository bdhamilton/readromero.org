#!/usr/bin/env python3
"""
Search analytics — one row per successful /api/search request.

Design: docs/specs/2026-08-30-search-analytics-design.md

Writes to its own gitignored, server-local database for the same reason
flags.db is separate: romero.db is the corpus, stays in git, and is
read-only on the server, so deploys never conflict with live writes.
"""

import sqlite3
import sys

DB_PATH = 'analytics.db'

SCHEMA = '''
    CREATE TABLE IF NOT EXISTS searches (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
        term TEXT NOT NULL,          -- raw, as typed
        lang TEXT,                   -- 'es' | 'en'
        total_occurrences INTEGER,   -- 0 marks a zero-result search
        total_homilies INTEGER,
        elapsed REAL,
        ip TEXT,
        user_agent TEXT
    )
'''


def client_ip(request):
    """The visitor's IP rather than the proxy's.

    Gunicorn listens on a unix socket, so remote_addr is empty or loopback
    for every visitor; the real address only arrives in a header nginx sets.

    X-Real-IP is preferred over X-Forwarded-For because nginx sets it from
    the actual peer address and overwrites anything the client sent. XFF is
    built with $proxy_add_x_forwarded_for, which *appends* the peer to
    whatever the client supplied, so its first entry is client-spoofable.
    XFF is kept only as a fallback for a proxy setup that omits X-Real-IP.
    """
    real = request.headers.get('X-Real-IP', '').strip()
    if real:
        return real
    forwarded = request.headers.get('X-Forwarded-For', '')
    if forwarded:
        return forwarded.split(',')[0].strip()
    return request.remote_addr


def log_search(term, lang, result, request, db_path=None):
    """Record one search. Never raises.

    Analytics must not be able to break a search. A locked database or a
    full disk should cost us a row, not turn a working search into a 500,
    so every failure is swallowed and reported to stderr.

    Called only after the result is computed, so total_occurrences is real
    and a search that errored is simply never logged.
    """
    try:
        conn = sqlite3.connect(db_path or DB_PATH)
        try:
            conn.execute(SCHEMA)
            conn.execute(
                'INSERT INTO searches '
                '(term, lang, total_occurrences, total_homilies, elapsed, '
                ' ip, user_agent) '
                'VALUES (?, ?, ?, ?, ?, ?, ?)',
                (term, lang,
                 result.get('total_count'),
                 result.get('total_homilies'),
                 result.get('elapsed'),
                 client_ip(request),
                 request.headers.get('User-Agent')),
            )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:
        print(f'analytics: could not log search: {exc}', file=sys.stderr)
