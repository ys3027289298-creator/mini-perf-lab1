# mini-perf-lab1

排序与查找：慢实现基线 + ctypes 绑定 + 工程级快排 + 服务端批处理闭环。

## 背景与问题

旧的 Python 绑定（`python/perf1.py` 的 `sort()`）对**每个元素**做一次
Python↔C 转换：进 `(c_int*n)(*data)`、出 `list(a)`。剖析显示 n=2000 时
光封送就约 160µs，占整批耗时约九成，且这一占比不随 n 变化（封送与排序都是 O(n)）。
C 里的排序例程本身也是故意写慢的 O(n²)/重复分配版本，直连 C 仍比系统排序慢约 70 倍。

## 方案

### C 层（新增 `src/p1_fast.c`，旧 `src/perf1.c` 原样保留作基线）

- `p1_radix_sort_fast`：LSD 基数排序，base-256、最多 4 趟，符号位翻转处理负数；
  线性 O(n)，高位全 0 的趟自动跳过。**函数内不分配**，scratch 由调用方常驻提供。
- `p1_introsort`：三向切分 + 三数取中 + 小区间插入 + 深度超限转堆排，
  最坏 O(n log n)，**零堆分配**（仅 O(log n) 栈），作为无 scratch 时的保底。

### Python 绑定（`python/perf1.py` 新增批量接口，旧接口保留）

`BatchSorter` 持有两块跨批复用、只扩不缩的原生缓冲（work + scratch，
峰值 ≤ 2n 个 int）。三条路径：

| 路径 | 封送 | 用途 |
|---|---|---|
| `sort_buffer(array)` | 排序段 0 次，原地 | 服务端主路径，数据常驻原生内存 |
| `load()`+`sort()`+`to_list()` | 整批 2 次批量 | 分步，结果留在 work |
| `sort_fast(list)` | 整批 2 次批量，list→list | 便捷封装 |

批量封送走 `array('i', ...)` 与 `memmove`，整块搬运，与 n 无关地恒为 2 次
（旧实现是 2n 次逐元素转换）。

### 服务端闭环（`python/server.py` + `bench/index.html`）

- `SortService` 在批处理路径上排序并分段计时；
- `BenchmarkStore` 用 sqlite 把每批耗时写入 `sort_benchmark` 基准表；
- `make_server` 提供只读 HTTP 接口，`bench/index.html` 按接口显示每批耗时。

## 用法

```
make test     # C 测试 + 堆插桩 + Python 正确性/封送/服务闭环
make bench    # 旧基线 + 验收基准
python3 -I bench/scale_sweep.py                 # 2k→1M 全规模扫描
python3 -I bench/run_server.py --port 8000      # 起服务，浏览器打开看基准
```

接口：`GET /health`、`GET /benchmarks?limit=`、`GET /stats`、`GET /`（前端页）。

## 验收结论（本机 gcc 13 -O2，WSL2）

| 需求 | 结果 |
|---|---|
| 整批最多两次封送 | 批量封送恒 2 次、与 n 无关；主路径排序段 0 次 |
| 2000 条排一次 ≤ 30µs | 零拷贝主路径 **~7.3µs** |
| 100 万条 ≤ 40ms | radix **~3.2ms**（余量约 12 倍） |
| 结果与升序完全一致 | 7 种分布 × 多规模，对拍 qsort/`sorted` 全过 |
| 无一次性大块分配 | 排序函数内 0 分配；稳态 100 批 0 分配（插桩验证） |
| 堆占用 ≤ 输入 2 倍 | 峰值含输入正好 2.00×，排序额外 1× |
| 同批排两次结果相同 | 原地确定性排序，幂等测试通过 |
| 2k→1M 全达标 | 每元素稳定 3–6ns，近似线性 |

内存安全经 ASan/UBSan/LeakSanitizer 检查无报错、无泄漏。
默认算法用 radix（全规模达标）；introsort 在 1M 全范围约 50ms 超 40ms 预算，
仅作为零堆保底，不作默认。
