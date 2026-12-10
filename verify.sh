#!/usr/bin/env bash
# 五条/七条验收一键门禁：干净重建 -> 原有 C 自检 -> 新内核 C 自检 ->
# 堆插桩检查 -> Python 单测与 HTTP 契约 -> 任务书逐条验收（落库+报告）。
# 任一步失败立即非零退出；平台“验证”脚本或人工均可直接执行本文件。
set -euo pipefail
cd "$(dirname "$0")"

echo "########## [1/5] 干净构建（plain, -O2） ##########"
make clean
make all

echo "########## [2/5] 原有 60+ 模板 C 自检 ##########"
./build/plain/test_perf1 | tail -n 3

echo "########## [3/5] fsort 内核自检 + 堆占用插桩 ##########"
./build/plain/test_fsort --check
./build/plain/heap_check | tail -n 1

echo "########## [4/5] Python 绑定/DB 单测 + 服务 HTTP 契约 ##########"
python3 -I -m unittest discover -s tests -p 'test_*.py' -v

echo "########## [5/5] 任务书七条验收（四点矩阵 + SQLite 基准表 + 报告） ##########"
python3 -I bench/sort_acceptance.py

echo "########## verify.sh: 全部门禁通过 ##########"
