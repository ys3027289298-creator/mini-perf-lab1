#include "nextperm_fast.h"
#include <stddef.h>

/* 16 元素的下一个排列。
 * 后缀扫描展开成 15 次相邻比较，交换点最多再走 15 次比较，尾部翻转
 * 按后缀边界分成 14 种定长交换，整条路径没有循环，16 个元素全部常驻
 * 寄存器与一层缓存。 */

static inline void swap_int(int *a, int *b) {
    int t = *a; *a = *b; *b = t;
}

/* 翻转 a[from..15]。from 是后缀边界减一，只会落在 1..15。 */
static inline void reverse_tail(int *a, int from) {
    switch (from) {
    case 1:  swap_int(a + 1, a + 15);  swap_int(a + 2, a + 14);  swap_int(a + 3, a + 13);  swap_int(a + 4, a + 12); swap_int(a + 5, a + 11); swap_int(a + 6, a + 10); swap_int(a + 7, a + 9); return;
    case 2:  swap_int(a + 2, a + 15);  swap_int(a + 3, a + 14);  swap_int(a + 4, a + 13);  swap_int(a + 5, a + 12); swap_int(a + 6, a + 11); swap_int(a + 7, a + 10); swap_int(a + 8, a + 9); return;
    case 3:  swap_int(a + 3, a + 15);  swap_int(a + 4, a + 14);  swap_int(a + 5, a + 13);  swap_int(a + 6, a + 12); swap_int(a + 7, a + 11); swap_int(a + 8, a + 10); return;
    case 4:  swap_int(a + 4, a + 15);  swap_int(a + 5, a + 14);  swap_int(a + 6, a + 13);  swap_int(a + 7, a + 12); swap_int(a + 8, a + 11); swap_int(a + 9, a + 10); return;
    case 5:  swap_int(a + 5, a + 15);  swap_int(a + 6, a + 14);  swap_int(a + 7, a + 13);  swap_int(a + 8, a + 12); swap_int(a + 9, a + 11); return;
    case 6:  swap_int(a + 6, a + 15);  swap_int(a + 7, a + 14);  swap_int(a + 8, a + 13);  swap_int(a + 9, a + 12); swap_int(a + 10, a + 11); return;
    case 7:  swap_int(a + 7, a + 15);  swap_int(a + 8, a + 14);  swap_int(a + 9, a + 13);  swap_int(a + 10, a + 12); return;
    case 8:  swap_int(a + 8, a + 15);  swap_int(a + 9, a + 14);  swap_int(a + 10, a + 13); swap_int(a + 11, a + 12); return;
    case 9:  swap_int(a + 9, a + 15);  swap_int(a + 10, a + 14); swap_int(a + 11, a + 13); return;
    case 10: swap_int(a + 10, a + 15); swap_int(a + 11, a + 14); swap_int(a + 12, a + 13); return;
    case 11: swap_int(a + 11, a + 15); swap_int(a + 12, a + 14); return;
    case 12: swap_int(a + 12, a + 15); swap_int(a + 13, a + 14); return;
    case 13: swap_int(a + 13, a + 15); return;
    case 14: swap_int(a + 14, a + 15); return;
    default: return;
    }
}

int np_next_permutation_16(int *a) {
    int i;
    if (a[14] < a[15]) i = 15;
    else if (a[13] < a[14]) i = 14;
    else if (a[12] < a[13]) i = 13;
    else if (a[11] < a[12]) i = 12;
    else if (a[10] < a[11]) i = 11;
    else if (a[9] < a[10]) i = 10;
    else if (a[8] < a[9]) i = 9;
    else if (a[7] < a[8]) i = 8;
    else if (a[6] < a[7]) i = 7;
    else if (a[5] < a[6]) i = 6;
    else if (a[4] < a[5]) i = 5;
    else if (a[3] < a[4]) i = 4;
    else if (a[2] < a[3]) i = 3;
    else if (a[1] < a[2]) i = 2;
    else if (a[0] < a[1]) i = 1;
    else return 0;
    int pivot = a[i - 1];
    int j = 15;
    while (a[j] <= pivot) j--;
    a[i - 1] = a[j];
    a[j] = pivot;
    reverse_tail(a, i);
    return 1;
}

int np_next_permutation(int *a, size_t n) {
    if (n < 2) return 0;
    size_t i = n - 1;
    while (i > 0 && a[i - 1] >= a[i]) i--;
    if (i == 0) return 0;
    int pivot = a[i - 1];
    size_t j = n - 1;
    while (a[j] <= pivot) j--;
    a[i - 1] = a[j];
    a[j] = pivot;
    for (size_t l = i, r = n - 1; l < r; l++, r--) swap_int(a + l, a + r);
    return 1;
}

size_t np_next_permutation_batch16(int *rows, size_t count) {
    size_t advanced = 0;
    for (size_t k = 0; k < count; k++) advanced += (size_t)np_next_permutation_16(rows + k * 16);
    return advanced;
}

int np_next_permutation_ref(int *a, size_t n) {
    if (n < 2) return 0;
    size_t i = n - 1;
    while (i > 0 && a[i - 1] >= a[i]) i--;
    if (i == 0) return 0;
    size_t j = n - 1;
    while (a[j] <= a[i - 1]) j--;
    swap_int(a + i - 1, a + j);
    for (size_t l = i, r = n - 1; l < r; l++, r--) swap_int(a + l, a + r);
    return 1;
}
