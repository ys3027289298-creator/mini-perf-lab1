# mini-perf-lab1

排序与查找，六十余个慢实现 + ctypes 绑定 + 基线；
另含一个面向“两千一百万条记录按字段排序”的稳定快内核 `keysort_fast`。

```
make test      # 原有全部 C 自检 + keysort 契约/对拍 + 21M 五条验收（含 57ms 门槛）
make bench     # 原始 n=2000 基线 + bench/bench_keysort.py（ctypes 五条件验收）
make accept    # 只跑 21M 验收驱动（可带参：./build/plain/accept_keysort [线程] [轮数]）
make           # 构建 libperf1.so 与全部测试/验收程序
make MODE=asan test   # ASan+UBSan 跑两个正确性套件（计时门槛仅 plain 判定）
```

## 记录按字段排序：`p1_sort_by_key` / `ks_sort_by_key`

题面现象：按某个字段排两千一百万条记录后，字段已经升序，但重复键那几条的
内容互相串位；字段全不相同时正常，规模翻倍后串得更多。根因是排序时键数组
与记录载荷没有作为同一条记录一起搬动（或用了非稳定的独立重排）。

契约（五条，一条不落）：

1. 排完之后 `keys` 非降；
2. 每个位置的 `(key, vals[i])` 来自同一条原始记录（`vals` 存原始下标时
   恒有 `keys[i] == orig[vals[i]]`）；
3. 所有 key 相同时记录顺序不变（稳定；全等 / 已升序在扫描阶段直接原样返回）；
4. 空数组、单条记录、以及“记录只有一个 int 字段”的定长布局都正确
   （`ks_sort_records_int_field` / Python `perf1.sort_keys` /
   `perf1.sort_records(records, key=...)`）；
5. 21,000,000 条在本机（AMD Ryzen 7 9700X，8 核 16 线程，Ubuntu 24.04 WSL2，
   gcc 13 `-O3 -march=native`）best-of-7 不超过 57 ms：实测随机全 int
   best ≈ 42–46 ms、重复键 mod-4096 best ≈ 33–40 ms、全等/已升序 ≈ 3–6 ms；
   4200 万重复键正确性翻倍回归通过（≈ 84 ms）。共享机器上同批任务抢占会
   抬高 median/max，门槛按 best-of 轮判定，与 `tests/accept_keysort.c` 一致。

实现（`src/keysort_fast.c`，`include/keysort_fast.h`）：

- 把 `(key, val)` 打包成一条 64 位记录（高 32 位为翻转符号位后的 key，
  无符号比较等价于有符号升序；低 32 位为 val），所有搬动都以整条记录为单位，
  从机制上杜绝“键动了、内容没跟着动”；
- 自适应两级稳定基数排序：并行扫描求公共位/升序标志与高 11 位直方图，
  以最高变化位为顶选 ≤11 位分桶窗口（小值域重复键会落到真正变化的高位，
  桶均约十条，直接插入；随机全 int 为 2048 桶、桶均约一万条、常驻 L2）；
- 各线程独立直方图行 + 全局前缀和得到互不重叠的桶内落点，稳定分散；
  桶间原子领桶并行做桶内 LSD 基数排序，最后一遍直接拆回 `keys/vals`；
- 阶段间用 pthread join 汇合（无线程屏障死锁面），创建失败有串行补跑与
  插入兜底；主打包缓冲按容量进程内复用并提示 THP，避免每轮 168 MB 缺页；
- 默认线程数取物理核数（8），`ks_set_threads` /
  `perf1.set_sort_threads` 可覆盖（上限 16）。

入口与验证：

- 正式 ABI `void p1_sort_by_key(int *keys, int *vals, size_t n)`
  （`src/perf1.c`）已改为委托该内核，旧调用方与 ctypes 绑定不变；
- `python/perf1.py` 新增 `sort_by_key` / `sort_keys` / `sort_records` /
  `set_sort_threads`，并注册 `p1_sort_by_key` 的 ctypes 签名；
- `tests/test_keysort.c`：边界、8 种键形 × 15 种规模、强制 1/2/4/16 线程、
  与 `qsort` 稳定参考逐条对拍、多字段/单字段定长记录，ASan+UBSan 干净；
- `tests/accept_keysort.c`：21M 六布局（全随机 / mod-4096 重复 / 全等 /
  已升序 / 逆序 / mod-1M）每轮全新数据计时并全量校验升序、置换、配对、
  同键稳定，best ≤ 57 ms 硬门槛，外加 42M 翻倍回归；
- `bench/bench_keysort.py`：ctypes/高层 API 五条件验收，
  `--json artifacts/acceptance_keysort.json` 输出指标证据。

## 其余内容

`src/perf1.c` 保留六十余个教学用慢实现（冒泡/插入/选择/归并/快排/堆排、
各类查找、选择、集合、基数/桶/Shell 等），`tests/test_perf1.c` 为其自检，
`bench/bench.py` 是 n=2000 的逐条 ctypes 封送基线。
