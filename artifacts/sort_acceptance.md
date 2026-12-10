# 批处理排序七条判据验收报告

- 生成时间：2026-12-11T06:09:13+0800
- 环境：Linux-6.18.33.2-microsoft-standard-WSL2-x86_64-with-glibc2.39 / Python 3.12.3 / 16 CPU / load=6.49, 5.37, 4.91
- 内核：`fsort-hybrid-2: ordered-scan + insertion(<=64) + in-place-msd-radix (counted-introsort fallback)`
- 结论：**全部通过**

| 判据 | 结果 | 细节 |
|---|---|---|
| C1 | PASS | Python 侧 1328 个用例全部与 sorted() 逐值相等；fs_selfcheck=0；矩阵 24 点另见 C7；不一致 0 个 |
| C2 | PASS | 2k list 路径：C 入口 1 次、批量封送 2 次（进 23.6µs/出 53.4µs）；buffer 零拷贝路径 C 入口 1 次、数据封送 0；四点 list 路径均为 2 封送 + 1 C 入口；探针记录 2000:OK,20000:OK,200000:OK,1000000:OK |
| C3 | PASS | 2k 六形态最差 best=14.76µs（rand1k）/ 限 30µs（余量 2.03x）；已有序 2000 条 list 路径：2 封送、排序段 best=1.20µs（101 次）、结果一致=True；各形态 best：mod37=14.4,rand32=12.1,rand1k=14.8,sorted=1.9,reverse=10.1,nearly=13.4 |
| C4 | PASS | 1M 六形态最差 best=17560.91µs（17.56 ms，形态 rand32）/ 限 50000µs（余量 2.85x）；各形态 best：mod37=7.44ms,rand32=17.56ms,rand1k=9.48ms,sorted=0.52ms,reverse=5.36ms,nearly=9.98ms |
| C5 | PASS | 2k: max cmp/n=2.77(rand32) OK；20k: max cmp/n=1.00(sorted) OK；200k: max cmp/n=1.28(rand32) OK；1M: max cmp/n=4.88(rand32) OK |
| C6 | PASS | heap_check 退出码 0 且末行 PASS；四点窗口 malloc 增量/存活增量/ratio：n=2000 alloc=0 live=0B ratio=0.0000；n=20000 alloc=0 live=0B ratio=0.0000；n=200000 alloc=0 live=0B ratio=0.0000；n=1000000 alloc=0 live=0B ratio=0.0000；100 批稳态增量 [0, 0, 0, 0] |
| C7 | PASS | 四点 pass=[True, True, True, True]；sort_batches 累计 24 行（本次矩阵播种 24 行，含比较次数/耗时/封送/堆字段）；db=/home/ys/feedback/uidreczz28joZu9yYaM/data/sort_baseline.db |

## 四点规模矩阵（每点六形态，最佳样本）

| n | 最差 best | 形态 | 时限 | 最大 cmp/n | 堆比 | 封送 | 结论 |
|---|---|---|---|---|---|---|---|
| 2k | 14.76 µs | rand1k | ≤ 30 µs | 2.77 | 0.0000 | 2 | PASS |
| 20k | 217.95 µs | rand32 | 中点 | 1.00 | 0.0000 | 2 | PASS |
| 200k | 2870.94 µs | rand32 | 中点 | 1.28 | 0.0000 | 2 | PASS |
| 1M | 17560.91 µs | rand32 | ≤ 50 ms | 4.88 | 0.0000 | 2 | PASS |

### 各形态明细

| n | 形态 | best µs | median µs | 比较次数 | cmp/n | 正确 |
|---|---|---|---|---|---|---|
| 2k | mod37 | 14.377 | 15.918 | 28 | 0.014 | ✓ |
| 2k | rand32 | 12.133 | 16.314 | 5537 | 2.768 | ✓ |
| 2k | rand1k | 14.763 | 15.126 | 2 | 0.001 | ✓ |
| 2k | sorted | 1.881 | 1.947 | 1999 | 1.000 | ✓ |
| 2k | reverse | 10.142 | 11.001 | 1 | 0.001 | ✓ |
| 2k | nearly | 13.409 | 14.400 | 73 | 0.036 | ✓ |
| 20k | mod37 | 121.817 | 137.746 | 28 | 0.001 | ✓ |
| 20k | rand32 | 217.949 | 251.874 | 3290 | 0.165 | ✓ |
| 20k | rand1k | 124.193 | 140.892 | 1 | 0.000 | ✓ |
| 20k | sorted | 10.494 | 10.869 | 19999 | 1.000 | ✓ |
| 20k | reverse | 67.927 | 72.844 | 497 | 0.025 | ✓ |
| 20k | nearly | 128.846 | 137.690 | 122 | 0.006 | ✓ |
| 200k | mod37 | 1277.309 | 1389.391 | 28 | 0.000 | ✓ |
| 200k | rand32 | 2870.942 | 3359.873 | 255878 | 1.279 | ✓ |
| 200k | rand1k | 1654.476 | 1805.663 | 1 | 0.000 | ✓ |
| 200k | sorted | 101.081 | 135.710 | 199999 | 1.000 | ✓ |
| 200k | reverse | 912.914 | 956.827 | 1 | 0.000 | ✓ |
| 200k | nearly | 1852.866 | 1929.461 | 12 | 0.000 | ✓ |
| 1M | mod37 | 7441.770 | 7933.631 | 28 | 0.000 | ✓ |
| 1M | rand32 | 17560.914 | 18902.608 | 4884572 | 4.885 | ✓ |
| 1M | rand1k | 9475.152 | 9748.113 | 1 | 0.000 | ✓ |
| 1M | sorted | 521.436 | 550.026 | 999999 | 1.000 | ✓ |
| 1M | reverse | 5360.340 | 5562.921 | 1 | 0.000 | ✓ |
| 1M | nearly | 9984.521 | 10241.993 | 12 | 0.000 | ✓ |

## C6 堆检查（malloc 插桩）

heap_check_pass=True；稳态 100 批 malloc 增量=[0, 0, 0, 0]

| n | malloc 增量 | 存活增量 B | 辅助堆/输入 | 有序 |
|---|---|---|---|---|
| 2000 | 0 | 0 | 0.0000 | ✓ |
| 20000 | 0 | 0 | 0.0000 | ✓ |
| 200000 | 0 | 0 | 0.0000 | ✓ |
| 1000000 | 0 | 0 | 0.0000 | ✓ |

## 叙事基线对照

- 旧 C 气泡排序（仓库 p1_bubble_sort，n=2000 mod37）最佳 0.861 ms，固定比较量级 n(n-1)/2=1999000；
- 系统 libc qsort 计数回调：17739 次比较（8.87/n），结果正确=True；
- Python 内置 sorted(n=2000) 最佳 32.77 µs；
- fsort 生产内核 2k 六形态最差最佳 14.76 µs，对旧气泡加速约 58.3x。

## 落库

sort_batches 累计 24 行（本次矩阵播种 24 行，含比较次数/耗时/封送/堆字段）；db=/home/ys/feedback/uidreczz28joZu9yYaM/data/sort_baseline.db
