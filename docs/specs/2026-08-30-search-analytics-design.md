# Search Analytics

**Date:** 2026-08-30
**Status:** Historical design. Superseded on 2026-12-30.

## Current behavior

Each successful GET of `/`, including shared links and bot requests, increments
one UTC daily counter in `page_loads(day, loads)`. Automatic examples are
embedded in the page and cached per worker and language until the corpus
modification time changes. They never call the search API.

Successful API searches, including explicit links and zero matches, still
record one row per term. New rows store only the UTC date, term, language,
occurrence count, homily count and elapsed time alongside the row ID.
Existing databases retain historical data, including visitor identifiers
and automatic searches. New rows leave legacy visitor columns empty.
Raw terms may contain sensitive information. Web server access logs have
their own retention and may include IP addresses and query strings.

## Original proposal

## Problem

There was no way to answer "is anyone using this?" beyond nginx access logs,
which rotate after 14 days. Mining them (`zgrep 'api/search' access.log*.gz`)
worked and was genuinely informative — 32 searches in two weeks, a repeat
visitor from a university netblock, one attempt at `campesino*` (a wildcard,
which is Phase 2 item #1), and one SQL injection probe. But the evidence
expires. We want a record that doesn't.

Four questions the data should answer:

1. Is anyone using this? (volume, distinct visitors)
2. What are people searching for?
3. Where does it break? (zero-result searches)
4. How do people use the features?

Question 4 is **out of scope** for this design. The `norm` and `smoothing`
controls are applied client-side in JS after the fetch (`ngram.html:436-447`)
and never reach the server; `accent_sensitive` is a server parameter the
client never sends. Answering question 4 would mean adding parameters to the
request purely so they could be logged. Not worth it yet.

## Approach

A SQLite table in its own database file, following the `flags.db` pattern
already established in this codebase (`docs/specs/2026-06-11-flags-split-design.md`):
gitignored, server-local, auto-created, so `romero.db` stays read-only on the
server and deploys never conflict.

Rejected alternatives:

- **JSONL append log.** Simpler to write, and atomic under `O_APPEND`. But
  three of the four questions are genuinely *queries*, and JSONL is only
  simpler until the second time you want to slice it — after that you're
  writing a parser.
- **Python `logging` to a file.** Least new code, but inherits logging's
  config surface and produces output that is a pain to parse.

## Schema

`analytics.db` (gitignored, auto-created):

```sql
CREATE TABLE IF NOT EXISTS searches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    term TEXT NOT NULL,          -- raw, as typed
    lang TEXT,                   -- 'es' | 'en'
    total_occurrences INTEGER,   -- search_corpus result['total_count']
    total_homilies INTEGER,      -- homilies with >= 1 match
    elapsed REAL,                -- seconds, already computed by search_corpus
    ip TEXT,
    user_agent TEXT
);
```

Notes on specific columns:

- **`term` is stored raw, as typed.** This is the point of the whole exercise.
  `campesino*` told us someone wants wildcards; a sanitized or normalized term
  would have thrown that away.
- **`total_occurrences == 0` is the zero-result signal**, which answers
  question 3. `total_homilies` is kept because it distinguishes a term
  concentrated in one homily from one spread across the corpus.
- **`ip` and `user_agent` are stored raw.** This makes the file personal data
  on a public research tool. Accepted deliberately: it preserves the ability
  to distinguish a repeat human reader from a crawler, and to identify
  institutional interest.

## Retention

Keep everything. No expiry rule for now. Revisit if the file grows or if the
tool's audience changes the calculus.

## Components

### `analytics.py` (new)

One public function:

```python
log_search(term, lang, result, request) -> None
```

Opens its own connection to `analytics.db`, `CREATE TABLE IF NOT EXISTS`,
inserts one row, closes.

It deliberately does **not** go through `app.get_db()`. `api_search` does not
use `get_db()` today — `search_corpus` opens its own connection — so attaching
a third database there would buy nothing and would slow down every browse and
flag page.

Two invariants:

1. **It can never break a search.** The entire body is wrapped in
   `try/except Exception`, which writes to stderr and returns. A locked
   database or a full disk must not turn a working search into a 500.
2. **It is called after the result is computed**, so `total_occurrences` is
   real. A search that errors is simply never logged.

IP extraction: gunicorn listens on a unix socket, so `request.remote_addr`
is empty or loopback for every visitor. The real address only arrives in a
header nginx sets.

Prefer **`X-Real-IP`**, falling back to the first `X-Forwarded-For` entry,
then `remote_addr`. `X-Real-IP` is set by nginx from the actual peer address
and overwrites anything the client sent; `$proxy_add_x_forwarded_for`
*appends* the peer to whatever the client supplied, so XFF's first entry is
client-spoofable.

**Verified 2026-08-30: the `location /romero/` block set no proxy headers at
all.** Without the config below, every row logs the same IP and the
distinct-visitor query is meaningless:

```nginx
location /romero/ {
    proxy_pass http://unix:/run/romero/romero.sock;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
}
```

Applying it needs sudo: `sudo nginx -t && sudo systemctl reload nginx`.

### `app.py` (modified)

One call in `api_search`, after the result is built and before `jsonify`.

### `.gitignore` (modified)

Add `analytics.db`.

## Reading it back

No new code and no UI. `analytics.db` lives only on the server; read it with
`sqlite3 analytics.db` over ssh, or `scp` it down.

The default search fires on every page load, so it must be excluded from
"what are people searching for." **The defaults as of this spec are
`amor, justicia` (es) and `love, justice` (en)** — `ngram.html:354,366`.
If a default ever changes, this filter must become date-aware: old rows
carry the old default string.

Caveat to confirm once logging is live: nginx logs showed the term arriving
as `amor%2Cjusticia`, without the space that `ngram.html` sends. Check the
actual stored value in `searches` before trusting the literals below, since
an exact-match filter fails silently on a whitespace mismatch.

```sql
-- 1. Volume by week
SELECT strftime('%Y-%W', created_at) AS week, COUNT(*)
FROM searches GROUP BY week ORDER BY week;

-- 2. Top terms, excluding the page-load default
SELECT term, COUNT(*) AS n
FROM searches WHERE term NOT IN ('amor, justicia', 'love, justice')
GROUP BY term ORDER BY n DESC LIMIT 20;

-- 3. Zero-result searches
SELECT term, lang, COUNT(*) AS n
FROM searches WHERE total_occurrences = 0
GROUP BY term, lang ORDER BY n DESC;

-- 4. Distinct visitors by week
SELECT strftime('%Y-%W', created_at) AS week, COUNT(DISTINCT ip)
FROM searches GROUP BY week ORDER BY week;
```

No filtering happens at write time. Bots are logged like anyone else and
separated at read time, where the judgment can be revised.

## Testing

`tests/test_analytics.py` (pytest), four guarantees:

- `log_search` — inserts exactly one row with the term, lang, and counts it
  was given
- `log_search` — returns normally and writes nothing when the database is
  unwritable; the caller is unaffected
- `log_search` — records the first entry of `X-Forwarded-For` when present,
  and `remote_addr` otherwise
- `GET /api/search` — writes one row per successful request, and none for a
  400 (empty term)

## Out of scope

- Feature-usage analytics (`norm`, `smoothing`, `accent_sensitive`) — see above
- Any web UI for viewing analytics
- Logging `/api/snippets` or page views — nginx already covers page views
- Bot filtering at write time
