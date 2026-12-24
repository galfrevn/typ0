/* Writes the format of mix.h, and chooses the classes. */
#define MIX_ENCODE
#include "mix.h"

enum {
    MOST_CLASSES = 250,
    MOST_OPERATIONS = 200, /* that are classes, which leaves some for patterns */
    RARE = 4,         /* operations that come less often have no class */
    WORTH_FIXING = 100, /* the bits that a class with fixed numbers has to save, not for the size but for the time */
};

typedef struct { uint32_t mask, value; int bits; } mix_pattern;

/* The coder may have to add one to all that it wrote. */
static void encode_bit(struct mixer *m, uint32_t bit, uint64_t bound) {
    bytes *out = m->out;
    if (bit) {
        m->range = bound;
    } else {
        m->range -= bound;
        m->code += bound;
        for (size_t i = out->n; m->code < bound; i -= 4) {
            uint32_t v = load32(out->p + i - 4) + 1;
            memcpy(out->p + i - 4, &v, 4);
            if (v) break;
        }
    }
    if (m->range < 1ull << 32) {
        uint32_t v = (uint32_t)(m->code >> 32);
        put(out, &v, 4);
        m->code <<= 32;
        m->range <<= 32;
    }
}

/* Writes a number between the ends of what is left. The decoder reads the zeros too, but nothing depends on them. */
static void close_mixed(struct mixer *m) {
    uint64_t zero = 0;
    encode_bit(m, 0, m->range - 1);
    zero = m->code >> 32;
    put(m->out, &zero, 4);
    zero = 0;
    put(m->out, &zero, 8);
    ((bytes *)m->out)->n -= 8;
}

static int by_operation(const void *a, const void *b) {
    const mix_pattern *x = a, *y = b;
    if (x->value >> 21 != y->value >> 21) return x->value >> 21 > y->value >> 21 ? 1 : -1;
    return x->bits != y->bits ? x->bits - y->bits : (x->value > y->value) - (x->value < y->value);
}

/* The list for mix_read_classes: the operations of the n instructions, and the patterns that spare the decoder most numbers. */
static bytes choose_patterns(const uint32_t *w, int n) {
    static const uint32_t field[PARTS] = {31, 31 << 5, 63 << 10, 31 << 16};
    static const int bits[PARTS] = {5, 5, 6, 5}, place[PARTS] = {0, 5, 10, 16};
    mix_pattern list[MOST_CLASSES];
    int counts[2048] = {0}, count = 0, kept = 0;
    uint32_t *own = need(sizeof *own * (size_t)n), *common = need(sizeof *own * (size_t)n);
    uint8_t *spared = need((size_t)n);
    for (int i = 0; i < n; i++) counts[w[i] >> 21]++;
    for (int common_ones = 1, rare = RARE; common_ones; rare++) {
        common_ones = -MOST_OPERATIONS;
        for (int i = 0; i < 2048; i++) if (counts[i] < rare) counts[i] = 0; else common_ones++;
        common_ones = common_ones > 0;
    }
    for (int i = 0; i < 2048; i++) if (counts[i]) list[count++] = (mix_pattern){0x7ffu << 21, (uint32_t)i << 21, 0};
    for (int i = 0; i < n; i++) if (counts[w[i] >> 21]) common[kept++] = w[i];
    while (count < MOST_CLASSES - 1) {
        double best = WORTH_FIXING;
        mix_pattern chosen = {0};
        for (int parts = 1; parts < 1 << PARTS; parts++) {
            mix_pattern p = {.mask = 0x7ffu << 21};
            int m = 0;
            for (int f = 0; f < PARTS; f++) if (parts >> f & 1) p.mask |= field[f], p.bits += bits[f];
            for (int i = 0; i < kept; i++) if (spared[i] < p.bits) own[m++] = common[i] & p.mask;
            qsort(own, (size_t)m, sizeof *own, by_instruction);
            for (int i = 0, end; i < m; i = end) {
                for (end = i; end < m && own[end] == own[i]; end++) {}
                if ((double)(end - i) * p.bits <= best) continue;
                double gain = 0;
                p.value = own[i];
                for (int k = 0; k < kept; k++) if ((common[k] & p.mask) == p.value && spared[k] < p.bits) gain += p.bits - spared[k];
                if (gain > best) best = gain, chosen = p;
            }
        }
        if (!chosen.bits) break;
        for (int i = 0; i < kept; i++) if ((common[i] & chosen.mask) == chosen.value && spared[i] < chosen.bits) spared[i] = (uint8_t)chosen.bits;
        list[count++] = chosen;
    }
    qsort(list, (size_t)count, sizeof *list, by_operation);
    bytes out = {0};
    for (int i = 0, last = 0; i < count; i++) {
        int operation = (int)(list[i].value >> 21), distance = operation - last;
        uint8_t fixed = 0;
        for (; distance >= 255; distance -= 255) put(&out, &(uint8_t){255}, 1);
        for (int f = 0; f < PARTS; f++) if (list[i].mask & field[f]) fixed |= (uint8_t)(1 << f);
        put(&out, &(uint8_t){(uint8_t)distance}, 1);
        put(&out, &fixed, 1);
        for (int f = 0; f < PARTS; f++) if (fixed >> f & 1) put(&out, &(uint8_t){(uint8_t)((list[i].value & field[f]) >> place[f])}, 1);
        last = operation;
    }
    free(own); free(common); free(spared);
    return out;
}

static struct mixer *new_mixer(void) {
    struct mixer *m = aligned_alloc(256, (sizeof *m + 255) & ~(size_t)255);
    if (!m) die("out of memory");
    memset(m, 0, sizeof *m);
    mix_start(m);
    return m;
}

/* Packs n instructions, given what comes before them, and unpacks them again. */
static bytes mix_instructions(const bytes *classes, const uint32_t *before, uint32_t known, const uint32_t *w, uint32_t n) {
    bytes out = {0};
    size_t room = known + n + 4;
    uint32_t *all = need(room * 4);
    uint8_t *c = need(room);
    for (int decode = 0; decode < 2; decode++) {
        struct mixer *m = new_mixer();
        memset(all, 0, room * 4);
        memset(c, 0, room);
        mix_read_classes(m, classes->p, classes->p + classes->n);
        memcpy(all + 4, before, known * 4);
        mix_prime(m, all + 4, c + 4, known);
        if (decode) {
            mix_unpack_instructions(m, out.p, all + 4 + known, c + 4 + known, n);
            if (memcmp(all + 4 + known, w, n * 4)) die("a mixed block does not read back");
        } else {
            memcpy(all + 4 + known, w, n * 4);
            m->out = &out;
            m->range = ~0ull;
            for (uint32_t i = 4 + known; i < room; i++) c[i] = (uint8_t)mix_class(m, all[i]), mix_instruction(m, ENCODE, all + i, c + i);
            close_mixed(m);
        }
        free(m);
    }
    free(all); free(c);
    return out;
}

/* The same for bytes. */
static bytes mix_bytes(const uint8_t *before, uint32_t known, const uint8_t *text, uint32_t n) {
    bytes out = {0};
    uint8_t *known_text = need(known), *copy = need(n);
    uint32_t word = 0;
    struct mixer *m = new_mixer();
    memcpy(known_text, before, known);
    memcpy(copy, text, n);
    m->out = &out;
    m->range = ~0ull;
    for (uint32_t i = 0; i < known; i++) mix_byte(m, PRIME, known_text, i, &word);
    for (uint32_t i = word = 0; i < n; i++) mix_byte(m, ENCODE, copy, i, &word);
    close_mixed(m);
    free(m);
    memset(copy, 0, n);
    mix_unpack_bytes(m = new_mixer(), out.p, known_text, known, copy, n);
    if (memcmp(copy, text, n)) die("a mixed text does not read back");
    free(m); free(known_text); free(copy);
    return out;
}
