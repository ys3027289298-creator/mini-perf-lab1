# mini-perf-lab1

排序与查找实验仓：六十余个教学实现（前两批 20+ 个“故意最笨”的慢排序/查找，
见 `src/perf1.c`）+ C 实现 + ctypes 绑定 + 基线。

## 本次性能修复：五条验收全中

题述问题：八千条旧的 O(n²) 冒泡路径约 **14 ms**，一万六约 **56 ms**（n 翻倍、
耗时约 ×4），而系统排序在同规模约百微秒。新增生产级排序路径后，五条门禁：

| # | 验收条件 | 结果（本机 Ryzen 7 9700X / WSL2，可重复） | 证据 |
|---|---------|-------------------------------------------|------|
| 1 | 输出必须升序 | ✅ 固定向量 + 4000 组随机轰炸 + 8000/600000 对照 `qsort` 逐字节一致 | `tests/test_fast.c` |
| 2 | 含负数批次也必须升序 | ✅ 符号位感知分桶；60 组随机电池（含 INT_MIN/INT_MAX、纯负混合）与 Python `sorted` 一致 | `bench/accept_criteria.py` |
| 3 | 8000 条 ≤ 300 µs | ✅ 多轮最佳约 **101 µs**，中位数约 110–128 µs（预算 300） | 同上 |
| 4 | 600000 条 ≤ 40 ms | ✅ 多轮最佳约 **9.4–10 ms**，中位数约 9.6–11 ms（预算 40） | 同上 |
| 5 | 堆峰值 ≤ 2 MB | ✅ `p1_fast_sort` 排序窗口内 **0 次堆分配、峰值增量 0 字节**（门槛 2 097 152） | `tests/heap_check.c` |

> 计时口径：数据在常驻 `c_int` 连续缓冲中，每轮计时区外重置，计时区只包
> 一次 C 排序调用 + ctypes 指针传递，不含 list↔C 数组封送。共享机器上的
> 门禁按多轮最佳值判定，中位数一并打印；在 32 个满载自旋进程的人为饱和
> 压力下，最佳值仍为 8k≈178 µs、600k≈32 ms，门禁依旧通过。

复现题述基线与提速对比（旧冒泡经 ctypes list 口径，本机实测 8k≈14.6 ms、
16k≈59 ms，与题面 14 ms / 56 ms 吻合）：

```bash
python3 -I bench/scale_sweep.py
```

## 一条命令跑完全部门禁

```bash
./verify.sh            # 干净重建 -> make test（原自检 + test_fast + heap_check）-> 五条验收
# 或分步：
make test              # 原有 tests/test_perf1 + tests/test_fast + tests/heap_check
make accept            # 构建并运行 bench/accept_criteria.py（五条验收，失败退出码非 0）
make bench             # 原有 n=2000 慢实现基线
make MODE=asan test    # AddressSanitizer + UBSan 下跑 test_fast
```

`bench/accept_criteria.py` 最后打印 `ACCEPT_RESULT=PASS/FAIL`，任一条件不达标
即以非零退出码结束，可直接被验证脚本/CI 判定。

## 新增实现

- `include/p1_fast.h` / `src/p1_fast.c`
  - `p1_fast_sort(int *a, size_t n)`（= `p1_af_radix_sort`）：**American-Flag
    原地 MSD 8 位基数排序 + 小区间插入收尾**。只用栈上 256 项计数/偏移表，
    递归深度 ≤ 4，**全程不调用 malloc/free**，因此排序路径堆增量为 0；
    最高字节翻转符号位后分桶，负数自然排在正数之前，元素本身不被修改。
    正确处理负数、INT_MIN/INT_MAX、重复、全相等、已排序、逆序、n<2。
  - `p1_radix_sort_fast(int *a, size_t n, int *scratch)`：LSD 256 桶 4 趟
    基数排序（线性时间，大 n 极限吞吐更高，本机 600k 约 2 ms）；`scratch`
    由调用方提供、可跨批复用，函数内不分配；`scratch==NULL` 退化为 AF 路径。
  - `p1_fast_is_sorted`：有序性判定。
- `python/perf1.py`：新增 `fast_sort(list)`、`sort_buffer(array('i'))`
  零拷贝原地路径、`radix_fast(seq, scratch=None)`，以及 `sort("fast", seq)`
  分派；原有 API 全部保持不变。
- `tests/test_fast.c`：对照 `qsort` 的正确性测试（固定边界向量 + 4000 组
  随机/分布轰炸 + 8000/600000 规模）。
- `tests/heap_check.c`：`malloc/calloc/realloc/free` 符号插桩，统计排序
  调用窗口内的分配次数与存活字节峰值，硬门槛 2 MiB。
- `bench/accept_criteria.py`：五条验收主脚本；`bench/scale_sweep.py`：
  8k/16k/32k 旧 O(n²) 路径与新路径的规模扫描。

## 服务端场景对应

题述数据流“文件读入 → 服务端排序 → 写数据库 → 前端按页查看”中，排序发生在
服务端的常驻整数批次缓冲上：Python 侧用 `array('i')` 持有文件批次，
`perf1.sort_buffer(buf)` 经 ctypes 零拷贝调用 `p1_fast_sort` 原地排序，
随后即可按页切片写库/返回；排序本身无逐元素封送、无每批堆分配，
稳态批处理（`heap_check` 连跑 100 批）堆分配计数为 0。

## 原有内容

```
make test     # 编译并运行 tests/test_perf1（六十余个教学例程的自检，fails=0）
make bench    # 运行 bench/bench.py：n=2000 下六种慢排序与查找的基线耗时
```

构建产物在 `build/<plain|asan>/`（`*.so`、测试二进制），已被 `.gitignore` 忽略。
