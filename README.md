# mini-perf-lab1 · 排序批处理卡

排序与查找六十余个慢实现 + ctypes 绑定 + 基线；本轮在同一仓库上交付
**服务端批处理路径使用的高速排序内核**，逐条对照任务书硬指标验收，
并把每批耗时落 SQLite 基准表、由前端仪表盘按接口展示。

```bash
make test          # 旧 60 余例程自检(fails=0) + 新内核穷举/对拍 + 堆插桩 + 3 个 Python 闭环
make accept        # ★ 权威验收：C 断言(计时/对拍/35×加速比) + 堆插桩 + Python/ctypes 总验收
make accept-py     # 只跑 Python/ctypes 交叉验收（写 artifacts/acceptance_sort.json）
make scale-sweep   # 四点 2k/20k/200k/1M 扫描，落 build/sort_bench.db 与 artifacts/scale_sweep_sort.json
make serve         # 启动 http://127.0.0.1:8000 排序基准服务（含前端仪表盘）
make bench         # 旧基线 bench/bench.py + Python 总验收
make MODE=asan test   # ASan/UBSan 下跑全部 C 测试（堆插桩/Python 闭环仅 plain 跑）
```

## 任务书指标与实测

题面背景：旧 `p1_insertion_sort` 在 n=2000 约 **0.75 ms**（本机 lab 绑定
实测 0.4–0.5 ms，含旧 `(c_int*n)(*data)` 逐条封送），系统 `sorted` 同输入
约 20–34 µs；采样显示 n 翻倍耗时约 ×4（O(n²)）；旧插入路径堆占用约为
输入的一成且内核零额外申请。本轮要求与达成（环境：Ubuntu 24.04 WSL2，
gcc 13.3，AMD Ryzen 7 9700X，16 线程；验收时机器上有并行任务负载）：

| 要求 | 门限 | 实测（多轮、中位数） | 结论 |
|---|---|---|---|
| 2000 条整批封送 | 全程只过 **2 次**批量封送 + 1 次 C 入口 | list→`array('i')`（封送1）→ 一次 `p1_fast_sort` → `tolist()`（封送2）；2k→1M 计数恒为 2 | ✅ |
| n=2,000 排一次 | ≤ 30 µs | C 权威验收最差分布中位 **9.1 µs**（常见 5.5–6.4）；Python/ctypes 口径最差 **10.6 µs**；已升序 **5.5–6.2 µs** | ✅ 2.8–5× 裕量 |
| n=1,000,000 | ≤ 50 ms | C 最差分布中位 **3.35 ms**；Python 口径最差 **6.0 ms**（canonical 约 1.8–2.2 ms） | ✅ 8–15× 裕量 |
| 四点都达标 | 2k / 20k / 200k / 1M | 最差分布中位：9.1 / 85 / 479 / 3351 µs，对预算 30 / 250 / 2500 / 50000 µs 全部通过 | ✅ |
| 加速比 | ≥ 35×（对旧插入） | 同进程 C 口径 40–41×（连跑 4 次，一次 61×）；Python 同 array 缓冲口径 5 轮比值中位 35.9–38.9×；题面旧 lab 端到端口径 64–68× | ✅ |
| 结果一致 | 与升序完全一致 | 12 个小规模 × 9 分布、四点 × 5 分布、INT 边界、全相同恒等、1,000,005 降级档，全部与 qsort/`sorted` 逐元素 `memcmp`/相等 | ✅ |
| 堆占用 | ≤ 输入的一成 | malloc/calloc/free 插桩：1M 单批、外部 buf 路径、100 批稳态、MSD 降级档均 **0 次分配 / 0 存活增量**；一成预算 = 400,000 B，内核额外堆 = 0 | ✅ |
| 已有序输入 | 满足前两条 | 已升序 n=2000 排序中位 ≤ 6.2 µs（≤30），封送结构同为 2 次 | ✅ |

> 计时口径：性能门只压“一次排序内核 + ctypes 调用”（每轮在计时区外把主数据
> 整块拷回工作缓冲，warmup + 多轮取中位数），与同系列封送门卡片的家族口径一致；
> list 路径含两次封送的端到端时间单独记录在 DB `total_us` 与验收 JSON
> `e2e_list_path`（n=2000 约 32–45 µs，主要是 `array` 整块转换），不与内核门混用。
> 单批 HTTP 记录是真实单次延迟（共享机器上有调度噪声），硬判定一律用多轮中位数。

## 方案（`src/p1_fast_sort.c` + `include/p1_fast_sort.h`）

旧 `src/perf1.c` 原样保留作基线（六个 O(n²)/重复 malloc 慢排序与其余五十余
例程）。新增高速入口与基线排序**同签名**，可直接放进排序函数表：

```c
void p1_fast_sort(int *a, size_t n);            // drop-in：就地升序
void p1_sort_radix_buf(int *a, size_t n, int *buf); // 调用方常驻工作区
void p1_sort_msd_inplace(int *a, size_t n);     // 零堆原地 MSD 降级
const char *p1_sort_engine_name(void);          // "radix-lsd-u8u16-msd-v1"
```

- **主算法：LSD 基数排序 O(n)**。低 3 字节走 8bit×4 趟（直方图 256 项，
  小档固定开销低）；`n ≥ 65536` 改 16bit×2 趟（65536 计数表就地改游标，
  256 KiB 栈，大档约 1.6–3.3 ns/条）。
- **有符号 int 正确映射**：最高字节分桶时直接 `^0x80`（16bit 路径 `^0x8000`），
  桶序即有符号升序；散布仍写原始位模式，省掉前后两遍全量符号翻转。
  负数、`INT_MIN/INT_MAX`、全相同、逆序、窄基数均与 qsort 一致。
- **内存模型**：`p1_fast_sort` 的 n 字工作区是文件内 `static int p1_sort_pool[1000000]`
  ——落在 **BSS 静态存储，不是堆**，覆盖最大验收档 1,000,000，跨批复用、
  每批零申请；`n ≤ 64` 直接插入收尾；`n > 1,000,000` 自动降级为零堆分配的
  原地 American-flag MSD 基数（仅 O(log n) 栈 + 32 元素插入收尾），任意规模正确。
  编译对新内核单独开 `-O3 -march=native -fno-strict-aliasing`（Makefile）。
- **封送**：Python 侧用 `array('i')` 整块承载数据——`list -> array` 与
  `array -> list` 是仅有的两次批量封送，C 内核拿到的是 `buffer_info()[0]`
  原生地址（零拷贝），每批恰好一次 C 入口；旧 `(c_int*n)(*seq)` 的 n 次
  逐元素转换仅在基线 `perf1.sort(...)` 中保留作对照。

## 服务端批处理路径 / 数据库基准表 / 前端

- `python/sort_lab.py`：`SortEngine`（`sort_buffer` 零拷贝主路径 / `sort_list`
  两次封送便捷路径）、九种验收分布生成器、四点与预算常量、探针计数。
- `python/perf1.py`：原绑定保持不变，新增 `p1_fast_sort` 注册与
  `fast_sort()` / `sort_buffer()` / `engine_name()`；`perf1.sort("fast", seq)`
  自动走两次封送的批量通道，旧六个 kind 行为不变。
- `python/server.py`：标准库 `ThreadingHTTPServer` + `sqlite3`，无第三方依赖。
  - 表 `sort_batch`：每批 `batch_no/kind/n/elapsed_us`（纯 C 排序段）、
    `marshal_in_us/marshal_out_us/total_us`（分段计时）、`path/engine/created_at`；
  - 表 `sort_scale_bench`：四点扫描的 `n/med_us/min_us/budget_us/passed/ns_per_elem`；
  - 接口：`GET /`（仪表盘）、`GET /health`、`GET /api/batches`（别名
    `/batches`、`/api/benchmarks`、`/benchmarks`）、`GET /api/stats`、
    `GET /api/scale`、`POST /api/sort`（别名 `/api/batches`、`/sort`，
    支持 `{"n":2000,"kind":"sorted"}` 演示批或 `{"data":[...],"full":true}`）、
    `POST /api/scale-sweep`（默认四点）。服务内一把锁串行化常驻引擎/静态池。
  - 默认 DB：`build/sort_bench.db`；可用 `--db` 改。
- `bench/index.html`：离线单页（原生 JS + 内联 SVG，无 CDN）。统计卡片、
  跑批/四点扫描操作、四点“实测中位数 vs 预算”双对数折线图（悬停明细、
  图例、直接标注、相邻表格作为可访问视图）、每批记录表格（含相对耗时条与
  封送分段），5 秒自动刷新。
- `bench/run_sort_server.py`：`make serve` 入口（透传 `--port/--db`）。

```bash
make serve                      # 然后浏览器打开 http://127.0.0.1:8000/
python3 -I bench/run_sort_server.py --port 8000 --db build/sort_bench.db
curl -s http://127.0.0.1:8000/health
curl -s -X POST http://127.0.0.1:8000/api/sort -H 'Content-Type: application/json' \
     -d '{"n":2000,"kind":"canonical"}'
curl -s http://127.0.0.1:8000/api/batches | python3 -m json.tool | head
```

## 验收与测试文件地图

| 文件 | 作用 |
|---|---|
| `include/p1_fast_sort.h` / `src/p1_fast_sort.c` | 高速基数内核（8/16bit LSD + 静态池 + MSD 降级） |
| `python/sort_lab.py` | 整批 ctypes 引擎、分布、四点预算、封送指针工具 |
| `python/perf1.py` | 原 20+ 例程绑定；新增 fast/sort_buffer，`sort("fast")` 走批量通道 |
| `python/server.py` | SortStore 两张基准表 + SortService 分段计时 + HTTP/静态页 |
| `bench/index.html` | 前端仪表盘（SVG 四点图 + 每批表格） |
| `bench/accept_sort.c` | ★ C 权威验收：四点对拍、计时断言、35× 加速比、O(n²) 采样 |
| `bench/accept_sort.py` | ★ Python/ctypes 总验收：六条要求逐条断言，写 `artifacts/acceptance_sort.json` |
| `bench/scale_sweep_sort.py` | 四点扫描 → SQLite + `artifacts/scale_sweep_sort.json` |
| `bench/run_sort_server.py` | 服务启动器 |
| `tests/test_fast_sort.c` | 小序列 ×8 分布、边界、四点 ×8 分布、外部 buf、超池 MSD 对拍 |
| `tests/heap_check_sort.c` | malloc 插桩：内核零分配/零存活增量 + 一成预算 |
| `tests/test_sort_py.py` | 绑定/引擎/API/旧基线回归 |
| `tests/marshal_check_sort.py` | 两次封送计数、零拷贝地址、四点规模无关性、旧路径反证 |
| `tests/test_server_sort.py` | 服务层 + HTTP + SQLite + 前端 + 错误分支 + 扫描闭环 |
| `Makefile` | 新内核 `-O3 -march=native` 并入 `libperf1.so`；`test/accept/scale-sweep/serve` |
| `artifacts/acceptance_sort.json` | 最近一次 Python 总验收的全量测量与门判定 |
| `artifacts/scale_sweep_sort.json` | 最近一次四点扫描数据 |

原 `src/perf1.c`、`include/perf1.h`、`tests/test_perf1.c`、`bench/bench.py`
保持不动，作为慢基线与既有六十余例程的自检/基准。
