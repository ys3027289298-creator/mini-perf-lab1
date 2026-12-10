#ifndef DEDUP_FAST_H
#define DEDUP_FAST_H
#include <stddef.h>

/*
 * 稳定去重（保留每个值第一次出现的顺序），期望 O(n)。
 *
 * p1_dedup_fast: 一次性接口，内部建表、用完即释放。
 *   a   输入，n 个 int；允许 out == a（原地去重，已读元素被覆盖是安全的）
 *   out 至少能容纳 n 个 int
 *   返回去重后的条数；n == 0 返回 0
 */
size_t p1_dedup_fast(const int *a, size_t n, int *out);

/* 复用表：服务端热路径每批重建表的 malloc/free 也省掉。
 * cap_hint 为预计单批条数，传 0 给默认值；不够会自动扩容。 */
typedef struct p1_dedup_table p1_dedup_table;

p1_dedup_table *p1_dedup_table_new(size_t cap_hint);
void            p1_dedup_table_reset(p1_dedup_table *t);
size_t          p1_dedup_table_run(p1_dedup_table *t, const int *a, size_t n, int *out);
void            p1_dedup_table_free(p1_dedup_table *t);

/* 观测：表当前占用的堆字节数（ctrl + keys） */
size_t          p1_dedup_table_bytes(const p1_dedup_table *t);
size_t          p1_dedup_table_capacity(const p1_dedup_table *t);

#endif
