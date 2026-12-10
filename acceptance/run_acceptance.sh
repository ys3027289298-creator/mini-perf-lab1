#!/usr/bin/env bash
# =============================================================================
# run_acceptance.sh —— 区间和（前缀和 + 整批两次封送）题面一键验收
#
# 逐条对应题面“要交的线”：
#   L1 一万次求整批只过两次封送  -> tests/test_rs.py（绑定层 FFI 计数，
#                                  K=100/10000/50000 均为 build 1 + batch 1）
#   L2 两千条里单次 <= 10 ns      -> bench/bench_rs.c G1（真实 p1_rs_query ABI，
#                                  11 轮中位数，本机实测 ~0.9–1.9 ns）
#   L3 一百万条里单次 <= 10 ns    -> G2（随机端点池，比固定热查询更严，
#                                  本机实测 ~1.5–2.2 ns）
#   L4 加速比 >= 400 倍           -> bench/bench_rs.py 汇总：题面 40us 基线 /
#                                  新内核最差中位 ≈ 1.8 万倍；同机万次旧包装
#                                  vs 新端到端也在数百倍量级
#   L5 与逐项相加完全一致         -> tests/test_rs.c 73,950 项对拍（含旧
#                                  p1_range_sum）+ test_rs.py 11,088 差分区间
#                                  + 服务一万区间全量对拍 + 六档规模总量核对
#   L6 空区间返回零               -> C/Python/HTTP 三层固定向量
#   L7 数组一路加到一亿都达标     -> G3 六档 2k..1e8：全部建表/总量/批量精确，
#                                  1e8 热查询 ~0.8–1.4 ns、万区间批 ~8 ns/q
# 另含：原始脚手架 test_perf1 不回归、ASan+UBSan 同源测试、
#       服务端链路（SQLite rs_batch/rs_item 统计表 + HTTP + 前端）集成测试
#       与真实进程冒烟。
#
# 用法：bash acceptance/run_acceptance.sh
# 任一阶段失败立即非零退出；机器繁忙时计时轮次的离散已由多轮中位数覆盖，
# 两条 10ns 门限有 5 倍以上裕量。
# =============================================================================
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PY="${PY:-python3}"
OUT="$ROOT/artifacts/acceptance"
LOGD="$ROOT/build/accept"
SMOKE_PORT="${SMOKE_PORT:-18097}"
mkdir -p "$OUT" "$LOGD" "$ROOT/build/srv-smoke"

line() { printf '\n======================================================================\n'; echo "== $*"; printf '======================================================================\n'; }

{
  echo "# acceptance run: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "# host: $(uname -srm)"
  echo "# compiler: $(gcc --version | head -1)"
  echo "# cpu: $(grep -m1 'model name' /proc/cpuinfo | cut -d: -f2 | sed 's/^ //')"
  echo "# loadavg: $(cat /proc/loadavg)"
} | tee "$OUT/env.txt"

line "1/9 清理并全量构建（make clean && make all，含 libperf1.so + 两个 C 测试）"
make clean
make all

line "2/9 原始脚手架回归（test_perf1：六十余个模板不破坏）"
./build/plain/test_perf1 | tail -2

line "3/9 C 正确性：test_rs（73,950 项：全区间枚举对拍旧基线 + fuzz + 极值 + 批量）"
./build/plain/test_rs | tee "$OUT/test_rs_c.txt"

line "4/9 ASan + UBSan 同源构建并运行 test_rs"
make MODE=asan all >/dev/null
ASAN_OPTIONS=detect_leaks=1:abort_on_error=0 ./build/asan/test_rs | tee "$OUT/test_rs_asan.txt"
./build/asan/test_perf1 | tail -1

line "5/9 Python/ctypes 差分 + 封送计数（test_rs.py）"
"$PY" -I tests/test_rs.py 2>&1 | tee "$OUT/test_rs_py.txt" | tail -8

line "6/9 服务端链路集成（HTTP + SQLite 统计表 + 前端 + 一万区间对拍）"
"$PY" -I tests/test_rs_server.py 2>&1 | tee "$OUT/test_rs_server.txt" | grep -E '^==|ALL PASS|FAIL'

line "7/9 C 权威性能闸门（G1/G2/G3 + 规模扫描到 1e8 + JSON）"
make accept-bin
# 顶层已开 pipefail：闸门失败会经 tee/grep 管道让本脚本非零退出
./build/accept/bench_rs --gate --json-out "$LOGD/bench_rs.json" 2>&1 | tee "$LOGD/bench_rs.gate.log" \
  | grep -E '^\[G|^  median|^GATE|^SUMMARY|^  ROW scale n=(2000|1000000|100000000) '

line "8/9 Python 基准与七条硬线汇总判定（bench_rs.py -> artifacts/acceptance/range_sum_report.json）"
RS_C_JSON="$LOGD/bench_rs.json" "$PY" -I bench/bench_rs.py 2>&1 | tee "$OUT/bench_rs_py.txt" | tail -22

line "9/9 真实服务进程冒烟（server/rs_service.py + HTTP 入库/取批/前端页面）"
# 注意：阶段 1 的 make clean 会删掉整个 build/，这里必须重新建冒烟目录。
mkdir -p "$ROOT/build/srv-smoke"
SMOKE_DB="$ROOT/build/srv-smoke/rs_smoke.db"
rm -f "$SMOKE_DB" "$SMOKE_DB"-wal "$SMOKE_DB"-shm
RS_HOST=127.0.0.1 RS_PORT="$SMOKE_PORT" RS_DB="$SMOKE_DB" \
  "$PY" -I server/rs_service.py >"$ROOT/build/srv-smoke/server.log" 2>&1 &
SRV_PID=$!
cleanup() { kill "$SRV_PID" 2>/dev/null || true; wait "$SRV_PID" 2>/dev/null || true; }
trap cleanup EXIT
ready=0
for _ in $(seq 1 60); do
  if "$PY" -I -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:$SMOKE_PORT/api/health', timeout=1)" 2>/dev/null; then
    ready=1; break
  fi
  sleep 0.25
done
if [ "$ready" != 1 ]; then
  echo "服务未就绪，日志："; cat "$ROOT/build/srv-smoke/server.log"; exit 1
fi
SMOKE_PORT="$SMOKE_PORT" "$PY" -I - <<'PYEOF'
import json, os, urllib.request
port = int(os.environ["SMOKE_PORT"])
base = "http://127.0.0.1:%d" % port

def call(method, path, obj=None):
    data = json.dumps(obj).encode() if obj is not None else None
    req = urllib.request.Request(base + path, data=data,
                                 headers={"Content-Type": "application/json"}, method=method)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode())

h = call("GET", "/api/health")
assert h["ok"] and "p1_rs" in h["impl"], h
# 内置 demo 数据集上跑 2000 区间真实批次（一次 batch FFI，结果落库）
b = call("POST", "/api/datasets/demo-2000/stress", {"k": 2000, "seed": 11})
assert b["k"] == 2000 and len(b["sums"]) == 2000 and b["ffi_calls_this_batch"] == 1, b
d = call("GET", "/api/batches/" + b["batch_id"])
assert d["k"] == 2000 and len(d["items"]) == 2000, d
# 自定义数据集 + 空区间
ds = call("POST", "/api/datasets", {"id": "smoke-1", "values": [3, 1, 4, 1, 5, 9]})
assert ds["n"] == 6, ds
b2 = call("POST", "/api/datasets/smoke-1/batches", {"intervals": [[0, 6], [2, 2], [1, 4]]})
assert b2["sums"] == [23, 0, 6], b2["sums"]  # 3+1+4+1+5+9=23；空区间=0；[1,4)=1+4+1=6
page = urllib.request.urlopen(base + "/", timeout=10).read().decode("utf-8")
assert "区间和统计" in page and "rs_batch" in page, "前端页面缺失关键内容"
print("server smoke OK: health=%s stress_batch=%s k=%d elapsed=%.1fus "
      "ns/q=%.2f ffi=%d; custom empty-interval sums=%s; frontend=%dB"
      % (h["impl"], b["batch_id"], b["k"], b["elapsed_us"],
         b["ns_per_query_python_api"], b["ffi_calls_this_batch"], b2["sums"], len(page)))
PYEOF
cleanup
trap - EXIT

line "ACCEPTANCE ALL PASS"
echo "证据目录：$OUT"
echo "  - range_sum_report.json   七条硬线逐条判定（含 C 闸门全部测量）"
echo "  - test_rs_c.txt / test_rs_asan.txt / test_rs_py.txt / test_rs_server.txt"
echo "  - bench_rs_py.txt         Python 层基准与七线汇总表"
echo "  - ../build/accept/bench_rs.gate.log  C 闸门 GATE/ROW 原始记录"
echo "  - env.txt                 运行环境与负载"
grep -E '^\s+\[PASS\] L' "$OUT/bench_rs_py.txt" || true
