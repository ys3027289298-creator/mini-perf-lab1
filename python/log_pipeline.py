# -*- coding: utf-8 -*-
"""
端到端场景：日志文件 -> 排序写库 -> 前端按页查看。

数据以 ctypes int 数组常驻内存，读日志时填充一次，之后排序/分页都在同一块
缓冲上进行，避免题述基线里"每条都过一次封送"的 O(n) 重复拷贝。
排序调用零堆分配的 p1_fast_sort（introsort + MSD radix 混合）。
"""
import ctypes
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "python"))
import perf1  # noqa: E402


class SortedLogStore:
    """日志记录的排序存储：一块 ctypes 缓冲 + 页数组视图。"""

    def __init__(self, values):
        n = len(values)
        self._buf = (ctypes.c_int * n)(*values)
        self._n = n
        perf1.fast_sort_inplace(self._buf)

    def __len__(self):
        return self._n

    def page(self, page_no, page_size):
        """前端取第 page_no 页（0 起），返回该页的 Python list 快照。"""
        start = page_no * page_size
        if start >= self._n:
            return []
        end = min(start + page_size, self._n)
        return [self._buf[i] for i in range(start, end)]

    def bisect_left(self, key):
        """排序数组上的二分定位，供"从某条记录开始翻页"用。"""
        lo, hi = 0, self._n
        while lo < hi:
            mid = (lo + hi) // 2
            if self._buf[mid] < key:
                lo = mid + 1
            else:
                hi = mid
        return lo

    def to_list(self):
        return list(self._buf)


def load_log(path):
    """读日志文件：每行一个整数（真实场景这里替换成字段解析），只封送一次。"""
    values = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                values.append(int(line))
    return SortedLogStore(values)


def main():
    log_path = sys.argv[1] if len(sys.argv) > 1 else "artifacts/sample.log"
    store = load_log(log_path)
    ref = sorted(int(x) for x in open(log_path, encoding="utf-8") if x.strip())

    # 门2：与系统排序逐个相等
    assert store.to_list() == ref, "排序结果与 Python sorted 不一致"
    assert all(store.to_list()[i] <= store.to_list()[i + 1]
               for i in range(len(store) - 1)), "非升序"

    print("记录数=%d，排序后与系统 sorted 完全一致且升序" % len(store))
    print("第 0 页（page_size=10）：", store.page(0, 10))
    print("第 1 页：", store.page(1, 10))
    key = ref[len(ref) // 2]
    print("bisect_left(%d) = %d，该位置值=%d" % (key, store.bisect_left(key), key))
    print("端到端场景自检通过")


if __name__ == "__main__":
    main()
