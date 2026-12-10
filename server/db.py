"""SQLite 基准库：每批第 K 小的结果落 ``kth_records``（题面所说的基准表），
验收/基准指标落 ``bench_metrics``，一次批量请求落 ``batch_runs``。

仅用标准库 sqlite3；库文件默认在 <仓库>/data/perf_lab.db，
可用环境变量 PERF_LAB_DB 覆盖（测试用临时库）。
"""
import os
import sqlite3
import threading

_HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(_HERE)
DEFAULT_DB = os.path.join(ROOT, "data", "perf_lab.db")

DB_PATH = os.environ.get("PERF_LAB_DB", DEFAULT_DB)

_lock = threading.Lock()
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS batch_runs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    source         TEXT NOT NULL DEFAULT 'api',
    n_batches      INTEGER NOT NULL,
    total_items    INTEGER NOT NULL,
    k_default      INTEGER,
    engine         TEXT,
    native_calls   INTEGER NOT NULL DEFAULT 0,
    marshal_blocks INTEGER NOT NULL DEFAULT 0,
    total_ns       INTEGER NOT NULL DEFAULT 0,
    note           TEXT
);

CREATE TABLE IF NOT EXISTS kth_records (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id       INTEGER NOT NULL REFERENCES batch_runs(id) ON DELETE CASCADE,
    batch_idx    INTEGER NOT NULL,
    n            INTEGER NOT NULL,
    k            INTEGER NOT NULL,
    value        INTEGER NOT NULL,
    elapsed_ns   INTEGER NOT NULL DEFAULT 0,
    engine       TEXT NOT NULL DEFAULT 'c-int32',
    distribution TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS idx_kth_records_run ON kth_records(run_id);
CREATE INDEX IF NOT EXISTS idx_kth_records_id  ON kth_records(id);

CREATE TABLE IF NOT EXISTS bench_metrics (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    metric     TEXT NOT NULL,
    scenario   TEXT,
    n          INTEGER,
    k          INTEGER,
    value      REAL,
    limit_value REAL,
    unit       TEXT,
    passed     INTEGER,
    detail     TEXT
);
CREATE INDEX IF NOT EXISTS idx_bench_metrics_id ON bench_metrics(id);
"""


def connect(db_path=None):
    path = db_path or DB_PATH
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path=None):
    """建表并返回共享连接（进程内复用，写操作走 _lock）。"""
    global _conn, DB_PATH
    if db_path:
        DB_PATH = db_path
    if _conn is None:
        _conn = connect(DB_PATH)
    with _lock:
        _conn.executescript(SCHEMA)
        _conn.commit()
    return _conn


def get_conn():
    if _conn is None:
        init_db()
    return _conn


def reset_connection():
    """测试辅助：关闭共享连接，使下次 init_db 重新打开（配合临时 PERF_LAB_DB）。"""
    global _conn
    if _conn is not None:
        try:
            _conn.close()
        except sqlite3.Error:
            pass
    _conn = None


def insert_run(n_batches, total_items, k_default, engine, native_calls,
               marshal_blocks, total_ns, source="api", note=None):
    conn = get_conn()
    with _lock:
        cur = conn.execute(
            "INSERT INTO batch_runs (source,n_batches,total_items,k_default,"
            "engine,native_calls,marshal_blocks,total_ns,note) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (source, n_batches, total_items, k_default, engine, native_calls,
             marshal_blocks, total_ns, note))
        conn.commit()
        return cur.lastrowid


def insert_records(run_id, rows):
    """rows: 可迭代 dict(batch_idx,n,k,value,elapsed_ns,engine,distribution)。"""
    conn = get_conn()
    with _lock:
        conn.executemany(
            "INSERT INTO kth_records (run_id,batch_idx,n,k,value,elapsed_ns,"
            "engine,distribution) VALUES (?,?,?,?,?,?,?,?)",
            [(run_id, r["batch_idx"], r["n"], r["k"], r["value"],
              r.get("elapsed_ns", 0), r.get("engine", "c-int32"),
              r.get("distribution")) for r in rows])
        conn.commit()


def insert_metrics(metrics):
    """metrics: 可迭代 dict(metric,scenario,n,k,value,limit_value,unit,passed,detail)。"""
    conn = get_conn()
    with _lock:
        conn.executemany(
            "INSERT INTO bench_metrics (metric,scenario,n,k,value,limit_value,"
            "unit,passed,detail) VALUES (?,?,?,?,?,?,?,?,?)",
            [(m.get("metric"), m.get("scenario"), m.get("n"), m.get("k"),
              m.get("value"), m.get("limit_value"), m.get("unit"),
              m.get("passed"), m.get("detail")) for m in metrics])
        conn.commit()


def recent_records(limit=100, run_id=None):
    conn = get_conn()
    if run_id is not None:
        cur = conn.execute(
            "SELECT * FROM kth_records WHERE run_id=? ORDER BY id DESC LIMIT ?",
            (run_id, limit))
    else:
        cur = conn.execute(
            "SELECT r.*, b.source AS run_source FROM kth_records r "
            "LEFT JOIN batch_runs b ON b.id=r.run_id ORDER BY r.id DESC LIMIT ?",
            (limit,))
    return [dict(row) for row in cur.fetchall()]


def recent_runs(limit=20):
    conn = get_conn()
    cur = conn.execute(
        "SELECT * FROM batch_runs ORDER BY id DESC LIMIT ?", (limit,))
    return [dict(row) for row in cur.fetchall()]


def latest_metrics(limit=200):
    """每个 metric 取最新一条（按 id 去重），保持 id 升序便于前端渲染。"""
    conn = get_conn()
    cur = conn.execute(
        "SELECT m.* FROM bench_metrics m JOIN ("
        "  SELECT metric, MAX(id) AS mid FROM bench_metrics GROUP BY metric"
        ") t ON m.id=t.mid ORDER BY m.id ASC LIMIT ?", (limit,))
    return [dict(row) for row in cur.fetchall()]


def count_records():
    conn = get_conn()
    return conn.execute("SELECT COUNT(*) FROM kth_records").fetchone()[0]
