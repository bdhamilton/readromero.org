from app import app


def test_health():
    response = app.test_client().get('/health')
    assert response.status_code == 200
    assert response.get_json() == {'status': 'ok'}


def test_health_missing_corpus(monkeypatch, tmp_path):
    path = tmp_path / 'missing.db'
    monkeypatch.setattr('app.DB_PATH', path)
    response = app.test_client().get('/health')
    assert response.status_code == 503
    assert response.get_json() == {'status': 'unavailable'}
    assert not path.exists()


def test_health_empty_corpus(monkeypatch, tmp_path):
    import sqlite3

    path = tmp_path / 'empty.db'
    monkeypatch.setattr('app.DB_PATH', path)
    conn = sqlite3.connect(path)
    conn.execute('CREATE TABLE homilies (id INTEGER PRIMARY KEY)')
    conn.close()
    assert app.test_client().get('/health').status_code == 503
