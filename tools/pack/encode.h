/* Writes the format of codec.h: finds the cheapest way to write every block with the tables at hand, makes new tables from that, and repeats. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "codec.h"

/* So many instructions keep their whole opcode at the start. */
#ifndef WHOLE
#define WHOLE 96
#endif

enum {
    ROUNDS = 9,
    SEEDS = 800, /* the contexts that tables start from */
    /* How many tables to share. More of them pack better, up to what one symbol can name. */
    MOST_CLASS_TABLES = 63, MOST_PART_TABLES = 62,
};

/* What a table costs in the model, in bits: each symbol, each gap between symbols, each change of table from one context to the next. */
static const double SYMBOL_BITS = 3.2, GAP_BITS = 4, CHANGE_BITS = 10;

static const int part_bit[PARTS] = {16, 10, 5, 0}, part_symbols[PARTS] = {32, 64, 32, 32};

/* Counts of symbols by context, and the few tables that the contexts share. */
typedef struct {
    int contexts, symbols, precision, most, used;
    double *counts; /* contexts * symbols */
    int *table_of;  /* by context */
    int *sizes;     /* used * symbols */
    double *prices; /* used * symbols, in bits */
} tables;

/* A copy of `len` earlier units, or with len 0 the unit itself. */
typedef struct {
    int at;
    uint32_t len, off, kind;
    int c, g; /* instructions: the classes before it */
    int run;  /* bytes: the literals before it */
} step;

typedef struct {
    const uint8_t *bytes;
    int size, unit;
    int start; /* where its instructions are in the coder */
    step *steps;
    int nsteps;
    uint8_t *packed;
    size_t packed_size;
} block;

typedef struct { uint8_t *p; size_t n, room; } bytes;

static void die(const char *why) { fprintf(stderr, "pack: %s\n", why); exit(1); }
static void *need(size_t n) { void *p = calloc(1, n ? n : 1); if (!p) die("out of memory"); return p; }
static double *doubles(size_t n) { return need(n * sizeof(double)); }

static void put(bytes *b, const void *p, size_t n) {
    if (b->n + n > b->room && !(b->p = realloc(b->p, b->room = (b->n + n) * 2))) die("out of memory");
    if (n) memcpy(b->p + b->n, p, n);
    b->n += n;
}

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
static void set_sizes(const double *counts, int n, int precision, int *size) {
    int whole = 1 << precision, top = 0, rest = whole;
    double total = 0;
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

static size_t pair_index(int a, int b, int seeds) {
    return (size_t)a * (size_t)(2 * seeds - a - 1) / 2 + (size_t)(b - a - 1);
}

/* Shares few tables between the contexts: joins the most common contexts pairwise while that helps, then gives every context the table that
   suits it, and repeats that with the new counts. */
static void share_tables(tables *t) {
    int n = t->symbols, contexts = t->contexts, active = 0, live, *order = need(sizeof(int) * (size_t)contexts);
    if (contexts <= 0) die("no contexts for tables");
    double *total = doubles((size_t)contexts), *counts = t->counts;
    for (int c = 0; c < contexts; c++) {
        for (int s = 0; s < n; s++) total[c] += counts[(size_t)c * n + s];
        if (total[c] <= 0) continue;
        int k = active++;
        for (; k > 0 && total[order[k - 1]] < total[c]; k--) order[k] = order[k - 1];
        order[k] = c;
    }
    int seeds = active < SEEDS ? active : SEEDS;
    if (!seeds) order[0] = 0, seeds = 1;
    double *sums = doubles((size_t)seeds * n), *own = doubles((size_t)seeds), *both = doubles((size_t)n),
           *gain = doubles((size_t)seeds * (size_t)(seeds - 1) / 2);
    char *gone = need((size_t)seeds);
    int *best = need(sizeof(int) * (size_t)seeds);
    for (int k = 0; k < seeds; k++) {
        memcpy(sums + (size_t)k * n, counts + (size_t)order[k] * n, sizeof(double) * (size_t)n);
        own[k] = cost_of(sums + (size_t)k * n, n);
        best[k] = -1;
    }
    live = seeds;
    for (int joined = -1, removed = -1;;) {
        int x = -1, y = -1;
        double best_gain = 0;
        for (int a = 0; a < seeds; a++) {
            if (gone[a]) continue;
            int rescan = joined < 0 || a == joined || best[a] == joined || best[a] == removed || best[a] < 0;
            int incumbent = rescan ? -1 : best[a];
            int first = seeds, end = seeds;
            if (rescan) first = a + 1;
            else if (a < joined) first = joined, end = joined + 1;
            double least = incumbent < 0 ? 0 : gain[pair_index(a, incumbent, seeds)];
            /* only gains touching the merged row or column go stale */
            for (int b = first; b < end; b++) {
                if (gone[b]) continue;
                size_t index = pair_index(a, b, seeds);
                double g;
                if (joined < 0 || a == joined || b == joined) {
                    for (int s = 0; s < n; s++) both[s] = sums[(size_t)a * n + s] + sums[(size_t)b * n + s];
                    g = cost_of(both, n) - own[a] - own[b];
                    gain[index] = g;
                } else {
                    g = gain[index];
                }
                if (incumbent < 0 || g < least || (g == least && b < incumbent)) least = g, incumbent = b;
            }
            best[a] = incumbent;
            if (incumbent >= 0 && (x < 0 || least < best_gain)) x = a, y = incumbent, best_gain = least;
        }
        if (x < 0 || (live <= t->most && best_gain >= 0)) break;
        for (int s = 0; s < n; s++) sums[(size_t)x * n + s] += sums[(size_t)y * n + s];
        own[x] = cost_of(sums + (size_t)x * n, n);
        gone[y] = 1;
        joined = x;
        removed = y;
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
        set_sizes(sums + (size_t)k * n, n, t->precision, size);
        for (int s = 0; s < n; s++) t->prices[(size_t)k * n + s] = size[s] ? t->precision - log2(size[s]) : t->precision + SYMBOL_BITS;
    }
    free(order); free(total); free(sums); free(own); free(both); free(gain); free(gone); free(best); free(bitsof); free(cost); free(from);
}

/* A symbol, some bits, or a refill. rANS writes backwards, so everything is listed first. */
typedef struct { uint8_t state, precision; uint16_t size; uint32_t start; } op;
typedef struct { op *p; int n, room; } ops;
enum { REFILL = 0 }; /* the size that no symbol has */

static void put_op(ops *l, uint32_t state, uint32_t start, uint32_t size, uint32_t precision) {
    if (l->n == l->room && !(l->p = realloc(l->p, sizeof(op) * (size_t)(l->room = l->room * 2 + 4096)))) die("out of memory");
    l->p[l->n++] = (op){(uint8_t)state, (uint8_t)precision, (uint16_t)size, start};
}

static void put_refill(ops *l, uint32_t state) { put_op(l, state, 0, REFILL, 0); }
static void put_bits(ops *l, uint32_t state, uint32_t v, uint32_t n) { if (n) put_op(l, state, v & ((1u << n) - 1), 1, n); }
static void put_symbol(ops *l, uint32_t state, const uint8_t *at, const uint16_t *start, uint32_t s, uint32_t precision) {
    uint32_t from = start[s], to = start[s + 1];
    if (to > 1u << precision || to <= from || at[from] != s || at[to - 1] != s) die("a symbol without a place in its table");
    put_op(l, state, from, to - from, precision);
}
static void put_small(ops *l, uint32_t state, const struct small_table *t, uint32_t s) { put_symbol(l, state, t->at, t->start, s, SMALL_BITS); }
static void put_big(ops *l, uint32_t state, const struct big_table *t, uint32_t s) { put_symbol(l, state, t->at, t->start, s, BIG_BITS); }
static void put_number(ops *l, uint32_t state, const struct small_table *t, uint32_t v) {
    put_small(l, state, t, number_symbol(v));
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

/* What tables say: symbols of a reader's own tables, or plain bits. */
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

static void note_tables(notes *l, const tables *t) {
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

static void write_notes(const notes *l, uint32_t own_tables, bytes *out) {
    struct unpack_reader r;
    for (uint32_t t = 0; t < own_tables; t++) {
        double counts[SMALL_SYMBOLS] = {0};
        int size[SMALL_SYMBOLS], top = 0, gap = 0;
        for (int i = 0; i < l->n; i++) if (l->p[i].table == t) counts[l->p[i].v]++;
        set_sizes(counts, SMALL_SYMBOLS, SMALL_BITS, size);
        /* A byte says up to 63, or a multiple of 8. */
        for (int s = 0; s < SMALL_SYMBOLS; s++) if (size[s] > size[top]) top = s;
        for (int s = 0; s < SMALL_SYMBOLS; s++) if (s != top && size[s] > 63) size[top] += size[s] % 8, size[s] -= size[s] % 8;
        for (int s = 0; size[top] > 63 && size[top] % 8; s = (s + 1) % SMALL_SYMBOLS) if (size[s] && size[s] < 63) size[s]++, size[top]--;
        uint32_t start = 0;
        for (uint32_t s = 0; start < 1 << SMALL_BITS; s++) {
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
        if (t->table < OWN_TABLES) put_small(&o, state, &r.own[t->table], t->v);
        else put_bits(&o, state, t->v, t->precision);
    }
    write_ops(&o, 2, out);
    free(o.p);
}

/* The cheapest ways found to get to a unit, with different last offsets. */
enum { WAYS = 3 };
typedef struct {
    double cost, rank; /* rank: the cost with what the open run of literals will take */
    uint32_t last[REPEATS];
    int from, by;
    step taken;
    int c, g, run; /* as in step, for the next one */
} way;

static void keep(way *ways, const way *a) {
    int k = 0;
    while (k < WAYS - 1 && !(ways[k].last[0] == a->last[0] && ways[k].last[1] == a->last[1])) k++;
    if (a->rank >= ways[k].rank) return;
    for (; k > 0 && ways[k - 1].rank > a->rank; k--) ways[k] = ways[k - 1];
    ways[k] = *a;
}

static void use_offset(way *w, uint32_t off, uint32_t kind) {
    for (uint32_t z = kind < REPEATS ? kind : REPEATS - 1; z; z--) w->last[z] = w->last[z - 1];
    w->last[0] = off;
}

/* The way back from the end. */
static void take_steps(block *b, way (*ways)[WAYS], int first, int n, int with_literals) {
    b->nsteps = 0;
    for (int i = n, k = 0; i > first;) { const way *a = &ways[i][k]; b->nsteps += with_literals || a->taken.len; i = a->from; k = a->by; }
    free(b->steps);
    b->steps = need(sizeof(step) * (size_t)b->nsteps);
    for (int i = n, k = 0, z = b->nsteps; i > first;) {
        const way *a = &ways[i][k];
        if (with_literals || a->taken.len) b->steps[--z] = a->taken;
        i = a->from;
        k = a->by;
    }
}

static double number_price(const tables *t, uint32_t v) { return price(t, 0, number_symbol(v)) + number_bits(v); }

/* The nearest place for each length that earlier units match from i on. `before` links the places that start alike. */
static int find_copies(const uint32_t *w, int n, int i, const int *before, int shortest, int (*found)[2]) {
    int count = 0, longest = shortest - 1;
    for (int j = before[i], tries = 0; j >= 0 && tries < 4096 && count < 256; j = before[j], tries++) {
        if (i + longest >= n || w[j + longest] != w[i + longest]) continue;
        int len = 0;
        while (i + len < n && w[j + len] == w[i + len]) len++;
        if (len > longest) found[count][0] = longest = len, found[count++][1] = i - j;
    }
    return count;
}

/* Links each place to the one before it that starts with the same `size` units. */
static int *link_places(const uint32_t *w, int n, int size) {
    int *before = need(sizeof(int) * (size_t)n), *head = need(sizeof(int) << 16);
    for (int i = 0; i < n; i++) {
        uint32_t key = (size == 1 ? w[i] : i + 1 < n ? w[i] | w[i + 1] << 8 : 1u << 31) * 0x9e3779b1u >> 16;
        before[i] = head[key] - 1;
        head[key] = i + 1;
    }
    free(head);
    return before;
}

/* ---- blocks of bytes ---- */
typedef struct { tables literal, step, near, far, length; } byte_tables;

static uint32_t step_symbol(int run, uint32_t len, uint32_t kind) {
    len -= SHORTEST;
    return (uint32_t)(run < LONG_RUN ? run : LONG_RUN) << 5 | kind << 3 | (len < LONG_COPY ? len : LONG_COPY);
}

static double step_price(const byte_tables *t, int run, uint32_t len, uint32_t kind) {
    double b = price(&t->step, 0, step_symbol(run, len, kind));
    if (run >= LONG_RUN) b += number_price(&t->length, (uint32_t)run - LONG_RUN);
    if (len - SHORTEST >= LONG_COPY) b += number_price(&t->length, len - SHORTEST - LONG_COPY);
    return b;
}

static void learn_bytes(byte_tables *t, const block *b) {
    tables_init(&t->literal, 1, 256, BIG_BITS, 1);
    tables_init(&t->step, 1, 256, BIG_BITS, 1);
    tables_init(&t->near, 1, SMALL_SYMBOLS, SMALL_BITS, 1);
    tables_init(&t->far, 1, SMALL_SYMBOLS, SMALL_BITS, 1);
    tables_init(&t->length, 1, SMALL_SYMBOLS, SMALL_BITS, 1);
    int at = 0;
    for (int i = 0; i < b->nsteps; i++) {
        const step *s = &b->steps[i];
        for (; at < s->at; at++) tally(&t->literal, 0, b->bytes[at]);
        at += (int)s->len;
        tally(&t->step, 0, step_symbol(s->run, s->len, s->kind));
        if (s->run >= LONG_RUN) tally(&t->length, 0, number_symbol((uint32_t)s->run - LONG_RUN));
        if (s->len - SHORTEST >= LONG_COPY) tally(&t->length, 0, number_symbol(s->len - SHORTEST - LONG_COPY));
        if (s->kind == REPEATS) tally(s->len - SHORTEST > 1 ? &t->far : &t->near, 0, number_symbol(s->off - 1));
    }
    for (; at < b->size; at++) tally(&t->literal, 0, b->bytes[at]);
    share_tables(&t->literal);
    share_tables(&t->step);
    share_tables(&t->near);
    share_tables(&t->far);
    share_tables(&t->length);
}

static void parse_bytes(const byte_tables *t, block *b) {
    int n = b->size;
    way (*ways)[WAYS] = need(sizeof *ways * (size_t)(n + 1));
    uint32_t *w = need(sizeof(uint32_t) * (size_t)n);
    double open[LONG_RUN + 1];
    for (int i = 0; i < n; i++) w[i] = b->bytes[i];
    for (int i = 0; i <= n; i++) for (int k = 0; k < WAYS; k++) ways[i][k].rank = 1e300;
    for (int run = 0; run <= LONG_RUN; run++) {
        open[run] = 1e300;
        for (uint32_t s = 0; s < 32; s++) open[run] = fmin(open[run], price(&t->step, 0, (uint32_t)run << 5 | s));
    }
    int *before = link_places(w, n, SHORTEST);
    ways[0][0] = (way){.last = {1, 1, 1}};
    for (int i = 0; i < n; i++) {
        int found[256][2], nfound = find_copies(w, n, i, before, SHORTEST, found);
        for (int k = 0; k < WAYS && ways[i][k].rank < 1e299; k++) {
            const way from = ways[i][k];
            way to = from;
            to.from = i;
            to.by = k;
            to.cost += price(&t->literal, 0, w[i]);
            to.run++;
            to.taken = (step){.at = i};
            to.rank = to.cost + (i + 1 < n ? open[to.run < LONG_RUN ? to.run : LONG_RUN] : 0);
            keep(ways[i + 1], &to);
            to.run = 0;
            for (uint32_t kind = 0; kind <= REPEATS; kind++) {
                int off = kind < REPEATS ? (int)from.last[kind] : 0, len = 0, m = 0;
                while (off && off <= i && i + len < n && w[i + len] == w[i + len - off]) len++;
                if (kind == REPEATS) len = nfound ? found[nfound - 1][0] : 0;
                for (int l = SHORTEST; l <= len; l++) {
                    if (kind == REPEATS) { while (found[m][0] < l) m++; off = found[m][1]; }
                    if (l > 40 && l < len - 8) continue;
                    to.cost = from.cost + step_price(t, from.run, (uint32_t)l, kind);
                    if (kind == REPEATS) to.cost += number_price(l - SHORTEST > 1 ? &t->far : &t->near, (uint32_t)off - 1);
                    to.rank = to.cost + open[0];
                    memcpy(to.last, from.last, sizeof to.last);
                    use_offset(&to, (uint32_t)off, kind);
                    to.taken = (step){.at = i, .len = (uint32_t)l, .off = (uint32_t)off, .kind = kind, .run = from.run};
                    keep(ways[i + l], &to);
                }
            }
        }
    }
    take_steps(b, ways, 0, n, 0);
    free(ways);
    free(w);
    free(before);
}

static void place(const tables *t, uint8_t *at, uint16_t *start) {
    uint32_t from = 0;
    for (int s = 0; s < t->symbols; s++) if (t->sizes[s]) from = give(at, start, from, (uint32_t)s, (uint32_t)t->sizes[s]);
}

static void pack_bytes(block *b) {
    byte_tables t = {0};
    b->steps = need(1);
    learn_bytes(&t, b); /* all literals */
    for (int round = 0; round < 2 * ROUNDS; round++) {
        parse_bytes(&t, b);
        learn_bytes(&t, b);
    }
    struct big_table literal, copy_step;
    struct small_table near, far, length;
    notes l = {0};
    ops o = {0};
    bytes out = {0};
    place(&t.literal, literal.at, literal.start);
    place(&t.step, copy_step.at, copy_step.start);
    place(&t.near, near.at, near.start);
    place(&t.far, far.at, far.start);
    place(&t.length, length.at, length.start);
    note_tables(&l, &t.literal);
    note_tables(&l, &t.step);
    note_tables(&l, &t.near);
    note_tables(&l, &t.far);
    note_tables(&l, &t.length);

    /* the literals, after as many of the most common one as make the rounds full */
    uint8_t *literals = need((size_t)b->size + LITERAL_ROUND);
    uint32_t count = 0, common = 0, padding, steps = (uint32_t)b->nsteps;
    for (int i = 0, at = 0; i <= b->nsteps; i++) {
        for (int end = i < b->nsteps ? b->steps[i].at : b->size; at < end; at++) literals[count++] = b->bytes[at];
        if (i < b->nsteps) at += (int)b->steps[i].len;
    }
    for (uint32_t s = 0; s < 256; s++) if (t.literal.sizes[s] > t.literal.sizes[common]) common = s;
    padding = (LITERAL_ROUND - count % LITERAL_ROUND) % LITERAL_ROUND;
    for (uint32_t i = 0; i < padding + count; i++) {
        for (uint32_t k = 0; i % LITERAL_ROUND == 0 && k < 4; k++) put_refill(&o, k);
        put_big(&o, i % LITERAL_ROUND % 4, &literal, i < padding ? common : literals[i - padding]);
    }
    for (int i = 0; i < b->nsteps; i++) {
        const step *s = &b->steps[i];
        uint32_t y = 4 + (uint32_t)i % 2 * 2;
        put_refill(&o, y);
        put_refill(&o, y + 1);
        put_big(&o, y, &copy_step, step_symbol(s->run, s->len, s->kind));
        if (s->kind == REPEATS) put_number(&o, y + 1, s->len - SHORTEST > 1 ? &far : &near, s->off - 1);
        if (s->run >= LONG_RUN) put_number(&o, y, &length, (uint32_t)s->run - LONG_RUN);
        if (s->len - SHORTEST < LONG_COPY) continue;
        put_refill(&o, y + 1);
        put_number(&o, y + 1, &length, s->len - SHORTEST - LONG_COPY);
    }
    put(&out, &(uint8_t){1}, 1);
    put(&out, &count, 4);
    put(&out, &steps, 4);
    write_notes(&l, RANK, &out);
    write_ops(&o, 8, &out);
    b->packed = out.p;
    b->packed_size = out.n;
    free(literals); free(l.p); free(o.p);
}

/* ---- blocks of instructions ---- */
typedef struct {
    int count, plain; /* classes; those from `plain` on are whole instructions */
    uint32_t value[256];
    uint8_t class_of[2048];
    int shift[PARTS][256];
    tables next, part[PARTS], near, far, length;
    uint32_t *w; /* the instructions of all blocks */
    int n;
    step *steps;
    int nsteps;
} coder;

static int class_at(const coder *q, int i) { return q->class_of[q->w[i] >> 21]; }
/* The class with which an instruction is written; q->count if it has none. */
static int own_class(const coder *q, int i) {
    for (int c = q->plain; c < q->count; c++) if (q->value[c] == q->w[i]) return c;
    return class_at(q, i);
}
static int group_of(int g) { return g < GROUPS - 1 ? g : GROUPS - 1; }
static int next_context(int c, int g) { return c * GROUPS + group_of(g); }
/* What is known when part f comes, and the five bits of it that choose a table. */
static uint64_t seen(const coder *q, int f, int i) { return f ? q->w[i - 1] | (uint64_t)(q->w[i] & 0x1f0000) << 32 : q->w[i - 1] >> 16; }
static uint32_t hint(const coder *q, int f, int c, int i) { return seen(q, f, i) >> q->shift[f][c] & 31; }
static int part_context(const coder *q, int f, int c, int i) { return c * 32 + (int)hint(q, f, c, i); }
static uint32_t part_at(const coder *q, int f, int i) { return q->w[i] >> part_bit[f] & (uint32_t)(part_symbols[f] - 1); }
static uint32_t part_value(const coder *q, int f, int c, int i) { return c < q->plain ? part_at(q, f, i) : 0; }
static uint32_t copy_symbol(const coder *q, uint32_t len, uint32_t kind) { return (uint32_t)q->count + kind * LENGTHS + (len < LENGTHS ? len : LENGTHS) - 1; }
static uint32_t class_symbol(const coder *q, const step *t) {
    if (t->len) return copy_symbol(q, t->len, t->kind);
    int c = own_class(q, t->at);
    return (uint32_t)(c < q->count ? c : q->count + ESCAPE);
}

/* The five bits of what is known that tell most about part f of the instructions at these places. */
static int best_shift(const coder *q, const int *at, int n, int f) {
    int best = 0;
    double least = 0;
    for (int shift = 0; shift <= (f ? OWN_PART : 11); shift = shift == 27 ? OWN_PART : shift + 1) {
        double h[32][64] = {{0}}, cost = 0;
        for (int i = 0; i < n; i++) h[seen(q, f, at[i]) >> shift & 31][part_at(q, f, at[i])]++;
        for (int k = 0; k < 32; k++) {
            double total = 0, b = 0, used = 0;
            for (int s = 0; s < part_symbols[f]; s++) if (h[k][s] > 0) total += h[k][s], b -= h[k][s] * lg(h[k][s]), used++;
            if (total > 0) cost += b + total * lg(total) + fmin(used * 2, total * 3) + 3;
        }
        if (!shift || cost < least - 1e-6) least = cost, best = shift;
    }
    return best;
}

/* Makes the tables from the steps. */
static void learn(coder *q) {
    tables_init(&q->next, (q->count + 1) * GROUPS, q->count + ESCAPE + 1, BIG_BITS, MOST_CLASS_TABLES);
    tables_init(&q->near, 1, SMALL_SYMBOLS, SMALL_BITS, 1);
    tables_init(&q->far, 1, SMALL_SYMBOLS, SMALL_BITS, 1);
    tables_init(&q->length, 1, SMALL_SYMBOLS, SMALL_BITS, 1);
    int (*own)[2] = need(sizeof *own * (size_t)q->nsteps), *at = need(sizeof(int) * (size_t)q->nsteps), n = 0, first[258] = {0};
    for (int i = 0; i < q->nsteps; i++) {
        const step *t = &q->steps[i];
        uint32_t s = class_symbol(q, t);
        tally(&q->next, next_context(t->c, t->g), s);
        if (s < (uint32_t)q->count) own[n][0] = t->at, own[n++][1] = (int)s, first[s + 1]++;
        if (t->len && t->kind == REPEATS) tally(t->len > 1 ? &q->far : &q->near, 0, number_symbol(t->off - 1));
        if (t->len >= LENGTHS) tally(&q->length, 0, number_symbol(t->len - LENGTHS));
    }
    share_tables(&q->next);
    share_tables(&q->near);
    share_tables(&q->far);
    share_tables(&q->length);
    for (int c = 0; c < 256; c++) first[c + 1] += first[c];
    for (int i = n - 1; i >= 0; i--) at[--first[own[i][1] + 1]] = own[i][0]; /* now first[c + 1] is where class c starts */
    first[q->count + 1] = n;
    for (int f = 0; f < PARTS; f++) {
        tables_init(&q->part[f], q->count * 32, part_symbols[f], SMALL_BITS, MOST_PART_TABLES);
        for (int c = 0; c < q->plain; c++) q->shift[f][c] = best_shift(q, at + first[c + 1], first[c + 2] - first[c + 1], f);
        for (int i = 0; i < n; i++) tally(&q->part[f], part_context(q, f, own[i][1], own[i][0]), part_value(q, f, own[i][1], own[i][0]));
        share_tables(&q->part[f]);
    }
    free(own); free(at);
}

static void parse(const coder *q, block *b) {
    const uint32_t *w = q->w + b->start;
    int n = b->size / 4, *before = link_places(w, n, 1);
    way (*ways)[WAYS] = need(sizeof *ways * (size_t)(n + 1));
    for (int i = 0; i <= n; i++) for (int k = 0; k < WAYS; k++) ways[i][k].rank = 1e300;
    ways[2][0] = (way){.last = {1, 1, 1}, .c = class_at(q, b->start + 1), .g = class_at(q, b->start)};
    for (int i = 2; i < n; i++) {
        int at = b->start + i, c = own_class(q, at), found[256][2], nfound = find_copies(w, n, i, before, 1, found);
        double itself = c < q->count ? 0 : 32;
        for (int f = 0; c < q->count && f < PARTS; f++) itself += price(&q->part[f], part_context(q, f, c, at), part_value(q, f, c, at));
        for (int k = 0; k < WAYS && ways[i][k].rank < 1e299; k++) {
            const way from = ways[i][k];
            int context = next_context(from.c, from.g);
            way to = from;
            to.from = i;
            to.by = k;
            to.taken = (step){.at = at, .c = from.c, .g = from.g};
            to.rank = to.cost += itself + price(&q->next, context, (uint32_t)(c < q->count ? c : q->count + ESCAPE));
            to.g = c < q->count ? from.c : class_at(q, at - 1);
            to.c = c;
            keep(ways[i + 1], &to);
            for (uint32_t kind = 0; kind <= REPEATS; kind++) {
                int off = kind < REPEATS ? (int)from.last[kind] : 0, len = 0, m = 0;
                while (off && off <= i && i + len < n && w[i + len] == w[i + len - off]) len++;
                if (kind == REPEATS) len = nfound ? found[nfound - 1][0] : 0;
                for (int l = 1; l <= len; l++) {
                    if (kind == REPEATS) { while (found[m][0] < l) m++; off = found[m][1]; }
                    if (l > 20 && l < len - 20) continue;
                    to.cost = from.cost + price(&q->next, context, copy_symbol(q, (uint32_t)l, kind));
                    if (kind == REPEATS) to.cost += number_price(l > 1 ? &q->far : &q->near, (uint32_t)off - 1);
                    if (l >= LENGTHS) to.cost += number_price(&q->length, (uint32_t)l - LENGTHS);
                    to.rank = to.cost;
                    memcpy(to.last, from.last, sizeof to.last);
                    use_offset(&to, (uint32_t)off, kind);
                    to.taken = (step){.at = at, .len = (uint32_t)l, .off = (uint32_t)off, .kind = kind, .c = from.c, .g = from.g};
                    to.c = class_at(q, at + l - 1);
                    to.g = class_at(q, at + l - 2);
                    keep(ways[i + l], &to);
                }
            }
        }
    }
    take_steps(b, ways, 2, n, 1);
    free(ways);
    free(before);
}

static void write_block(const coder *q, const struct unpack_model *m, block *b) {
    uint32_t turn = 0;
    ops l = {0};
    bytes out = {0};
    for (int i = 0; i < b->nsteps; i++) {
        const step *t = &b->steps[i];
        uint32_t s = class_symbol(q, t), y = turn * STATES;
        put_refill(&l, y);
        put_big(&l, y, &m->classes[m->next[t->c][group_of(t->g)]], s);
        if (s < (uint32_t)q->count) {
            for (int f = 0; f < PARTS; f++) {
                put_refill(&l, y + 1 + (uint32_t)f);
                put_small(&l, y + 1 + (uint32_t)f, &m->parts[m->part[f][s][hint(q, f, (int)s, t->at)]], part_value(q, f, (int)s, t->at));
            }
            turn ^= 1;
            continue;
        }
        put_refill(&l, y + 1);
        if (!t->len) put_bits(&l, y, q->w[t->at], 16), put_bits(&l, y + 1, q->w[t->at] >> 16, 16);
        if (t->len && t->kind == REPEATS) put_number(&l, y + 1, t->len > 1 ? &m->far : &m->near, t->off - 1);
        if (t->len >= LENGTHS) put_number(&l, y, &m->length, t->len - LENGTHS);
    }
    put(&out, &(uint8_t){4}, 1);
    put(&out, b->bytes, 8);
    write_ops(&l, 2 * STATES, &out);
    free(l.p);
    b->packed = out.p;
    b->packed_size = out.n;
}

/* The sections of the model. Their tables do not touch, as `give` writes a little too far. */
static bytes write_section(const coder *q, int section) {
    struct unpack_section h = {.count = (uint8_t)q->count, .whole = (uint8_t)(q->count - q->plain)};
    notes l = {0};
    bytes out = {0};
    if (!section) {
        for (int c = 0; c < q->count; c++) {
            put_note(&l, BITS, q->value[c] >> 21, 11);
            put_note(&l, BITS, q->value[c], c < q->plain ? 0 : 21);
        }
        note_map(&l, &q->next);
        note_tables(&l, &q->next);
        note_tables(&l, &q->near);
        note_tables(&l, &q->far);
        note_tables(&l, &q->length);
        h.classes = (uint8_t)q->next.used;
    } else {
        h.first_part = (uint8_t)(section * 2 - 2);
        h.end_part = h.first_part + 2;
        h.base = (uint8_t)(section - 1);
        for (int f = 0; f < h.first_part; f++) h.base += (uint8_t)q->part[f].used;
        for (int f = h.first_part; f < h.end_part; f++) {
            for (int c = 0; c < q->plain; c++) put_note(&l, SHIFT, (uint32_t)q->shift[f][c], 0);
            note_map(&l, &q->part[f]);
            note_tables(&l, &q->part[f]);
            h.parts[f] = (uint8_t)q->part[f].used;
        }
    }
    put(&out, &h, sizeof h);
    write_notes(&l, OWN_TABLES, &out);
    free(l.p);
    return out;
}

/* The most common opcode bits get classes. */
static void choose_classes(coder *q, int whole) {
    int counts[2048] = {0};
    for (int i = 0; i < q->n; i++) counts[q->w[i] >> 21]++;
    for (q->count = 0; q->count < MAX_CLASSES - whole; q->count++) {
        uint32_t best = 0;
        for (uint32_t i = 1; i < 2048; i++) if (counts[i] > counts[best]) best = i;
        if (!counts[best]) break;
        counts[best] = 0;
        q->value[q->count] = best << 21;
    }
    q->plain = q->count;
    for (int i = 0; i < 2048; i++) q->class_of[i] = (uint8_t)q->count;
    for (int c = 0; c < q->count; c++) q->class_of[q->value[c] >> 21] = (uint8_t)c;
}

static int by_instruction(const void *a, const void *b) {
    uint32_t x = *(const uint32_t *)a, y = *(const uint32_t *)b;
    return (x > y) - (x < y);
}

/* The instructions whose parts cost most, all together, get classes of their own. */
static void choose_whole(coder *q, int whole) {
    uint32_t (*own)[2] = need(sizeof *own * (size_t)q->nsteps), value[MAX_CLASSES];
    double gains[MAX_CLASSES];
    int n = 0, chosen = 0;
    for (int i = 0; i < q->nsteps; i++) if (!q->steps[i].len) own[n][0] = q->w[q->steps[i].at], own[n++][1] = (uint32_t)q->steps[i].at;
    qsort(own, (size_t)n, sizeof *own, by_instruction);
    for (int i = 0, end; i < n; i = end) {
        double gain = -40; /* for its place in the model */
        for (end = i; end < n && own[end][0] == own[i][0]; end++) {
            int at = (int)own[end][1], c = class_at(q, at);
            gain -= 1.5; /* for the wider choice of classes */
            for (int f = 0; c < q->plain && f < PARTS; f++) gain += price(&q->part[f], part_context(q, f, c, at), part_at(q, f, at));
        }
        int k = chosen;
        if (gain <= 0 || (chosen == whole && gain <= gains[--k])) continue;
        if (chosen < whole) chosen++;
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
    for (int i = 0; i < n; i++) if (b[i].unit == 4) {
        int at = b[i].start + 2, c = class_at(q, at - 1), g = class_at(q, at - 2);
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

/* Packs the blocks, and the model that those of instructions need. */
static void compress(block *b, int n, bytes *sections, int whole) {
    static struct unpack_model m;
    coder *q = need(sizeof *q);
    for (int i = 0; i < n; i++) if (b[i].unit == 4) q->n += b[i].size / 4;
    q->w = need(sizeof(uint32_t) * (size_t)q->n);
    q->steps = need(sizeof(step) * (size_t)q->n);
    q->n = 0;
    for (int i = 0; i < n; i++) {
        if (b[i].unit == 1) { pack_bytes(&b[i]); continue; }
        b[i].start = q->n;
        b[i].steps = need(sizeof(step) * (size_t)b[i].size / 4);
        for (int k = 0; k < b[i].size / 4; k++) {
            if (k >= 2) b[i].steps[b[i].nsteps++] = (step){.at = q->n};
            q->w[q->n++] = load32(b[i].bytes + 4 * k);
        }
    }
    choose_classes(q, whole);
    collect(q, b, n);
    learn(q);
    for (int round = 0; round < ROUNDS; round++) {
        for (int i = 0; i < n; i++) if (b[i].unit == 4) parse(q, &b[i]);
        collect(q, b, n);
        if (round < ROUNDS - 2) choose_whole(q, whole), collect(q, b, n);
        learn(q);
    }
    unpack_with = &m;
    for (int s = 0; s < SECTIONS; s++) {
        sections[s] = write_section(q, s);
        if (!unpack_section(&m, sections[s].p, sections[s].n)) die("the model does not read back");
    }
    for (int i = 0; i < n; i++) {
        uint8_t *back = need((size_t)b[i].size);
        if (b[i].unit == 4) write_block(q, &m, &b[i]);
        if (!unpack_block(b[i].packed, b[i].packed_size, back, (size_t)b[i].size) || memcmp(back, b[i].bytes, (size_t)b[i].size)) die("a block does not read back");
        free(back);
    }
}
