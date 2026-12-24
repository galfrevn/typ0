/* Turns x86-64 code into the words of x86.h. A walk from the first byte reads what the compiler wrote; where it loses its way nothing breaks, as
   every word is checked against the bytes that it stands for. */
#include "x86.h"

typedef struct {
    int size;                                /* of all of it */
    uint8_t prefix, map, opcode, modrm, sib;
    int prefixes, rex, has_modrm, has_sib;   /* rex: its low 4 bits, of a VEX prefix too */
    int vex, third, wide, long_vector;       /* what VEX adds */
    int empty_rex, distance_size, immediate_size, is_distance;
    int32_t distance;
    int64_t immediate;
} instruction;

static int has_group(const instruction *x) {
    uint8_t o = x->opcode;
    if (x->vex) return 0;
    if (x->map == 0) return (o >= 0x80 && o <= 0x83) || o == 0x8f || o == 0xc0 || o == 0xc1 || o == 0xc6 || o == 0xc7 || (o >= 0xd0 && o <= 0xd3) || o == 0xf6 || o == 0xf7 || o >= 0xfe;
    return x->map == 1 && (o == 0x18 || o == 0x1f || (o >= 0x71 && o <= 0x73) || (o >= 0x90 && o <= 0x9f) || o == 0xae || o == 0xba || o == 0xc7);
}

/* The size of the immediate; -1 if the opcode is unknown. */
static int read_opcode(instruction *x) {
    uint8_t o = x->opcode;
    int full = x->prefix == 0x66 ? 2 : 4;
    x->has_modrm = 1;
    if (x->map >= 2) return x->map == 3;
    if (x->map == 1) {
        if ((o & 0xf0) == 0x80) { x->has_modrm = 0; x->is_distance = 1; return 4; }
        if (o == 0x05 || o == 0x0b || o == 0x31 || o == 0x77 || o == 0xa2 || (o & 0xf8) == 0xc8) { x->has_modrm = 0; return 0; }
        return (o >= 0x70 && o <= 0x73) || o == 0xa4 || o == 0xac || o == 0xba || o == 0xc2 || (o >= 0xc4 && o <= 0xc6);
    }
    if (o < 0x40 && (o & 7) < 4) return 0;
    if (o == 0x63 || (o >= 0x84 && o <= 0x8f) || (o >= 0xd0 && o <= 0xd3) || (o >= 0xd8 && o <= 0xdf) || o >= 0xfe) return 0;
    if (o == 0xf6 || o == 0xf7) return (x->modrm >> 3 & 7) > 1 ? 0 : o == 0xf6 ? 1 : full;
    if (o == 0x69 || o == 0x81 || o == 0xc7) return full;
    if (o == 0x6b || o == 0x80 || o == 0x83 || o == 0xc0 || o == 0xc1 || o == 0xc6) return 1;
    x->has_modrm = 0;
    if (o < 0x40 && (o & 7) == 4) return 1;
    if ((o < 0x40 && (o & 7) == 5) || o == 0x68 || o == 0xa9) return full;
    if (o >= 0x40 && o < 0x60) return 0;
    if (o == 0xe8 || o == 0xe9) { x->is_distance = 1; return 4; }
    if ((o >= 0x70 && o < 0x80) || o == 0xeb) { x->is_distance = 1; return 1; }
    if (o == 0x6a || o == 0xa8 || o == 0xcd || (o >= 0xb0 && o < 0xb8)) return 1;
    if (o >= 0xb8 && o < 0xc0) return x->wide ? 8 : full;
    if (o == 0xc2) return 2;
    if ((o >= 0x90 && o <= 0x99) || (o >= 0xa4 && o <= 0xaf) || o == 0xc3 || o == 0xc9 || o == 0xcc || (o >= 0xf8 && o <= 0xfd)) return 0;
    return -1;
}

static int64_t read_value(const uint8_t *p, int size) {
    int64_t v = 0;
    memcpy(&v, p, (size_t)size);
    return size && size < 8 ? v << (64 - size * 8) >> (64 - size * 8) : v;
}

/* 1 if the bytes are an instruction that this knows. At least 16 of them can be read. */
static int read_instruction(const uint8_t *start, int left, instruction *x) {
    const uint8_t *p = start;
    memset(x, 0, sizeof *x);
    for (; *p == 0x66 || *p == 0xf2 || *p == 0xf3 || *p == 0xf0 || *p == 0x64; p++) if (x->prefixes++) return 0; else x->prefix = *p;
    if (*p == 0xc4 || *p == 0xc5) {
        static const uint8_t prefixes[] = {0, 0x66, 0xf3, 0xf2};
        if (x->prefix) return 0;
        x->vex = 1;
        x->map = 1;
        x->rex = ~p[1] >> 5 & 4;
        if (*p++ == 0xc4) x->rex = ~*p >> 5 & 7, x->map = *p++ & 31, x->wide = *p >> 7;
        if (x->map < 1 || x->map > 3) return 0;
        x->third = ~*p >> 3 & 15;
        x->long_vector = *p >> 2 & 1;
        x->prefix = prefixes[*p++ & 3];
    } else {
        if ((*p & 0xf0) == 0x40) x->rex = *p & 7, x->wide = *p >> 3 & 1, x->empty_rex = *p == 0x40, p++;
        if (*p == 0x0f) x->map = 1, p++;
        if (x->map && (*p == 0x38 || *p == 0x3a)) x->map = *p++ == 0x38 ? 2 : 3;
    }
    x->opcode = *p++;
    x->modrm = *p;
    x->immediate_size = read_opcode(x);
    if (x->immediate_size < 0) return 0;
    if (x->has_modrm) {
        int mod = *p >> 6, base = *p++ & 7;
        if (mod < 3 && base == 4) x->has_sib = 1, x->sib = *p++, base = x->sib & 7;
        x->distance_size = mod == 1 ? 1 : mod == 2 || (mod == 0 && base == 5) ? 4 : 0;
    }
    x->distance = (int32_t)read_value(p, x->distance_size);
    p += x->distance_size;
    x->immediate = read_value(p, x->immediate_size);
    p += x->immediate_size;
    x->size = (int)(p - start);
    return x->size <= left;
}

typedef struct {
    struct x86_op op[2048];
    int uses[2048], n, closed; /* closed: takes no more operations */
    struct x86_layout layout;
} x86_table;

enum { NO_OP = 0xffffffff };

static uint32_t op_word(x86_table *t, const struct x86_op *op, uint32_t v) {
    int i = 0;
    while (i < t->n && memcmp(&t->op[i], op, sizeof *op)) i++;
    if (i == t->n && t->closed) return NO_OP;
    if (i == 2048) die("too many operations");
    if (i == t->n) t->op[t->n++] = *op;
    return (uint32_t)i << 21 | (v & 0x1fffff);
}

static void fill_op(struct x86_op *op) {
    static const uint8_t place[X86_WIDER] = {0, 0, 5, 0, 0, 10, 10, 10, 16, 0}, width[X86_WIDER] = {21, 21, 16, 21, 21, 11, 11, 11, 5, 21};
    uint8_t bytes[4] = {0x0f, op->map == 2 ? 0x38 : 0x3a};
    int n = op->map > 1 ? 2 : op->map;
    bytes[n++] = op->opcode;
    memcpy(&op->tail, bytes, (size_t)n);
    op->tail_bits = (uint8_t)(n * 8);
    op->prefix_bits = op->prefix ? 8 : 0;
    op->up = (uint8_t)(32 - place[op->kind] - width[op->kind]);
    op->down = (uint8_t)(32 - width[op->kind]);
}

static uint32_t special_word(x86_table *t, uint8_t kind, uint32_t v) { return op_word(t, &(struct x86_op){.kind = kind}, v); }
static int fits(int64_t v, int bits) { return v >= -(1ll << (bits - 1)) && v < 1ll << (bits - 1); }

static int put_bytes(x86_table *t, const uint8_t *p, int size, uint32_t *w) {
    int n = 0;
    for (; size > 1; size -= 2, p += 2) w[n++] = special_word(t, X86_TWO_BYTES, (p[0] & 31u) | (p[0] >> 5u) << 16 | (p[1] & 63u) << 10 | (p[1] >> 6u) << 19);
    if (size) w[n++] = special_word(t, X86_BYTE, (*p & 31u) | (*p >> 5u) << 16);
    return n;
}

/* The words of an instruction, the operation's own one at *own; 0 if it does not fit them. */
static int put_instruction(x86_table *t, const instruction *x, uint32_t pc, uint32_t *w, int *own) {
    struct x86_op op = {.opcode = x->opcode, .immediate = (uint8_t)x->immediate_size, .prefix = x->prefix, .map = x->map, .wide = (uint8_t)x->wide};
    uint32_t reg = (x->modrm >> 3 & 7u) | (x->rex & 4u) << 1, base = (x->modrm & 7u) | (x->rex & 1u) << 3, v = 0;
    int64_t value = x->immediate;
    int n = 0, bits = 0, place = 0, mod = x->modrm >> 6, separate = 0;
    op.form = x->vex ? (uint8_t)(X86_VEX + x->long_vector) : x->empty_rex ? X86_REX : 0;
    if (!x->has_modrm) {
        int low = !x->map && ((x->opcode >= 0x50 && x->opcode < 0x60) || (x->opcode >= 0xb0 && x->opcode < 0xc0));
        op.kind = low ? X86_LOW : X86_PLAIN;
        if (low) op.opcode &= 0xf8, v = (x->opcode & 7u) | (x->rex & 1u) << 3;
        if (x->immediate_size) op.kind = low ? X86_LOW_VALUE : X86_VALUE, bits = low ? 16 : 21, place = low ? 5 : 0;
        if (x->immediate_size == 8) op.immediate = 2, value = (int16_t)value; /* the rest follows as bytes */
        if (x->is_distance && x->opcode == 0xe8) op.kind = X86_CALL, value += pc + (uint32_t)x->size;
    } else {
        if (has_group(x)) op.group = (uint8_t)(8 | (reg & 7)), reg = 0;
        v = reg;
        if (mod == 3) {
            op.kind = X86_REGISTERS;
            v |= base << 5;
            if (x->vex) {
                v |= (uint32_t)x->third << 10;
                if (fits(value, 7)) v |= ((uint32_t)value & 0x7f) << 14; else separate = 1;
            } else if (x->immediate_size) bits = 11, place = 10;
        } else if (mod == 0 && (x->modrm & 7) == 5) {
            uint32_t address = pc + (uint32_t)x->size + (uint32_t)x->distance;
            op.kind = X86_GLOBAL;
            if (address >= t->layout.code) address -= t->layout.size;
            if (address >> 17) return 0;
            v |= (address & 0xffff) << 5 | address >> 16 << 4;
            separate = x->immediate_size > 0;
        } else {
            uint32_t index = (x->sib >> 3 & 7u) | (x->rex & 2u) << 2;
            op.kind = X86_MEMORY;
            bits = 11;
            place = 10;
            value = x->distance;
            if (x->has_sib) base = (x->sib & 7u) | (x->rex & 1u) << 3;
            if (x->has_sib && index != 4) op.kind = X86_INDEXED, bits = 5, place = 16, v |= index << 10 | (x->sib >> 6u) << 14;
            else if (!fits(value, 11) && value % 8 == 0 && fits(value / 8, 11)) op.kind = X86_MEMORY_8, value /= 8;
            v |= base << 5;
            if (x->immediate_size && op.group && fits(x->immediate, 5)) v |= (uint32_t)x->immediate & 31; else separate = x->immediate_size > 0;
        }
        separate |= x->vex && mod != 3 && x->third;
        if (separate && x->vex) w[n++] = special_word(t, X86_IMMEDIATE, (uint32_t)x->third << 8 | ((uint32_t)x->immediate & 255));
        else if (separate && !fits(x->immediate, 21)) return 0;
        else if (separate) w[n++] = special_word(t, X86_IMMEDIATE, (uint32_t)x->immediate);
    }
    if (bits) {
        if (!fits(value, bits < 11 ? bits + 21 : 32)) return 0;
        if (!fits(value, bits)) w[n++] = special_word(t, X86_WIDER, (uint32_t)((uint64_t)value >> bits) & (bits == 21 ? 0x7ff : 0x1fffff));
        v |= ((uint32_t)value & ((1u << bits) - 1)) << place;
    }
    *own = n;
    fill_op(&op);
    w[n] = op_word(t, &op, v);
    if (w[n++] == NO_OP) return 0;
    if (x->immediate_size == 8) {
        uint8_t rest[8];
        memcpy(rest, &x->immediate, 8);
        n += put_bytes(t, rest + 2, 6, w + n);
    }
    return n;
}

/* Drops the operations that are too rare for a place in the table. */
static int keep_common(x86_table *t) {
    int n = 0;
    for (int i = 0; i < t->n; i++) if (t->uses[i] >= 8 || t->op[i].kind >= X86_WIDER) t->uses[n] = t->uses[i], t->op[n++] = t->op[i];
    t->closed = 1;
    return n;
}

/* Turns `size` bytes of code, which run at address pc, into words. While counting it lists the operations, and after
   that it spells out as bytes those that are not in the table. `starts` gets the offset of the instruction that each word belongs to. */
static int put_words(x86_table *t, const uint8_t *code, int size, uint32_t pc, uint32_t *words, int *starts) {
    int n = 0;
    for (int at = 0, step; at < size; at += step) {
        uint8_t in[32] = {0}, back[64];
        uint32_t w[16];
        instruction x;
        int own = 0, k = 0;
        memcpy(in, code + at, size - at < 16 ? (size_t)(size - at) : 16);
        step = read_instruction(in, size - at, &x) ? x.size : 1;
        if (x.size == step) k = put_instruction(t, &x, pc + (uint32_t)at, w, &own);
        if (k && (x86_assemble(t->op, &t->layout, w, (uint32_t)k, back, sizeof back, pc + (uint32_t)at) != back + step || memcmp(back, in, (size_t)step))) k = 0;
        if (k && !t->closed) t->uses[w[own] >> 21]++;
        if (!k) k = put_bytes(t, in, step, w);
        for (int i = 0; i < k; i++) starts[n] = at, words[n++] = w[i];
    }
    return n;
}
