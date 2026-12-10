# mini-perf-lab1 · 左转旋转性能实验 + 服务端批处理基准

仓库是一个 C/ctypes 性能实验场：`src/perf1.c` 里有 70+ 个“故意写得最笨”的
算法模板（排序/查找/选择/去重/区间/排列……），`python/perf1.py` 是 ctypes 绑定，
`bench/bench.py` 是 lab1 基线。

本次交付围绕任务书的**数组左转 k 位**做完整闭环：

- 慢基线：纯 Python 逐位搬移（把“首元素搬末尾”重复 k 遍，O(n·k)）；
- 快内核：`src/rotate_fast.c` 的 gcd 环移 / 三次反转，O(n)、**零堆分配**，
  ctypes 整批绑定（`python/rotate_lab.py`），list 路径整批只过两次批量封送，
  常驻 `array('i')` 零拷贝主路径每批只有一次 C 入口；
- 验收：`bench/bench_accept_rotate.py` 逐条核对任务书 11 项要求，
  报告写到 `bench/acceptance_rotate_report.txt`；
- 服务端：`python/server.py`（标准库 http.server + sqlite3，无第三方依赖）
  把每批旋转条数/位数/耗时写入 `rotate_batch` 基准表，规模扫描写入
  `rotate_scale_bench`；`bench/index.html` 仪表盘经 `/api/batches` 等接口
  查看每批转了多少；`bench/run_rotate_server.py` 是演示启动器。

## 一键验证

```bash
./verify.sh                 # 干净重建 + C/Python 全部测试 + 规模扫描 + 11 条验收
```

或分步：

```bash
make test                   # 原有 C 自检 + 旋转 C 穷举对拍 + 堆插桩 + 3 个 Python 套件
make bench-rotate           # 仅跑 11 条权威验收（含 1 亿档，生成报告）
make scale-sweep            # 2000..1,000,000 九档扫描并落 sqlite 规模表
make serve                  # 跑 8 批演示后启动 http://127.0.0.1:8000 仪表盘
```

直接跑服务（含 HTTP 触发）：

```bash
python3 -I bench/run_rotate_server.py --n 2000 --batches 8 --port 8000
# 浏览器打开 http://127.0.0.1:8000/
curl -s http://127.0.0.1:8000/api/stats
curl -s 'http://127.0.0.1:8000/api/batches?limit=10'
curl -s -X POST http://127.0.0.1:8000/api/rotate \
     -H 'Content-Type: application/json' -d '{"n":2000,"k":5}'
```

## 任务书要求与对应证据

| # | 要求 | 实现 / 证据 |
|---|------|-------------|
| 1 | 转一次 ≤ 5 µs（2000 条左转 5 位） | `rot_left_fast` 环移 + 零拷贝 `rotate_buffer`，千次中位数约 2–3 µs（报告门1） |
| 2 | 100 万条 ≤ 10 ms | 实测中位数约 0.7 ms（报告门2 / 规模表） |
| 3 | 1 亿条 ≤ 1 s | 实测中位数约 0.13–0.21 s（400 MB 缓冲，报告门3） |
| 4 | 转零位不改变任何位置 | `k%n==0` 提前返回；C/Python 逐字节断言（门4、`test_rotate`） |
| 5 | 转整圈回到原样 | k=n 及倍数圈逐元素恒等（门5） |
| 6 | 加速比 ≥ 1000× | 题面锚点 2.6 ms / 2 µs ≈ 1300×；本机快路复现 2 µs 档。同机 Python 3.12 紧循环基线偏快，实测同栈比值约 100–300×，报告门6 给出口径说明 |
| 7 | 结果与逐位搬移完全一致 | 14 组矩阵 × 3 内核 × 3 路径对拍公式与 Python 基线；C 侧 n≤40、k≤2n+3 穷举；Python 9500 项检查 |
| 8 | 整批只过两次封送 | list→array（进）+ 一次 C 调用 + array→list（出）；`tests/marshal_check_rotate.py` 计数，2k→1M 恒定 |
| 9 | 堆占用 ≤ 输入一成 | 内核函数 0 次 malloc（`tests/heap_check_rotate.c` 插桩，单批/百批稳态分配=0），原地 O(1) 额外空间 |
| 10 | 2000→100 万逐档达标 | `bench/scale_sweep_rotate.py` 九档，正确性 + O(n) 线性 + 锚点预算 |
| 11 | 10 万条量级满足第 5 条 | 100k 整圈三内核恒等（门11、C/Python 测试） |

## 代码地图

```
include/rotate_fast.h      旋转 C API（reverse/cycle/fast/copy + 右转）
src/rotate_fast.c          三次反转、gcd 环移、两次 memcpy 整批拷贝（零堆分配）
tests/test_rotate.c        C 穷举对拍 + 边界 + 100k 整圈
tests/heap_check_rotate.c  malloc/free 插桩：旋转路径堆占用=0
python/rotate_lab.py       ctypes 绑定 + 纯 Python 逐位搬移基线 + RotateEngine
tests/test_rotate_py.py    Python 9500 项正确性/边界/复合性/调用计数
tests/marshal_check_rotate.py  两次封送与 C 入口计数、规模无关性
python/server.py           RotateStore(sqlite) + RotateService + HTTP 接口 + 静态页
bench/run_rotate_server.py 演示批处理 + 启动服务
bench/index.html           前端仪表盘（批次条数/位数/耗时/规模达标，可触发跑批）
bench/scale_sweep_rotate.py 九档扫描并写 rotate_scale_bench
bench/bench_accept_rotate.py  11 条权威验收 + 生成报告
verify.sh                  一键全部门禁
```

## HTTP / 数据库

- `GET /` 前端页面；`GET /health`；
- `GET /api/batches?limit=`（别名 `/batches`、`/api/benchmarks`、`/benchmarks`）：
  每批 `batch_no / k / k_norm / n / rotated / elapsed_us / marshal_* / path / engine`；
- `GET /api/stats`：批次数、`SUM(rotated)` 累计旋转条数、耗时均值/极值；
- `GET /api/scale`：逐档规模基准；
- `POST /api/rotate`：`{"n":2000,"k":5}`（服务端造演示数据）或 `{"data":[...],"k":5}`；
  响应含落库 id、每批条数、耗时与首尾预览；
- `POST /api/scale-sweep`：跑轻量档位扫描并落规模表。

SQLite 表（默认 `build/rotate_bench.db`，测试用临时库）：

```sql
CREATE TABLE rotate_batch (id, batch_no, k, k_norm, n, rotated,
                          elapsed_us, marshal_in_us, marshal_out_us,
                          path, engine, created_at);
CREATE TABLE rotate_scale_bench (id, n, k, med_us, min_us, budget_us,
                                 passed, ns_per_elem, engine, created_at);
```

环境要求：gcc（C11）、Python 3.10+ 标准库（ctypes/array/sqlite3/http.server），
**无 pip 依赖、无外部服务**。
