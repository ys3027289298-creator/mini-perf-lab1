# mini-perf-lab1

排序与查找，二十个慢实现 + ctypes 绑定 + 基线。

```
make test
make bench
```

## is_sorted 快路径（两千四百万 int / 9ms 门禁）

`p1_is_sorted` 在朴素标量早退出扫描之上加了运行时分派的 SIMD 内核：
AVX-512（16 对相邻元素/指令）、AVX2（8 对）、无 SIMD 时回退标量；
语义不变（非降序，相等合法；空、单元素、全相等均返回 1），
发现 `a[i] > a[i+1]` 立即退出，乱序在开头时首个向量块即返回。

一键验收（五样判据 + ASan + C/Python 双路 24M 9ms 硬门禁，报告落盘
`artifacts/is_sorted_acceptance_report.txt`）：

```
./verify.sh
```

单独跑 24M 基准：

```
gcc -O2 -Iinclude bench/bench_is_sorted.c build/plain/perf1.o -o /tmp/bench_is_sorted
/tmp/bench_is_sorted 24000000 21
python3 -I bench/bench_is_sorted.py
```

本机（Ryzen 7 9700X / WSL2）实测 24,000,000 个 int（96 MB）：
升序 best ≈ 2.6–3.6 ms（门禁 9 ms，余量约 2.5–3.4×），
开头乱序 ≈ 0（首块退出），末尾乱序 ≈ 2.6–3.6 ms。
