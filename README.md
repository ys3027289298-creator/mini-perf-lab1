# mini-perf-lab1

排序与查找，二十个慢实现 + ctypes 绑定 + 基线。

`p1_lis_length` 已换成 O(n log n)（尾巴数组 + 二分），`p1_lis_length_ref` 保留 O(n^2) DP 仅作校验。

```
make test
make bench
python3 bench/bench_lis.py   # LIS 达标基准
```
