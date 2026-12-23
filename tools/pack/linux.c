typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long usize;

extern const u32 payload_start[];
extern const u8 payload_end[];

#if defined(__x86_64__)
#define SYS_memfd_create 319
#define SYS_ftruncate 77
#define SYS_mmap 9
#define SYS_execveat 322
#define SYS_exit 60
static inline long sc1(long n, long a) {
    long r;
    __asm__ volatile("syscall" : "=a"(r) : "a"(n), "D"(a) : "rcx", "r11", "memory");
    return r;
}
static inline long sc2(long n, long a, long b) {
    long r;
    __asm__ volatile("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b) : "rcx", "r11", "memory");
    return r;
}
static inline long sc5(long n, long a, long b, long c, long d, long e) {
    register long r10 __asm__("r10") = d;
    register long r8 __asm__("r8") = e;
    long r;
    __asm__ volatile("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b), "d"(c), "r"(r10), "r"(r8)
                     : "rcx", "r11", "memory");
    return r;
}
static inline long sc6(long n, long a, long b, long c, long d, long e, long f) {
    register long r10 __asm__("r10") = d;
    register long r8 __asm__("r8") = e;
    register long r9 __asm__("r9") = f;
    long r;
    __asm__ volatile("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b), "d"(c), "r"(r10), "r"(r8), "r"(r9)
                     : "rcx", "r11", "memory");
    return r;
}
__asm__(
    ".text\n"
    ".globl _start\n"
    "_start:\n"
    "xor %ebp, %ebp\n"
    "pop %rdi\n"
    "mov %rsp, %rsi\n"
    "lea 8(%rsi,%rdi,8), %rdx\n"
    "and $-16, %rsp\n"
    "call start_c\n"
    "hlt\n"
);
#elif defined(__aarch64__)
#define SYS_memfd_create 279
#define SYS_ftruncate 46
#define SYS_mmap 222
#define SYS_execveat 281
#define SYS_exit 93
static inline long sc1(long n, long a) {
    register long x0 __asm__("x0") = a;
    register long x8 __asm__("x8") = n;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8) : "memory");
    return x0;
}
static inline long sc2(long n, long a, long b) {
    register long x0 __asm__("x0") = a;
    register long x1 __asm__("x1") = b;
    register long x8 __asm__("x8") = n;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x1), "r"(x8) : "memory");
    return x0;
}
static inline long sc5(long n, long a, long b, long c, long d, long e) {
    register long x0 __asm__("x0") = a;
    register long x1 __asm__("x1") = b;
    register long x2 __asm__("x2") = c;
    register long x3 __asm__("x3") = d;
    register long x4 __asm__("x4") = e;
    register long x8 __asm__("x8") = n;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x8) : "memory");
    return x0;
}
static inline long sc6(long n, long a, long b, long c, long d, long e, long f) {
    register long x0 __asm__("x0") = a;
    register long x1 __asm__("x1") = b;
    register long x2 __asm__("x2") = c;
    register long x3 __asm__("x3") = d;
    register long x4 __asm__("x4") = e;
    register long x5 __asm__("x5") = f;
    register long x8 __asm__("x8") = n;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5), "r"(x8) : "memory");
    return x0;
}
__asm__(
    ".text\n"
    ".globl _start\n"
    "_start:\n"
    "ldr x0, [sp]\n"
    "add x1, sp, #8\n"
    "add x2, x1, x0, lsl #3\n"
    "add x2, x2, #8\n"
    "bl start_c\n"
    "brk #0\n"
);
#else
#error unsupported arch
#endif

#if !defined(PACK_LC) || !defined(PACK_LP) || !defined(PACK_PB)
#if defined(__x86_64__)
#define PACK_LC 4
#define PACK_LP 0
#define PACK_PB 0
#else
#define PACK_LC 2
#define PACK_LP 2
#define PACK_PB 2
#endif
#endif
#define POS_STATES (1u << PACK_PB)
#define LP_STATES (1u << PACK_LP)
#define LIT_STATES (1u << (PACK_LC + PACK_LP))

struct len {
    u16 choice, choice2;
    u16 low[POS_STATES * 8];
    u16 mid[POS_STATES * 8];
    u16 high[256];
};

struct lz {
    u16 isMatch[12 * POS_STATES];
    u16 isRep[12];
    u16 isRepG0[12];
    u16 isRepG1[12];
    u16 isRepG2[12];
    u16 isRep0Long[12 * POS_STATES];
    u16 posSlot[4 * 64];
    u16 posDec[115];
    u16 align[16];
    struct len len, rlen;
    u16 lit[LIT_STATES * 0x300];
};

struct rc {
    const u8 *src, *end;
    u32 range, code;
};

static inline u32 nextbyte(struct rc *r) {
    return r->src < r->end ? *r->src++ : 0;
}

static inline void norm(struct rc *r) {
    if (r->range < (1u << 24)) {
        r->range <<= 8;
        r->code = (r->code << 8) | nextbyte(r);
    }
}

static inline int dbit(struct rc *r, u16 *p) {
    norm(r);
    u32 bound = (r->range >> 11) * *p;
    if (r->code < bound) {
        r->range = bound;
        *p += (2048 - *p) >> 5;
        return 0;
    }
    r->range -= bound;
    r->code -= bound;
    *p -= *p >> 5;
    return 1;
}

static u32 btree(struct rc *r, u16 *p, int bits) {
    u32 m = 1;
    for (int i = 0; i < bits; i++) m = (m << 1) | dbit(r, p + m);
    return m - (1u << bits);
}

static u32 rtree(struct rc *r, u16 *p, int bits) {
    u32 m = 1, v = 0;
    for (int i = 0; i < bits; i++) {
        int b = dbit(r, p + m);
        m = (m << 1) | b;
        v |= (u32)b << i;
    }
    return v;
}

static u32 direct(struct rc *r, int bits) {
    u32 v = 0;
    while (bits--) {
        norm(r);
        r->range >>= 1;
        v <<= 1;
        if (r->code >= r->range) {
            r->code -= r->range;
            v |= 1;
        }
    }
    return v;
}

static u32 declen(struct rc *r, struct len *l, u32 ps) {
    if (!dbit(r, &l->choice)) return btree(r, l->low + ps * 8, 3) + 2;
    if (!dbit(r, &l->choice2)) return btree(r, l->mid + ps * 8, 3) + 10;
    return btree(r, l->high, 8) + 18;
}

static u8 copy_match(u8 *out, u32 pos, u32 dist, u32 len, u32 size) {
    if (dist >= pos || len > size - pos) return 0;
    for (u32 i = 0; i < len; i++) out[pos + i] = out[pos + i - dist - 1];
    return 1;
}

static int decode(const u8 *in, const u8 *in_end, u8 *out, u32 outsize) {
    struct lz m;
    u16 *p = (u16 *)&m;
    for (usize i = 0; i < sizeof(m) / 2; i++) p[i] = 1024;
    struct rc r;
    r.src = in;
    r.end = in_end;
    r.range = 0xFFFFFFFFu;
    r.code = 0;
    for (int i = 0; i < 5; i++) r.code = (r.code << 8) | nextbyte(&r);
    u32 reps[4] = {0, 0, 0, 0};
    u32 state = 0, pos = 0;
    while (pos < outsize) {
        u32 ps = pos & (POS_STATES - 1);
        if (!dbit(&r, &m.isMatch[state * POS_STATES + ps])) {
            u32 prev = pos ? out[pos - 1] : 0;
            u32 ctx = ((prev >> (8 - PACK_LC)) << PACK_LP) | (pos & (LP_STATES - 1));
            u16 *lp = m.lit + ctx * 0x300;
            u32 sym = 1;
            if (state < 7) {
                do { sym = (sym << 1) | dbit(&r, lp + sym); } while (sym < 0x100);
            } else {
                if (reps[0] >= pos) return 0;
                u32 mb = out[pos - reps[0] - 1], offs = 0x100;
                do {
                    mb <<= 1;
                    u32 b = dbit(&r, lp + offs + (mb & offs) + sym);
                    sym = (sym << 1) | b;
                    if (b != ((mb >> 8) & 1)) offs = 0;
                } while (sym < 0x100);
            }
            out[pos++] = (u8)sym;
            state = state < 4 ? 0 : state - (state < 10 ? 3 : 6);
            continue;
        }
        if (!dbit(&r, &m.isRep[state])) {
            reps[3] = reps[2];
            reps[2] = reps[1];
            reps[1] = reps[0];
            u32 len = declen(&r, &m.len, ps);
            state = state < 7 ? 7 : 10;
            u32 lps = len - 2;
            if (lps > 3) lps = 3;
            u32 slot = btree(&r, m.posSlot + lps * 64, 6);
            u32 dist;
            if (slot < 4) {
                dist = slot;
            } else {
                int nd = (int)(slot >> 1) - 1;
                dist = (2 | (slot & 1)) << nd;
                if (slot < 14) {
                    dist += rtree(&r, m.posDec + dist - slot, nd);
                } else {
                    dist += direct(&r, nd - 4) << 4;
                    dist += rtree(&r, m.align, 4);
                }
            }
            reps[0] = dist;
            if (!copy_match(out, pos, dist, len, outsize)) return 0;
            pos += len;
        } else {
            u32 dist;
            if (!dbit(&r, &m.isRepG0[state])) {
                if (!dbit(&r, &m.isRep0Long[state * POS_STATES + ps])) {
                    state = state < 7 ? 9 : 11;
                    if (!copy_match(out, pos, reps[0], 1, outsize)) return 0;
                    pos++;
                    continue;
                }
                dist = reps[0];
            } else {
                if (!dbit(&r, &m.isRepG1[state])) {
                    dist = reps[1];
                } else {
                    if (!dbit(&r, &m.isRepG2[state])) {
                        dist = reps[2];
                    } else {
                        dist = reps[3];
                        reps[3] = reps[2];
                    }
                    reps[2] = reps[1];
                }
                reps[1] = reps[0];
                reps[0] = dist;
            }
            u32 len = declen(&r, &m.rlen, ps);
            state = state < 7 ? 8 : 11;
            if (!copy_match(out, pos, dist, len, outsize)) return 0;
            pos += len;
        }
    }
    return 1;
}

static inline u32 ld32le(const u8 *p) {
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) | ((u32)p[3] << 24);
}

static inline void st32le(u8 *p, u32 v) {
    p[0] = (u8)v;
    p[1] = (u8)(v >> 8);
    p[2] = (u8)(v >> 16);
    p[3] = (u8)(v >> 24);
}

#if defined(__x86_64__)
/* Bytes of the opcode before a 32-bit offset from the next instruction: call, jmp, jcc, and mov, lea and cmp on globals. */
static u32 rel_at(const u8 *p) {
    if ((p[0] & 0xFE) == 0xE8) return 1;
    if (p[0] == 0x0F && (p[1] & 0xF0) == 0x80) return 2;
    if ((p[0] & 0xF0) == 0x40 && (p[2] & 0xC7) == 5 &&
        (p[1] == 0x8D || p[1] == 0x8B || p[1] == 0x89 || p[1] == 0x3B)) return 3;
    return 0;
}

/* The packer stores offsets as big-endian targets, which repeat and so compress. `end` is the position the offset counts from.
   A value that only looks like a target was moved out of the way by the packer, along the chain that the loop walks back. */
static void bcj_x86(u8 *b, u32 n) {
    u32 limit = n + 0x10000;
    for (u32 i = 0; i + 7 < n;) {
        u32 k = rel_at(b + i);
        if (!k) {
            i++;
            continue;
        }
        u32 end = i + k + 4;
        u32 v = ld32le(b + i + k);
        if (__builtin_bswap32(v) < limit) {
            v = __builtin_bswap32(v) - end;
        } else {
            while (v + end < limit) v = __builtin_bswap32(v + end);
        }
        st32le(b + i + k, v);
        i = end;
    }
}
#else
static void bcj_arm64(u8 *b, u32 n) {
    for (usize i = 0; i + 4 <= n; i += 4) {
        u32 x = ld32le(b + i);
        if ((x & 0xFC000000u) == 0x94000000u) {
            u32 dest = (x & 0x03FFFFFFu) << 2;
            u32 rel = dest - (u32)i;
            x = 0x94000000u | ((rel >> 2) & 0x03FFFFFFu);
            st32le(b + i, x);
        } else if ((x & 0x9F000000u) == 0x90000000u) {
            u32 page = (((x >> 5) & 0x7FFFFu) << 2) | ((x >> 29) & 3u);
            u32 imm = (page - ((u32)i >> 12)) & 0x1FFFFFu;
            x = (x & 0x9F00001Fu) | (((imm >> 2) & 0x7FFFFu) << 5) | ((imm & 3u) << 29);
            st32le(b + i, x);
        }
    }
}
#endif

static __attribute__((noreturn, noinline)) void die(void) {
    sc1(SYS_exit, 127);
    __builtin_unreachable();
}

static const char name[] = "x";

__attribute__((noreturn, used)) void start_c(usize argc, char **argv, char **envp) {
    (void)argc;
    u32 size = payload_start[0];
    long fd = sc2(SYS_memfd_create, (long)name, 0x11);
    if (fd < 0) fd = sc2(SYS_memfd_create, (long)name, 1);
    if (fd < 0) die();
    if (sc2(SYS_ftruncate, fd, size) < 0) die();
    long mem = sc6(SYS_mmap, 0, size, 3, 1, fd, 0);
    if ((usize)mem > (usize)-4096) die();
    if (!decode((const u8 *)(payload_start + 1), payload_end, (u8 *)mem, size)) die();
#if defined(__x86_64__)
    bcj_x86((u8 *)mem, size);
#else
    bcj_arm64((u8 *)mem, size);
#endif
    sc5(SYS_execveat, fd, (long)(name + 1), (long)argv, (long)envp, 0x1000);
    die();
}
