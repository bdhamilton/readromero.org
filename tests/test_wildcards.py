"""Tests for wildcard search patterns.

Regression coverage for the backtracking blowup: consecutive stars used to
emit adjacent \\w*\\w* quantifiers, so 'a' + 16 stars + 'b' — a 19-character
query — could occupy a worker for half an hour.
"""

import time

import pytest

from search import _build_pattern, _token_pattern, tokenize_query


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
