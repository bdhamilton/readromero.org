"""
Tests for search analytics (docs/specs/2026-08-30-search-analytics-design.md).

Run from the project root: python -m pytest tests/
The analytics DB is pointed at a pytest temp file, so these tests never
touch real analytics data.
"""

import json
import sqlite3
from datetime import date
from unittest.mock import patch

import pytest

import analytics
import app as app_module


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    """Point the analytics module at a temp DB that doesn't exist yet."""
    path = tmp_path / 'analytics.db'
    monkeypatch.setattr(analytics, 'DB_PATH', str(path))
    return path


@pytest.fixture
def client(db_path):
    app_module.app.config['TESTING'] = True
    return app_module.app.test_client()


def rows(db_path):
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute('SELECT * FROM searches')]
    finally:
        conn.close()


RESULT = {'total_count': 42, 'total_homilies': 7, 'elapsed': 0.123}


def test_logs_one_row_with_the_values_it_was_given(db_path):
    analytics.log_search('justicia', 'es', RESULT)

    logged = rows(db_path)
    assert len(logged) == 1
    assert logged[0]['term'] == 'justicia'
    assert logged[0]['lang'] == 'es'
    assert logged[0]['total_occurrences'] == 42
    assert logged[0]['total_homilies'] == 7
    assert logged[0]['elapsed'] == pytest.approx(0.123)
    assert logged[0]['created_at']


def test_stores_the_term_exactly_as_typed(db_path):
    """Raw terms are the point: 'campesino*' is how we learned about wildcards."""
    analytics.log_search('campesino*', 'es', RESULT)

    assert rows(db_path)[0]['term'] == 'campesino*'


def test_zero_results_are_recorded_not_skipped(db_path):
    """total_occurrences == 0 is the signal for 'where does it break'."""
    empty = {'total_count': 0, 'total_homilies': 0, 'elapsed': 0.01}
    analytics.log_search('xyzzy', 'es', empty)

    assert rows(db_path)[0]['total_occurrences'] == 0


def test_unwritable_database_does_not_raise(tmp_path, monkeypatch):
    """A search must never 500 because analytics failed."""
    unwritable = tmp_path / 'no-such-dir' / 'analytics.db'
    monkeypatch.setattr(analytics, 'DB_PATH', str(unwritable))

    analytics.log_search('justicia', 'es', RESULT)

    assert not unwritable.exists()


def test_new_database_has_no_visitor_fields(client, db_path):
    client.get('/api/search?term=amor', headers={
        'X-Real-IP': '203.0.113.7', 'User-Agent': 'Test browser'})
    row, = rows(db_path)
    assert 'ip' not in row and 'user_agent' not in row
    date.fromisoformat(row['created_at'])


def test_existing_database_uses_date_only_and_keeps_old_rows(db_path):
    with sqlite3.connect(db_path) as conn:
        conn.executescript("""
            CREATE TABLE searches (created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                term TEXT, lang TEXT, total_occurrences INTEGER, total_homilies INTEGER,
                elapsed REAL, ip TEXT, user_agent TEXT);
            INSERT INTO searches (term) VALUES ('old');
        """)
    analytics.log_search('new', 'es', RESULT)
    old, new = rows(db_path)
    assert old['term'] == 'old'
    date.fromisoformat(new['created_at'])
    assert new['ip'] is None and new['user_agent'] is None


def test_homepage_counts_and_caches_only_automatic_examples(client, db_path):
    app_module._default_results.cache_clear()
    with patch.object(app_module, 'search_corpus', wraps=app_module.search_corpus) as search:
        for lang, terms in [('es', ['amor', 'justicia']), ('en', ['love', 'justice'])]:
            for _ in range(2):
                html = client.get('/?lang=' + lang).get_data(as_text=True)
                data = html.split('doSearch(initialTerm, ')[1].split(');')[0]
                assert [row['term'] for row in json.loads(data)] == terms
        assert search.call_count == 4
        shared = client.get('/?term=amor,justicia')
        assert b'doSearch(initialTerm, null)' in shared.data
        client.head('/')
    with sqlite3.connect(db_path) as conn:
        assert conn.execute('SELECT loads FROM page_loads').fetchall() == [(5,)]
        assert not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name='searches'").fetchone()


def test_api_search_writes_exactly_one_row(client, db_path):
    assert client.get('/api/search?term=justicia&lang=es').status_code == 200

    logged = rows(db_path)
    assert len(logged) == 1
    assert logged[0]['term'] == 'justicia'
    assert logged[0]['lang'] == 'es'
    assert logged[0]['total_occurrences'] > 0


def test_api_search_logs_nothing_for_an_empty_term(client, db_path):
    assert client.get('/api/search?term=').status_code == 400
    assert not db_path.exists()


def test_api_search_logs_nothing_for_a_rejected_wildcard(client, db_path):
    """Bare '*' is rejected before the result exists, so there's nothing to log."""
    assert client.get('/api/search?term=*').status_code == 400
    assert not db_path.exists()
