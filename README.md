# mini-perf-lab1

排序与查找，二十个慢实现 + ctypes 绑定 + 基线。

```
make test             # C 自检（含 ASan：MODE=asan）+ 堆峰值核查 + Python 测试
make bench            # 原基线
make bench-sort       # 排序五条验收线分档基准
```

## 快速排序：LSD 基数 + 有界分块 + 缓冲归并

线上慢路径是 O(n²) 的冒泡/插入/选择一类实现：1500 条要约 600 µs，
3000 条涨到 2.4 ms。新实现 `p1_sort_fast`（`src/perf1_sort_fast.c`，
旧慢实现全部保留作对照）把同一规模压到个位数微秒。

### 算法

- **块内 LSD 基数排序**：base-256、32 位 key 固定 4 趟，符号位翻转把
  有符号数值序映射成无符号字典序，统一处理负数。顺序读写、缓存友好，
  是 16 万档能进 2ms 的关键（比较类 O(n log n) 在这档慢一个量级）。
- **有界分块**：朴素 LSD 需要与输入等大的 scratch（16 万 int ≈ 625 KiB），
  超过 500 KiB 预算。超过缓冲容量的输入递归切成每个都不超过
  `SORT_FAST_SCRATCH_CAP`（80000 int ≈ 312.5 KiB）的块，块内各跑 LSD。
- **缓冲归并**：相邻有序块归并时把左段暂存进同一块 scratch，再与留在
  原数组的右段流式合并。写指针恒满足 `wi <= ri`，右段未读元素不会被覆盖；
  同一块 scratch 在 LSD 与归并间复用，工作内存始终有界。

### 五条验收线（实测，本机）

| 需求 | 预算 | 实测 | 判定 |
|---|---|---|---|
| 输出升序 | — | 与 `qsort`/`sorted` 逐元素一致 | ✅ |
| 有序输入恒等 | 逐个相等 | 已升序输入输出与原输入相同 | ✅ |
| 1500 条耗时 | ≤ 18 µs | ~5–7 µs | ✅ |
| 16 万条耗时 | ≤ 2 ms | ~0.9–1.2 ms | ✅ |
| 排序期堆峰值 | ≤ 500 KiB | ≤ 312.5 KiB（`--wrap=malloc` 实测） | ✅ |

### 内存口径

`tests/test_sort_alloc.c` 用 `-Wl,--wrap=malloc,free` 拦截，只统计
**排序调用期间**的存活字节峰值（输入数组在调用外分配，不计入）：

- `p1_sort_fast_with(a, n, scratch, cap)`：scratch 由调用方注入并可跨批复用，
  排序内 **零 malloc**，服务端热路径用它；
- `p1_sort_fast(a, n)`：自管理一块有界 scratch，单次分配
  ≤ 312.5 KiB，结束即归还；
- 分配失败时退回 `qsort`，正确性优先。

### Python 接口（`python/perf1.py`）

- `sort_fast(seq)`：list 进 list 出，整批一次 C 调用（进、出各一次封送）；
- `sort_buffer_fast(array('i', ...))`：原地、零拷贝；
- `FastSorter`：常驻 scratch 跨批复用，稳态下每批零大块分配。
