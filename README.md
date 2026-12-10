# mini-perf-lab1

排序/查找/统计的教学性能实验室：第一批是 **60 余个故意写慢的 C 模板 + ctypes 绑定 + 基线 bench**（`src/perf1.c`、`python/perf1.py`、`bench/bench.py`）；第二批（perf lab 2）在同一仓库落地**服务端批处理高速排序路径** `fsort`：

- C 混合内核（有序探测 + 小数据插入 + 大批原地 MSD American-flag 基数，计数 introsort 兜底），**排序例程零堆分配**；
- 所有值比较收口到 C 侧计数比较器，比较次数可读数、可入库；
- ctypes 批量绑定：2000 条整批 list 路径**恰好两次批量封送 + 一次 C 入口**，次数与 n 无关；
- 七条验收门禁 `bench/sort_acceptance.py`，四点规模 2k/20k/200k/1M 全达标，产出 `artifacts/sort_acceptance.{json,md}`；
- SQLite 基准表 `data/sort_baseline.db`（`sort_batches` / `sort_acceptance`）；
- 标准库 HTTP 服务 + 单文件中文看板 `server/`：`GET /api/batches`、`GET /api/summary`、`POST /api/sort`，前端按接口看每批耗时与比较次数。

## 任务指标与实测（本机 WSL2 / gcc 13 -O2 / 16 CPU）

| 要求 | 门禁口径 | 实测（验收最佳样本，详见报告） |
|---|---|---|
| 2000 条整批只过两次封送 | list→`array('i')`（进）+ C 一次调用 + `tolist()`（出）；ctypes 入口探针计数 | 2 次封送、1 次 C 入口；2k/20k/200k/1M 恒定 |
| 排一次 ≤ 30 µs（n=2000） | `sort_buffer` 每轮重新装载，best-of-501，六形态最差 | 最差 ≈ 14–16 µs（余量 ~1.9×）；已有序 ≈ 2 µs |
| 100 万条 ≤ 50 ms | 同口径 best-of-21，六形态最差 | 最差 rand32 ≈ 17–20 ms（余量 ~2.5–2.9×） |
| 结果与升序完全一致 | 1328 个 Python 用例 + C 自检 312 组 + 24 矩阵点对 `sorted`/qsort | 0 不一致；ASan/UBSan + 3000 组模糊通过 |
| 比较次数 ≤ 20n | C `fs_cmp_count()` 四点×六形态 | 最大 cmp/n = 4.89（1M rand32，小桶插入）；有序=1.00 |
| 堆占用 ≤ 输入一成 | malloc 插桩 `tests/heap_check.c` 排序窗口 | 四点 malloc 增量 0、存活增量 0 B，ratio=0 |
| 四点都达标 + 有序输入满足前两条 | `bench/sort_acceptance.py` C1–C7 | **7/7 PASS** |

叙事基线对照（同一 mod37 数据）：旧 C 气泡排序 2000 条约 0.9–2.1 ms、比较量 n(n-1)/2 ≈ 200 万（题面按 n² 口径记四百万）；系统 libc qsort 计数回调约 1.77 万次比较（≈8.9/n）；fsort 六形态最差约 15 µs，对旧气泡约 **60×**。

> 计时随机器负载波动；验收一律取多轮最佳样本并同时报告中位数，判据只认最佳口径。复跑 `./verify.sh` 会在当前机器上重新生成全部数字与报告。

## 快速开始

```bash
make            # 构建 libperf1.so、libfsort.so 与 C 测试
make test       # 旧模板 C 自检 + fsort 自检（--check）+ 堆插桩检查
make fsbench    # 打印 fsort 四点×七形态的比较数/耗时表
make test-py    # 20 个 Python 单测 + HTTP 契约测试
make accept     # 七条验收：构建→矩阵→堆检查→落库→artifacts 报告
./verify.sh     # 一键全门禁（干净重建 + 全部测试 + 验收），任一步失败即非零退出
make serve      # 启动看板 http://127.0.0.1:8765/ （可用 --port/--db 改）
make bench      # 旧基线 bench/bench.py + fsort C 表
```

服务接口：

```bash
python3 server/app.py --host 127.0.0.1 --port 8765
curl -s http://127.0.0.1:8765/api/health
curl -s http://127.0.0.1:8765/api/summary        # 四点门禁 + 验收结论 + DB 汇总
curl -s "http://127.0.0.1:8765/api/batches?limit=100"
curl -s -X POST http://127.0.0.1:8765/api/sort \
     -H 'Content-Type: application/json' \
     -d '{"data":[3,1,2,-5,0,7,7],"return_result":true}'
```

## 新代码布局

| 路径 | 作用 |
|---|---|
| `include/fsort.h` / `src/fsort.c` | 高速排序内核：`fs_sort_i32`（生产入口）、`fs_introsort_i32`（对照内核）、`fs_cmp_reset/count`、`fs_selfcheck`；零堆分配 |
| `python/fsort.py` | ctypes 绑定与 `BatchSorter`：`sort_buffer`（零拷贝主路径）、`sort_list`（两次封送便捷路径）、`sort_i32` |
| `python/sortdb.py` | SQLite 基准表 `sort_batches` / `sort_acceptance`（`SORT_DB` 可覆盖路径） |
| `bench/sort_acceptance.py` | 任务书 C1–C7 验收，写 `artifacts/sort_acceptance.{json,md}` 并播种基准表 |
| `tests/test_fsort.c` | C 自检 + 四点七形态比较/耗时探针 + introsort 对照表 |
| `tests/heap_check.c` | dlsym malloc 插桩，证明排序窗口零堆分配 |
| `tests/test_fsort.py` / `tests/test_server.py` | 绑定/计数/封送/DB 单测与 HTTP 契约（unittest） |
| `server/app.py` / `server/static/index.html` | 标准库 HTTP 服务与单文件中文看板（门禁卡片、SVG 柱状图、试批、基准表） |
| `verify.sh` | 平台/人工可直接执行的一键门禁 |

## 内核为什么同时有 introsort 和基数

任务硬门是「比较次数 ≤ 20n + 辅助堆 ≤ 输入 10% + 2k ≤ 30 µs + 1M ≤ 50 ms」。
纯教科书 introsort 在逆序/近有序的特定枢轴序列下会触发堆排兜底，比较常数可能
贴近甚至超过 20n（探针实测过 21–23n 的种子）；而 int32 批次用保序键变换
（`k ^ 0x80000000`）做原地 MSD 基数，比较量只剩入口有序探测（有序输入恰 n−1）
与小桶插入（1M 随机实测 ≤ 4.9n），且全程栈上定长表、零 malloc。
因此生产入口按规模自适应：`n ≤ 64` 直接计数插入；更大批次先做有序探测，
非有序则走原地 American-flag 基数（含公共前缀跳过、≤32 小桶插入、
深度防御性 introsort 兜底）。计数 introsort 仍完整保留并导出，供
`tests/test_fsort.c` 与验收报告做同口径对照。

## 原有 lab 1 内容（保留）

`make test` 仍运行 `tests/test_perf1.c`，覆盖 `include/perf1.h` 中 60 余个
慢排序/查找/选择/去重/区间/集合/统计模板，全部与 `qsort` 对照。
`bench/bench.py` 是最初的基线剖面（bubble 2000 条 ≈ 2 ms、逐条/整批封送口径）。
