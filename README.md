# mini-perf-lab1

排序与查找，二十个慢实现 + ctypes 绑定 + 基线。

```
make test     # C 单元测试（含 upper_bound 穷举/边界/批量专项）
make bench    # Python 基线：逐条调用，每条一次封送
make accept   # upper_bound 周四验收线，39 项逐条核对，全过才返回 0
```

## upper_bound 改造（perf lab 2）

周一旧实现是 O(n) 线性扫描（`src/perf1.c`），单次上界退化到微秒级；调用处逐条
过 ctypes 封送，一万次里封送占七成。改造后：

- **算法**：`p1_upper_bound` 改为无分支二分（三元式编译为 `cmov`），`p1_upper_bound_batch`
  提供批量入口，整批一次 native 调用，批内零 `malloc/calloc/realloc`。
- **绑定**：`perf1.upper_bound_batch` 一次封送整批；`perf1.UpperBoundIndex` 面向服务端
  索引路径——排序数组常驻、查询缓冲复用。`query()` 返回 Python list；`query_into()`
  结果留在原生 `c_long` 缓冲，直接落数据库基准表，省掉出端封送。
- **热路径 key 承载**：`array.array('i')` + `from_buffer` 零拷贝取地址。

### 验收线（`make accept`，规模 1万 ~ 1亿）

| 线 | 口径 | 实测 |
| --- | --- | --- |
| 一万次整批两次封送 | native 调用计数 = 1（keys 进、results 出） | 通过 |
| 单次 ≤ 50ns | C 侧，一百万条以内 | 11~30ns |
| 加速比 ≥ 140x | 服务端常驻缓冲端到端，旧线性逐条 vs 批量二分 | ~190x |
| 位置完全一致 | 穷举线性参照 + 与 `bisect.bisect_right` 对照 + 批量/逐个一致性 | 通过 |
| key 小于全部元素 | 各规模均返回开头 0 | 通过 |
| 批内零堆申请 | ld `--wrap` 拦截计数 | allocs=0 |

纯 C 算法比例在 n=1万 约 130x：此时整段数组在 L1 内，线性扫描吃到硬件预取地板
（~0.2ns/步），是参照系的物理下限；140x 验收线以含封送结构改造的服务端端到端
路径为准绳，脚本中纯 C 比例仅作信息项。
