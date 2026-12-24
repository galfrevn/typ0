/* The compression of the packed program: LZ77 with fixed tables for rANS, one kind for bytes and one for ARM64 instructions.
   A block of bytes brings its tables. Blocks of instructions share theirs, the model. Other than that a block needs only room for its output, so
   blocks unpack on any thread, in any order. encode.h writes the format. */
#include <stddef.h>
#include <stdint.h>

/* 1 packs better and unpacks a little slower. Linux takes it, where the file is near its limit. On macOS a file grows in steps of 16 KB. */
#ifndef TIGHT
#define TIGHT 0
#endif

enum {
    BIG_BITS = 9,   /* precision of the big tables */
    SMALL_BITS = 8, /* and of the small ones: parts of an instruction, offsets, lengths, and the sizes in tables */
    SMALL_SYMBOLS = 64,
    BIG_TABLES = 64,
    SMALL_TABLES = 256,
    REPEATS = 3, /* the last offsets have symbols of their own */
    LENGTHS = TIGHT ? 4 : 8, /* so do the short lengths; the last one stands for all the longer ones */
    ESCAPE = (REPEATS + 1) * LENGTHS, /* an instruction without a class */
    MAX_CLASSES = 256 - ESCAPE - 2,
    GROUPS = 32,
    PARTS = 4,
};

#define INLINE static inline __attribute__((always_inline))
INLINE uint32_t load32(const void *p) { uint32_t v; __builtin_memcpy(&v, p, 4); return v; }
INLINE uint64_t load64(const void *p) { uint64_t v; __builtin_memcpy(&v, p, 8); return v; }

/* After this a state holds 31 bits or more, enough for all that is read from it until the next time. */
INLINE uint64_t refill(uint64_t x, const uint8_t **p) {
    uint64_t more = x << 32 | load32(*p);
    int low = x < 1ull << 31;
    *p += low ? 4 : 0;
    return low ? more : x;
}

INLINE uint32_t bits(uint64_t *x, uint32_t n) {
    uint32_t v = (uint32_t)*x & ((1u << n) - 1);
    *x >>= n;
    return v;
}

/* In a table `at` has the symbol of each position, and `start` where each symbol starts, which is where the one before ends. */
struct small_table {
    uint16_t start[SMALL_SYMBOLS + 1];
    uint8_t at[(1 << SMALL_BITS) + 16];
};

struct big_table {
    uint16_t start[256 + 1];
    uint8_t at[(1 << BIG_BITS) + 16];
};

INLINE uint32_t symbol(uint64_t *x, const uint8_t *at, const uint16_t *start, uint32_t precision) {
    uint32_t i = (uint32_t)*x & ((1u << precision) - 1), s = at[i], range = load32(start + s), from = range & 0xffff;
    *x = (uint64_t)((range >> 16) - from) * (*x >> precision) + i - from;
    return s;
}
INLINE uint32_t small(uint64_t *x, const struct small_table *t) { return symbol(x, t->at, t->start, SMALL_BITS); }
INLINE uint32_t big(uint64_t *x, const struct big_table *t) { return symbol(x, t->at, t->start, BIG_BITS); }

/* Numbers from 0: the first four as they are, then two symbols for each power of two, and the low bits. */
INLINE uint32_t number(uint64_t *x, const struct small_table *t) {
    uint32_t s = small(x, t), n = (s >> 1) - 1;
    return s < 4 ? s : (2 | (s & 1)) << n | bits(x, n);
}

/* Tables come as symbols too, coded with tables that are plain bytes. */
enum { SIZE = 0, RANK = SIZE + 5, RUN, SHIFT, OWN_TABLES, EXACT = 0, GAP = 24 };

struct unpack_reader {
    struct small_table own[OWN_TABLES];
    const uint8_t *p;
    uint64_t x, y; /* they take turns */
};

INLINE void next_state(struct unpack_reader *r) {
    uint64_t x = refill(r->y, &r->p);
    r->y = r->x;
    r->x = x;
}

INLINE uint32_t give(uint8_t *at, uint16_t *starts, uint32_t start, uint32_t s, uint32_t size) {
    uint64_t v = s * 0x0101010101010101ull;
    uint8_t *p = at + start, *end = p + size;
    starts[s] = (uint16_t)start;
    starts[s + 1] = (uint16_t)(start + size);
    do {
        __builtin_memcpy(p, &v, 8);
        __builtin_memcpy(p + 8, &v, 8);
    } while ((p += 16) < end);
    return start + size;
}

static __attribute__((noinline)) void open_reader(struct unpack_reader *r, const uint8_t *p, uint32_t tables) {
    for (uint32_t t = 0; t < tables; t++) {
        for (uint32_t s = 0, start = 0; start < 1 << SMALL_BITS;) {
            uint32_t c = *p++;
            if (c >= 128) s += c - 127;
            else start = give(r->own[t].at, r->own[t].start, start, s++, c < 64 ? c : (c - 63) * 8);
        }
    }
    r->x = load64(p);
    r->y = load64(p + 8);
    r->p = p + 16;
}

/* The sizes of the symbols of a table: gaps, rounded sizes, and one that is exact, so that they fill the table. */
static __attribute__((noinline)) void read_table(struct unpack_reader *r, uint8_t *at, uint16_t *starts, uint32_t precision) {
    for (uint32_t s = 0, start = 0, before = 0; start < 1u << precision;) {
        next_state(r);
        uint32_t c = small(&r->x, &r->own[SIZE + before]), n = (c >> 1) - 1;
        if (c >= GAP) {
            n -= GAP / 2;
            c -= GAP;
            s += (c < 4 ? c : (2 | (c & 1)) << n | bits(&r->x, n)) + 1;
            before = 1;
            continue;
        }
        uint32_t size = c < 4 ? c : (2 | (c & 1)) << n;
        if (c == EXACT) size = bits(&r->x, precision) + 1;
        start = give(at, starts, start, s++, size);
        before = c == EXACT || c > 6 ? 4 : c < 3 ? 2 : 3;
    }
}
INLINE void read_small(struct unpack_reader *r, struct small_table *t) { read_table(r, t->at, t->start, SMALL_BITS); }
INLINE void read_big(struct unpack_reader *r, struct big_table *t) { read_table(r, t->at, t->start, BIG_BITS); }

/* Copies up to `to`, 16 bytes at a time where the bytes from `to` up to `end` may change. */
INLINE uint8_t *copy(uint8_t *dst, uint8_t *to, const uint8_t *from, const uint8_t *end, uint32_t unit) {
    if (dst - from >= 16 && end - to >= 16) {
        do {
            __builtin_memcpy(dst, from, 16);
            dst += 16;
            from += 16;
        } while (dst < to);
    } else while (dst < to) {
        __builtin_memcpy(dst, from, unit);
        dst += unit;
        from += unit;
    }
    return to;
}

/* A block of bytes is a list of steps: some bytes as they are, the literals, and then a copy of earlier output. All literals unpack first, to the
   end of the output, where the steps never get to them before they are read. Not inline, as its tables take 10 KB of stack: a block of code may
   unpack at the end of a thread's stack. */
enum { LONG_RUN = 7, LONG_COPY = 7, SHORTEST = 2, LITERAL_ROUND = 12 };

static __attribute__((noinline)) int unpack_bytes(const uint8_t *src, size_t n, uint8_t *dst, size_t raw) {
    struct unpack_reader r;
    struct big_table literal, step;
    struct small_table near, far, length;
    uint32_t literals = load32(src), steps = load32(src + 4), last[REPEATS] = {1, 1, 1};
    open_reader(&r, src + 8, RANK);
    read_big(&r, &literal);
    read_big(&r, &step);
    read_small(&r, &near);
    read_small(&r, &far);
    read_small(&r, &length);

    const uint8_t *p = r.p, *start = dst, *end = dst + raw, *from = end - literals;
    uint32_t rounds = (literals + LITERAL_ROUND - 1) / LITERAL_ROUND;
    if (rounds * LITERAL_ROUND > raw) return 0;
    uint64_t x[8];
    __builtin_memcpy(x, p, sizeof x);
    p += sizeof x;
    for (uint8_t *to = dst + raw - rounds * LITERAL_ROUND; to < end; to += LITERAL_ROUND) {
        for (int i = 0; i < 4; i++) x[i] = refill(x[i], &p);
        for (int k = 0; k < LITERAL_ROUND; k++) to[k] = (uint8_t)big(&x[k % 4], &literal);
    }

    /* two sets of states take turns, so that a step need not wait for the one before */
    for (uint64_t *y = x + 4; steps--; y = x + 4 + (y == x + 4) * 2) {
        uint64_t a = refill(y[0], &p), b = refill(y[1], &p);
        uint32_t s = big(&a, &step), run = s >> 5, kind = s >> 3 & 3, len = s & 7;
        uint32_t off = kind == REPEATS ? number(&b, len > 1 ? &far : &near) + 1 : last[kind];
        if (kind > 1) last[2] = last[1];
        if (kind) last[1] = last[0];
        last[0] = off;
        if (run == LONG_RUN) run += number(&a, &length);
        if (len == LONG_COPY) {
            b = refill(b, &p);
            len += number(&b, &length);
        }
        len += SHORTEST;
        y[0] = a;
        y[1] = b;
        if ((size_t)(end - from) < run || (size_t)(from - dst) < len || (size_t)(dst + run - start) < off) return 0;
        if (from - dst >= 16 && (size_t)(end - from) >= run + 16) {
            for (uint32_t k = 0; k < run; k += 16) __builtin_memcpy(dst + k, from + k, 16);
        } else {
            for (uint32_t k = 0; k < run; k++) dst[k] = from[k];
        }
        dst += run;
        from += run;
        dst = copy(dst, dst + len, dst - off, from, 1);
    }
    return dst == from && p == src + n;
}

/* The class of an instruction is its opcode bits, or all of it if it is a common one. Classes go by how common they are. The table for the next
   class depends on the last two, those for the parts of an instruction on its class and on five bits: of the instruction before or, if TIGHT, its
   own part 0. That one depends on the upper half of the instruction before only, which is there first, so that nothing waits for two tables. */
enum { OWN_PART = 48 }; /* the shift that stands for part 0 */

struct unpack_model {
    uint8_t next[256][GROUPS];
    uint8_t part[PARTS][256][32];
    uint32_t value[256];
    uint8_t shift[256][PARTS];
    uint8_t class_of[2048];
    uint32_t count;
    struct small_table near, far, length;
    struct big_table classes[BIG_TABLES];
    struct small_table parts[SMALL_TABLES];
};

/* Which table each context uses: runs of the same one, each given by how recently it was last used. */
static __attribute__((noinline)) void read_map(struct unpack_reader *r, uint8_t *to, uint32_t n, uint32_t base) {
    uint8_t recent[256];
    for (uint32_t i = 0; i < 256; i++) recent[i] = (uint8_t)(base + i);
    for (uint8_t *end = to + n; to < end;) {
        next_state(r);
        uint32_t k = small(&r->x, &r->own[RANK]);
        uint64_t t = recent[k];
        for (; k; k--) recent[k] = recent[k - 1];
        recent[0] = (uint8_t)t;
        t *= 0x0101010101010101ull;
        next_state(r);
        k = number(&r->x, &r->own[RUN]) + 1;
        for (uint32_t i = 0; i < k; i += 8) __builtin_memcpy(to + i, &t, 8);
        to += k;
    }
}

/* The model comes in sections that unpack on their own: the classes, and two with the parts. */
enum { SECTIONS = 3 };

struct unpack_section {
    uint8_t classes;             /* how many tables */
    uint8_t first_part, end_part;
    uint8_t parts[PARTS];        /* how many tables each part has */
    uint8_t base;                /* where they go */
    uint8_t count, whole;        /* of classes, and of those that are whole instructions */
};

static __attribute__((noinline)) int unpack_section(struct unpack_model *m, const uint8_t *src, size_t n) {
    struct unpack_section h;
    struct unpack_reader r;
    __builtin_memcpy(&h, src, sizeof h);
    open_reader(&r, src + sizeof h, OWN_TABLES);
    uint32_t plain = h.count - h.whole;
    if (h.classes) {
        m->count = h.count;
        for (uint32_t i = 0; i < 2048; i++) m->class_of[i] = h.count;
        for (uint32_t c = 0; c < h.count; c++) {
            next_state(&r);
            uint32_t v = bits(&r.x, 11);
            if (c < plain) m->class_of[v] = (uint8_t)c;
            next_state(&r);
            m->value[c] = v << 21 | (c < plain ? 0 : bits(&r.x, 21));
        }
        read_map(&r, m->next[0], (h.count + 1u) * GROUPS, 0);
        for (uint32_t t = 0; t < h.classes; t++) read_big(&r, &m->classes[t]);
        read_small(&r, &m->near);
        read_small(&r, &m->far);
        read_small(&r, &m->length);
    }
    for (uint32_t f = h.first_part; f < h.end_part; f++) {
        for (uint32_t c = 0; c < plain; c++) {
            next_state(&r);
            m->shift[c][f] = (uint8_t)small(&r.x, &r.own[SHIFT]);
        }
        read_map(&r, m->part[f][0], h.count * 32u, h.base);
        for (uint32_t t = h.parts[f]; t; t--) read_small(&r, &m->parts[h.base++]);
    }
    return r.p == src + n;
}

enum { STATES = 1 + PARTS };

static int unpack_instructions(const struct unpack_model *m, const uint8_t *src, size_t n, uint8_t *dst, size_t raw) {
    const uint32_t count = m->count;
    const uint8_t *p = src + 8 + 16 * STATES, *start = dst, *end = dst + raw;
    uint64_t x[2 * STATES], *y = x; /* two sets of states take turns here too */
    __builtin_memcpy(dst, src, 8);
    __builtin_memcpy(x, src + 8, sizeof x);
    dst += 8;
    uint32_t last[REPEATS] = {4, 4, 4};
    uint32_t before, early, c, g; /* the last instruction, its upper half, its class, and the class before that */
#define LOOK_BACK() (before = early = load32(dst - 4), c = m->class_of[before >> 21], g = m->class_of[load32(dst - 8) >> 21])
    LOOK_BACK();
    while (dst < end) {
        uint64_t a = refill(y[0], &p);
        uint32_t s = big(&a, &m->classes[m->next[c][g < GROUPS - 1 ? g : GROUPS - 1]]);
        if (__builtin_expect(s < count, 1)) {
            const uint8_t *shift = m->shift[s];
            uint64_t x0 = refill(y[1], &p), x1 = refill(y[2], &p), x2 = refill(y[3], &p), x3 = refill(y[4], &p);
            early = m->value[s] | small(&x0, &m->parts[m->part[0][s][early >> (16 + shift[0]) & 31]]) << 16;
            uint64_t known = before | (TIGHT ? (uint64_t)early << 32 : 0);
            uint32_t t1 = m->part[1][s][known >> shift[1] & 31], t2 = m->part[2][s][known >> shift[2] & 31], t3 = m->part[3][s][known >> shift[3] & 31];
            before = early | small(&x1, &m->parts[t1]) << 10 | small(&x2, &m->parts[t2]) << 5 | small(&x3, &m->parts[t3]);
            __builtin_memcpy(dst, &before, 4);
            dst += 4;
            g = c;
            c = s;
            y[0] = a;
            y[1] = x0;
            y[2] = x1;
            y[3] = x2;
            y[4] = x3;
            y = (uint64_t *)((char *)x + (((char *)y - (char *)x) ^ sizeof x / 2));
            continue;
        }
        s -= count;
        uint64_t b = refill(y[1], &p);
        if (s == ESCAPE) {
            uint32_t w = bits(&a, 16);
            w |= bits(&b, 16) << 16;
            __builtin_memcpy(dst, &w, 4);
            dst += 4;
        } else {
            uint32_t len = s % LENGTHS + 1, kind = s / LENGTHS;
            uint32_t off = kind == REPEATS ? (number(&b, len > 1 ? &m->far : &m->near) + 1) * 4 : last[kind];
            if (kind > 1) last[2] = last[1];
            if (kind) last[1] = last[0];
            last[0] = off;
            if (len == LENGTHS) len += number(&a, &m->length);
            if ((size_t)(dst - start) < off || (size_t)(end - dst) < len * 4) return 0;
            dst = copy(dst, dst + len * 4, dst - off, end, 4);
        }
        y[0] = a;
        y[1] = b;
        LOOK_BACK();
    }
#undef LOOK_BACK
    return p == src + n;
}

static const struct unpack_model *unpack_with;

/* 1 if all of it came out. The first byte is the size of the units. */
static __attribute__((noinline, unused)) int unpack_block(const uint8_t *src, size_t n, uint8_t *dst, size_t raw) {
    if (*src == 1) return unpack_bytes(src + 1, n - 1, dst, raw);
    return unpack_instructions(unpack_with, src + 1, n - 1, dst, raw);
}
