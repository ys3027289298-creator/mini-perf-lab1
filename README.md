# mini-perf-lab1

排序与查找的性能实验仓库：六十余个故意写得很笨的 C 模板（O(n²) 排序、
每次递归 malloc、线性下界等），通过 ctypes 接给 Python；另有大规模验收
用的高速排序内核与逐条对拍/基准。

## 常用命令

```sh
make test            # 原有 C 自检（fails=0）+ sort_fast 三千余例对拍
make bench           # n=2000 的旧实现基线（bench/bench.py）
make bench-fast      # 排序题五条验收：C 全规模台 + Python ctypes 验收
make bench-sort-c    # 只跑 C 全规模验收（27M/54M，qsort 参考逐字节比对）
make bench-sort-py   # 只跑 Python/ctypes 五条验收
make MODE=asan test  # ASan+UBSan 下跑全部 C 测试（零报告）
```

构建产物在 `build/plain/`（`libperf1.so`、`test_perf1`、`test_sort_fast`、
`bench_sort_fast`）；`make clean` 可清掉。

## 大规模排序：27M / 54M 单次 ≤ 8 秒

题目五条，缺一不可：

1. 排完是升序；
2. 结果与输入排序后的值逐个相等（多重集一致）；
3. 重复值一个不少；
4. 全部相同时近乎不花时间；
5. 27_000_000 与 54_000_000 两档，单次调用都不超过 8 秒。

### 实现

- `include/sort_fast.h` + `src/sort_fast.c`：`p1_fast_sort(int *a, size_t n)`。
  - 键变换 `key = (uint32_t)v ^ 0x80000000`，把 int32 数值序映成
    uint32 字典序，负数、`INT_MIN/INT_MAX` 无需特判；
  - 顶层单遍检查已有序（全等输入在此覆盖），有序直接返回；
  - 否则原地 8 位 MSD 基数排序（American Flag 换位），字节全同的桶
    自动下探，小桶（≤48）插入排序收尾；递归深度 ≤ 4；
  - 零堆分配、确定性、纯 C11，`-O2` 通用 x86-64 即可，不依赖
    `-march=native` 或 SIMD。
- `src/perf1.c`：`p1_radix_sort` 转调 `p1_fast_sort`。题面描述的
  “值越互不相同、范围越宽越慢，大半重复最快，全等空转”正是旧十进制
  基数（每轮 malloc、带 64 位除法）的画像；旧实现保留为
  `p1_radix_sort_naive` 供对照。
- `python/perf1.py`：新增 `sort_fast(seq)`（list 路径）、
  `sort_fast_buffer(array('i'))` 与 `radix_sort_buffer(buf)`
  （零拷贝、单次 C 调用）；`perf1.sort("fast", seq)` 与
  `perf1.sort("radix", seq)` 都走新内核；原有 API 不变。

### 验证

- `tests/test_sort_fast.c`：3469 个用例，覆盖空/单元素、cutoff 48/49
  边界、`INT_MIN/INT_MAX`、全等/逆序、八种分布、24 个种子与中等规模，
  每个用例同时对拍 `p1_fast_sort` 与转调后的 `p1_radix_sort` 和 qsort；
  普通构建与 `MODE=asan`（`halt_on_error`）均退出 0、无 sanitizer 报告。
- `tests/test_sort_fast.py`：402 个 ctypes 绑定用例，含零拷贝缓冲路径、
  三条快路径与原有六种排序的回归。
- `bench/sort_fast_bench.c`：严格按 27M/54M 两档、题面三种采样分布
  （全 int32 两两不同 / 92% 同值 / 全等）加 sorted/reverse/narrow；
  每个头条分布 3 次**单次**调用并打印三次读数，判定按最坏一次；
  27M 六分布与 54M 头条三档用 qsort 参考拷贝 `memcmp`。
- `bench/bench_sort_fast.py`：经 ctypes 零拷贝路径复跑五条验收，
  与 Python `sorted` 参考做逐元素数组相等比较，并用 `array.count`
  核对重复值计数。

### 实测数字（Ryzen 7 9700X，gcc 13.3 `-O2`，16 核机器上与十余个
并行评测会话共享负载；以下为 `bench/sort_fast_bench.c` 单次调用三次的
最坏读数，单位秒）

| 规模 | 全不同（最慢档） | 92% 同值 | 全等 | 已有序 |
| --- | --- | --- | --- | --- |
| 27,000,000 | 0.873 | 0.256 | 0.090 | 0.049 |
| 54,000,000 | 2.735 | 1.243 | 0.054 | 0.256 |

两档最坏单调用都远低于 8 秒预算（54M 全不同在争抢最严重的一次也只有
2.74 s）。所有规模/分布的排序结果与 qsort 参考逐字节一致。Python
ctypes 路径的读数见 `make bench-sort-py` 的输出。

## 仓库原有内容

`src/perf1.c` 里的六十余个模板（六种基础排序、第二批九种排序、
查找/边界、选择、去重、区间统计、集合运算、置换、旋转等）保持原样，
`tests/test_perf1.c` 的自检 `fails=0`。
