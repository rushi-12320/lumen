import json
import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

DB_PATH = os.environ.get("LUMEN_DB", os.path.join(os.path.dirname(__file__), "..", "data", "lumen.db"))
_lock = threading.RLock()          # for connections not made by connect()
_locks, _locks_guard = {}, threading.Lock()


class _Conn(sqlite3.Connection):
    lumen_path = None


def _lock_for(conn):
    """Writers queue per database file, so one organisation's (or demo copy's) big write never blocks the others."""
    p = getattr(conn, "lumen_path", None)
    if not p:
        return _lock
    with _locks_guard:
        lk = _locks.get(p)
        if lk is None:
            if len(_locks) > 5000:                           # forget files that are gone (deleted orgs, old demo copies)
                for k in [k for k in _locks if not os.path.exists(k)]:
                    _locks.pop(k, None)
            lk = _locks[p] = threading.RLock()
        return lk

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, name TEXT, created_at TEXT, settings TEXT);
CREATE TABLE IF NOT EXISTS api_keys(id TEXT PRIMARY KEY, project_id TEXT, name TEXT, key_hash TEXT UNIQUE, prefix TEXT,
  created_at TEXT, created_by TEXT, revoked INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS traces(id TEXT PRIMARY KEY, project_id TEXT, name TEXT, ts TEXT, user_id TEXT, session_id TEXT,
  tags TEXT, metadata TEXT, prompt_name TEXT, prompt_version TEXT, model TEXT, status TEXT, latency_ms REAL, cost REAL,
  tokens_in INTEGER, tokens_out INTEGER, input TEXT, output TEXT, redactions INTEGER, injection INTEGER,
  eval_passed INTEGER, eval_failed TEXT);
CREATE INDEX IF NOT EXISTS ix_traces_pts ON traces(project_id, ts);
CREATE TABLE IF NOT EXISTS spans(id TEXT, trace_id TEXT, project_id TEXT, parent_id TEXT, type TEXT, name TEXT, model TEXT,
  input TEXT, output TEXT, tokens_in INTEGER, tokens_out INTEGER, latency_ms REAL, cost REAL, status TEXT, error TEXT,
  start_ms REAL, attrs TEXT, PRIMARY KEY(trace_id, id));
CREATE TABLE IF NOT EXISTS evals(trace_id TEXT, project_id TEXT, evaluator TEXT, score REAL, passed INTEGER, detail TEXT,
  PRIMARY KEY(trace_id, evaluator));
CREATE INDEX IF NOT EXISTS ix_evals_p ON evals(project_id, evaluator);
CREATE TABLE IF NOT EXISTS alert_rules(id TEXT PRIMARY KEY, project_id TEXT, name TEXT, metric TEXT, op TEXT, threshold REAL,
  window_min INTEGER, filter TEXT, severity TEXT, enabled INTEGER DEFAULT 1, created_at TEXT, created_by TEXT);
CREATE TABLE IF NOT EXISTS incidents(id TEXT PRIMARY KEY, project_id TEXT, rule_id TEXT, created_at TEXT, severity TEXT,
  title TEXT, detail TEXT, evidence TEXT, status TEXT, run_id TEXT);
CREATE TABLE IF NOT EXISTS datasets(id TEXT PRIMARY KEY, project_id TEXT, name TEXT, description TEXT, created_at TEXT, created_by TEXT);
CREATE TABLE IF NOT EXISTS dataset_items(id TEXT PRIMARY KEY, dataset_id TEXT, input TEXT, expected TEXT, context TEXT,
  source_trace TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS experiments(id TEXT PRIMARY KEY, project_id TEXT, dataset_id TEXT, name TEXT, prompt_name TEXT,
  prompt_version TEXT, model TEXT, evaluators TEXT, created_at TEXT, created_by TEXT, status TEXT, summary TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS experiment_results(experiment_id TEXT, item_id TEXT, output TEXT, latency_ms REAL, cost REAL,
  scores TEXT, passed INTEGER, PRIMARY KEY(experiment_id, item_id));
CREATE TABLE IF NOT EXISTS prompts(project_id TEXT, name TEXT, version INTEGER, template TEXT, model TEXT, params TEXT,
  created_at TEXT, created_by TEXT, note TEXT, PRIMARY KEY(project_id, name, version));
CREATE TABLE IF NOT EXISTS prompt_labels(project_id TEXT, name TEXT, label TEXT, version INTEGER, updated_at TEXT, updated_by TEXT,
  PRIMARY KEY(project_id, name, label));
CREATE TABLE IF NOT EXISTS proposals(id TEXT PRIMARY KEY, project_id TEXT, created_at TEXT, kind TEXT, title TEXT, payload TEXT,
  evidence TEXT, critic TEXT, status TEXT, decided_by TEXT, decided_at TEXT, note TEXT, run_id TEXT);
CREATE TABLE IF NOT EXISTS llm_requests(id TEXT PRIMARY KEY, project_id TEXT, created_at TEXT, created_by TEXT, purpose TEXT,
  target TEXT, model TEXT, endpoint TEXT, n_calls INTEGER, est_tokens INTEGER, preview TEXT, payload TEXT, status TEXT,
  decided_by TEXT, decided_at TEXT, result TEXT);
CREATE TABLE IF NOT EXISTS agent_runs(id TEXT PRIMARY KEY, project_id TEXT, kind TEXT, started_at TEXT, finished_at TEXT,
  status TEXT, steps TEXT, input_hash TEXT, output_hash TEXT, summary TEXT, params TEXT, replay_of TEXT);
CREATE TABLE IF NOT EXISTS ledger(seq INTEGER PRIMARY KEY, ts TEXT, event_type TEXT, actor TEXT, target TEXT, payload TEXT,
  prev_hash TEXT, entry_hash TEXT);
CREATE TABLE IF NOT EXISTS guard_log(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, project_id TEXT, actor TEXT, action TEXT,
  target TEXT, decision TEXT, reasons TEXT, run_id TEXT);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS scores(id TEXT PRIMARY KEY, project_id TEXT, trace_id TEXT, name TEXT, value REAL, comment TEXT,
  source TEXT, created_at TEXT, created_by TEXT, data_type TEXT, string_value TEXT, config_id TEXT, queue_id TEXT);
CREATE INDEX IF NOT EXISTS ix_scores_trace ON scores(project_id, trace_id);
CREATE TABLE IF NOT EXISTS review_queue(project_id TEXT, trace_id TEXT, reason TEXT, added_at TEXT, added_by TEXT, status TEXT,
  done_by TEXT, done_at TEXT, PRIMARY KEY(project_id, trace_id));
CREATE INDEX IF NOT EXISTS ix_traces_session ON traces(project_id, session_id);
CREATE INDEX IF NOT EXISTS ix_traces_user ON traces(project_id, user_id);
CREATE TABLE IF NOT EXISTS dashboards(id TEXT PRIMARY KEY, project_id TEXT, name TEXT, description TEXT, widgets TEXT,
  created_at TEXT, created_by TEXT, updated_at TEXT, updated_by TEXT);
CREATE TABLE IF NOT EXISTS evaluator_defs(id TEXT PRIMARY KEY, project_id TEXT, name TEXT, kind TEXT, config TEXT, query TEXT,
  description TEXT, enabled INTEGER, created_at TEXT, created_by TEXT, UNIQUE(project_id, name));
CREATE TABLE IF NOT EXISTS comments(id TEXT PRIMARY KEY, project_id TEXT, trace_id TEXT, text TEXT, created_at TEXT, created_by TEXT);
CREATE INDEX IF NOT EXISTS ix_comments_trace ON comments(project_id, trace_id);
CREATE INDEX IF NOT EXISTS ix_scores_name ON scores(project_id, name);
CREATE TABLE IF NOT EXISTS score_configs(id TEXT PRIMARY KEY, project_id TEXT, name TEXT, data_type TEXT, min_value REAL, max_value REAL,
  categories TEXT, description TEXT, archived INTEGER DEFAULT 0, created_at TEXT, created_by TEXT, UNIQUE(project_id, name));
CREATE TABLE IF NOT EXISTS annotation_queues(id TEXT PRIMARY KEY, project_id TEXT, name TEXT, description TEXT, config_ids TEXT,
  assignees TEXT, created_at TEXT, created_by TEXT, UNIQUE(project_id, name));
CREATE TABLE IF NOT EXISTS queue_items(id TEXT PRIMARY KEY, queue_id TEXT, project_id TEXT, object_type TEXT, object_id TEXT, status TEXT,
  added_at TEXT, added_by TEXT, done_at TEXT, done_by TEXT, UNIQUE(queue_id, object_type, object_id));
CREATE INDEX IF NOT EXISTS ix_queue_items ON queue_items(queue_id, status, added_at);
CREATE TABLE IF NOT EXISTS llm_connections(id TEXT PRIMARY KEY, project_id TEXT, name TEXT, provider TEXT, base_url TEXT, api_key TEXT,
  default_model TEXT, created_at TEXT, created_by TEXT, UNIQUE(project_id, name));
CREATE TABLE IF NOT EXISTS model_runs(id TEXT PRIMARY KEY, project_id TEXT, dataset_id TEXT, connection_id TEXT, model TEXT, name TEXT,
  status TEXT, total INTEGER, done INTEGER, errors INTEGER, judged INTEGER, experiment_id TEXT, params TEXT, error TEXT,
  created_at TEXT, created_by TEXT, finished_at TEXT);
"""
# columns added after a table first shipped: (table, column, type). connect() adds any that an older database lacks.
MIGRATIONS = [("scores", "data_type", "TEXT"), ("scores", "string_value", "TEXT"), ("scores", "config_id", "TEXT"),
              ("scores", "queue_id", "TEXT")]
_migrated = set()


def _migrate(conn):
    if conn.lumen_path in _migrated:
        return
    have = {}
    for table, col, typ in MIGRATIONS:
        if table not in have:
            have[table] = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if col not in have[table]:
            try:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
            except sqlite3.OperationalError as e:          # another connection added it first
                if "duplicate column" not in str(e):
                    raise
    _migrated.add(conn.lumen_path)


def now_dt():
    return datetime.now(timezone.utc).replace(microsecond=0)


def now_iso():
    return now_dt().isoformat()


def iso_minus(ts, **kw):
    return (datetime.fromisoformat(ts) - timedelta(**kw)).isoformat()


def connect(path=None):
    from .sandbox import current_db  # demo mode: this request's private copy
    path = path or current_db() or DB_PATH
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=15, factory=_Conn)
    conn.lumen_path = os.path.abspath(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


@contextmanager
def tx(conn):
    with _lock_for(conn):
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def rows(conn, sql, args=()):
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def one(conn, sql, args=()):
    r = conn.execute(sql, args).fetchone()
    return dict(r) if r else None


def jl(v, default=None):
    if v is None or v == "":
        return default
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return default


def get_setting(conn, key, default=None):
    r = one(conn, "SELECT value FROM settings WHERE key=?", (key,))
    return json.loads(r["value"]) if r else default


def set_setting(conn, key, value):
    conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                 (key, json.dumps(value)))
