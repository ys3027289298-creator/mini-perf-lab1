# mini-perf-lab1

排序与查找，六十余个慢实现 + ctypes 绑定 + 基线（`src/perf1.c` / `python/perf1.py`）。

本轮在同一仓库交付**区间和专题**：把“每条区间逐元素累加、一万次查询过一万次
封送”的旧路径，换成 **int64 前缀和 + 整批一次 FFI** 的 `p1_rs` 引擎，并配齐
C/Python/HTTP 三层正确性测试、C 性能闸门、一键验收脚本与服务端落库链路。

```bash
make test                 # 原始 test_perf1 + C test_rs + Python 差分/封送测试
make bench                # 原始 bench.py 基线 + bench_rs.py 七线汇总
make accept               # = bash acceptance/run_acceptance.sh（九阶段一键验收）
bash acceptance/run_acceptance.sh
bash server/run.sh        # http://127.0.0.1:18097 区间和统计服务 + 前端
```

仅依赖 gcc / python3 标准库 / ctypes / sqlite3，无第三方包。

---

## 题面七条线与本机实测（2026-12-11，Ryzen 7 9700X / WSL2 / gcc 13.3）

题面：两千条里一段区间的和旧路径要约 40 µs；前缀和 O(1) 只要约 2 ns。
一万个区间逐条调用要过一万次封送。要交的线与 `acceptance/run_acceptance.sh`
的最终实测（`artifacts/acceptance/range_sum_report.json`、
`build/accept/bench_rs.gate.log`）：

| # | 要交的线 | 门限 | 本机实测（验收轮，11 轮中位数） | 证据 |
|---|---|---|---|---|
| L1 | 一万次求整批只过两次封送 | 恰好 2 次 FFI | `p1_rs_build`×1 + `p1_rs_batch`×1 = **2**；K=100/10000/50000 次数不变；旧逐条路径对照实测 K=10000 次 FFI | `tests/test_rs.py` [3] |
| L2 | 两千条里单次查询 | ≤ 10 ns | **0.981 ns**（min 0.937），真实 `p1_rs_query` ABI | `bench_rs.c` G1 |
| L3 | 一百万条里求一次 | ≤ 10 ns | **1.626 ns**（min 1.390），随机端点池（比固定热查询更严，8 MB 前缀在 L3） | G2 |
| L4 | 加速比 | ≥ 400× | 题面基线 40 µs / 最差闸门 1.626 ns = **24,597×**；同机实测旧包装中位 94.2 µs 口径 = 57,918×；万次端到端旧包装 1064 ms vs 新“建表+整批” 0.626 ms = **1701×**（含 Python 数组构造与装箱） | `bench/bench_rs.py` |
| L5 | 与逐项相加完全一致 | 0 差异 | C **73,950** 项检查（全区间枚举对拍旧 `p1_range_sum` + 20 组 fuzz + INT32 极值/大 n），ASan+UBSan 干净；Python **28** 项检查含 **11,088** 个随机差分区间；HTTP 一万区间对拍 `sum(slice)` 0 差异；六档规模总量/批量逐一对拍 | `tests/test_rs.c`、`test_rs.py`、`test_rs_server.py` |
| L6 | 空区间返回零 | — | 2001 个 `l==r` 查询 + 批量空区间 + HTTP `[2,2)` 均为 0；`n=0` 亦安全 | 三层测试 |
| L7 | 数组一路加到一亿 | 各线保持 | n=2k…1e8 六档全部建表成功、总量精确、批量精确；1e8 建表 580 ms、前缀堆 762.9 MiB、RSS 1150 MB；1e8 热查询 **1.184 ns**，万区间批 **10.5 ns/query**（较空闲一轮 8.31） | G3 + scale ROW |

验收轮机器同时跑着十余个并行任务（loadavg ~3–7），两条 10 ns 硬门仍有
6–10 倍裕量；脚本对计时取多轮中位数，任一硬线失败即非零退出。

### 规模扫描明细（C 闸门最终轮）

| n | 建表 ms | 前缀堆 MiB | 热查询 ns | 随机池 ns（min） | 万区间批 ns/query | 精确 |
|---:|---:|---:|---:|---:|---:|:---:|
| 2,000 | 0.001 | 0.02 | 1.06 | 0.84 (0.82) | 0.55 | OK |
| 10,000 | 0.005 | 0.08 | 0.80 | 0.94 (0.85) | 0.38 | OK |
| 100,000 | 0.025 | 0.76 | 0.82 | 0.91 (0.86) | 0.69 | OK |
| 1,000,000 | 0.538 | 7.63 | 0.81 | 1.27 (1.15) | 0.80 | OK |
| 10,000,000 | 39.6 | 76.3 | 0.80 | 6.65 (6.47) | 6.45 | OK |
| 100,000,000 | 580.4 | 762.9 | 1.18 | 27.7 (14.1) | 10.51 | OK |

口径说明：`热查询` 是同一合法区间在紧循环里重复（前缀单元常驻缓存，对应题面
“两纳秒”）；`随机池` 是 65536 个随机端点循环访问（吞吐口径），n=1e8 时
763 MB 前缀超出 L3、落到 DRAM，单点随机延迟约几十 ns 是硬件层级事实，
但 O(1) 公式不变、相对旧的区间扫描（亿级数组上每区间平均数千万次加法）
仍是上万倍差距；服务端真实形态是 `p1_rs_batch` 紧循环批量，1e8 档实测
约 8–11 ns/query（内存级并行摊薄延迟）。

## 设计与语义契约

```
pref[0] = 0
pref[i+1] = pref[i] + (int64)a[i]      # 单趟顺序累加，与旧 long 累加同序列
sum(a[lo..hi)) = pref[hi] - pref[lo]   # O(1)，两次 64 位读 + 一条减
```

- 输入元素是仓库一贯的有符号 32 位 `int`；前缀用 `int64_t`。n ≤ 1e8 时
  任意区间和绝对值 ≤ 1e8 × 2³¹ ≈ 2.15e17 < 2⁶³，**整数运算无溢出、无舍入**，
  因此与 Python 任意精度 `sum(data[l:r])`、旧 `p1_range_sum` 的 `long` 顺序
  累加逐值相等（测试用 INT32 极值交替数据专门跨过 2³¹ 验证）。
- 半开区间 `[lo, hi)`；`lo == hi` 空区间自然得 0；`lo > hi`、`hi > n`、
  空表/空指针等非法情形 C 接口一律返回 0（与旧基线拒绝口径一致，不夹取、
  不崩溃）；HTTP 层对非法端点返回 400。
- 内存：每张表只有**一次** malloc（句柄 + `(n+1)` 个 int64 前缀同块，
  `p1_rs_bytes()` 可查）；`p1_rs_query` / `p1_rs_batch` 热路径**零堆分配**，
  结果缓冲由调用方持有。前缀宽度 8 B 是“逐值精确 + O(1)”的必要代价
  （相对 int32 输入为 2× 字节数；服务端统计表同样用 BIGINT）。

## 封送模型（为什么是两次）

旧 `python/perf1.py::range_sum` 每次调用都 `(c_int*n)(*seq)` 重建输入数组并
过一次 ctypes；一万个区间 = 一万次 FFI 进入，且 C 内还要逐元素扫区间。

新路径（`python/range_sum.py`，复用同一个 `libperf1.so`）：

1. `RangeSumTable(data)` → `p1_rs_build`：输入整块经 `array('i')` +
   `from_buffer` 零拷贝进 C，建前缀表，句柄与前缀常驻原生堆——对应服务端
   “数据集加载/统计路径初始化”，数据集只建一次；
2. `table.batch_pairs(pairs)` → `p1_rs_batch`：一万个端点用 `array('Q')`
   整块构造、`from_buffer` 零拷贝传入，结果写 `array('q')` 后一次 `list()`
   装箱，**整批只有一次 FFI**。

从原始数组算起的一万区间整批流程恰好 **2 次 FFI 进入**；表常驻后每个请求批
只新增 1 次 `p1_rs_batch`（入参/出参两个方向的批量封送都在这一次调用内）。
`range_sum.FFI_CALLS` / `reset_call_counter()` 是绑定层真实进入计数，
`tests/test_rs.py` 动态核对，不依赖静态猜测。

## 代码地图

| 文件 | 作用 |
|---|---|
| `include/p1_rs.h` | 前缀表 ABI：`p1_rs_build/free/n/bytes/query/batch` + 内联热核 `p1_rs_pref_sum` |
| `src/p1_rs.c` | 单块分配建表、O(1) 查询、带兜底的整批查询、顺序参考实现 |
| `python/range_sum.py` | ctypes 绑定、`RangeSumTable`（array 零拷贝）、FFI 计数、`range_sums()` 便捷入口 |
| `python/perf1.py` | 旧基线保持不动；末尾追加 `perf1.rs_table()` / `perf1.rs_range_sums()` 惰性入口 |
| `tests/test_rs.c` | C 正确性：73,950 项对拍（含旧基线、全区间枚举、fuzz、极值、批量、n=0） |
| `tests/test_rs.py` | Python 差分 + 封送计数（K=100/10k/50k）+ 旧万次对照 |
| `tests/test_rs_server.py` | 真实 HTTP（端口 0）+ SQLite + 前端 + 万区间对拍，26 项 |
| `bench/bench_rs.c` | C 权威闸门：G1/G2/G3、规模扫描、批量/旧基线对比、`--json-out` |
| `bench/bench_rs.py` | Python 层基准 + 读 C 闸门 JSON + 七线汇总判定 → `artifacts/acceptance/range_sum_report.json` |
| `server/rs_service.py` | stdlib HTTP + sqlite3 统计服务（数据集/批次/压测/历史/明细/健康） |
| `server/static/index.html` | 无依赖前端：数据集选择、单区间、万区间压测、批次历史与明细表 |
| `server/run.sh` | 服务启动脚本（`RS_HOST/RS_PORT/RS_DB` 可覆盖，默认 127.0.0.1:18097） |
| `acceptance/run_acceptance.sh` | 九阶段一键验收，任一失败即非零退出，证据落 `artifacts/acceptance/` |
| `Makefile` | 新增 `p1_rs.o`（`-O3 -march=native`）链入 `libperf1.so`、`test_rs`、`accept-bin`、`accept` 目标 |

## 服务端落地链路（统计路径 → 数据库统计表 → 前端接口）

```bash
bash server/run.sh                 # 默认 build/server/rs_stats.db，端口 18097
# 或：python3 -I server/rs_service.py --port 18097 --db /path/rs.db
```

- 启动自动注册内置 `demo-2000`（`(i*37)%1000`）数据集；`POST /api/datasets`
  注册自定义 int32 数组（一次 build FFI，前缀表常驻）。
- `POST /api/datasets/<id>/batches` `{"intervals":[[lo,hi],...]}`：一次
  `p1_rs_batch` 算完整批，事务写入统计表：
  - `rs_batch(batch_id, dataset_id, k, elapsed_ns, ffi_calls, kind, created_at)`
  - `rs_item(batch_id, idx, lo, hi, sum)`（每个区间一行，和为 BIGINT）
  - `rs_dataset(id, name, n, heap_bytes, created_at)`
- `POST /api/datasets/<id>/stress {"k":10000,"seed":7}`：服务端确定性造 K 个
  区间并走同一整批路径（验收/压测用）。
- `GET /api/batches?dataset_id=&limit=`、`GET /api/batches/<bid>`（含全部
  明细）、`GET /api/datasets`、`GET /api/health`（含 FFI 计数）。
- `GET /` 返回 `server/static/index.html`：选数据集、提交单区间、一键跑
  一万区间批（展示耗时/摊薄 ns/FFI 次数）、从数据库加载批次历史与明细。
- 集成测试 `tests/test_rs_server.py` 用端口 0 起真实服务 + 临时库，覆盖
  26 项（含非法参数 400/404、SQLite 落库行数、HTTP 万区间全量对拍）；
  `acceptance/run_acceptance.sh` 第 9 阶段再做真实进程冒烟。

## 单独运行

```bash
make build/plain/test_rs && ./build/plain/test_rs
make MODE=asan all && ./build/asan/test_rs
python3 -I tests/test_rs.py
python3 -I tests/test_rs_server.py
make build/accept/bench_rs && ./build/accept/bench_rs --gate --json-out build/accept/bench_rs.json
python3 -I bench/bench_rs.py
python3 -I - <<'PY'
import sys; sys.path.insert(0, "python")
from range_sum import RangeSumTable
with RangeSumTable([3,1,4,1,5,9]) as t:
    print(t.batch_pairs([(0,6),(2,2),(1,4)]))   # [23, 0, 6]
PY
```

原始 lab1 的 `make test`（`tests/test_perf1`，六十余个模板自检 `fails=0`）
与 `python3 bench/bench.py` 基线保持原样、不回归。
