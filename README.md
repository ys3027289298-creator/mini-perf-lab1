# mini-perf-lab1

排序与查找，二十个慢实现 + ctypes 绑定 + 基线。

```
make test
make bench
```

## 三色划分（荷兰国旗）

`p1_dutch_flag` / `p1_three_way` 把数组就地排成 `[<pivot][==pivot][>pivot]`。

- 小数组（< 1e6）走经典 Dijkstra 原地交换，无额外内存。
- 大数组内部多线程并行：分块计数 → 前缀和定全局三段边界 → 各线程向
  不相交子段散写 → 并行拷回；线程数随规模与在线 CPU 数自适应（上限 12）。
- 任一分配失败自动退回原地 Dijkstra，正确性不受影响。
- `make test` 中的 `test_dutch_flag` 覆盖两值/三值、缺值、计数守恒，
  并打印 2100 万、4200 万两档耗时（预算 45 ms）。
