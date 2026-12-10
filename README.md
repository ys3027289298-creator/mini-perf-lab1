# mini-perf-lab1 · perf lab 2：第 K 小的极限选择 + 服务端统计路径

排序与查找实验仓（六十余个「故意最笨」的慢实现 + ctypes 绑定 + 基线）之上，
本阶段解决题面的第 K 小问题：

> 从两千条里取第十小，旧路径（拷贝整组 + 冒泡排序 + 逐次 ctypes 封送）要 ~1 ms 量级，
> 条数 2k→20k 耗时涨约 90–100 倍（O(n²)），C 侧拷贝与 ctypes 数组使峰值堆约为输入两倍、
> 调用结束才回落。要求：单次 ≤5 µs、100 条 ≤2 µs、100 万条 ≤20 ms、加速比 ≥500×、
> 与完整排序取第 k 个逐例一致（含两端边界与重复值）、整批只过两次封送、
> 选择相位堆占用 ≤ 输入两成；并把结果落到 SQLite 基准表，前端经接口查看每批的值。

交付：**C 零堆选择内核 + 整批一次原生调用的 ctypes 绑定 + stdlib HTTP 服务 + SQLite 基准库 + 无构建前端**。

```bash
make test        # 旧 60+ 例程自检 + test_kth + Python 绑定/HTTP 端到端（10 例）
make accept      # ★ 题面 7 道硬门权威验收（C 口径 + malloc 插桩），退出码即结论
make bench       # 旧基线 bench/bench.py（逐条封送的慢实现对照，保持原样）
make bench-kth   # Python/ctypes 口径基准 + 封送计数 + tracemalloc，写 artifacts/kth_bench.json
make seed-db     # 标准批次与验收指标写入 data/perf_lab.db
make serve       # 启动服务：http://127.0.0.1:8765/ （自动建库并播种标准批次）
```

`make test MODE=asan` 下 C 测试在 AddressSanitizer/UBSan 下全部通过（`fails=0`）。

---

## 验收对照（本机实测，Ryzen 7 9700X / Ubuntu 24.04 WSL2 / gcc 13.3 `-O2` / Python 3.12，单线程中位数）

权威门由 `bench/accept.c` 断言并写 `artifacts/accept_kth.json`（`make accept`，与 `libperf1.so`
同一份 `src/kth.c`、同一套 CFLAGS 编译）。下表为最终一次 `make accept` 的数字；
重复运行（含共享机其他负载）头条在 0.74–1.51 µs、加速比在 913–1222× 间波动，门限均有数量级余量。

| 题面要求 | 门限 | 实测（C 选择相位） | 判定 |
|---|---:|---:|:--:|
| 一百条取一次 | ≤ 2 µs | n=100：121–253 ns（中位数 209 ns） | ✅ |
| 两千条 k=10 取一次 | ≤ 5 µs（目标 2 µs） | classic 题面数据 **781 ns**（min 725）；random 825 ns | ✅ |
| 一百万条 | ≤ 20 ms | k=10 堆扫描 **0.203 ms**；中位数 k 走基数路径 0.796 ms | ✅ |
| 加速比（对旧 `p1_kth_smallest`） | ≥ 500× | 基线 0.713 ms / 新内核 781 ns = **913×**（min-pair 943×）；多次 975–1222× | ✅ |
| 正确性 | 与完整排序取第 k 个一致 | 7 种分布 × n=2000 **全 2000 个 k 穷举**；n≤128 全 k；大规格关键 k；Python 侧 3153 例对拍 | ✅ |
| 两端边界 / 重复 | 必须正确 | k=0、k=n−1、k=9/10、全相同、`i%7` 重复、`INT_MIN/INT_MAX` 交替均逐例一致 | ✅ |
| 整批封送 | 整批 2 次 | B=64 批：`p2_kth_batch` **1 次原生调用** + 1 个输入负载块 + 1 个输出块（审计计数） | ✅ |
| 堆占用 | ≤ 输入的 20% | 选择相位 malloc/calloc/realloc **0 次、存活增量 0 B**（n=2k/20k/1M 与 B=8 批量均是）；n=2000 预算 1600 B | ✅ |

Python/ctypes 绑定口径（数据已驻留 `array('i')`，含 ctypes 调用开销，`make bench-kth`）：
n=100 **0.599 µs**、n=2000 k=10 **1.230 µs**、n=1M **0.208 ms**、对旧 C 基线
**764×**（min-pair 632×）。B=64×2000 的整批工作负载：旧逐次路径 64 次原生调用、
wall 67.7 ms（≈1058 µs/批）；新整批路径 1 次调用、wall 7.86 ms（≈123 µs/批，含 Python 侧
拼包；C 批量内每批选择本身约 0.8–5 µs）。

旧路径的问题在本仓可直接复现：`make bench` 的 `kth`（n=2000）约 0.8 ms，
早期探针测得 Python 包装中位数 928 µs；n=20000 时 `perf1.kth` 中位数 **86 ms**
（C 冒泡核约 109 ms）——条数 ×10、耗时 ×90+。malloc 插桩显示旧 `p1_kth_smallest`
一次调用内 `malloc(n*4)` 一份拷贝（n=2000 即 8000 B = 输入的 1×），
叠加 ctypes `(c_int*n)(*seq)` 封送数组的又一个 1× 块，峰值即输入两倍且调用返回才释放。

> 口径说明：5 µs / 2 µs / 20 ms / 500× 是题面叙事对应的 **C 选择相位**口径
> （计时只包选择调用，每次迭代在计时区外重新拷贝；`CLOCK_MONOTONIC` 纳秒，取中位数/最小值）。
> Python 列表→C 的整块封送成本在批量口径里单独报告，不混入内核门。k 为 **0-based 下标**，
> 与仓库 `p1_kth_smallest(a,n,k)` 约定一致：题面「第十个 / 第十小」对应 `k=10`
> （此时 1-based 的第十小是 `k=9`，测试同时锚定 `sorted[9]=4`、`sorted[10]=5`）。

---

## 方案

### C 内核：`src/kth.c` + `include/kth.h`（零堆分配，两条路径自动选择）

入口 `int p2_kth_select(int *a, size_t n, size_t k)`，结果等价于 `qsort` 后 `a_sorted[k]`：

1. **栈上有界堆扫描（服务端默认 k=10 与两端边界走这里）**。
   当 `min(k+1, n-k) ≤ 64`：低端维护至多 64 个元素的**最大堆**保留最小的 k+1 个，
   堆顶即第 k 小；高端（k 接近 n−1）对称地用**最小堆**保留最大的 n−k 个。
   单趟顺序扫描，O(n log m)、m≤64，实际接近线性；只读输入、不修改数组；
   栈上仅 256 B。k=10（窗口 11）与 k=0 / k=n−1（窗口 1）都在此路径。
2. **MSB 基数窄化选择（中间秩，如中位数）**。把 `int` 翻符号位映射成
   `uint32` 字典序（`key = x ^ 0x80000000`，`INT_MIN..INT_MAX` 全范围正确），
   从最高字节到最低字节：256 桶直方图 → 定位含秩 k 的桶 → 把该桶原地收拢到活动区间前端
   → 只在该桶继续下一字节。严格 O(4n) 最坏情况、无比较器病态；某字节在活动区间内只有一个桶时
   跳过收拢（窄范围数据不做无用趟）；栈上仅 2 KB 计数表。重复值与边界值由秩/计数天然处理。

两条路径都**不调用任何堆分配函数**（`bench/accept.c` 用 `malloc/calloc/realloc/free`
interposition 实测选择相位 0 分配、0 字节存活增量），附加内存是常数栈空间，
远低于「输入两成」（n 很大时两成预算是数十万字节）。基数路径会就地重排缓冲内元素，
但值集合不变（测试排序后 `memcmp` 核对）；服务端的批次负载是一次性的，可接受。

### 整批 ABI：一次调用处理 B 批（`p2_kth_batch`）

```c
int p2_kth_batch(int *data, size_t total,
                 const size_t *off, const size_t *len, const size_t *ks,
                 size_t B, int *out, uint64_t *ns_each);
```

所有批次首尾相接放进一个 `int32` 负载，`off/len/k` 三个数组描述每批；
一次调用逐批选择，`out[B]` 写结果，`ns_each[B]` 用 `CLOCK_MONOTONIC` 记每批内核纳秒。
带完整参数校验（空指针 / B=0 / 区间越界 / 空批 / k 越界，返回负错误码）。
每批的重排只发生在自己的区间内，批次间不重叠。

### Python 绑定：`python/perf1.py` 新增段（沿用同一个 `libperf1.so`）

- `kth_fast(seq, k)`：`array('i', seq)` 整块封送一次，把 `buffer_info()[0]` 作为
  `c_void_p` 传给 C，**不逐元素转换、不额外拷贝**；已是 `array('i')` 时走 `kth_array` 零封送。
- `kth_batch_report(jobs)`：把 B 个 `(data, k)` 拼成**一个** `array('i')` 负载块 +
  三个 `array('Q')` 描述数组 + 一个 `out` 块 + 一个 `ns` 块；对 `p2_kth_batch`
  **只发一次原生调用**，结果一次性读回。审计计数器 `perf1.MARSHAL_AUDIT`
  机械记录 `batch_native_calls=1 / bulk_input_blocks=1 / bulk_output_blocks=1`。
  含 int32 域外整数（如 10¹⁸）的批次自动改走等价的 `sorted(data)[k]` 参考路径，
  保证任意 JSON 整数都正确（指标标 `mixed`）。
- 旧 `perf1.kth` 等全部原接口保持不变，`bench/bench.py` 与 `make bench` 原样可用。

「两次封送」的口径：整个批量任务相对于 Python↔C 边界只有**输入负载块一次、输出结果块一次**
两个整块封送事件、一次原生调用；对照旧路径 B 批是 B 次 `(c_int*n)(*seq)` 封送 + B 次 C 调用。

### 服务端 / 数据库 / 前端

- `server/db.py`：stdlib `sqlite3`，库文件默认 `data/perf_lab.db`（`PERF_LAB_DB` 可覆盖）。
  三张表：
  - `batch_runs`：一次批量请求（来源、批数、总条数、k 默认、engine、原生调用数、封送块数、wall）；
  - `kth_records`（**题面的基准表**）：每批一行——`run_id, batch_idx, n, k, value,
    elapsed_ns, engine, distribution, created_at`；
  - `bench_metrics`：验收/基准指标（metric、实测值、门限、单位、passed、说明），前端门表数据源。
- `server/service.py`：请求归一化（`specs` 服务端生成 / `batches+k` / `jobs` 显式数据三种形态）、
  分布生成（classic `(i*37)%1000`、random、sorted、reverse、equal、dups、extremes）、
  调 `perf1.kth_batch_report`、单事务落库。
- `server/benchmark.py`：3153 例绑定对拍 + 绑定口径计时 + 64 批封送计数，
  以及把 `artifacts/accept_kth.json` 的权威 C 门转成 `bench_metrics` 行。
- `server/kth_server.py`：`ThreadingHTTPServer`（仅标准库），路由见下；
  首次启动且基准表为空时自动播种 14 个标准批次并导入 C 门指标（启动播种不跑重型基准）。
- `server/seed.py`：`python3 -m server.seed [--reset]`，写入题面叙事的标准批次
  （6 批 2000/classic/k=10 头条 + 100 随机 + 20000 classic + 全相同 + 极值 + 升序 +
  重复 + k=0 与 k=n−1 边界）与全部指标。
- `web/`：无构建、无外部 CDN 的原生 HTML/CSS/JS 中文仪表盘。验收门砖 + 门表
  （PASS/FAIL/INFO 徽章，状态不只靠颜色）、发起整批表单（规模阶梯 / 同规格 B 批两种模式）、
  每批值与耗时两张手写 SVG 单序列柱状图（零 NaN 防御、hover 提示、柱顶直标、
  表格作为完整数据视图）、`kth_records` 基准表每 4 秒轮询、手动「运行 Python 基准并写库」。
  色板取自 dataviz 参考校验过的浅色 token（蓝 `#2a78d6` / 橙 `#eb6834` / 状态绿红）。

### HTTP 接口

| 方法路径 | 说明 |
|---|---|
| `GET /` | 前端 `web/index.html`（`/app.js`、`/styles.css` 为静态资源，带目录穿越防护） |
| `GET /api/health` | `{ok, algo, db, records, marshal}` |
| `POST /api/batches` | 跑一批并落库，返回 `run_id` 与每批 `{batch_idx,n,k,value,ns,elapsed_ns,engine,distribution}`、`native_calls/marshal_blocks/wall_ms` |
| `GET /api/records?limit=&run_id=` | 基准表 `kth_records`（前端「按接口看每批取到的值」） |
| `GET /api/runs?limit=` | 批量请求 `batch_runs` |
| `GET /api/metrics` | `bench_metrics` 每个指标最新一条 |
| `POST /api/benchmark` | 现场跑 Python 口径基准 + 3153 例对拍并写库，返回 summary 与最新指标 |

`POST /api/batches` 请求体三选一：

```json
{"k": 10, "source": "ui-ladder",
 "specs": [{"n": 100, "k": 10, "distribution": "classic"},
           {"n": 2000, "k": 10, "distribution": "classic"},
           {"n": 20000, "k": 10, "distribution": "classic"}]}
```

```json
{"k": 10, "batches": [[1, 5, 3], [42, 42]], "distribution": "custom"}
{"jobs": [{"data": [3, 1, 2], "k": 1, "distribution": "custom"}]}
```

参数错误（空批、k 越界、非整数等）返回 400 与中文 `error`。

---

## 目录结构

```
include/kth.h            # 新选择内核与整批 ABI
src/kth.c                # 堆扫描 + MSB 基数窄化 + p2_kth_batch（零堆分配）
src/perf1.c              # 原六十余个慢实现基线（原样保留，作加速比对照）
python/perf1.py          # 原 ctypes 绑定 + 新增 kth_fast/kth_array/kth_batch_report/审计
bench/accept.c           # ★ 7 道硬门验收（对拍/计时/加速比/malloc 插桩/JSON 报告）
bench/bench_kth.py       # Python 口径基准、封送计数、tracemalloc、artifacts/kth_bench.json
bench/bench.py           # 原基线基准（未改）
tests/test_kth.c         # C 单元测试（全 k 穷举/边界/批量 ABI/错误码）
tests/test_perf1.c       # 原 C 自检（fails=0）
tests/test_kth_binding.py   # Python 绑定对拍与封送审计
tests/test_server_api.py     # 起真实 HTTP 服务 + 临时 SQLite 的端到端测试
server/                  # db / service / benchmark / seed / kth_server（纯标准库）
web/                     # index.html + styles.css + app.js（无构建前端）
Makefile                 # all/test/test-py/accept/bench/bench-kth/seed-db/serve/clean
data/perf_lab.db        # 运行时 SQLite（gitignore；make serve 自动播种）
artifacts/accept_kth.json, kth_bench.json   # 验收/基准机器可读报告
```

## 复现实验

```bash
make clean && make test            # 全量测试（C 两套 + Python 10 例）
make accept                       # 权威硬门；任一门不过进程退出码非 0
make bench-kth                    # 绑定口径与两次封送证据
python3 -m server.seed --reset   # 重建基准库（14 标准批 + 指标）
make serve                        # 打开 http://127.0.0.1:8765/
# 可选：PORT=9000 HOST=0.0.0.0 make serve
# 可选：make test MODE=asan        # ASan/UBSan 跑 C 测试
```

前端页面加载后会自动运行一次默认规模阶梯（100/500/2000/5000/20000/100000，classic，k=10），
图表与基准表立即有真实数据；之后每 4 秒拉取 `kth_records`。
