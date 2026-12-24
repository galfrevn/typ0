/* The stronger compression, for code and texts that can wait: context mixing. Every bit is predicted from what came after the same contexts before,
   by eight models whose votes are weighed by how well they did. It takes a fifth of a microsecond or more for an instruction, and 3 MB while it runs.
   An instruction is a class and up to four numbers. Classes are operations, or those with some of their numbers fixed. A decoder first learns from
   the code or text that is there already (PRIME), which costs little and says a lot about what follows. mix_encode.h writes the format.
   mix.c is a part of the program itself, so that it is packed too; the launcher calls it there. */
#include "codec.h"

#if defined(__aarch64__)
#include <arm_neon.h>
typedef int16x4_t votes;
INLINE votes load_votes(const int16_t *p) { return vld1_s16(p); }
INLINE void store_votes(int16_t *p, votes v) { vst1_s16(p, v); }
INLINE votes make_votes(uint64_t v) { return vreinterpret_s16_u64(vcreate_u64(v)); }
INLINE votes same_votes(int32_t v) { return vdup_n_s16((int16_t)v); }
INLINE int32_t weighed(votes x, votes w) { return vaddvq_s32(vmull_s16(x, w)); }
INLINE votes change_of(votes x, int32_t error) { return vrshr_n_s16(vqdmulh_n_s16(x, (int16_t)error), 1); }
INLINE votes add_votes(votes a, votes b) { return vqadd_s16(a, b); }
#else
#include <emmintrin.h>
typedef int16_t votes __attribute__((vector_size(16))); /* the upper half is of no use and does no harm */
INLINE votes load_votes(const int16_t *p) { return (votes)_mm_loadl_epi64((const __m128i *)p); }
INLINE void store_votes(int16_t *p, votes v) { _mm_storel_epi64((__m128i *)p, (__m128i)v); }
INLINE votes make_votes(uint64_t v) { return (votes)_mm_cvtsi64_si128((int64_t)v); }
INLINE votes same_votes(int32_t v) { return (votes)_mm_set1_epi16((int16_t)v); }
INLINE int32_t weighed(votes x, votes w) {
    __m128i s = _mm_madd_epi16((__m128i)x, (__m128i)w);
    return _mm_cvtsi128_si32(_mm_add_epi32(s, _mm_shuffle_epi32(s, 1)));
}
INLINE votes add_votes(votes a, votes b) { return (votes)_mm_adds_epi16((__m128i)a, (__m128i)b); }
INLINE votes change_of(votes x, int32_t error) { return add_votes((votes)_mm_mulhi_epi16((__m128i)(x + x), (__m128i)same_votes(error)), same_votes(1)) >> 1; }
#endif

enum {
    HISTORIES = 4, GUESSES = 4, CONTEXTS = HISTORIES + GUESSES,
    HISTORY_BITS = 21, GUESS_BITS = 19, /* the sizes of their tables */
    KINDS = 6,      /* of symbols: the class, the four numbers, and rare operations. In a text, its bytes are of kind 0 */
    SYMBOLS = 256,
    CERTAIN = 1 << 13, /* half of the range of a sum of votes */
};
enum { CLASSES, FIVE_BITS, SIX_BITS, EIGHT_BITS, TREES };
enum { PRIME, ENCODE, DECODE };

struct mixer {
    uint64_t range, code; /* encoder: code is the low end */
    const uint8_t *src;
    void *out;
    uint32_t classes;
    uint32_t value[SYMBOLS], mask[SYMBOLS]; /* of each class. Number 0 is for the operations that have none */
    uint16_t first[2049];                   /* the classes of each operation */
    uint32_t last[2048];                    /* the last instruction of each operation */
    uint16_t path[TREES][SYMBOLS];
    uint8_t cut[TREES][SYMBOLS];
    uint8_t next[2][256];
    int16_t says[256], sure[16];
    uint16_t chance[2 * CERTAIN];
    int32_t by_node[KINDS][SYMBOLS][HISTORIES], by_class[KINDS][SYMBOLS][HISTORIES];
    int16_t of_guesses[KINDS][SYMBOLS][GUESSES];
    uint16_t guesses[1 << GUESS_BITS];
    uint8_t histories[1 << HISTORY_BITS] __attribute__((aligned(256)));
};

#ifdef MIX_ENCODE
static void encode_bit(struct mixer *m, uint32_t bit, uint64_t bound);
#else
#define encode_bit(m, bit, bound)
#endif

/* A history is how often a bit was 0 and 1 in a context, 4 bits each. A guess is the symbol that came last in a context, 4 bits to check the
   context, how often the symbol came in a row (3 bits), and whether there was another one before. */
INLINE uint16_t learn_guess(uint32_t guess, uint32_t symbol) {
    uint32_t times = guess >> 12 & 7, again = 0u - (times && (guess & 255) == symbol);
    uint32_t more = guess + (times < 7 ? 1 << 12 : 0), other = (guess & 0x8f00) | symbol | 1 << 12 | (times ? 1 << 15 : 0);
    return (uint16_t)((more & again) | (other & ~again));
}

/* v where the top bit of the path is set, -v elsewhere */
INLINE votes turned(votes v, votes path) { votes no = ~(path >> 15); return (v ^ no) - no; }

/* One symbol out of n. A tree is given by its cuts, in preorder: each node has a range of symbols and asks whether it is one from the cut on. The path
   of a symbol has the answers, from the top bit on. `h` are hashes of the contexts, `set` says which weights to use. */
INLINE uint32_t mix_symbol(struct mixer *m, int mode, uint32_t kind, uint32_t set, uint32_t tree, uint32_t n, const uint32_t *h, uint32_t symbol) {
    uint8_t *at[HISTORIES];
    uint16_t *guess[GUESSES];
    uint32_t from = 0, to = n, node = 0;
    const uint8_t *cuts = m->cut[tree];
#define EACH(X) X(0) X(1) X(2) X(3)
#define HASH(t) ((h[t] + (kind * CONTEXTS + t) * 0x9E3779B1u) * 0x85ebca6bu)
#define FIND(t) { \
        uint32_t place = HASH(t + HISTORIES), check = place & 0xf00, old, known; \
        at[t] = m->histories + (HASH(t) >> (32 - HISTORY_BITS)); \
        guess[t] = &m->guesses[place >> (32 - GUESS_BITS)]; \
        old = *guess[t]; \
        known = 0u - ((old & 0xf00) == check); \
        *guess[t] = (uint16_t)((old & known) | (check & ~known)); \
    }
    EACH(FIND)
#define HISTORY(t) ((uint8_t *)((uintptr_t)at[t] ^ node)) /* all of a small symbol are in one line of the cache */
#define DESCEND() (node += bit ? cut - from : 1, from = bit ? cut : from, to = bit ? to : cut)
    if (mode == PRIME) {
        while (to - from > 1) {
            uint32_t cut = cuts[node], bit = symbol >= cut;
#define TOUCH(t) *HISTORY(t) = m->next[bit][*HISTORY(t)];
            EACH(TOUCH)
            DESCEND();
        }
    } else {
        uint64_t range = m->range, code = m->code, paths = 0, sure = 0;
        const uint8_t *next = m->next[0];
        const uint16_t *chance = m->chance + CERTAIN;
        int32_t *weights = m->by_class[kind][set], w0 = weights[0], w1 = weights[1], w2 = weights[2], w3 = weights[3];
        votes w = load_votes(m->of_guesses[kind][set]), alive = same_votes(-1); /* alive: the guesses that were right so far */
#define GUESSED(t) paths |= (uint64_t)m->path[tree][*guess[t] & 255] << 16 * t; sure |= (uint64_t)(uint16_t)m->sure[*guess[t] >> 12] << 16 * t;
        EACH(GUESSED)
        votes path = make_votes(paths), surely = make_votes(sure), x = turned(surely, path);
        int32_t guessed = weighed(x, w);
        while (to - from > 1) {
            uint32_t cut = cuts[node], bit;
            int32_t *v = m->by_node[kind][node];
#define LOOK(t) uint8_t *history##t = HISTORY(t); int32_t x##t = m->says[*history##t];
            EACH(LOOK)
            /* What the guesses say of the next bit is worked out for both ways that this one can go, as the processor would wait for it. */
            votes yes = path >> 15 & alive, no = alive - yes, following = turned(surely, path + path);
            int32_t if_one = weighed(following & yes, w), if_zero = weighed(following & no, w);
            uint32_t p = chance[(x0 * (v[0] + w0) + x1 * (v[1] + w1) + x2 * (v[2] + w2) + x3 * (v[3] + w3) + guessed) >> 16];
            uint64_t bound = (range >> 16) * p;
            if (mode == DECODE) {
                uint64_t rest = range - bound, left = code - bound;
                bit = code < bound;
                range = bit ? bound : rest;
                code = bit ? code : left;
                if (__builtin_expect(range < 1ull << 32, 0)) {
                    range <<= 32;
                    code = code << 32 | load32(m->src);
                    m->src += 4;
                }
            } else {
                bit = symbol >= cut;
                encode_bit(m, bit, bound);
                range = m->range;
            }
            int32_t error = (int32_t)(bit << 16) - (int32_t)p;
            guessed = bit ? if_one : if_zero;
            w = add_votes(w, change_of(x, error >> 2));
            alive = no ^ (alive & same_votes(-(int32_t)bit));
            path = path + path;
            x = following & alive;
#define LEARN(t) { int32_t change = (x##t * error + (1 << 15)) >> 16; v[t] += change; w##t += change; *history##t = next[(bit << 8) + *history##t]; }
            EACH(LEARN)
            DESCEND();
        }
        weights[0] = w0, weights[1] = w1, weights[2] = w2, weights[3] = w3;
        store_votes(m->of_guesses[kind][set], w);
        m->range = range;
        if (mode == DECODE) m->code = code;
    }
#define KEEP(t) *guess[t] = learn_guess(*guess[t], from);
    EACH(KEEP)
    return from;
#undef EACH
#undef HASH
#undef FIND
#undef HISTORY
#undef DESCEND
#undef TOUCH
#undef GUESSED
#undef LOOK
#undef LEARN
#undef KEEP
}

static __attribute__((noinline)) uint32_t mix_one(struct mixer *m, int mode, uint32_t kind, uint32_t set, uint32_t tree, uint32_t n, const uint32_t *h,
                                                  uint32_t symbol) {
    return mix_symbol(m, mode, kind, set, tree, n, h, symbol);
}
#define SYMBOL(kind, set, tree, n, symbol, ...) mix_one(m, mode, kind, set, tree, n, (const uint32_t[CONTEXTS]){__VA_ARGS__}, symbol)
enum { H1 = 0x9E3779B1u, H2 = 0xC2B2AE35u, H3 = 0x27D4EB2Fu, H4 = 0x165667B1u, H5 = 0xB5297A4Du, H6 = 0x68E31DA5u };

/* The class that says most about an instruction. */
INLINE uint32_t mix_class(const struct mixer *m, uint32_t w) {
    uint32_t best = 0;
    for (uint32_t c = m->first[w >> 21]; c < m->first[(w >> 21) + 1]; c++) if ((w & m->mask[c]) == m->value[c]) best = c;
    return best;
}

/* The instruction *w and its class *c. There are four of both before them. */
static __attribute__((noinline)) void mix_instruction(struct mixer *m, int mode, uint32_t *w, uint8_t *c) {
    uint32_t a = w[-1], b = w[-2], c1 = c[-1], c2 = c[-2], c3 = c[-3], c4 = c[-4], known = 0;
    uint32_t class = SYMBOL(0, c1, CLASSES, m->classes, *c, (c1 << 8 | (a & 31)) * H1, (c1 << 8 | c2) * H2, 0, c1 * H3,
        (c1 | c2 << 8 | c3 << 16 | c4 << 24) * H4, a * H5, b * H6 + c1 * H3, (c1 << 10 | (a & 1023)) * H2);
    uint32_t x = m->value[class], mask = m->mask[class], all = mode == DECODE ? 0 : *w;
    if (!class) {
        x = SYMBOL(5, 0, FIVE_BITS, 32, all >> 27, 0) << 27;
        x |= SYMBOL(5, 1, SIX_BITS, 64, all >> 21 & 63, x) << 21;
    }
    uint32_t last = m->last[x >> 21], top = x >> 24 << 16 | a >> 24 << 8;
#define NUMBER(kind, shift, bits, ...) { \
        uint32_t ones = (1u << bits) - 1, number = x >> shift & ones; \
        if (!(mask >> shift & 1)) { \
            uint32_t so_far = (class + known) * H5, in_a = a >> shift & ones, in_b = b >> shift & ones, in_last = last >> shift & ones; \
            (void)in_a, (void)in_b, (void)in_last; \
            number = SYMBOL(kind, class, bits - 4, ones + 1, all >> shift & ones, __VA_ARGS__); \
            x |= number << shift; \
        } \
        known = (known + number) * H1; \
    }
    NUMBER(1, 0, 5, so_far + in_a * H1, so_far + c1 * H2, so_far, (top | in_a) * H4,
           (class | c1 << 8 | (a & 31) << 16) * H2 + (c2 | (b & 31) << 8) * H6, so_far + a * H3, so_far + (c2 | c3 << 8) * H6,
           class * H3 + ((a & 31) | (b & 31) << 5 | (w[-3] & 31) << 10) * H4)
    NUMBER(2, 5, 5, so_far, class * H3, (class | c2 << 8 | in_b << 16) * H4, (top | in_a) * H4,
           (class | c1 << 8 | (a & 31) << 16) * H2, so_far + (c2 | (b & 31) << 8) * H6, so_far + (c1 | in_a << 8) * H1, class * H3)
    NUMBER(3, 10, 6, class * H3, (x >> 24) * H6 + known * H2, (class | c1 << 8) * H1, (class | in_last << 8) * H2,
           (class | c1 << 8) * H2 + (a >> 10 & 0xfff) * H6, so_far, so_far + b * H4, so_far + w[-3] * H4)
    NUMBER(4, 16, 5, class * H3, (top | in_a) * H4, (class | in_last << 8) * H2, (class | c2 << 8 | in_b << 16) * H4,
           so_far + (c1 | in_a << 8) * H1, (x >> 24) * H6 + known * H2, so_far + (last >> 10 & 0x7ff) * H6, (class | c1 << 8 | (a & 31) << 16) * H2)
#undef NUMBER
    m->last[x >> 21] = x;
    *w = x;
    *c = (uint8_t)class;
}

/* The byte p[i] of a text. `word` is a hash of the letters before it. */
static __attribute__((noinline)) void mix_byte(struct mixer *m, int mode, uint8_t *p, uint32_t i, uint32_t *word) {
    uint32_t c = i > 3 ? load32(p + i - 4) : 0, d = i > 7 ? load32(p + i - 8) : 0, c1 = c >> 24;
    *word = (c1 | 32) - 'a' < 26 ? (*word + (c1 | 32)) * H5 : 0;
    uint32_t byte = SYMBOL(0, c1, EIGHT_BITS, 256, p[i], c1 * H1, (c >> 16) * H2, (c >> 8) * H3, *word + H6,
        c * H4, c * H5 + (d >> 16) * H1, *word * H2 + c1, (i & 3) * H1 + (c & 255) * H2 + (d & 255) * H3);
    if (mode == DECODE) p[i] = (uint8_t)byte;
}

/* The tree for n symbols that come as often as `count` says: each range is cut into halves, as near as the order allows. */
static __attribute__((noinline)) void mix_plant(struct mixer *m, uint32_t tree, const uint32_t *count, uint32_t n) {
    struct { uint16_t from, to, node, path, bit; } left[SYMBOLS], x; /* bit: the one of the path that comes next */
    uint32_t d = 0;
    left[d].from = left[d].node = left[d].path = 0;
    left[d].to = (uint16_t)n;
    left[d++].bit = 1 << 15;
    while (d) {
        x = left[--d];
        if (x.to - x.from < 2) {
            m->path[tree][x.from] = x.path;
            continue;
        }
        uint32_t all = 0, half = 0, cut = x.from;
        for (uint32_t i = x.from; i < x.to; i++) all += count[i];
        do half += count[cut++]; while (cut + 1 < x.to && 2 * half + count[cut] <= all);
        m->cut[tree][x.node] = (uint8_t)cut;
        x.bit /= 2;
        left[d] = x;
        left[d].to = (uint16_t)cut;
        left[d++].node = x.node + 1;
        left[d] = x;
        left[d].from = (uint16_t)cut;
        left[d].path = (uint16_t)(x.path | x.bit << 1);
        left[d++].node = (uint16_t)(x.node + cut - x.from);
    }
}

/* Makes all tables but those of the classes. The mixer is all zeros before. */
static __attribute__((noinline)) void mix_start(struct mixer *m) {
    /* 65536 / (1 + exp(-x / 2)) for x from -16 to 16, within what the coder takes */
    static const uint16_t curve[33] = {36, 48, 64, 96, 160, 256, 432, 720, 1168, 1920, 3104, 4960, 7792, 11952, 17616, 24736, 32768, 40800, 47920, 53584,
                                       57744, 60576, 62432, 63616, 64368, 64816, 65104, 65280, 65376, 65440, 65472, 65488, 65500};
    /* These were counted on typ0 itself: how far a history with so many of one bit and up to 3 of the other, and a guess, are to be believed; and the
       weights that prove right in the end, by kind: for the histories, by node and by class, and for the guesses. */
    static const int8_t strength[16][4] = {
        {0, 0, 0, 0}, {15, 0, 0, 0}, {23, 6, 0, 0}, {29, 14, 3, 0}, {33, 18, 7, 2}, {37, 22, 11, 5}, {40, 25, 15, 6}, {43, 28, 18, 7}, {45, 28, 20, 10},
        {47, 35, 23, 17}, {48, 38, 26, 18}, {50, 40, 27, 20}, {52, 43, 30, 21}, {53, 44, 31, 22}, {55, 46, 32, 24}, {76, 60, 45, 25}};
    static const int8_t trust[16] = {0, 31, 48, 56, 62, 68, 71, 89, 0, 19, 30, 37, 42, 46, 49, 61};
    static const int8_t weight[KINDS][3][4] = {
        {{46, 50, 2, 5}, {106, 100, 124, 100}, {75, 51, 54, 20}},
        {{37, 54, 117, 63}, {47, 57, 32, 61}, {59, 60, 51, 46}},
        {{26, 36, 46, 35}, {108, 59, 46, 39}, {58, 59, 58, 47}},
        {{103, 5, 60, 51}, {56, 94, 35, 51}, {60, 55, 71, 59}},
        {{98, 68, 58, 51}, {61, 35, 31, 44}, {59, 80, 59, 49}},
        {{72, 69, 70, 69}, {58, 28, 36, 31}, {48, 48, 49, 48}}};
    uint32_t even[SYMBOLS];
    for (int i = 0; i < SYMBOLS; i++) even[i] = 1;
    mix_plant(m, FIVE_BITS, even, 32);
    mix_plant(m, SIX_BITS, even, 64);
    mix_plant(m, EIGHT_BITS, even, 256);
    for (int32_t i = 0; i < 2 * CERTAIN; i++) {
        int32_t x = (i - CERTAIN) * 2 + 2048;
        x = x < 0 ? 0 : x > 4095 ? 4095 : x;
        m->chance[i] = (uint16_t)((curve[x >> 7] * (128 - (x & 127)) + curve[(x >> 7) + 1] * (x & 127)) >> 7);
    }
    for (int s = 0; s < 256; s++) {
        int zeros = s & 15, ones = s >> 4;
        m->next[0][s] = (uint8_t)((ones > 2 ? (ones + 1) / 2 : ones) << 4 | (zeros < 15 ? zeros + 1 : 15));
        m->next[1][s] = (uint8_t)((ones < 15 ? ones + 1 : 15) << 4 | (zeros > 2 ? (zeros + 1) / 2 : zeros));
        m->says[s] = (int16_t)(ones > zeros ? zeros < 4 ? strength[ones][zeros] * 16 : 0 : ones < 4 ? strength[zeros][ones] * -16 : 0);
        for (int k = 0; k < KINDS; k++) for (int t = 0; t < 4; t++) {
            m->by_node[k][s][t] = weight[k][0][t] * 80;
            m->by_class[k][s][t] = weight[k][1][t] * 80;
            m->of_guesses[k][s][t] = (int16_t)(weight[k][2][t] * 80);
        }
    }
    for (int i = 0; i < 16; i++) m->sure[i] = (int16_t)(trust[i] * 32);
}

/* The classes, in the order of their operations: for each one the distance to the operation before, which numbers are fixed, and those. 255 as a distance
   goes on in the next byte. */
static __attribute__((noinline)) void mix_read_classes(struct mixer *m, const uint8_t *p, const uint8_t *end) {
    static const uint8_t shift[4] = {0, 5, 10, 16}, ones[4] = {31, 31, 63, 31};
    uint32_t operation = 0, n = 1;
    while (p < end) {
        uint32_t before = operation, fixed;
        for (; *p == 255; p++) operation += 255;
        operation += *p++;
        for (; before < operation; before++) m->first[before + 1] = (uint16_t)n;
        fixed = *p++;
        m->value[n] = operation << 21;
        m->mask[n] = 0x7ffu << 21;
        for (int f = 0; f < 4; f++) if (fixed >> f & 1) {
            m->value[n] |= (uint32_t)*p++ << shift[f];
            m->mask[n] |= (uint32_t)ones[f] << shift[f];
        }
        n++;
    }
    for (; operation < 2048; operation++) m->first[operation + 1] = (uint16_t)n;
    m->classes = n;
}

/* Learns from n instructions from w on. */
static __attribute__((noinline)) void mix_prime(struct mixer *m, uint32_t *w, uint8_t *c, uint32_t n) {
    uint32_t count[SYMBOLS];
    for (uint32_t i = 0; i < SYMBOLS; i++) count[i] = 1;
    for (uint32_t i = 0; i < n; i++) count[c[i] = (uint8_t)mix_class(m, w[i])]++;
    mix_plant(m, CLASSES, count, m->classes);
    for (uint32_t i = 0; i < n; i++) mix_instruction(m, PRIME, w + i, c + i);
}

/* The list of classes for mix_read_classes takes no more than this. */
struct mix_list { uint8_t bytes[SYMBOLS * 7]; };

/* What the launcher wants unpacked: n instructions behind the `known` ones at `words`, or n bytes to `text`, after learning from known ones. */
struct mix_work {
    struct mixer *memory; /* zeros */
    const uint8_t *src;
    const uint8_t *classes, *classes_end;
    uint32_t *words;   /* after four zeros */
    uint8_t *class_of; /* room for the class of each word, after four zeros too */
    uint8_t *known_text, *text; /* or none */
    uint32_t known, n;
};

INLINE void mix_open(struct mixer *m, const uint8_t *src) {
    m->range = ~0ull;
    m->code = (uint64_t)load32(src) << 32 | load32(src + 4);
    m->src = src + 8;
}

static __attribute__((noinline)) void mix_unpack_instructions(struct mixer *m, const uint8_t *src, uint32_t *w, uint8_t *c, uint32_t n) {
    mix_open(m, src);
    for (uint32_t i = 0; i < n; i++) mix_instruction(m, DECODE, w + i, c + i);
}

static __attribute__((noinline)) void mix_unpack_bytes(struct mixer *m, const uint8_t *src, uint8_t *known_text, uint32_t known, uint8_t *text,
                                                       uint32_t n) {
    uint32_t word = 0;
    for (uint32_t i = 0; i < known; i++) mix_byte(m, PRIME, known_text, i, &word);
    mix_open(m, src);
    for (uint32_t i = word = 0; i < n; i++) mix_byte(m, DECODE, text, i, &word);
}
