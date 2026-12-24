/* Writes the format of codec.h: finds the cheapest way to write every block with the tables at hand, makes new tables from that, and repeats. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "codec.h"

enum {
    ROUNDS = 6,
    WHOLE = 40, /* classes for whole instructions */
    /* How many tables to share. More of them pack better and take longer to unpack. */
    BYTE_TABLES = 40, INSTRUCTION_TABLES = 48, MOST_PART_TABLES = 32,
};

/* What a table costs in the model, in bits: each symbol, each gap between symbols, each change of table from one context to the next. */
static const double SYMBOL_BITS = 3.2, GAP_BITS = 4, CHANGE_BITS = 7;

#define PART_SIZE(f) ((f) == 1 ? 64 : 32)
static const int part_bit[PARTS] = {16, 10, 5, 0};

typedef struct { int at; uint32_t len, off, kind; int c, g; } step; /* len 0: the unit itself. c and g are the classes before it. */

/* Counts of symbols by context, and the few tables that the contexts share. */
typedef struct {
    int contexts, symbols, precision, most, used;
    double *counts; /* contexts * symbols */
    int *table_of;  /* by context */
    int *sizes;     /* used * symbols */
    double *prices; /* used * symbols, in bits */
    double data, header; /* bits */
} tables;

/* All blocks of one kind of unit. */
typedef struct {
    int unit, count, plain; /* classes; those from `plain` on are whole instructions */
    uint32_t value[256];
    uint8_t class_of[2048];
    int shift[PARTS][256];
    tables next, part[PARTS], offset, length;
    uint32_t *w; /* the units */
    int n;
    step *steps;
    int nsteps;
} coder;

typedef struct {
    const uint8_t *bytes;
    int size, unit, start, n; /* start: of its units in the coder */
    step *steps;
    int nsteps;
    uint8_t *packed;
    size_t packed_size;
} block;

static void die(const char *why) { fprintf(stderr, "pack: %s\n", why); exit(1); }
static void *need(size_t n) { void *p = calloc(1, n ? n : 1); if (!p) die("out of memory"); return p; }
static double *doubles(size_t n) { return need(n * sizeof(double)); }

static uint32_t number_symbol(uint32_t v) { if (v < 4) return v; uint32_t n = 31 - (uint32_t)__builtin_clz(v); return n * 2 + (v >> (n - 1) & 1); }
static uint32_t number_bits(uint32_t v) { return v < 4 ? 0 : 30 - (uint32_t)__builtin_clz(v); }
static int rounded(uint32_t s) { return s < 4 ? (int)s : (2 | (s & 1)) << ((s >> 1) - 1); }

static double lg(double x) { /* of a count */
    static double table[1 << 17];
    if (!table[2]) for (int i = 1; i < 1 << 17; i++) table[i] = log2(i);
    return x < 1 << 17 ? table[(int)(x + 0.5)] : log2(x);
}

static void tables_init(tables *t, int contexts, int symbols, int precision, int most) {
    free(t->counts); free(t->table_of); free(t->sizes); free(t->prices);
    *t = (tables){.contexts = contexts, .symbols = symbols, .precision = precision, .most = most};
    t->counts = doubles((size_t)contexts * symbols);
    t->table_of = need(sizeof(int) * (size_t)contexts);
}

static void tally(tables *t, int context, uint32_t s) { t->counts[(size_t)context * t->symbols + s]++; }
static double price(const tables *t, int context, uint32_t s) { return t->prices[(size_t)t->table_of[context] * t->symbols + s]; }

/* Sizes near the least cost. All are rounded but that of the most common symbol, which takes what is left. */
static double set_sizes(const double *counts, int n, int precision, int *size) {
    int whole = 1 << precision, top = 0, rest = whole;
    double total = 0, cost = 0;
    for (int i = 0; i < n; i++) total += counts[i], size[i] = 0, top = counts[i] > counts[top] ? i : top;
    for (int i = 0; i < n; i++) if (counts[i] > 0 && i != top) {
        double share = counts[i] / total * whole;
        uint32_t s = 1;
        while (rounded(s + 1) <= share) s++;
        if (share > 1 && share - rounded(s) > rounded(s + 1) - share) s++;
        rest -= size[i] = rounded(s);
    }
    for (;;) { /* one step up or down at a time, while it helps */
        int best = -1, to = 0;
        double least = -1e-9;
        for (int i = 0; i < n; i++) if (size[i]) for (int up = 0; up < 2; up++) {
            uint32_t s = number_symbol((uint32_t)size[i]);
            if (up ? rest <= 0 : s == 1) continue;
            int next = rounded(up ? s + 1 : s - 1), left = rest + size[i] - next;
            if (up && left < 1) continue;
            double change = counts[i] * log2((double)size[i] / next);
            if (rest > 0) change -= counts[top] * log2((double)left / rest);
            else change = change / (size[i] - next) - 1e12;
            if (change < least) least = change, best = i, to = next;
        }
        if (best < 0) break;
        rest += size[best] - to;
        size[best] = to;
    }
    if (rest < 1) die("too many symbols for one table");
    size[top] = rest;
    for (int i = 0; i < n; i++) if (size[i]) cost += counts[i] * (precision - log2(size[i]));
    return cost;
}

/* The bits of a table with these counts, and of all that it codes. */
static double cost_of(const double *counts, int n) {
    double total = 0, b = 8;
    int gap = 0;
    for (int i = 0; i < n; i++) {
        if (counts[i] > 0) {
            total += counts[i];
            b += SYMBOL_BITS - counts[i] * lg(counts[i]) + (gap ? GAP_BITS : 0);
        }
        gap = counts[i] <= 0;
    }
    return b + total * lg(total);
}

/* Shares few tables between the contexts: joins the most common contexts pairwise while that helps, then gives every context the table that
   suits it, and repeats that with the new counts. */
static void share_tables(tables *t) {
    int n = t->symbols, contexts = t->contexts, active = 0, live, *order = need(sizeof(int) * (size_t)contexts);
    double *total = doubles((size_t)contexts), *counts = t->counts;
    for (int c = 0; c < contexts; c++) {
        for (int s = 0; s < n; s++) total[c] += counts[(size_t)c * n + s];
        if (total[c] <= 0) continue;
        int k = active++;
        for (; k > 0 && total[order[k - 1]] < total[c]; k--) order[k] = order[k - 1];
        order[k] = c;
    }
    int seeds = active < 200 ? active : 200;
    if (!seeds) order[0] = 0, seeds = 1;
    double *sums = doubles((size_t)seeds * n), *own = doubles((size_t)seeds), *both = doubles((size_t)n), *gain = doubles((size_t)seeds * seeds);
    char *gone = need((size_t)seeds);
    for (int k = 0; k < seeds; k++) {
        memcpy(sums + (size_t)k * n, counts + (size_t)order[k] * n, sizeof(double) * (size_t)n);
        own[k] = cost_of(sums + (size_t)k * n, n);
    }
    live = seeds;
    for (int joined = -1;;) {
        int x = -1, y = -1;
        for (int a = 0; a < seeds; a++) for (int b = a + 1; b < seeds && !gone[a]; b++) {
            if (gone[b]) continue;
            if (joined < 0 || a == joined || b == joined) {
                for (int s = 0; s < n; s++) both[s] = sums[(size_t)a * n + s] + sums[(size_t)b * n + s];
                gain[a * seeds + b] = cost_of(both, n) - own[a] - own[b];
            }
            if (x < 0 || gain[a * seeds + b] < gain[x * seeds + y]) x = a, y = b;
        }
        if (x < 0 || (live <= t->most && gain[x * seeds + y] >= 0)) break;
        for (int s = 0; s < n; s++) sums[(size_t)x * n + s] += sums[(size_t)y * n + s];
        own[x] = cost_of(sums + (size_t)x * n, n);
        gone[y] = 1;
        joined = x;
        live--;
    }
    live = 0;
    for (int k = 0; k < seeds; k++) if (!gone[k]) memmove(sums + (size_t)live++ * n, sums + (size_t)k * n, sizeof(double) * (size_t)n);

    double *bitsof = doubles((size_t)live * n), *cost = doubles((size_t)live);
    uint8_t *from = need((size_t)contexts * live);
    for (int round = 0; round < 6; round++) {
        for (int k = 0; k < live; k++) {
            double *sum = sums + (size_t)k * n, all = 0;
            for (int s = 0; s < n; s++) all += sum[s];
            double absent = fmin(t->precision + 4, lg(all + 1) + SYMBOL_BITS + 1);
            for (int s = 0; s < n; s++) bitsof[(size_t)k * n + s] = sum[s] > 0 ? fmin(absent, lg(all) - lg(sum[s])) : absent;
            cost[k] = 0;
        }
        /* the cheapest walk over all contexts */
        for (int c = 0; c < contexts; c++) {
            int low = 0, some[256], m = 0;
            for (int k = 1; k < live; k++) if (cost[k] < cost[low]) low = k;
            double jump = cost[low] + CHANGE_BITS;
            if (total[c] > 0) for (int s = 0; s < n; s++) if (counts[(size_t)c * n + s] > 0) some[m++] = s;
            for (int k = 0; k < live; k++) {
                int stay = cost[k] <= jump;
                from[(size_t)c * live + k] = (uint8_t)(stay ? k : low);
                if (!stay) cost[k] = jump;
                for (int i = 0; i < m; i++) cost[k] += counts[(size_t)c * n + some[i]] * bitsof[(size_t)k * n + some[i]];
            }
        }
        int k = 0, to[256], kept = 0, last = 0;
        for (int j = 1; j < live; j++) if (cost[j] < cost[k]) k = j;
        for (int c = contexts - 1; c >= 0; c--) t->table_of[c] = k, k = from[(size_t)c * live + k];
        memset(sums, 0, sizeof(double) * (size_t)live * n);
        for (int j = 0; j < live; j++) to[j] = -1;
        for (int c = 0; c < contexts; c++) {
            if (total[c] <= 0) { t->table_of[c] = last; continue; }
            if (to[t->table_of[c]] < 0) to[t->table_of[c]] = kept++;
            t->table_of[c] = last = to[t->table_of[c]];
            for (int s = 0; s < n; s++) sums[(size_t)last * n + s] += counts[(size_t)c * n + s];
        }
        live = kept ? kept : 1;
    }
    t->used = live;
    t->sizes = need(sizeof(int) * (size_t)live * n);
    t->prices = doubles((size_t)live * n);
    for (int k = 0; k < live; k++) {
        int *size = t->sizes + (size_t)k * n;
        t->data += set_sizes(sums + (size_t)k * n, n, t->precision, size);
        t->header += 8;
        for (int s = 0; s < n; s++) {
            t->prices[(size_t)k * n + s] = size[s] ? t->precision - log2(size[s]) : t->precision + SYMBOL_BITS;
            if (size[s]) t->header += SYMBOL_BITS + (s && !size[s - 1] ? GAP_BITS : 0);
        }
    }
    for (int c = 1; c < contexts; c++) if (t->table_of[c] != t->table_of[c - 1]) t->header += CHANGE_BITS;
    free(order); free(total); free(sums); free(own); free(both); free(gain); free(gone); free(bitsof); free(cost); free(from);
}

static int class_at(const coder *q, int i) { return q->class_of[q->unit == 4 ? q->w[i] >> 21 : q->w[i]]; }
/* The class with which a unit is written; q->count if it has none. */
static int own_class(const coder *q, int i) {
    for (int c = q->plain; c < q->count; c++) if (q->value[c] == q->w[i]) return c;
    return class_at(q, i);
}
static int group_of(int g) { return g < GROUPS - 1 ? g : GROUPS - 1; }
static int next_context(int c, int g) { return c * GROUPS + group_of(g); }
static uint32_t hint(const coder *q, int f, int c, int i) { return q->w[i - 1] >> q->shift[f][c] & 31; }
static int part_context(const coder *q, int f, int c, int i) { return c * 32 + (int)hint(q, f, c, i); }
static uint32_t part_value(const coder *q, int f, int c, int i) { return c < q->plain ? q->w[i] >> part_bit[f] & (uint32_t)(PART_SIZE(f) - 1) : 0; }
static int is_far(const coder *q, uint32_t len) { return len > (q->unit == 4 ? 1 : 3); }
static uint32_t reuse_symbol(const coder *q, uint32_t len, uint32_t kind) { return (uint32_t)q->count + kind * LENGTHS + (len < LENGTHS ? len : LENGTHS) - 1; }
static uint32_t unit_symbol(const coder *q, const step *t) {
    if (t->len) return reuse_symbol(q, t->len, t->kind);
    int c = own_class(q, t->at);
    return (uint32_t)(c < q->count ? c : q->count + ESCAPE);
}

/* The five bits of the instruction before that tell most about part f of the instructions at these places. */
static int best_shift(const coder *q, const int *at, int n, int f) {
    int best = 0;
    double least = 0;
    for (int shift = 0; shift < 28; shift++) {
        double h[32][64] = {{0}}, cost = 0;
        for (int i = 0; i < n; i++) h[q->w[at[i] - 1] >> shift & 31][q->w[at[i]] >> part_bit[f] & (uint32_t)(PART_SIZE(f) - 1)]++;
        for (int k = 0; k < 32; k++) {
            double total = 0, b = 0, used = 0;
            for (int s = 0; s < PART_SIZE(f); s++) if (h[k][s] > 0) total += h[k][s], b -= h[k][s] * lg(h[k][s]), used++;
            if (total > 0) cost += b + total * lg(total) + fmin(used * 2, total * 3) + 3;
        }
        if (!shift || cost < least - 1e-6) least = cost, best = shift;
    }
    return best;
}

/* Makes the tables from the steps. */
static void learn(coder *q) {
    tables_init(&q->next, (q->count + 1) * GROUPS, q->count + ESCAPE + 1, UNIT_BITS, q->unit == 4 ? INSTRUCTION_TABLES : BYTE_TABLES);
    tables_init(&q->offset, 2, PART_SYMBOLS, PART_BITS, 2);
    tables_init(&q->length, 1, PART_SYMBOLS, PART_BITS, 1);
    int (*own)[2] = need(sizeof *own * (size_t)q->nsteps), *at = need(sizeof(int) * (size_t)q->nsteps), n = 0, first[258] = {0};
    for (int i = 0; i < q->nsteps; i++) {
        const step *t = &q->steps[i];
        uint32_t s = unit_symbol(q, t);
        tally(&q->next, next_context(t->c, t->g), s);
        if (s < (uint32_t)q->count) own[n][0] = t->at, own[n++][1] = (int)s, first[s + 1]++;
        if (t->len && t->kind == REPEATS) tally(&q->offset, is_far(q, t->len), number_symbol(t->off - 1));
        if (t->len >= LENGTHS) tally(&q->length, 0, number_symbol(t->len - LENGTHS));
    }
    share_tables(&q->next);
    share_tables(&q->offset);
    share_tables(&q->length);
    if (q->unit == 4) {
        for (int c = 0; c < 256; c++) first[c + 1] += first[c];
        for (int i = n - 1; i >= 0; i--) at[--first[own[i][1] + 1]] = own[i][0]; /* now first[c + 1] is where class c starts */
        first[q->count + 1] = n;
        for (int f = 0; f < PARTS; f++) {
            tables_init(&q->part[f], q->count * 32, PART_SIZE(f), PART_BITS, MOST_PART_TABLES);
            for (int c = 0; c < q->plain; c++) q->shift[f][c] = best_shift(q, at + first[c + 1], first[c + 2] - first[c + 1], f);
            for (int i = 0; i < n; i++) tally(&q->part[f], part_context(q, f, own[i][1], own[i][0]), part_value(q, f, own[i][1], own[i][0]));
            share_tables(&q->part[f]);
        }
    }
    free(own); free(at);
}

/* The cheapest ways found to get to a unit, with different last offsets. */
enum { WAYS = 3 };
typedef struct { double cost; uint32_t last[REPEATS]; int from, by; step last_step; int c, g; } way;

static void keep(way *ways, const way *a) {
    int k = 0;
    while (k < WAYS - 1 && !(ways[k].last[0] == a->last[0] && ways[k].last[1] == a->last[1])) k++;
    if (a->cost >= ways[k].cost) return;
    for (; k > 0 && ways[k - 1].cost > a->cost; k--) ways[k] = ways[k - 1];
    ways[k] = *a;
}

static double number_price(const tables *t, int context, uint32_t v) { return price(t, context, number_symbol(v)) + number_bits(v); }

static void reuse(const coder *q, way (*ways)[WAYS], int first, int i, int k, uint32_t len, uint32_t off, uint32_t kind, double cost) {
    way to = ways[i][k];
    to.cost += cost + price(&q->next, next_context(to.c, to.g), reuse_symbol(q, len, kind));
    if (len >= LENGTHS) to.cost += number_price(&q->length, 0, len - LENGTHS);
    if (to.cost >= ways[i + (int)len][WAYS - 1].cost) return;
    to.last_step = (step){first + i, len, off, kind, to.c, to.g};
    for (uint32_t z = kind < REPEATS ? kind : REPEATS - 1; z; z--) to.last[z] = to.last[z - 1];
    to.last[0] = off;
    to.from = i;
    to.by = k;
    to.c = class_at(q, first + i + (int)len - 1);
    to.g = class_at(q, first + i + (int)len - 2);
    keep(ways[i + (int)len], &to);
}

static void parse(const coder *q, block *b) {
    const uint32_t *w = q->w + b->start;
    int n = b->n, given = 8 / q->unit, shortest = q->unit == 4 ? 1 : 2;
    way (*ways)[WAYS] = need(sizeof *ways * (size_t)(n + 1));
    int *before = need(sizeof(int) * (size_t)n), *head = need(sizeof(int) << 16);
    for (int i = 0; i <= n; i++) for (int k = 0; k < WAYS; k++) ways[i][k].cost = 1e300;
    for (int i = 0; i < n; i++) {
        uint32_t key = (shortest == 1 ? w[i] : i + 1 < n ? w[i] | w[i + 1] << 8 : 1u << 31) * 0x9e3779b1u >> 16;
        before[i] = head[key] - 1;
        head[key] = i + 1;
    }
    ways[given][0] = (way){.last = {1, 1, 1}, .from = -1, .c = class_at(q, b->start + given - 1), .g = class_at(q, b->start + given - 2)};
    for (int i = given; i < n; i++) {
        int at = b->start + i, c = own_class(q, at), found[256][2], nfound = 0, longest = shortest - 1;
        double itself = c < q->count ? 0 : 32;
        if (q->unit == 4 && c < q->count) for (int f = 0; f < PARTS; f++) itself += price(&q->part[f], part_context(q, f, c, at), part_value(q, f, c, at));
        for (int j = before[i], tries = 0; j >= 0 && tries < 4096 && nfound < 256; j = before[j], tries++) {
            if (i + longest >= n || w[j + longest] != w[i + longest]) continue;
            int len = 0;
            while (i + len < n && w[j + len] == w[i + len]) len++;
            if (len > longest) found[nfound][0] = longest = len, found[nfound++][1] = i - j;
        }
        for (int k = 0; k < WAYS && ways[i][k].cost < 1e299; k++) {
            way to = ways[i][k];
            to.cost += itself + price(&q->next, next_context(to.c, to.g), (uint32_t)(c < q->count ? c : q->count + ESCAPE));
            to.last_step = (step){at, 0, 0, 0, to.c, to.g};
            to.from = i;
            to.by = k;
            to.g = c < q->count ? to.c : class_at(q, at - 1);
            to.c = c;
            keep(ways[i + 1], &to);
            for (uint32_t kind = 0; kind < REPEATS; kind++) {
                int off = (int)ways[i][k].last[kind], len = 0;
                while (off <= i && i + len < n && w[i + len] == w[i + len - off]) len++;
                for (int l = len; l > 0; l--) if (l > len - 20 || l < 12) reuse(q, ways, b->start, i, k, (uint32_t)l, (uint32_t)off, kind, 0);
            }
            for (int m = 0, l = shortest; m < nfound; m++) for (; l <= found[m][0]; l++) {
                uint32_t off = (uint32_t)found[m][1];
                reuse(q, ways, b->start, i, k, (uint32_t)l, off, REPEATS, number_price(&q->offset, is_far(q, (uint32_t)l), off - 1));
            }
        }
    }
    b->nsteps = 0;
    for (int i = n, k = 0; i > given; b->nsteps++) { way *a = &ways[i][k]; i = a->from; k = a->by; }
    free(b->steps);
    b->steps = need(sizeof(step) * (size_t)b->nsteps);
    for (int i = n, k = 0, z = b->nsteps; i > given;) { way *a = &ways[i][k]; b->steps[--z] = a->last_step; i = a->from; k = a->by; }
    free(ways); free(before); free(head);
}

/* A symbol, some bits, or a refill. rANS writes backwards, so everything is listed first. */
typedef struct { uint8_t state, precision; uint16_t size; uint32_t start; } op;
typedef struct { op *p; int n, room; } ops;
typedef struct { uint8_t *p; size_t n, room; } bytes;
enum { REFILL = 0 }; /* the size that no symbol has */

static void put_op(ops *l, uint32_t state, uint32_t start, uint32_t size, uint32_t precision) {
    if (l->n == l->room && !(l->p = realloc(l->p, sizeof(op) * (size_t)(l->room = l->room * 2 + 4096)))) die("out of memory");
    l->p[l->n++] = (op){(uint8_t)state, (uint8_t)precision, (uint16_t)size, start};
}

static void put(bytes *b, const void *p, size_t n) {
    if (b->n + n > b->room && !(b->p = realloc(b->p, b->room = (b->n + n) * 2))) die("out of memory");
    memcpy(b->p + b->n, p, n);
    b->n += n;
}

static void put_refill(ops *l, uint32_t state) { put_op(l, state, 0, REFILL, 0); }
static void put_bits(ops *l, uint32_t state, uint32_t v, uint32_t n) { if (n) put_op(l, state, v & ((1u << n) - 1), 1, n); }
static void put_symbol(ops *l, uint32_t state, const uint8_t *at, const uint16_t *start, uint32_t s, uint32_t precision) {
    uint32_t from = start[s], to = start[s + 1];
    if (to > 1u << precision || to <= from || at[from] != s || at[to - 1] != s) die("a symbol without a place in its table");
    put_op(l, state, from, to - from, precision);
}
static void put_number(ops *l, uint32_t state, const struct unpack_model *m, uint32_t table, uint32_t v) {
    put_symbol(l, state, m->part_at[table], m->part_start[table], number_symbol(v), PART_BITS);
    put_bits(l, state, v, number_bits(v));
}

/* The states to start with, and then the words that the refills take. */
static void write_ops(const ops *l, uint32_t states, bytes *out) {
    uint32_t *word = need(sizeof(uint32_t) * (size_t)l->n);
    char *taken = need((size_t)l->n);
    for (uint32_t s = 0; s < states; s++) {
        uint64_t x = 1ull << 31;
        for (int i = l->n - 1; i >= 0; i--) {
            const op *o = &l->p[i];
            if (o->state != s) continue;
            if (o->size != REFILL) { x = (x / o->size << o->precision) + x % o->size + o->start; continue; }
            uint64_t size = 1;
            uint32_t precision = 0;
            for (int k = i - 1; k >= 0; k--) if (l->p[k].state == s) {
                if (l->p[k].size == REFILL) break;
                size *= l->p[k].size;
                precision += l->p[k].precision;
            }
            if (precision > 31) die("too much between two refills");
            if (x >> (63 - precision) >= size) taken[i] = 1, word[i] = (uint32_t)x, x >>= 32;
        }
        put(out, &x, 8);
    }
    for (int i = 0; i < l->n; i++) if (taken[i]) put(out, &word[i], 4);
    put(out, "\0\0\0", 4); /* a refill reads the next word before it knows whether it takes it */
    out->n -= 4;
    free(word); free(taken);
}

static void write_block(const coder *q, const struct unpack_model *m, block *b) {
    uint32_t mode = q->unit == 4, special = mode ? SPECIAL : 0, turn = 0;
    ops l = {0};
    for (int i = 0; i < b->nsteps; i++) {
        const step *t = &b->steps[i];
        uint32_t s = unit_symbol(q, t), y = turn * STATES, table = m->next[mode][t->c][group_of(t->g)];
        put_refill(&l, y);
        put_symbol(&l, y, m->unit_at[table], m->unit_start[table], s, UNIT_BITS);
        if (s < (uint32_t)q->count) {
            for (int f = 0; mode && f < PARTS; f++) {
                table = m->part[f][s][hint(q, f, (int)s, t->at)];
                put_refill(&l, y + 1 + (uint32_t)f);
                put_symbol(&l, y + 1 + (uint32_t)f, m->part_at[table], m->part_start[table], part_value(q, f, (int)s, t->at), PART_BITS);
            }
            turn ^= 1;
            continue;
        }
        put_refill(&l, y + 1);
        if (!t->len) put_bits(&l, y, q->w[t->at], 16), put_bits(&l, y + 1, q->w[t->at] >> 16, 16);
        if (t->len && t->kind == REPEATS) put_number(&l, y + 1, m, special + (uint32_t)is_far(q, t->len), t->off - 1);
        if (t->len >= LENGTHS) put_number(&l, y, m, special + 2, t->len - LENGTHS);
    }
    bytes out = {0};
    uint8_t unit = (uint8_t)q->unit;
    put(&out, &unit, 1);
    put(&out, b->bytes, 8);
    write_ops(&l, 2 * STATES, &out);
    free(l.p);
    b->packed = out.p;
    b->packed_size = out.n;
}

/* What a section of the model says: symbols of its own tables, or plain bits. */
typedef struct { uint8_t table, precision; uint32_t v; } note;
typedef struct { note *p; int n, room; } notes;
enum { BITS = OWN_TABLES, LOW_BITS }; /* LOW_BITS belong to the symbol before */

static void put_note(notes *l, uint32_t table, uint32_t v, uint32_t precision) {
    if (l->n == l->room && !(l->p = realloc(l->p, sizeof(note) * (size_t)(l->room = l->room * 2 + 4096)))) die("out of memory");
    l->p[l->n++] = (note){(uint8_t)table, (uint8_t)precision, v};
}

static void note_number(notes *l, uint32_t table, uint32_t first, uint32_t v) {
    put_note(l, table, first + number_symbol(v), 0);
    put_note(l, LOW_BITS, v, number_bits(v));
}

static void note_table(notes *l, const int *size, int n, uint32_t precision) {
    int exact = 0;
    uint32_t before = 0;
    for (int s = 0; s < n; s++) if (size[s] > size[exact]) exact = s;
    for (int s = 0; s < n; s++) if (rounded(number_symbol((uint32_t)size[s])) != size[s]) exact = s;
    for (int s = 0, left = 1 << precision; left; ) {
        int end = s;
        while (!size[end]) end++;
        if (end > s) {
            note_number(l, SIZE + before, GAP, (uint32_t)(end - s - 1));
            before = 1;
            s = end;
            continue;
        }
        uint32_t c = s == exact ? EXACT : number_symbol((uint32_t)size[s]);
        put_note(l, SIZE + before, c, 0);
        if (c == EXACT) put_note(l, LOW_BITS, (uint32_t)size[s] - 1, precision);
        before = c == EXACT || c > 6 ? 4 : c < 3 ? 2 : 3;
        left -= size[s++];
    }
}

static void note_tables(notes *l, const tables *t, uint8_t *used) {
    if (used) *used = (uint8_t)t->used;
    for (int k = 0; k < t->used; k++) note_table(l, t->sizes + (size_t)k * t->symbols, t->symbols, (uint32_t)t->precision);
}

static void note_map(notes *l, const tables *t) {
    int recent[256];
    for (int i = 0; i < 256; i++) recent[i] = i;
    for (int i = 0, end; i < t->contexts; i = end) {
        int table = t->table_of[i], k = 0;
        for (end = i; end < t->contexts && t->table_of[end] == table; end++) {}
        while (recent[k] != table) k++;
        put_note(l, RANK, (uint32_t)k, 0);
        for (; k; k--) recent[k] = recent[k - 1];
        recent[0] = table;
        note_number(l, RUN, 0, (uint32_t)(end - i - 1));
    }
}

static void write_notes(const struct unpack_section *h, const notes *l, bytes *out) {
    struct unpack_reader r;
    put(out, h, sizeof *h);
    for (uint32_t t = 0; t < OWN_TABLES; t++) {
        double counts[PART_SYMBOLS] = {0};
        int size[PART_SYMBOLS], top = 0, gap = 0;
        for (int i = 0; i < l->n; i++) if (l->p[i].table == t) counts[l->p[i].v]++;
        set_sizes(counts, PART_SYMBOLS, PART_BITS, size);
        /* A byte says up to 63, or a multiple of 8. */
        for (int s = 0; s < PART_SYMBOLS; s++) if (size[s] > size[top]) top = s;
        for (int s = 0; s < PART_SYMBOLS; s++) if (s != top && size[s] > 63) size[top] += size[s] % 8, size[s] -= size[s] % 8;
        for (int s = 0; size[top] > 63 && size[top] % 8; s = (s + 1) % PART_SYMBOLS) if (size[s] && size[s] < 63) size[s]++, size[top]--;
        uint32_t start = 0;
        for (uint32_t s = 0; start < 1 << PART_BITS; s++) {
            uint8_t byte = (uint8_t)(127 + gap);
            if (!size[s]) { gap++; continue; }
            if (gap) put(out, &byte, 1);
            gap = 0;
            byte = (uint8_t)(size[s] < 64 ? size[s] : size[s] / 8 + 63);
            put(out, &byte, 1);
            start = give(r.own[t].at, r.own[t].start, start, s, (uint32_t)size[s]);
        }
    }
    ops o = {0};
    uint32_t state = 0;
    for (int i = 0; i < l->n; i++) {
        const note *t = &l->p[i];
        if (t->table != LOW_BITS) put_refill(&o, state ^= 1);
        if (t->table < OWN_TABLES) put_symbol(&o, state, r.own[t->table].at, r.own[t->table].start, t->v, PART_BITS);
        else put_bits(&o, state, t->v, t->precision);
    }
    write_ops(&o, 2, out);
    free(o.p);
}

/* The sections of the model: 0 for bytes, 1 to 3 for instructions. The tables of two sections do not touch, as `give` writes a little too far. */
static bytes write_section(const coder *coders, int section) {
    const coder *q = &coders[section > 0];
    struct unpack_section h = {.mode = section > 0, .count = (uint8_t)q->count, .whole = (uint8_t)(q->count - q->plain)};
    notes l = {0};
    bytes out = {0};
    if (section < 2) {
        for (int c = 0; c < q->count; c++) {
            put_note(&l, BITS, h.mode ? q->value[c] >> 21 : q->value[c], h.mode ? 11 : 8);
            if (c >= q->plain) put_note(&l, BITS, q->value[c], 21);
        }
        note_map(&l, &q->next);
        note_tables(&l, &q->next, &h.tables[0]);
        for (int t = 0; t < 2; t++) note_table(&l, q->offset.sizes + (size_t)q->offset.table_of[t] * PART_SYMBOLS, PART_SYMBOLS, PART_BITS);
        note_tables(&l, &q->length, NULL);
        h.units = (uint8_t)(section ? coders[0].next.used + 1 : 0);
        h.parts = section ? SPECIAL : 0;
    } else {
        h.first_part = (uint8_t)(section * 2 - 4);
        h.end_part = h.first_part + 2;
        h.parts = (uint8_t)(2 * SPECIAL + section - 2);
        for (int f = 0; f < h.first_part; f++) h.parts += (uint8_t)q->part[f].used;
        for (int f = h.first_part; f < h.end_part; f++) {
            for (int c = 0; c < q->plain; c++) put_note(&l, SHIFT, (uint32_t)q->shift[f][c], 0);
            note_map(&l, &q->part[f]);
            note_tables(&l, &q->part[f], &h.tables[1 + f]);
        }
    }
    write_notes(&h, &l, &out);
    free(l.p);
    return out;
}

/* The most common units get classes. */
static void choose_classes(coder *q) {
    int words = q->unit == 4, counts[2048] = {0}, most = MAX_CLASSES - (words ? WHOLE : 0);
    for (int i = 0; i < q->n; i++) counts[words ? q->w[i] >> 21 : q->w[i]]++;
    for (q->count = 0; q->count < most; q->count++) {
        uint32_t best = 0;
        for (uint32_t i = 1; i < 2048; i++) if (counts[i] > counts[best]) best = i;
        if (!counts[best]) break;
        counts[best] = 0;
        q->value[q->count] = words ? best << 21 : best;
    }
    q->plain = q->count;
    for (int i = 0; i < 2048; i++) q->class_of[i] = (uint8_t)q->count;
    for (int c = 0; c < q->count; c++) q->class_of[words ? q->value[c] >> 21 : q->value[c]] = (uint8_t)c;
}

static int by_instruction(const void *a, const void *b) {
    uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;
    return (x > y) - (x < y);
}

/* The instructions whose parts cost most, all together, get classes of their own. */
static void choose_whole(coder *q) {
    uint32_t (*own)[2] = need(sizeof *own * (size_t)q->nsteps), value[WHOLE];
    double gains[WHOLE];
    int n = 0, chosen = 0;
    for (int i = 0; i < q->nsteps; i++) if (!q->steps[i].len) own[n][0] = q->w[q->steps[i].at], own[n++][1] = (uint32_t)q->steps[i].at;
    qsort(own, (size_t)n, sizeof *own, by_instruction);
    for (int i = 0, end; i < n; i = end) {
        double gain = -40; /* for its place in the model */
        for (end = i; end < n && own[end][0] == own[i][0]; end++) {
            int at = (int)own[end][1], c = class_at(q, at);
            gain -= 1.5; /* for the wider choice of classes */
            for (int f = 0; c < q->plain && f < PARTS; f++) gain += price(&q->part[f], part_context(q, f, c, at), part_value(q, f, c, at));
        }
        int k = chosen;
        if (gain <= 0 || (chosen == WHOLE && gain <= gains[--k])) continue;
        if (chosen < WHOLE) chosen++;
        for (; k > 0 && gains[k - 1] < gain; k--) gains[k] = gains[k - 1], value[k] = value[k - 1];
        gains[k] = gain;
        value[k] = own[i][0];
    }
    q->count = q->plain + chosen;
    memcpy(q->value + q->plain, value, sizeof(uint32_t) * (size_t)chosen);
    for (int i = 0; i < 2048; i++) if (q->class_of[i] >= q->plain) q->class_of[i] = (uint8_t)q->count;
    free(own);
}

/* Lists the steps of all blocks, with the classes before each as they are now. */
static void collect(coder *q, block *b, int n) {
    q->nsteps = 0;
    for (int i = 0; i < n; i++) if (b[i].unit == q->unit) {
        int at = b[i].start + 8 / q->unit, c = class_at(q, at - 1), g = class_at(q, at - 2);
        for (int k = 0; k < b[i].nsteps; k++) {
            step *t = &b[i].steps[k];
            int own = own_class(q, t->at);
            t->c = c;
            t->g = g;
            q->steps[q->nsteps++] = *t;
            if (!t->len && own < q->count) { g = c; c = own; continue; }
            at = t->at + (t->len ? (int)t->len : 1);
            c = class_at(q, at - 1);
            g = class_at(q, at - 2);
        }
    }
}

/* Packs the blocks, and the model that they need. The size of every block is a multiple of its unit, and no less than 8 bytes. */
static void compress(block *b, int n, bytes *sections) {
    static struct unpack_model m;
    static coder coders[2] = {{.unit = 1}, {.unit = 4}};
    for (int i = 0; i < n; i++) coders[b[i].unit == 4].n += b[i].size / b[i].unit;
    for (coder *q = coders; q < coders + 2; q++) {
        q->w = need(sizeof(uint32_t) * (size_t)q->n);
        q->steps = need(sizeof(step) * (size_t)q->n);
        q->n = 0;
        for (int i = 0; i < n; i++) if (b[i].unit == q->unit) {
            b[i].start = q->n;
            b[i].n = b[i].size / q->unit;
            b[i].steps = need(sizeof(step) * (size_t)b[i].n);
            b[i].nsteps = 0;
            for (int k = 0; k < b[i].n; k++) {
                if (k >= 8 / q->unit) b[i].steps[b[i].nsteps++] = (step){.at = q->n};
                q->w[q->n++] = q->unit == 4 ? load32(b[i].bytes + 4 * k) : b[i].bytes[k];
            }
        }
        choose_classes(q);
        collect(q, b, n);
        learn(q);
        for (int round = 0; round < ROUNDS; round++) {
            for (int i = 0; i < n; i++) if (b[i].unit == q->unit) parse(q, &b[i]);
            collect(q, b, n);
            if (q->unit == 4 && round < ROUNDS - 2) choose_whole(q), collect(q, b, n);
            learn(q);
        }
    }
    unpack_with = &m;
    for (int s = 0; s < SECTIONS; s++) {
        sections[s] = write_section(coders, s);
        if (!unpack_section(&m, sections[s].p, sections[s].n)) die("the model does not read back");
    }
    for (int i = 0; i < n; i++) {
        uint8_t *back = need((size_t)b[i].size);
        write_block(&coders[b[i].unit == 4], &m, &b[i]);
        if (!unpack_block(b[i].packed, b[i].packed_size, back, (size_t)b[i].size) || memcmp(back, b[i].bytes, (size_t)b[i].size)) die("a block does not read back");
        free(back);
    }
}
