# -*- coding: utf-8 -*-
"""sortdb —— 排序批处理的 SQLite 基准表（标准库，无外部依赖）。

两张表：
  sort_batches    每批一行：规模/形态/算法/比较次数/各段耗时/封送次数/堆占用；
                  bench/sort_acceptance.py 的四点矩阵与 server/app.py 的
                  POST /api/sort 都写这张表，前端 GET /api/batches 读它。
  sort_acceptance 验收脚本每条判据一行（含报告 JSON 路径）。

数据库默认 data/sort_baseline.db，可用环境变量 SORT_DB 覆盖（测试用临时库）。
"""
import os
import sqlite3
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.environ.get("SORT_DB") or os.path.join(ROOT, "data", "sort_baseline.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sort_batches (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    ts                 TEXT    NOT NULL,
    batch_no           INTEGER,
    n                  INTEGER NOT NULL,
    pattern            TEXT,
    algorithm          TEXT    NOT NULL,
    comparisons        INTEGER NOT NULL DEFAULT 0,
    cmp_per_n          REAL    NOT NULL DEFAULT 0,
    sort_us            REAL    NOT NULL,
    total_us           REAL,
    marshal_in_us      REAL,
    marshal_out_us     REAL,
    marshal_crossings  INTEGER NOT NULL DEFAULT 2,
    ffi_calls          INTEGER NOT NULL DEFAULT 1,
    heap_extra_bytes   INTEGER NOT NULL DEFAULT 0,
    heap_ratio         REAL    NOT NULL DEFAULT 0,
    correct            INTEGER NOT NULL DEFAULT 1,
    source             TEXT    NOT NULL DEFAULT 'acceptance',
    note               TEXT
);
CREATE INDEX IF NOT EXISTS idx_sort_batches_point
    ON sort_batches(n, pattern, source, ts);

CREATE TABLE IF NOT EXISTS sort_acceptance (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    cid         TEXT NOT NULL,
    name        TEXT NOT NULL,
    ok          INTEGER NOT NULL,
    detail      TEXT,
    report_json TEXT
);
"""

BATCH_COLS = ["ts", "batch_no", "n", "pattern", "algorithm", "comparisons",
               "cmp_per_n", "sort_us", "total_us", "marshal_in_us",
               "marshal_out_us", "marshal_crossings", "ffi_calls",
               "heap_extra_bytes", "heap_ratio", "correct", "source", "note"]


def connect(path=None):
    """打开（必要时建表）数据库，返回 Row 工厂连接。"""
    path = path or DB_PATH
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def insert_batch(conn, **r):
    """插入一条批次基准记录，返回行 id。缺省时间戳。"""
    r.setdefault("ts", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    vals = [r.get(c) for c in BATCH_COLS]
    placeholders = ",".join("?" for _ in BATCH_COLS)
    cols = ",".join(BATCH_COLS)
    cur = conn.execute(
        "INSERT INTO sort_batches (%s) VALUES (%s)" % (cols, placeholders), vals)
    conn.commit()
    return cur.lastrowid


def insert_acceptance(conn, checks, report_json=None):
    """把验收脚本的 CHECKS（[{id,name,ok,detail}]）逐条落表。"""
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for c in checks:
        conn.execute(
            "INSERT INTO sort_acceptance(ts,cid,name,ok,detail,report_json)"
            " VALUES (?,?,?,?,?,?)",
            (ts, c["id"], c["name"], 1 if c["ok"] else 0, c.get("detail", ""),
             report_json))
    conn.commit()


def recent_batches(conn, limit=100, source=None):
    """最近的批次记录（前端表格用）。"""
    sql = "SELECT * FROM sort_batches"
    args = []
    if source:
        sql += " WHERE source=?"
        args.append(source)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(int(limit))
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def latest_points(conn):
    """每个 (n, pattern, source) 取最近一条，供四点面板展示。"""
    rows = conn.execute("""
        SELECT b.* FROM sort_batches b
        WHERE b.id = (SELECT MAX(id) FROM sort_batches
                       WHERE n=b.n AND IFNULL(pattern,'')=IFNULL(b.pattern,'')
                         AND source=b.source)
        ORDER BY b.n, b.pattern, b.source
    """).fetchall()
    return [dict(r) for r in rows]


def summary(conn):
    """总量统计 + 各规模最佳排序耗时（验收/前端总览用）。"""
    total = dict(conn.execute(
        "SELECT COUNT(*) AS batches, COALESCE(SUM(n),0) AS total_rows,"
        " COALESCE(SUM(comparisons),0) AS total_comparisons,"
        " MIN(sort_us) AS min_sort_us FROM sort_batches").fetchone())
    by_n = [dict(r) for r in conn.execute("""
        SELECT n, COUNT(*) AS rows_batches,
               MIN(sort_us) AS best_sort_us,
               AVG(sort_us) AS avg_sort_us,
               MAX(cmp_per_n) AS max_cmp_per_n,
               MAX(heap_ratio) AS max_heap_ratio
        FROM sort_batches GROUP BY n ORDER BY n
    """).fetchall()]
    acc = [dict(r) for r in conn.execute("""
        SELECT cid, name, ok, detail, ts FROM sort_acceptance a
        WHERE id IN (SELECT MAX(id) FROM sort_acceptance GROUP BY cid)
        ORDER BY cid
    """).fetchall()]
    return {"total": total, "by_n": by_n, "acceptance_latest": acc,
            "acceptance_all_pass": bool(acc) and all(r["ok"] for r in acc)}
