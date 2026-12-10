# mini-perf-lab1

排序与查找实验室：六十余个**故意写成最笨版本**的 C 例程 + ctypes 绑定 +
基线 bench。本轮在不破坏既有 ABI 与全部旧自检的前提下，把服务端批处理路径
使用的**快排**从“每层两块与输入等大的 `malloc` 数组”的教学实现，换成
原地、零堆分配、带最坏情况兜底的生产级 Introsort，并补齐
“两次封送 / 堆占用 / 规模预算 / 服务端落库 / 前端看耗时”的整条验收链路。

```bash
make test          # 构建 + lab1 全自检 + 快排 C 对拍 + 堆插桩 + Python 套件 + 服务闭环
make accept        # 任务书八条验收的权威判定，写 bench/acceptance_quick_report.txt
make scale-sweep   # 2,000 → 1,000,000 九档扫描并落 SQLite 基准表
make serve         # 启动批处理服务 + 浏览器仪表盘（默认 http://127.0.0.1:8000/）
./verify.sh        # 以上全部 + ASan/UBSan，一键门禁，任一步失败即非零退出
make bench         # 旧基线 bench/bench.py + 快排权威验收
make MODE=asan test   # ASan+UBSan 下跑 C 自检与快排百万级对拍
```

## 快排事故与修复

### 旧实现的问题（`src/perf1.c` 中的 `p1_quick_sort`）

旧 `quick_rec` 每个递归层都 `malloc` 两块 `n * sizeof(int)` 的数组
（`lo`/`hi`），分割后拷回，且父层的两块要等两个递归分支都排完才
`free`；再叠加 Python 绑定侧 `(c_int * n)(*seq)` 的入站缓冲，一次排序
同时存活三块与输入等大的缓冲，**峰值堆占用约为输入的 3 倍**；分配次数
随递归层数线性增长（2k→20k 时数千次分配）。窄域周期数据
`(i*37) % 1000`（n 超过 1000 后值域只有 0..999、重复值极多）还会让
“取中点”的 pivot 反复落到最小值附近，分割严重倾斜，同一批数据第二遍
（已有序）与第一遍的路径成本差异悬殊。

### 新内核 `src/quick_fast.c`（符号 `qf_quick_sort`）

- **完全原地**：只交换元素，内核函数体不调用任何分配函数；
  `tests/heap_check_quick.c` 用 `dlsym` 拦截 malloc/calloc/realloc/free
  实测：1M×6 分布、2k×3 分布、连续 100 批稳态，排序相位
  **分配 0 次、存活增量 0 字节、输入等大块 0 个**。
- **中位三选 pivot + Hoare 双侧分区**（相等元素也交换）：已升序、完全
  逆序、高重复窄域数据都保持均衡分割，不会在“第二遍排已排序数据”时
  退化成 O(n²)。
- **Introsort 兜底**：分区深度超过 `2*ceil(log2(n))` 时当前区间改原地
  堆排，任意输入最坏 O(n log n)。
- 小区间（≤20）插入排序收尾；小侧递归、大侧尾循环，递归栈深 O(log n)。
- 快排热对象以 `-O3` 编译（不使用 `-march=native`，保持可移植）。

`p1_quick_sort(int*, size_t)` 的 ABI 与签名不变，内部转调新内核，因此
`python/perf1.py`、`bench/bench.py`、`tests/test_perf1.c` 等所有既有
调用方零改动即获得新实现；旧事故代码原样保留为
`p1_quick_sort_naive`（声明在 `include/perf1.h`），仅用于前后对比。

### 封送：两千条整批只过两次

`python/perf1.py` 的 `sort()` 改为 `array('i')` 整块路径：
`list → array('i')`（封送 1，C 级连续转换）→ 一次 `p1_quick_sort`
ctypes 调用（传 `buffer_info()` 原生地址，不复制）→ `array.tolist()`
（封送 2）。跨边界批量搬运恒为两次，与 n 无关。

`python/quick_lab.py` 另提供服务端主路径 `QuickEngine.sort_buffer(buf)`：
数据常驻 `array('i')`，零拷贝把缓冲指针交给 C 内核，整批只有 1 次 C
入口、0 次逐元素封送；`sort_list(seq)` 即上述两次封送路径；
`c_calls` 探针与 `tests/marshal_check_quick.py` 对 2k/20k/200k/1M
逐档断言“C 入口恒为 1、批量封送恒为 2”，并以旧 `(c_int*n)(*data)`
逐元素构造作为反证。

## 验收结果（本机 Ubuntu 24.04 / WSL2 / Ryzen 7 9700X / gcc 13.3 / Python 3.12）

权威脚本 `bench/accept_quick.py` 共 19 项门禁断言全部通过
（报告：`bench/acceptance_quick_report.txt`，机器结果：
`artifacts/acceptance_quick.json`）。代表性实测（warmup + 多轮中位数，
计时口径为纯 C 排序段、每轮从新鲜缓冲开始）：

| 验收条 | 预算 | 实测（中位 / 最佳） | 结论 |
|---|---|---|---|
| 2,000 条整批封送次数 | 2 次 | list 路径恒 2 次批量封送 + 1 次 C 入口（2k→1M 不变） | ✅ |
| n=2000 canonical `(i*37)%1000` | ≤ 40 µs | 8.5 / 8.1 µs | ✅ 裕量 ~4.7× |
| n=2000 已升序 | ≤ 40 µs | 5.9 / 5.7 µs | ✅ 裕量 ~6.7× |
| n=2000 完全逆序 | ≤ 40 µs | 6.0 / 5.9 µs | ✅ 裕量 ~6.7× |
| `perf1.sort("quick")` 端到端（含两次封送） | 参考 40 µs | min 35–38 µs（Python 整块转换为主要成本） | ✅ |
| n=1,000,000 canonical | ≤ 50 ms | 25.3 / 24.8 ms | ✅ 裕量 ~2× |
| n=1,000,000 已升序 | ≤ 50 ms | 4.7 / 4.4 ms | ✅ 裕量 ~10× |
| n=1,000,000 完全逆序 | ≤ 50 ms | 4.7 / 4.4 ms | ✅ 裕量 ~10× |
| n=1,000,000 宽域随机（加严自测） | ≤ 50 ms | 48.7 / 47.6 ms（与同机 `std::sort` 同档；共享主机高负载时看中位） | ✅ |
| 结果与升序完全一致 | 必须 | C 层 qsort `memcmp` 全矩阵 + Python `sorted` 307 项断言 + 1M×6 分布 | ✅ |
| 排序期堆上输入等大临时块 | 0 | malloc 插桩：0 分配 / 0 等大块 / 0 存活增量 | ✅ |
| 峰值额外堆 ≤ 输入一成 | ≤ 400,000 B@1M | 内核额外堆 = 0 B | ✅ |
| 2,000→1,000,000 逐档 | 锚点预算 | 九档全部正确，2k/1M 锚点达标 | ✅ |
| ASan+UBSan | 无报错 | `test_perf1` / `test_quick_fast`（含 1M 对拍）干净 | ✅ |

事故旧内核同口径对照：n=2000 canonical list 路径中位约 **202 µs**
（且每次排序数千次堆分配、峰值约 3× 输入），新内核 C 段约 **8 µs**，
同机约 **25×**；同一批数据连排两遍比值 ~0.6（第二遍为已排序状态，
无退化）。

> 说明：在共享 WSL 主机上，隔离的单次短调用可能受 CPU 频率/调度影响
> （n=2000 单次约 50–80 µs）；所有硬门均按性能验收惯例用 warmup +
> 多轮中位数/最小值测量，`verify.sh` 与 `make accept` 可复现。

## 服务端批处理 / 数据库基准表 / 前端接口

快排跑在服务端批处理路径上，耗时落 SQLite，前端按接口看每批耗时：

- `python/server.py`：仅用标准库的三层实现
  - `SortStore`：SQLite 表 `sort_batch`（每批：批次号、分布、n、
    纯 C 段 `elapsed_us`、两段封送耗时、端到端、路径、正确性、引擎、
    时间戳）与 `sort_scale_bench`（逐档：n、分布、中位/最小 µs、预算、
    是否通过、ns/元素）；
  - `SortService`：一把锁串行化常驻引擎，分段计时并落库；
  - `make_server`：`ThreadingHTTPServer` + 静态页。
- `bench/run_quick_server.py`：先跑 8 批演示并自检落库，再起服务
  （`--once` 只跑批；`--n/--pattern/--port/--db` 可配）。
- `bench/index.html`：离线单页仪表盘（原生 JS + 内联 SVG，无 CDN）：
  统计卡片、验收门禁状态、2k→1M 双对数中位数/预算图（悬停明细）、
  每批记录与对数相对耗时条、规模基准表；支持明暗主题。
- 接口：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/` | 前端仪表盘 |
| GET | `/health` | 健康检查 + 引擎标识 |
| GET | `/api/batches?limit=` | 每批记录（别名 `/batches`、`/api/benchmarks`） |
| GET | `/api/stats` | 批数/累计条数/正确批/耗时分布 |
| GET | `/api/scale` | 逐档规模基准记录 |
| POST | `/api/sort` | 触发一批：`{"n":2000,"pattern":"sorted"}` 或 `{"data":[...]}`，`"full":true` 回完整结果 |
| POST | `/api/scale-sweep` | 跑逐档扫描并落 `sort_scale_bench` |

闭环由 `tests/test_server_quick.py` 覆盖（38 项断言：跑批落库、
接口读出、页面可取、POST 触发、非法 JSON/非整数/未知分布 400、
未知路径 404、扫描落库）。

## 文件地图

| 路径 | 内容 |
|---|---|
| `src/quick_fast.c` / `include/quick_fast.h` | 新的原地 Introsort 快排内核（0 堆分配） |
| `src/perf1.c` | lab1 六十余例程；`p1_quick_sort` 转调新内核，`p1_quick_sort_naive` 保留事故旧版 |
| `python/perf1.py` | ctypes 绑定；`sort()` 改为 array 两次封送路径（其余例程绑定不变） |
| `python/quick_lab.py` | `QuickEngine`（buffer 零拷贝 / list 两次封送 / naive 对照）、分布生成、oracle |
| `python/server.py` | SQLite 基准表 + 批处理服务 + HTTP 接口 |
| `bench/index.html` | 离线仪表盘（图表/表格/跑批/扫描） |
| `bench/run_quick_server.py` | 服务启动与演示批入口（`make serve`） |
| `bench/scale_sweep_quick.py` | 九档规模扫描 + 硬预算 + 落库 |
| `bench/accept_quick.py` | 19 项权威验收，写报告与 JSON |
| `tests/test_quick_fast.c` | C 正确性矩阵（qsort 对拍，可跑 ASan） |
| `tests/heap_check_quick.c` | malloc 插桩：0 分配 / 无输入等大块 / 峰值口径 |
| `tests/marshal_check_quick.py` | 两次封送与 C 入口计数 |
| `tests/test_quick_py.py` | Python 三路径 307 项正确性断言 |
| `tests/test_server_quick.py` | 服务/数据库/接口/前端闭环 |
| `verify.sh` | 一键全门禁（构建→C/Python→扫描→验收→ASan） |
| `bench/bench.py` | 原有慢实现基线 bench（`make bench` 仍可跑） |

原始 lab1 说明：排序与查找，二十个慢实现 + ctypes 绑定 + 基线，
`make test && make bench` 即可复现最初的毫秒级基线。
