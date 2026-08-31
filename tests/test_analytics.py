"""
Tests for search analytics (docs/specs/2026-08-30-search-analytics-design.md).

Run from the project root: python -m pytest tests/
The analytics DB is pointed at a pytest temp file, so these tests never
touch real analytics data.
"""

import sqlite3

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
    with app_module.app.test_request_context('/api/search?term=justicia'):
        from flask import request
        analytics.log_search('justicia', 'es', RESULT, request)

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
    with app_module.app.test_request_context('/'):
        from flask import request
        analytics.log_search('campesino*', 'es', RESULT, request)

    assert rows(db_path)[0]['term'] == 'campesino*'


def test_zero_results_are_recorded_not_skipped(db_path):
    """total_occurrences == 0 is the signal for 'where does it break'."""
    empty = {'total_count': 0, 'total_homilies': 0, 'elapsed': 0.01}
    with app_module.app.test_request_context('/'):
        from flask import request
        analytics.log_search('xyzzy', 'es', empty, request)

    assert rows(db_path)[0]['total_occurrences'] == 0


def test_unwritable_database_does_not_raise(tmp_path, monkeypatch):
    """A search must never 500 because analytics failed."""
    unwritable = tmp_path / 'no-such-dir' / 'analytics.db'
    monkeypatch.setattr(analytics, 'DB_PATH', str(unwritable))

    with app_module.app.test_request_context('/'):
        from flask import request
        analytics.log_search('justicia', 'es', RESULT, request)

    assert not unwritable.exists()


def test_prefers_x_real_ip(db_path):
    """X-Real-IP is nginx-set and unspoofable; XFF's first entry is not."""
    headers = {'X-Real-IP': '203.0.113.7',
               'X-Forwarded-For': '198.51.100.99, 203.0.113.7',
               'User-Agent': 'Mozilla/5.0'}
    with app_module.app.test_request_context('/', headers=headers):
        from flask import request
        analytics.log_search('justicia', 'es', RESULT, request)

    logged = rows(db_path)[0]
    assert logged['ip'] == '203.0.113.7'
    assert logged['user_agent'] == 'Mozilla/5.0'


def test_falls_back_to_first_forwarded_for_entry(db_path):
    """Only used if a proxy sets XFF but not X-Real-IP."""
    headers = {'X-Forwarded-For': '203.0.113.7, 10.0.0.1',
               'User-Agent': 'Mozilla/5.0'}
    with app_module.app.test_request_context('/', headers=headers):
        from flask import request
        analytics.log_search('justicia', 'es', RESULT, request)

    logged = rows(db_path)[0]
    assert logged['ip'] == '203.0.113.7'
    assert logged['user_agent'] == 'Mozilla/5.0'


def test_falls_back_to_remote_addr(db_path):
    with app_module.app.test_request_context(
            '/', environ_base={'REMOTE_ADDR': '198.51.100.4'}):
        from flask import request
        analytics.log_search('justicia', 'es', RESULT, request)

    assert rows(db_path)[0]['ip'] == '198.51.100.4'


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
