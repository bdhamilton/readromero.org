"""Tests for wildcard search patterns.

Regression coverage for the backtracking blowup: consecutive stars used to
emit adjacent \\w*\\w* quantifiers, so 'a' + 16 stars + 'b' — a 19-character
query — could occupy a worker for half an hour.
"""

import time

import pytest

from search import _build_pattern, _count_matches, _token_pattern, tokenize_query


def pattern_for(query):
    return _build_pattern(tokenize_query(query))


@pytest.mark.parametrize('query, expected', [
    ('liber*', r'\bliber\w*\b'),
    ('*cion', r'\b\w*cion\b'),
    ('campesino*', r'\bcampesino\w*\b'),
    ('violencia', r'\bviolencia\b'),
    ('pueblo de dios', r'\bpueblo\W+de\W+dios\b'),
])
def test_ordinary_queries_are_unchanged(query, expected):
    """Collapsing star runs must not alter any legitimate pattern."""
    assert pattern_for(query).pattern == expected


@pytest.mark.parametrize('stars', [2, 3, 8, 16, 40])
def test_consecutive_stars_collapse_to_one(stars):
    """'a**b' means what 'a*b' means, and compiles to the same regex."""
    assert pattern_for('a' + '*' * stars + 'b').pattern == r'\ba\w*b\b'


def test_no_adjacent_quantifiers():
    """The specific shape that caused the blowup must never be emitted."""
    assert r'\w*\w*' not in _token_pattern('a' + '*' * 20 + 'b')


def test_stacked_wildcards_stay_fast():
    """A stacked-wildcard query must not blow up on a realistic text.

    Pre-fix this took ~8s on one homily-sized string; the budget here is
    loose enough to survive a slow CI box but far under the old cost.
    """
    text = 'palabra de justicia y amor para el pueblo ' * 500
    pattern = pattern_for('a' + '*' * 16 + 'b')

    start = time.time()
    pattern.findall(text)

    assert time.time() - start < 1.0


def test_wildcard_phrase_counts_include_nonmatching_homilies(tmp_path):
    import sqlite3
    from search import search_corpus

    db = tmp_path / 'corpus.db'
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE homilies (id, date, occasion, spanish_title,
                               spanish_text_folded, spanish_word_count, detail_url);
        INSERT INTO homilies VALUES
            (1, '1978-01-01', NULL, NULL, 'la liberacion, del pueblo', 4, NULL),
            (2, '1978-01-08', NULL, NULL, 'la paz', 2, NULL);
    """)
    conn.close()

    month = search_corpus('liber*ción del pueblo', db)['months']['1978-01']
    assert month['count'] == 1
    assert month['total_words'] == 6
    assert month['num_homilies'] == 2
    assert month['per_homily'] == 0.5


@pytest.mark.parametrize('query, text, expected', [
    ('paz', 'capaz paz paz_2 ¡paz!', 2),
    ('la la', 'la la la', 1),
    ('lib*r*', 'liberar libros libre', 3),
    ('de *cion', 'de acción, de liberacion', 1),
    ('*cion', 'liberacion accion', 2),
    ('a', 'a la casa', 1),
    ('no existe', 'no hay', 0),
])
def test_candidate_counts_agree_with_regex(query, text, expected):
    tokens = tokenize_query(query)
    prefix = tokens[0].partition('*')[0]
    literal = max(query.replace('*', ' ').split(), key=len)
    pattern = pattern_for(query)
    assert _count_matches(text, pattern, prefix, literal) == len(pattern.findall(text)) == expected
