#include "dedup_fast.h"
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* x86-64 默认就有 SSE2；32 位 x86 由编译参数决定。都没有时走标量回退。 */
#if defined(__SSE2__) || defined(_M_X64) || defined(_M_AMD64)
#include <emmintrin.h>
#define DEDUP_HAVE_SSE2 1
#endif

#define CTRL_EMPTY ((unsigned char)0x80) /* 空槽标记；h1 只取 0..127，不会撞 */
#define GROUP      16
#define MIN_CAP    16u

struct p1_dedup_table {
    unsigned char *ctrl; /* cap + 16 字节，尾部 16 字节镜像开头，分组加载免回绕 */
    int           *keys;
    size_t         cap;  /* 2 的幂，且 >= 16 */
    size_t         size;
    uint64_t       seed;
};

static inline uint64_t mix64(uint64_t x) {
    /* int32 键：一次宽乘法雪崩 + 一次折叠，够均匀且只有 1 次 mul */
    uint64_t z = (x ^ (x >> 33)) * 0xff51afd7ed558ccdULL;
    return z ^ (z >> 33);
}

static size_t cap_for(size_t hint) {
    /* 负载上限 7/8：cap - cap/8 >= hint */
    size_t need = hint + hint / 7 + MIN_CAP;
    size_t cap = MIN_CAP;
    while (cap < need) cap <<= 1;
    return cap;
}

static inline uint32_t mask_lowbit(uint32_t m) { return m & (0u - m); }

static inline uint32_t group_match(const unsigned char *ctrl, size_t pos, unsigned char h1) {
#ifdef DEDUP_HAVE_SSE2
    __m128i v = _mm_loadu_si128((const __m128i *)(ctrl + pos));
    return (uint32_t)_mm_movemask_epi8(
        _mm_cmpeq_epi8(v, _mm_set1_epi8((char)h1)));
#else
    uint32_t m = 0;
    for (int i = 0; i < GROUP; i++)
        if (ctrl[pos + i] == h1) m |= 1u << i;
    return m;
#endif
}

static inline uint32_t group_empty(const unsigned char *ctrl, size_t pos) {
#ifdef DEDUP_HAVE_SSE2
    __m128i v = _mm_loadu_si128((const __m128i *)(ctrl + pos));
    return (uint32_t)_mm_movemask_epi8(
        _mm_cmpeq_epi8(v, _mm_set1_epi8((char)CTRL_EMPTY)));
#else
    uint32_t m = 0;
    for (int i = 0; i < GROUP; i++)
        if (ctrl[pos + i] == CTRL_EMPTY) m |= 1u << i;
    return m;
#endif
}

static p1_dedup_table *alloc_table(size_t cap, uint64_t seed) {
    p1_dedup_table *t = (p1_dedup_table *)malloc(sizeof(*t));
    if (!t) return NULL;
    t->ctrl = (unsigned char *)malloc(cap + GROUP);
    t->keys = (int *)malloc(cap * sizeof(int));
    if (!t->ctrl || !t->keys) {
        free(t->ctrl);
        free(t->keys);
        free(t);
        return NULL;
    }
    memset(t->ctrl, CTRL_EMPTY, cap + GROUP);
    t->cap = cap;
    t->size = 0;
    t->seed = seed;
    return t;
}

p1_dedup_table *p1_dedup_table_new(size_t cap_hint) {
    size_t cap = cap_for(cap_hint);
    uint64_t seed = mix64((uint64_t)(uintptr_t)&cap ^ 0xd1b54a32d192ed03ULL);
    return alloc_table(cap, seed);
}

void p1_dedup_table_reset(p1_dedup_table *t) {
    if (!t) return;
    memset(t->ctrl, CTRL_EMPTY, t->cap + GROUP);
    t->size = 0;
}

static inline void put_ctrl(unsigned char *ctrl, size_t cap, size_t slot, unsigned char h1) {
    ctrl[slot] = h1;
    if (slot < GROUP) ctrl[cap + slot] = h1; /* 镜像 */
}

/* 向已给定的底层数组里插一个键。返回 1 = 新值，0 = 已存在。
 * 热路径全部走参数寄存器，不碰结构体字段；强制内联进 run 循环。 */
static inline int insert_raw(unsigned char *restrict ctrl, int *restrict keys,
                             size_t mask, uint64_t seed, int key) {
    uint64_t h = mix64((uint64_t)(uint32_t)key ^ seed);
    unsigned char h1 = (unsigned char)(h >> 57);
    size_t pos = (size_t)h & mask;
    for (;;) {
        /* 标准 Swiss 线性组探测：组与组首尾相接，配合 ctrl 尾部镜像，
         * 每次 16 字节向量加载都落在同一缓存行附近，不跳着探测。 */
        uint32_t mm = group_match(ctrl, pos, h1);
        while (mm) {
            uint32_t bit = mask_lowbit(mm);
            size_t i = (pos + (size_t)__builtin_ctz(bit)) & mask;
            if (keys[i] == key) return 0;
            mm &= mm - 1;
        }
        uint32_t em = group_empty(ctrl, pos);
        if (em) {
            uint32_t bit = mask_lowbit(em);
            size_t slot = (pos + (size_t)__builtin_ctz(bit)) & mask;
            put_ctrl(ctrl, mask + 1, slot, h1);
            keys[slot] = key;
            return 1;
        }
        pos = (pos + GROUP) & mask;
    }
}

/* 扩容：调用频率极低，不内联 */
static int table_grow(p1_dedup_table *t) {
    size_t old_cap = t->cap;
    unsigned char *old_ctrl = t->ctrl;
    int *old_keys = t->keys;
    p1_dedup_table *nt = alloc_table(old_cap << 1, t->seed);
    if (!nt) return 0;
    size_t nmask = nt->cap - 1;
    for (size_t i = 0; i < old_cap; i++) {
        if (old_ctrl[i] != CTRL_EMPTY)
            insert_raw(nt->ctrl, nt->keys, nmask, nt->seed, old_keys[i]);
    }
    nt->size = t->size;
    free(old_ctrl);
    free(old_keys);
    t->ctrl = nt->ctrl;
    t->keys = nt->keys;
    t->cap = nt->cap;
    t->size = nt->size;
    free(nt);
    return 1;
}

/* 不加 restrict：API 允许 out 与 a 指向同一数组做原地去重。
 * 循环里先把 a[i] 读到局部 key 再写 out[m]（m <= i），覆盖的都是已读元素。 */
size_t p1_dedup_table_run(p1_dedup_table *t, const int *a, size_t n, int *out) {
    if (!t || n == 0) return 0;
    unsigned char *ctrl = t->ctrl;
    int *keys = t->keys;
    size_t cap = t->cap;
    uint64_t seed = t->seed;
    size_t size = t->size;
    size_t limit = cap - cap / 8;
    size_t m = 0;
    for (size_t i = 0; i < n; i++) {
        int key = a[i]; /* 先读：out == a 原地去重时写入不会覆盖未读元素 */
        if (size >= limit) {
            if (!table_grow(t)) return m;
            ctrl = t->ctrl; keys = t->keys; cap = t->cap;
            limit = cap - cap / 8;
        }
        if (insert_raw(ctrl, keys, cap - 1, seed, key)) {
            out[m++] = key;
            size++;
        }
    }
    t->ctrl = ctrl;
    t->keys = keys;
    t->cap = cap;
    t->size = size;
    return m;
}

void p1_dedup_table_free(p1_dedup_table *t) {
    if (!t) return;
    free(t->ctrl);
    free(t->keys);
    free(t);
}

size_t p1_dedup_table_bytes(const p1_dedup_table *t) {
    return t ? t->cap + GROUP + t->cap * sizeof(int) : 0;
}

size_t p1_dedup_table_capacity(const p1_dedup_table *t) {
    return t ? t->cap : 0;
}

size_t p1_dedup_fast(const int *a, size_t n, int *out) {
    if (n == 0) return 0;
    p1_dedup_table *t = p1_dedup_table_new(n);
    if (!t) return 0;
    size_t m = p1_dedup_table_run(t, a, n, out);
    p1_dedup_table_free(t);
    return m;
}
