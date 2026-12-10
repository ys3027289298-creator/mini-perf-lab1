#!/usr/bin/env bash
# 快排任务一键验收门禁：干净重建 -> lab1 原自检（防回归）-> 快排 C 穷举对拍 +
# 堆插桩 -> Python 正确性 / 两次封送 / 服务端闭环 -> 九档规模扫描（落基准表）
# -> 任务书全部验收条目权威判定并生成报告。
# 任一步失败立即非零退出；平台验证脚本或人工均可直接执行： ./verify.sh
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"

echo "########## [1/6] 干净构建（plain, 快排内核 -O3） ##########"
make clean
make all

echo "########## [2/6] C 层：lab1 六十余例程回归 + 快排对拍 + 堆占用插桩 ##########"
./build/plain/test_perf1 | tail -n 2
./build/plain/test_quick_fast | tail -n 3
./build/plain/heap_check_quick | tail -n 4

echo "########## [3/6] Python 层：307 项正确性 / 两次封送 / 服务端闭环 ##########"
"$PY" -I tests/test_quick_py.py | tail -n 2
"$PY" -I tests/marshal_check_quick.py | tail -n 2
"$PY" -I tests/test_server_quick.py | tail -n 2

echo "########## [4/6] 九档规模扫描（2000..1,000,000，硬预算 + 落 SQLite 基准表） ##########"
"$PY" -I bench/scale_sweep_quick.py

echo "########## [5/6] 任务书验收条目权威判定（含 1M 六分布）并写报告 ##########"
"$PY" -I bench/accept_quick.py

echo "########## [6/6] ASan/UBSan 构建与快排对拍（内存安全留证） ##########"
make MODE=asan all >/tmp/quick_asan_build.log 2>&1
./build/asan/test_perf1 | tail -n 1
./build/asan/test_quick_fast | tail -n 1
echo "ASan/UBSan 快排对拍通过（heap_check 按设计只在 plain 模式运行）"

echo
echo "########## verify.sh: 全部门禁通过 ##########"
echo "验收报告：bench/acceptance_quick_report.txt"
echo "机器结果：artifacts/acceptance_quick.json"
echo "启动服务与前端：make serve  （或 python3 -I bench/run_quick_server.py）"
