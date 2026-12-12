#!/usr/bin/env bash
#
# verify.sh —— p1_is_sorted 任务书一键验收门禁。
#
# 覆盖任务要求的五样（一条不落）：
#   1. 乱序返回 0（开头 / 中间 / 末尾注入 + 随机序列 + 小规模 fuzz）；
#   2. 升序返回 1（n = 24,000,000）；
#   3. 全部相同时返回 1；
#   4. 只有一个数时返回 1（另带空序列）；
#   5. 两千四百万个 int 判一遍 best-of-21 <= 9 ms（C 与 Python/ctypes 双路硬门禁）。
#
# 流程：release 构建 + make test（含五样与 SIMD 块边界 fuzz）
#       -> ASan/UBSan 构建 + 自检 -> C 24M 性能门禁
#       -> Python/ctypes 零拷贝验收；报告落盘 artifacts/is_sorted_acceptance_report.txt。
# 任一步失败立即非零退出；平台验证或人工均可直接执行： ./verify.sh
set -euo pipefail
cd "$(dirname "$0")"

ART=artifacts
mkdir -p "$ART" build
REPORT="$ART/is_sorted_acceptance_report.txt"
: > "$REPORT"

say() { printf '%s\n' "$@" | tee -a "$REPORT"; }
stage() { say ""; say "########## $* ##########"; }

{
  echo "p1_is_sorted 验收报告"
  echo "时间(UTC): $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  echo "主机: $(uname -a)"
  echo "CPU: $(grep -m1 'model name' /proc/cpuinfo | sed 's/^model name[[:space:]]*: //')"
  echo "在线逻辑核: $(nproc)；负载: $(cat /proc/loadavg)"
  echo "gcc: $(gcc --version | head -1)"
} | tee "$REPORT"

stage "[1/4] release(-O2) 构建 + make test（五样判据 + 边界 fuzz）"
make clean
make test 2>&1 | tee -a "$REPORT"

stage "[2/4] ASan/UBSan 干净构建 + make test MODE=asan"
make test MODE=asan 2>&1 | tee -a "$REPORT"

stage "[3/4] C 验收台：真实导出符号 p1_is_sorted，24M best-of-21 硬门禁 9ms"
gcc -D_POSIX_C_SOURCE=200809L -std=c11 -Wall -Wextra -O2 -Iinclude \
    bench/bench_is_sorted.c build/plain/perf1.o -o build/plain/bench_is_sorted
./build/plain/bench_is_sorted 24000000 21 2>&1 | tee -a "$REPORT"

stage "[4/4] Python/ctypes 验收：array('i') 零拷贝，五样 + 9ms 门禁"
python3 -I bench/bench_is_sorted.py 2>&1 | tee -a "$REPORT"

say ""
say "全部验收通过：五样判据齐全；24,000,000 int 判定 best <= 9ms（C 与 ctypes 双路）。"
say "报告: $REPORT"
