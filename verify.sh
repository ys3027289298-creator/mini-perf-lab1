#!/usr/bin/env bash
# 五条验收一键门禁：干净重建 -> 原有 C 自检 -> 新排序正确性 -> 堆峰值插桩 -> Python 五条验收。
# 任一步失败立即非零退出；平台“验证”脚本或人工均可直接执行本文件。
set -euo pipefail
cd "$(dirname "$0")"

echo "########## [1/3] 干净构建（plain, -O2） ##########"
make clean
make all

echo "########## [2/3] C 层测试 + 堆峰值检查 ##########"
./build/plain/test_perf1 | tail -n 3
./build/plain/test_fast
./build/plain/heap_check

echo "########## [3/3] 五条验收（Python 口径） ##########"
python3 -I bench/accept_criteria.py

echo "########## verify.sh: 全部门禁通过 ##########"
