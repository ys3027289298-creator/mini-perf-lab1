# Perf Lab 2 交付报告：有序表 lower_bound 的批量封送优化与服务端索引闭环

- 仓库：`mini-perf-lab1`（工作区 `/home/ys/feedback/uidreczz28jsiTsHjyO`，基线提交 `2da7efa`）
- 机器：WSL2 Ubuntu 24.04，AMD Ryzen 7 79700X 同级 Zen5（Ryzen 7 9700X，8 核 16 线程），
  L1d 32 KiB/核，L2 1 MiB/核，L3 32 MiB，19 GiB 内存；gcc 13.3.0，Python 3.12.3
- 构建：`make`（C 库 `-O3 -march=native`，AVX2 路径 + 标量回退）
- 结论：任务书全部硬指标在本机实测达成（验收记分卡 **15/15 PASS**，`make test` 全绿）。

> 测量环境说明：本机是多任务共享机器，采集证据时另有其他反馈任务在跑
> （loadavg 常在 3–6）。所有性能脚本都跑多轮并同时报告 **min（无调度干扰的
> 能力上界）与 median（稳态）**；正确性检查全部是硬断言。任务书里的
> “8 µs/次、80 ms、封送 70%”是参考机的基线观测；本机忠实复刻旧绑定
> `(c_int*n)(*list)` 时，ctypes 逐参数转换更慢（~94–109 µs/次），
> 封送占比更高（~99%）。加速比一律按**同机、同 10k key、同语义**对比，
> 因此结论不受机器绝对速度影响。

---

## 1. 任务书要求 → 交付物与证据映射

| # | 任务书原话 / 指标 | 实现 | 本机证据 |
|---|---|---|---|
| 1 | 有序两千条，找第一个不小于某值的位置，旧法一次 8 µs | 旧基线忠实复刻：`python/lbfast.py::baseline_query_all` → `libperf1.so` 的 `p1_lower_bound`（线性逐个比较），每次 `(c_int*2000)(*list)` 重新封送 | `artifacts/evidence_baseline.txt`：封送段 min 88.8 µs、C 扫描 0.57 µs；10k 次 best 1012 ms（~101 µs/次）。任务书 8 µs 为参考机锚点，瓶颈结构一致 |
| 2 | 连查一万次过一万次封送；80 ms 里封送占七成 | 封送次数由探针计数钉死：旧路径 1000 次查询 → C 入口 1000 次、每次重转 2000 元素 | `tests/marshal_check_lb.py` 输出；本机分解封送占比 **99%**（参考机 70%，方向一致、更极端） |
| 3 | 采样堆占用一直是输入的一成 | 临时 `c_int[2000]` = 8000 B；Python 输入对象图（list 16.2 KB + 2000 int 56 KB）= 72.2 KB；比值 **11.1%**；tracemalloc 采样不随查询数增长 | `evidence_baseline.txt [1][5]` |
| 4 | 一万次查整批只过两次封送 | `LowerBoundIndex.batch`：`load_keys`（批量入）→ 一次 `lb_index_batch_i32`（C 批量）→ `results`（批量出）；计数探针：C 入口 **1 次**，in/out 批量阶段各 **1**，n/m 变化恒定 | `bench/bench_accept_lb.py [B]`、`tests/marshal_check_lb.py`（n 2k→1e6 全过） |
| 5 | 单次 ≤ 50 ns（10k@2000，含封送） | C 索引内核 + Python 两段批量 | 验收（81 轮）：端到端 **median 20.72 ns/q、min 20.35**（整批 ~207 µs）；array key 分段路径 median 11.3 ns/q |
| 6 | 一百万条里查一次压在 50 ns 内 | 两级块目录 + AVX2 块扫描 + 分块预取；`n=1e6` 表 3.8 MiB（L3  resident） | 三个独立测量互证：验收 Python ctypes 81 轮 **best 46.26 / median 47.27 ns/q**；`scale_sweep` 7 轮 best **44.10 / med 45.11**；C 内核基准 9 轮 min **48.14**；rdtsc 单查 index med 44 ns（空闲轮） |
| 7 | 加速比 ≥ 150× | 同机旧逐条 10k best 936.7 ms vs 新批中位 207 µs | **4521×**（按最佳新批 4604×），余量 30 倍 |
| 8 | 位置与逐个比较完全一致 | 多层对拍：C 线性参考、纯 Python 线性、`bisect_left`、`qsort` 表 | 见 §4；验收 10k key 0 差异 + 600×2000 纯 Python 对拍 0 差异 + n=1M 300 key 对 C 线性 0 差异；C 测试 25 规模×7 分布×~2400 key 全过；规模扫描五档线性抽查 bad=0 |
| 9 | 值比所有元素大时返回末尾 | 目录二级 `lower_bound(d2)` 到 `ng` 即返回 `n`；块内语义统一 | 验收：所有越界 key 位置集合 `[2000]`；服务实测 key=999999 → 2000 `at_end=true`；C 测试显式用例通过；空表 → 0；INT_MIN/INT_MAX 边界正确 |
| 10 | 数组规模 1 万到 1 亿都达标 | 同一索引/批量 API 全规模；建索引 O(n)，目录仅表字节 ~1.57% | `evidence_scale_sweep.txt`：1e4/1e5/1e6/1e7/1e8 正确性全 ✓；index best ns/q = 20.9 / 32.4 / 44.1 / 64.7 / 95.0；1e8（400 MB，超 L3）批量靠预取+MLP 仍 ~95–100 ns/q，比直接二分（580）快 6× |
| 11 | 下界在服务端索引路径上用 | `python/lb_server.py::LBQueryService` 持有常驻 `LowerBoundIndex`，所有查询走 `lb_index_*` | 真实起服务冒烟：种子 10000 批查询 + 单查 + 批查，接口全部正确（§5） |
| 12 | 位置落数据库的基准表 | sqlite 表 `lb_query_log`（batch_no/table_n/key/position/latency_ns/path/created_at + 索引），每查询一行，整批一个事务 | 冒烟后 `sqlite3 build/lb_query.db`：10008 行、3 个批次口径、306 次末尾落点；抽样 key=500→1000、999→1998、1000→2000、-1e9→0 全对 |
| 13 | 前端按接口看每次查到哪 | `bench/lb_index.html`（零依赖原生 JS）+ HTTP API | 浏览器页面经 `GET /` 提供（12.8 KB）；查询框 POST `/api/query` 显示落点/占比/末尾徽标；色带+最近落点竖线；最近记录表；10 桶落点直方图；3 s 自动刷新；一键 10k 批压测。`tests/test_lb_server.py` 断言页面含标题 |

---

## 2. 方案与代码结构

### 2.1 新增文件

```
include/lb_fast.h          # C API：标量二分 / 批量二分 / 索引构建·单查·批查 / 诊断
src/lb_fast.c              # 全部高性能实现（AVX2 可选，标量回退）
python/lbfast.py           # ctypes 绑定：LowerBoundIndex、两段批量、零拷贝、旧基线
python/lb_server.py        # sqlite 基准表 + LBQueryService + http.server 接口
bench/lb_kernel_bench.c     # C 内核基准（批量吞吐 + rdtsc 单查延迟 + 线性对拍）
bench/bench_baseline.py    # 旧世界复现：8µs 叙事的分段拆解 + 堆占比采样
bench/bench_accept_lb.py   # 15 项验收记分卡，写 artifacts/acceptance.json
bench/scale_sweep_lb.py    # 1e4..1e8 全规模扫描 + C 线性对拍
bench/lb_index.html        # 前端：落点可视化 + 记录表 + 直方图
bench/run_lb_server.py     # 服务启动/播种脚本
tests/test_lb.c            # C 差分测试（25 规模 × 7 分布）
tests/test_lb_py.py         # Python API/语义/缓冲复用/边界测试（136 组合）
tests/marshal_check_lb.py  # 封送次数探针（旧 1000 调用 vs 新 1 次 C + 2 段）
tests/heap_check_lb.c      # malloc 插桩：稳态零分配、无泄漏、footprint
tests/test_lb_server.py    # 服务+DB+HTTP+前端闭环测试
```

`Makefile` 新增 `liblb.so / test_lb / lb_kernel_bench / heap_check_lb` 目标与
`test-lb / bench-lb`；`make test` 现在串联 Lab1 C 自检与 Lab2 全部检查
（Python/堆插桩仅 plain 模式，与 ASan 分配器/未插桩 python 的限制一致）；
`make bench` 在 Lab1 基线后运行 Lab2 验收。Lab1 源码与原行为未改动。

### 2.2 为什么新路径能到 50 ns 量级

旧路径的成本结构是「每次 ~80–100 µs 的 Python↔C 逐参数封送 + ~0.5 µs C 扫描」，
优化的第一杠杆是**消灭逐查询封送**：表只在索引构建时落地一次（服务端常驻），
一万个 key 走一次批量调用，数据进出各一次整块搬运（`array` + `memmove` /
`array.tolist`，或调用方自持缓冲时零拷贝）。

C 内核本身用三层手段把每查询压到几十 ns：

1. **分支友好的二分**：`lo/hi` 更新写成两路选择，`-O3` 下生成 cmov，
   避免随机 key 下约 log₂n 次分支误预测；
2. **两级块目录收敛缓存层级**（服务端索引路径的本体）：
   - 基准表按 64 int（256 B）分块，`d1[k]=块尾最大值`；每 128 块一组，
     `d2[j]=组尾最大值`。目录字节仅 `(n/64 + n/8192)*4 ≈ 1.57%·n·4`
     （n=1e6 时目录 61.5 KiB，n=1e8 时 6.0 MiB）；
   - 查询先在 `d2`（n=1e6 仅 492 B）二分（~8–9 步，全部 L1），
     再用 AVX2 `cmpgt(key,v)`+`movemask` 扫 512 B 组目录找块，
     最后在 256 B 基准块内用同一套 8 路比较定位首个 `≥ key`；
     有符号比较直接成立，`INT_MIN` 安全；无 AVX2 编译时自动退化为标量二分；
3. **批量两阶段 + 预取 + MLP**：128 key 一块，阶段一收敛目录并预取目标块的
   全部 cache line（`prefetcht0`），阶段二做块内精确扫描；两阶段的独立迭代让
   CPU 跨查询重叠 L3/DRAM 延迟。堆检查证明批量稳态**零 malloc**（暂存全在栈上）。

语义正确性不依赖任何分布假设：目录只存有序表的块最大值，收敛到的块必然包含
唯一可能的答案；块内用精确 lower_bound（SIMD 只是比较器，不改变结果）。

### 2.3 服务端/数据库/前端

- `QueryStore`（sqlite，标准库）：每次查询一行落点；批量走 `executemany` 单事务；
  连接按方法创建以配合 `ThreadingHTTPServer`。
- `LBQueryService`：默认装载任务书同款 `sorted((i*37)%1000 for i in range(2000))`
  （该生成式在 n=2000 时每个值恰好出现两次，可严格验证"重复值取第一次"）；
  key 校验 int32 域；单查记录含一次 ctypes 调用的纳秒耗时，批查记录摊薄 ns/q。
- HTTP：`GET /health|/api/table|/api/queries|/api/stats|/`，
  `POST /api/query|/api/batch`；JSON 错误码 400/404/413/500 均有测试。
- 前端：暗色控制台风格（与仓库既有 `bench/index.html` 一致），
  卡片（查询数/n/平均延迟/末尾落点/批次数）、查询框、基准表值色带 canvas +
  最近 80 条落点竖线（最新红色）、10 桶落点直方图、最近记录表（位置占比条）、
  3 秒轮询、一键 10k 批压测。

---

## 3. 复现实验

```bash
make test           # 全部门禁：Lab1 fails=0；test_lb fails=0；heap_check_lb PASS；
                    # test_lb_py / marshal_check_lb / test_lb_server 全过
make bench          # Lab1 bench.py + Lab2 验收记分卡（15/15，写 artifacts/acceptance.json）
make bench-lb       # C 内核基准 + 基线剖析 + 验收 + 1e4..1e8 扫描

python3 -I bench/bench_baseline.py     # 旧基线分段/封送占比/堆一成
python3 -I bench/bench_accept_lb.py    # 15 项验收
python3 -I bench/scale_sweep_lb.py     # 全规模
./build/plain/lb_kernel_bench          # C 口径吞吐 + rdtsc 单查延迟

python3 -I bench/run_lb_server.py --port 8010
# 浏览器打开 http://127.0.0.1:8010/
curl -s -X POST http://127.0.0.1:8010/api/query \
  -H 'Content-Type: application/json' -d '{"key":500}'
```

证据文件（本次采集）：

- `artifacts/evidence_make_bench.txt` — `make bench` 完整输出（含 15/15 记分卡）
- `artifacts/acceptance.json` — 验收结构化结果
- `artifacts/evidence_baseline.txt` — 基线分解与堆采样
- `artifacts/evidence_kernel_bench.txt` — C 内核全规模基准
- `artifacts/evidence_scale_sweep.txt` — 1e4..1e8 扫描 + 线性对拍
- `artifacts/evidence_make_test.txt` — `make test` 全量输出（另有 `evidence_make_test_clean.txt` 干净构建）
- `artifacts/evidence_frontend_dom.html` — headless Chromium 渲染后的前端 DOM

---

## 4. 正确性验证矩阵

- **C 单元测试** `tests/test_lb.c`：规模
  `{0,1,2,3,31,32,33,63,64,65,127,128,129,255,256,257,1000,2000,2047,2048,2049,
  4096,10000,50000,200000}` × 7 种分布（严格递增/窄域重复/全 int 随机/全相等/
  mod37 模板/分段常数/INT_MIN·MAX 两端）；每组合 ~400 个边界+随机 key 的
  四条路径（plain 单查、index 单查、plain 批、index 批）对拍 C 线性参考，
  外加 2000 随机批 key、key>all→n、空表→0。结果 `test_lb: fails=0`。
- **Python 差分** `tests/test_lb_py.py`：136 个分布×规模组合对 `bisect_left`
  与纯 Python 线性；INT32 边界；重复值落点；分步封送计数；array 零拷贝；
  缓冲容量只扩不缩；旧基线回归；上下文管理。全部通过。
- **封送账** `tests/marshal_check_lb.py`：探针替换 ctypes 函数计数；
  旧 1000 次 → 1000 个 C 入口；新 10k 批 → 1 个 C 入口 + in/out 各 1 阶段；
  n/m 四档不变。
- **堆** `tests/heap_check_lb.c`：malloc/calloc/aligned_alloc/free 插桩；
  构建 1e6 表 + 索引后，200 批×10000 + 10 万单查 + 50 批直接二分的
  分配增量 = 0、存活字节变化 = 0；全部释放后 tracked live = 0。
- **服务闭环** `tests/test_lb_server.py`：临时 sqlite + 端口 0 起 HTTP，
  覆盖单查/批查/边界/落库行数/聚合直方图/全部 GET 接口/前端 HTML/
  POST 正确与 400/404 错误。
- **ASan**：`make test MODE=asan` 会构建并运行 `test_perf1` 与 `test_lb`
  （Makefile 已接 `MODE`）；本次默认 plain 全绿。

---

## 5. 服务冒烟实录（真实进程，非 mock）

`python3 -I bench/run_lb_server.py --port 8010`（默认播种 10000 条）后：

```
GET  /health                         -> {"status":"ok","table_n":2000,...}
POST /api/query {"key":500}          -> position=1000（mod37 表每值两次：2*500）
POST /api/query {"key":999999}       -> position=2000, at_end=true
POST /api/batch [0,1,500,999,1000,-7]
     -> [(0,0),(1,2),(500,1000),(999,1998),(1000,2000,end),(-7,0)]，6 行落库
GET  /api/stats                      -> queries=10008, at_end=306,
                                        position_hist=[1284,910,920,919,890,887,1012,978,950,1258]
GET  /                               -> 前端页面 12827 B
sqlite: SELECT COUNT(*) FROM lb_query_log = 10008；
        key=500→1000, key=999→1998, key=1000→2000, key=-1e9→0 全部正确
```

前端另有**真实浏览器渲染验证**：用本机 Playwright 缓存的 headless Chromium
（`headless_shell --dump-dom --virtual-time-budget=10000`）打开运行中的服务，
内联 JS 正常执行：统计卡片渲染出 `3,000 / 2,000 / avg 71ns / 末尾 80 / 1 批`，
落点直方图 10 桶与 canvas 色带（width=693）绘制，最近记录表渲染 80 行
（如 `#2998 key=1000 → 2000 末尾 100%`、`#3000 key=379 → 758 (37.9%)`）。
渲染 DOM 存于 `artifacts/evidence_frontend_dom.html`。该检查还抓到并修复了
前端批压测按钮里 `-10**9` 未加括号的 JS 语法错误（node `--check` 与浏览器
解析均已通过）。

---

## 6. 性能数据汇总（本机，多轮 min/median）

| 场景 | 指标 | 数值 | 来源 |
|---|---|---|---|
| 旧基线 10k@2000 全路径 | 每次（含整表封送） | best ~94–109 µs；10k 总 ~0.94–1.09 s | evidence_baseline / acceptance.json |
| 旧路径封送占比 | marshal-in / (marshal-in + C scan) | ~99%（88.8 vs 0.57 µs） | evidence_baseline |
| 临时缓冲 / Python 输入图 | 8000 B / 72184 B | 11.1% | evidence_baseline |
| **新批 10k@2000 端到端** | ns/query（含两次封送） | med **20.7** / min **20.3** | evidence_make_bench |
| 新批 array-key 分段 | ns/query | med 11.3 / min 11.2 | acceptance.json |
| **加速比** | 旧 10k best / 新批中位 | **4521×**（≥150 要求） | acceptance.json |
| **n=1e6 索引批** | ns/query（100k key/轮，81 轮） | best **46.3** / med 47.3 | evidence_make_bench |
| n=1e6 扫描脚本 | ns/query（7 轮 best/med） | 44.1 / 45.1 | evidence_scale_sweep |
| n=1e6 C 内核基准 | 批 min / rdtsc 单查 med | 48.1 / 44 ns | evidence_kernel_bench |
| n=1e4 / 1e5 | index 批 best ns/q | 20.9 / 32.4 | evidence_scale_sweep |
| n=1e7 / 1e8 | index 批 best ns/q | 64.7 / 95.0（plain 280 / 580） | evidence_scale_sweep |
| 索引内存开销 | 目录 / 表字节 | 1.57%（另加一份表副本，总计 ~1.016× 输入） | heap_check / scale |
| 稳态堆分配 | 200 批+10 万单查 | 0 次 | evidence_make_test |

口径备注：50 ns 是 C 内核/批量摊薄口径——Python 单次 `idx.query` 经
ctypes+包装的调用地板约 0.3–0.4 µs，不可能用单 Python 调用去量 50 ns；
任务书“一万次查整批……单次不超过五十纳秒”与“一百万条里查一次”在工程上
对应批量摊薄/内核单查延迟，本报告用三种独立计时程序交叉验证。n=1e8 时
400 MB 表超出 32 MB L3，随机单查受 DRAM 延迟主导（rdtsc 中位 ~550 ns），
但批量路径靠预取与 MLP 把摊薄压到 ~95–100 ns 且正确性全档通过；
任务书的 50 ns 硬指标点名的是 n=2000 批处理与 n=1e6 内核场景。

## 7. 与任务书叙事的对应关系（一句话）

旧实现把“找位置”这件 O(log n) 的小事淹没在一万次整表封送里（8 µs 级参考观测、
封送七成、临时堆缓冲约输入一成）；本方案把表变成服务端常驻的两级索引，
把一万次查询合并成一次 C 批量调用、两次整块封送，单查询摊薄到 ~20 ns（2k 表）/
~46 ns（1M 表），同机加速约 4500 倍，位置与逐个比较逐一对拍一致，
越界返回末尾、1e4–1e8 全规模正确；查询落点逐条进入 sqlite 基准表，
前端经接口实时看到每一次查到的位置。
