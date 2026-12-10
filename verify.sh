#!/usr/bin/env bash
# 旋转任务一键验收门禁：干净重建 -> 原有 lab1 C 自检（防回归）->
# 旋转 C 穷举自检 + 堆插桩 -> Python 正确性/封送/服务端闭环 ->
# 九档规模扫描（含 2k/1M 硬预算）-> 11 条需求权威验收并生成报告。
# 任一步失败立即非零退出；平台验证脚本或人工均可直接执行： ./verify.sh
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"

echo "########## [1/5] 干净构建（plain, -O2） ##########"
make clean
make all

echo "########## [2/5] C 层：lab1 原自检 + 旋转穷举对拍 + 堆占用插桩 ##########"
./build/plain/test_perf1 | tail -n 4
./build/plain/test_rotate | tail -n 3
./build/plain/heap_check_rotate | tail -n 8

echo "########## [3/5] Python 层：9500 项正确性 / 两次封送 / 服务端闭环 ##########"
"$PY" -I tests/test_rotate_py.py | tail -n 3
"$PY" -I tests/marshal_check_rotate.py | tail -n 3
"$PY" -I tests/test_server_rotate.py | tail -n 3

echo "########## [4/5] 逐档规模扫描（2000..1,000,000，硬预算 + 落基准表） ##########"
"$PY" -I bench/scale_sweep_rotate.py

echo "########## [5/5] 11 条需求权威验收（含 1 亿档）并写报告 ##########"
"$PY" -I bench/bench_accept_rotate.py

echo
echo "########## verify.sh: 全部门禁通过 ##########"
echo "验收报告：bench/acceptance_rotate_report.txt"
echo "启动服务与前端：make serve  （或 python3 -I bench/run_rotate_server.py）"
