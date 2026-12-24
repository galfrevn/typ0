/* The compression of the packed program: LZ77 over units, which are ARM64 instructions or bytes, coded by rANS with fixed tables.
   All blocks share the tables, the model. A block needs only the model and room for its output, so blocks unpack on any thread, in any order.
   encode.h writes the format. */
#include <stddef.h>
#include <stdint.h>

enum {
    UNIT_BITS = 10, /* precision of the tables for units */
    PART_BITS = 9,  /* and of the small ones: parts of an instruction, offsets, lengths, and the model itself */
    UNIT_TABLES = 96,
    PART_TABLES = 160,
    PART_SYMBOLS = 64,
    REPEATS = 3, /* the last offsets have symbols of their own */
    LENGTHS = 8, /* so do the short lengths; the last one stands for all the longer ones */
    ESCAPE = (REPEATS + 1) * LENGTHS, /* a unit without a class */
    MAX_CLASSES = 256 - ESCAPE - 2,
    GROUPS = 32,
    PARTS = 4,
    STATES = 1 + PARTS,
    SPECIAL = 4, /* small tables of each kind of unit, before those for parts: two for offsets, one for lengths, one free */
};

/* The class of a unit is its byte, the opcode bits of its instruction or the whole instruction, by how common they are. The table for the next
   unit depends on the last two classes, those for the parts of an instruction on its class and on five bits of the instruction before. */
struct unpack_model {
    uint8_t next[2][256][GROUPS]; /* of bytes and of instructions */
    uint8_t part[PARTS][256][32];
    uint32_t value[2][256];
    uint8_t shift[256][PARTS];
    uint8_t class_of[2][2048];
    uint32_t count[2];
    uint16_t unit_start[UNIT_TABLES][256]; /* where the symbols start; one ends where the next one starts */
    uint16_t part_start[PART_TABLES][PART_SYMBOLS + 1];
    uint8_t unit_at[UNIT_TABLES][1 << UNIT_BITS]; /* the symbols by position */
    uint8_t part_at[PART_TABLES][1 << PART_BITS];
    uint8_t slack[16];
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

INLINE uint32_t symbol(uint64_t *x, const uint8_t *at, const uint16_t *start, uint32_t precision) {
    uint32_t i = (uint32_t)*x & ((1u << precision) - 1), s = at[i], range = load32(start + s), from = range & 0xffff;
    *x = (uint64_t)((range >> 16) - from) * (*x >> precision) + i - from;
    return s;
}

INLINE uint32_t part(const struct unpack_model *m, uint64_t *x, uint32_t table) {
    return symbol(x, m->part_at[table], m->part_start[table], PART_BITS);
}

/* Numbers from 0: the first four as they are, then two symbols for each power of two, and the low bits. */
INLINE uint32_t number(uint32_t s, uint64_t *x) {
    if (s < 4) return s;
    uint32_t n = (s >> 1) - 1;
    return (2 | (s & 1)) << n | bits(x, n);
}

/* The model comes in sections that unpack on their own: bytes, instructions, and two with parts. Each has tables for itself, as plain bytes. */
enum { SECTIONS = 4, RANK = 0, RUN, SHIFT, SIZE, OWN_TABLES = SIZE + 5, EXACT = 0, GAP = 24 };

struct unpack_section {
    uint8_t mode, first_part, end_part;
    uint8_t tables[1 + PARTS]; /* how many the units and each part have */
    uint8_t units, parts;      /* where they go */
    uint8_t count, whole;      /* classes, and those of them that are whole instructions */
};

struct unpack_reader {
    struct { uint16_t start[PART_SYMBOLS + 1]; uint8_t at[(1 << PART_BITS) + 16]; } own[OWN_TABLES];
    const uint8_t *p;
    uint64_t x, y; /* they take turns */
};

INLINE uint32_t read_symbol(struct unpack_reader *r, uint32_t table) {
    uint64_t x = refill(r->y, &r->p);
    r->y = r->x;
    uint32_t s = symbol(&x, r->own[table].at, r->own[table].start, PART_BITS);
    r->x = x;
    return s;
}

INLINE uint32_t read_bits(struct unpack_reader *r, uint32_t n) {
    uint64_t x = refill(r->y, &r->p);
    r->y = r->x;
    uint32_t v = bits(&x, n);
    r->x = x;
    return v;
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

/* The sizes of the symbols of a table: gaps, rounded sizes, and one that is exact, so that they fill the table. */
static __attribute__((noinline)) void read_table(struct unpack_reader *r, uint8_t *at, uint16_t *starts, uint32_t precision) {
    for (uint32_t s = 0, start = 0, before = 0; start < 1u << precision;) {
        uint32_t c = read_symbol(r, SIZE + before);
        if (c >= GAP) {
            s += number(c - GAP, &r->x) + 1;
            before = 1;
            continue;
        }
        uint32_t size = c < 4 ? c : (2 | (c & 1)) << ((c >> 1) - 1);
        if (c == EXACT) size = bits(&r->x, precision) + 1;
        start = give(at, starts, start, s++, size);
        before = c == EXACT || c > 6 ? 4 : c < 3 ? 2 : 3;
    }
}

/* Which table each context uses: runs of the same one, each given by how recently it was last used. */
static __attribute__((noinline)) void read_map(struct unpack_reader *r, uint8_t *to, uint32_t n, uint32_t base) {
    uint8_t recent[256];
    for (uint32_t i = 0; i < 256; i++) recent[i] = (uint8_t)(base + i);
    for (uint8_t *end = to + n; to < end;) {
        uint32_t k = read_symbol(r, RANK);
        uint64_t t = recent[k];
        for (; k; k--) recent[k] = recent[k - 1];
        recent[0] = (uint8_t)t;
        t *= 0x0101010101010101ull;
        k = read_symbol(r, RUN);
        k = number(k, &r->x) + 1;
        for (uint32_t i = 0; i < k; i += 8) __builtin_memcpy(to + i, &t, 8);
        to += k;
    }
}

static __attribute__((noinline)) int unpack_section(struct unpack_model *m, const uint8_t *src, size_t n) {
    struct unpack_section h;
    struct unpack_reader r;
    __builtin_memcpy(&h, src, sizeof h);
    r.p = src + sizeof h;
    for (uint32_t t = 0; t < OWN_TABLES; t++) {
        for (uint32_t s = 0, start = 0; start < 1 << PART_BITS;) {
            uint32_t c = *r.p++;
            if (c >= 128) s += c - 127;
            else start = give(r.own[t].at, r.own[t].start, start, s++, c < 64 ? c : (c - 63) * 8);
        }
    }
    r.x = load64(r.p);
    r.y = load64(r.p + 8);
    r.p += 16;
    uint32_t classes = h.count - h.whole;
    if (h.tables[0]) {
        m->count[h.mode] = h.count;
        for (uint32_t i = 0; i < 2048; i++) m->class_of[h.mode][i] = h.count;
        for (uint32_t c = 0; c < h.count; c++) {
            uint32_t v = read_bits(&r, h.mode ? 11 : 8);
            if (c < classes) m->class_of[h.mode][v] = (uint8_t)c;
            m->value[h.mode][c] = h.mode ? v << 21 : v;
            if (c >= classes) m->value[h.mode][c] |= read_bits(&r, 21);
        }
        read_map(&r, m->next[h.mode][0], (h.count + 1u) * GROUPS, h.units);
        for (uint32_t t = h.units; t < h.units + h.tables[0]; t++) read_table(&r, m->unit_at[t], m->unit_start[t], UNIT_BITS);
        for (uint32_t t = 0; t < 3; t++, h.parts++) read_table(&r, m->part_at[h.parts], m->part_start[h.parts], PART_BITS);
    }
    for (uint32_t f = h.first_part; f < h.end_part; f++) {
        for (uint32_t c = 0; c < classes; c++) m->shift[c][f] = (uint8_t)read_symbol(&r, SHIFT);
        read_map(&r, m->part[f][0], h.count * 32u, h.parts);
        for (uint32_t t = h.tables[1 + f]; t; t--, h.parts++) read_table(&r, m->part_at[h.parts], m->part_start[h.parts], PART_BITS);
    }
    return r.p == src + n;
}

INLINE int unpack_units(const struct unpack_model *m, const uint8_t *src, size_t n, uint8_t *dst, size_t raw, const uint32_t unit) {
    const uint32_t mode = unit == 4, tables = mode ? SPECIAL : 0, count = m->count[mode];
    const uint8_t *p = src + 8 + 16 * STATES, *start = dst, *end = dst + raw;
    uint64_t x[2 * STATES], *y = x; /* two sets of states take turns, so that a unit need not wait for the one before */
    __builtin_memcpy(dst, src, 8);
    __builtin_memcpy(x, src + 8, sizeof x);
    dst += 8;
    uint32_t last[REPEATS] = {unit, unit, unit};
    uint32_t before, c, g; /* the last unit, its class, and the class before that */
#define CLASS(v) m->class_of[mode][unit == 4 ? (v) >> 21 : (v)]
#define LOOK_BACK() (before = unit == 4 ? load32(dst - 4) : dst[-1], c = CLASS(before), g = CLASS(unit == 4 ? load32(dst - 8) : dst[-2]))
    LOOK_BACK();
    while (dst < end) {
        uint64_t a = refill(y[0], &p);
        uint32_t t = m->next[mode][c][g < GROUPS - 1 ? g : GROUPS - 1], s = symbol(&a, m->unit_at[t], m->unit_start[t], UNIT_BITS);
        if (__builtin_expect(s < count, 1)) {
            y[0] = a;
            g = c;
            c = s;
            uint32_t w = m->value[mode][s];
            if (unit == 4) {
                const uint8_t *shift = m->shift[s];
                uint32_t t0 = m->part[0][s][before >> shift[0] & 31], t1 = m->part[1][s][before >> shift[1] & 31];
                uint32_t t2 = m->part[2][s][before >> shift[2] & 31], t3 = m->part[3][s][before >> shift[3] & 31];
                uint64_t x0 = refill(y[1], &p), x1 = refill(y[2], &p), x2 = refill(y[3], &p), x3 = refill(y[4], &p);
                w |= part(m, &x0, t0) << 16 | part(m, &x1, t1) << 10 | part(m, &x2, t2) << 5 | part(m, &x3, t3);
                y[1] = x0;
                y[2] = x1;
                y[3] = x2;
                y[4] = x3;
                before = w;
            }
            __builtin_memcpy(dst, &w, unit);
            dst += unit;
            y = (uint64_t *)((char *)x + (((char *)y - (char *)x) ^ sizeof x / 2));
            continue;
        }
        s -= count;
        uint64_t b = refill(y[1], &p);
        if (s == ESCAPE) {
            uint32_t w = bits(&a, 16);
            w |= bits(&b, 16) << 16;
            __builtin_memcpy(dst, &w, unit);
            dst += unit;
        } else {
            uint32_t len = s % LENGTHS + 1, kind = s / LENGTHS, off;
            if (kind == REPEATS) off = (number(part(m, &b, tables + (len > (unit == 4 ? 1 : 3))), &b) + 1) * unit;
            else off = last[kind];
            if (kind > 1) last[2] = last[1];
            if (kind) last[1] = last[0];
            last[0] = off;
            if (len == LENGTHS) len += number(part(m, &a, tables + 2), &a);
            if ((size_t)(dst - start) < off || (size_t)(end - dst) < len * unit) return 0;
            do {
                __builtin_memcpy(dst, dst - off, unit);
                dst += unit;
            } while (--len);
        }
        y[0] = a;
        y[1] = b;
        LOOK_BACK();
    }
#undef LOOK_BACK
#undef CLASS
    return p == src + n;
}

static const struct unpack_model *unpack_with;

/* 1 if all of it came out. The first byte is the size of the units. */
static __attribute__((noinline)) int unpack_block(const uint8_t *src, size_t n, uint8_t *dst, size_t raw) {
    if (*src == 4) return unpack_units(unpack_with, src + 1, n - 1, dst, raw, 4);
    return unpack_units(unpack_with, src + 1, n - 1, dst, raw, 1);
}
