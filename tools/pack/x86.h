/* x86-64 instructions as words of 32 bits, so that the decoder for ARM64 instructions fits them: 11 bits for the operation, which says all that
   the operands do not, and 21 bits for those. x86_words.h makes them, and falls back to plain bytes for what is rare. */
#include <stdint.h>

enum {
    X86_PLAIN,     /* no operands */
    X86_LOW,       /* a register in the opcode */
    X86_LOW_VALUE, /* the same and a value of 16 bits */
    X86_VALUE,     /* a value of 21 bits, a distance too */
    X86_CALL,      /* a distance, given as its target */
    X86_REGISTERS, /* two registers, and a value of 11 bits or, with VEX, a third register and a value of 7 */
    X86_MEMORY,    /* a register, and memory at another one plus 11 bits */
    X86_MEMORY_8,  /* the same in steps of 8 bytes */
    X86_INDEXED,   /* a register, and memory at two others plus 5 bits */
    X86_GLOBAL,    /* a register, and memory at an address of 17 bits */
    X86_WIDER,     /* 21 bits more for the value of the next word */
    X86_IMMEDIATE, /* the immediate of the next word, if its value is a part of an address */
    X86_BYTE,
    X86_TWO_BYTES,
};

struct x86_op {
    uint8_t opcode, kind, immediate; /* immediate: its size in bytes */
    uint8_t prefix, map, group;      /* group: 8 plus what the opcode keeps where others have a register, or 0 */
    uint8_t wide, form;              /* form: 0, an empty REX, VEX, or VEX with 256 bits */
    /* the same again for the short way to assemble it */
    uint32_t tail;                   /* the bytes between REX and operands */
    uint8_t tail_bits, prefix_bits;
    uint8_t up, down;                /* the shifts that get the value out of the word */
};
enum { X86_REX = 1, X86_VEX = 2, X86_VEX_256 = 3 };

/* Addresses of globals leave out the code: those from `code` on have `size` added. */
struct x86_layout { uint32_t code, size; };

static inline int32_t x86_signed(uint32_t v, uint32_t bits) { return (int32_t)(v << (32 - bits)) >> (32 - bits); }

/* Writes the instructions of n words for the address pc, `size` bytes, and returns their end. Not a byte more, as the next block may be there
   already. */
static uint8_t *x86_assemble(const struct x86_op *ops, const struct x86_layout *layout, const uint32_t *w, uint32_t n, uint8_t *out, uint32_t size,
                             uint32_t pc) {
    uint8_t *o = out;
    uint32_t wider = 0, immediate = 0, has_wider = 0, has_immediate = 0;
    for (const uint32_t *end = w + n; w < end; w++) {
        const struct x86_op *op = &ops[*w >> 21];
        uint32_t v = *w & 0x1fffff, kind = op->kind;
        /* The short way, for nearly all of them: puts the bytes together in a register, with few branches to guess wrong. */
        if (kind <= X86_MEMORY_8 && op->form < X86_VEX && !(has_wider | has_immediate) && out + size - o >= 16) {
            uint32_t reg = v & 15, base = v >> 5 & 15, rex = op->wide << 3, bits = op->prefix_bits, tail = op->tail, tail_bits = op->tail_bits;
            int32_t value = (int32_t)(v << op->up) >> op->down;
            uint32_t distance_size = 0;
            uint64_t code = op->prefix;
            if (kind >= X86_REGISTERS) {
                reg = op->group ? op->group & 7 : reg;
                uint32_t operands = (reg & 7) << 3 | (base & 7);
                rex |= (reg >> 3) << 2 | base >> 3;
                if (kind == X86_REGISTERS) {
                    operands |= 0xc0;
                } else {
                    value *= kind == X86_MEMORY_8 ? 8 : 1;
                    distance_size = value == (int8_t)value ? (value || (base & 7) == 5) : 4;
                    operands |= distance_size == 4 ? 0x80 : distance_size << 6;
                }
                tail |= operands << tail_bits;
                tail_bits += 8;
            } else {
                uint32_t low = kind == X86_LOW || kind == X86_LOW_VALUE;
                rex |= low ? reg >> 3 : 0;
                tail |= (low ? reg & 7 : 0) << (tail_bits - 8);
            }
            code |= (uint64_t)(0x40 | rex) << bits;
            uint32_t with_rex = bits + 8;
            int has_rex = rex | op->form;
            code = has_rex ? code : op->prefix;
            bits = has_rex ? with_rex : bits;
            code |= (uint64_t)tail << bits;
            bits += tail_bits;
            __builtin_memcpy(o, &code, 8);
            o += bits / 8;
            if (kind >= X86_MEMORY) {
                *o = 0x24;
                o += (base & 7) == 4;
                __builtin_memcpy(o, &value, 4);
                o += distance_size;
                value = x86_signed(v & (op->group ? 31 : 0), 5);
            } else if (kind == X86_CALL) {
                value -= (int32_t)(pc + (uint32_t)(o - out) + 4);
            }
            __builtin_memcpy(o, &value, 4);
            o += op->immediate;
            continue;
        }
        if (kind >= X86_WIDER) {
            if (kind == X86_WIDER) wider = v, has_wider = 1;
            else if (kind == X86_IMMEDIATE) immediate = v, has_immediate = 1;
            else {
                *o++ = (uint8_t)((v & 31) | (v >> 16 & 7) << 5);
                if (kind == X86_TWO_BYTES) *o++ = (uint8_t)((v >> 10 & 63) | v >> 19 << 6);
            }
            continue;
        }
        uint32_t reg = v & 15, base = v >> 5 & 15, index = 0, scale = 0, third = 0, low = kind == X86_LOW || kind == X86_LOW_VALUE;
        uint32_t bits = 32 - op->down, raw = v << op->up >> op->down;
        int32_t value = has_wider ? x86_signed(wider << bits | raw, bits < 11 ? bits + 21 : 32) : x86_signed(raw, bits), last = value, distance = value;
        uint32_t modrm = 0, distance_size = 0, rex = op->wide << 3;
        if (kind >= X86_REGISTERS) {
            if (op->group) reg = op->group & 7;
            if (kind == X86_REGISTERS) {
                modrm = 0xc0;
                if (op->form >= X86_VEX) third = v >> 10 & 15, last = has_immediate ? (int32_t)immediate : x86_signed(v >> 14, 7);
            } else {
                last = has_immediate ? x86_signed(immediate, 21) : op->group ? x86_signed(v, 5) : 0;
                if (op->form >= X86_VEX) third = has_immediate ? immediate >> 8 & 15 : 0;
                if (kind == X86_MEMORY_8) distance *= 8;
                if (kind == X86_INDEXED) index = v >> 10 & 15, scale = v >> 14 & 3;
                if (kind == X86_GLOBAL) base = 5, distance_size = 4;
                else if (distance || (base & 7) == 5) distance_size = distance == (int8_t)distance ? 1 : 4, modrm = distance_size == 1 ? 0x40 : 0x80;
            }
            modrm |= (reg & 7) << 3 | (kind == X86_INDEXED ? 4 : base & 7);
            rex |= (reg >> 3) << 2 | (index >> 3) << 1 | base >> 3;
        } else if (low) {
            rex |= reg >> 3;
        }
        has_wider = has_immediate = 0;

        if (op->form >= X86_VEX) {
            uint32_t prefix = op->prefix == 0x66 ? 1 : op->prefix == 0xf3 ? 2 : op->prefix == 0xf2 ? 3 : 0, tail = (~third & 15) << 3 | (op->form - X86_VEX) << 2 | prefix;
            if ((rex & 11) || op->map != 1) {
                *o++ = 0xc4;
                *o++ = (uint8_t)((~rex & 7) << 5 | op->map);
                *o++ = (uint8_t)((rex >> 3) << 7 | tail);
            } else {
                *o++ = 0xc5;
                *o++ = (uint8_t)((~rex & 4) << 5 | tail);
            }
        } else {
            if (op->prefix) *o++ = op->prefix;
            if (rex || op->form == X86_REX) *o++ = (uint8_t)(0x40 | rex);
            if (op->map) *o++ = 0x0f;
            if (op->map > 1) *o++ = op->map == 2 ? 0x38 : 0x3a;
        }
        *o++ = (uint8_t)(op->opcode | (low ? reg & 7 : 0));
        if (kind >= X86_REGISTERS) {
            *o++ = (uint8_t)modrm;
            if (kind == X86_INDEXED) *o++ = (uint8_t)(scale << 6 | (index & 7) << 3 | (base & 7));
            else if (kind != X86_REGISTERS && kind != X86_GLOBAL && (base & 7) == 4) *o++ = 0x24;
        }
        if (kind == X86_GLOBAL) {
            uint32_t address = (v >> 5) | (v >> 4 & 1) << 16;
            if (address >= layout->code) address += layout->size;
            distance = (int32_t)(address - (pc + (uint32_t)(o - out) + 4 + op->immediate));
        }
        if (distance_size == 1) *o = (uint8_t)distance;
        if (distance_size == 4) __builtin_memcpy(o, &distance, 4);
        o += distance_size;
        if (kind == X86_CALL) last -= (int32_t)(pc + (uint32_t)(o - out) + 4);
        if (op->immediate == 1) *o = (uint8_t)last;
        if (op->immediate == 2) __builtin_memcpy(o, &last, 2);
        if (op->immediate == 4) __builtin_memcpy(o, &last, 4);
        o += op->immediate;
    }
    return o;
}
