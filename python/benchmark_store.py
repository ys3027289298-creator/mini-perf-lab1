# -*- coding: utf-8 -*-
"""基准表的结构与读写：每批两段归并的条数与耗时。

前端通过 server.py 的只读接口读这张表（GET /batches、GET /stats）。
独立出来是为了让跑基准与起服务两边共用同一份表定义。
"""
import os
import sqlite3
import time

# 基准表默认落在仓库的 bench/ 目录，跑基准与服务端共用同一份文件
DB_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "bench", "benchmark.db",
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS merge_benchmark (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_no      INTEGER NOT NULL,        -- 第几批
    n_a           INTEGER NOT NULL,        -- 第一段条数
    n_b           INTEGER NOT NULL,        -- 第二段条数
    n             INTEGER NOT NULL,        -- 本批并了多少条（n_a + n_b）
    elapsed_us    REAL    NOT NULL,        -- 合并本身耗时（微秒，C 侧）
    marshal_in_us REAL,                    -- 入站整批封送耗时
    marshal_out_us REAL,                   -- 出站整批封送耗时
    created_at    REAL    NOT NULL         -- unix 时间戳
);
"""


class BenchmarkStore(object):
    """基准表的薄封装。连接按次创建，配合 ThreadingHTTPServer 使用。"""

    def __init__(self, path=DB_PATH):
        self.path = path
        parent = os.path.dirname(os.path.abspath(path))
        if parent and not os.path.isdir(parent):
            os.makedirs(parent, exist_ok=True)
        conn = self._connect()
        try:
            conn.execute(SCHEMA)
            conn.commit()
        finally:
            conn.close()

    def _connect(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def record(self, batch_no, n_a, n_b, elapsed_us,
               marshal_in_us=None, marshal_out_us=None):
        conn = self._connect()
        try:
            cur = conn.execute(
                "INSERT INTO merge_benchmark"
                "(batch_no,n_a,n_b,n,elapsed_us,marshal_in_us,marshal_out_us,created_at)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (batch_no, n_a, n_b, n_a + n_b, elapsed_us,
                 marshal_in_us, marshal_out_us, time.time()),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()

    def recent(self, limit=50):
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM merge_benchmark ORDER BY id DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def stats(self):
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS batches, COALESCE(SUM(n),0) AS total_rows, "
                "AVG(elapsed_us) AS avg_us, MIN(elapsed_us) AS min_us, "
                "MAX(elapsed_us) AS max_us FROM merge_benchmark"
            ).fetchone()
            return dict(row)
        finally:
            conn.close()
