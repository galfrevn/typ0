/* The start of the packed program on Linux: unpacks the program file into memory, on a few threads, and runs it from there. It has no C library
   and no data of its own that it could write to. pack.c has checked the layout, so little is checked here. */
#include "codec.h"
#include "linux.h"

/* A thread that nobody waits for comes with 0x50f00: CLONE_VM, FS, FILES, SIGHAND, THREAD and SYSVSEM. */

#if defined(__x86_64__)
#include "x86.h"
enum { THREADS = X86_64_THREADS }; /* two of them often share a core, so a fourth costs more than it saves */
enum { SYS_mmap = 9, SYS_execve = 59, SYS_exit = 60, SYS_ftruncate = 77, SYS_futex = 202, SYS_sched_getaffinity = 204, SYS_exit_group = 231, SYS_memfd_create = 319, SYS_execveat = 322 };
static long call(long n, long a, long b, long c, long d, long e, long f) {
    register long r10 __asm__("r10") = d, r8 __asm__("r8") = e, r9 __asm__("r9") = f;
    __asm__ volatile("syscall" : "+a"(n) : "D"(a), "S"(b), "d"(c), "r"(r10), "r"(r8), "r"(r9) : "rcx", "r11", "memory");
    return n;
}
__asm__(".text\n"
        ".globl _start\n"
        "_start:\n"
        "xor %ebp, %ebp\n"
        "pop %rdi\n"
        "mov %rsp, %rsi\n"
        "lea 8(%rsi,%rdi,8), %rdx\n"
        "and $-16, %rsp\n"
        "call start\n"
        "start_thread:\n" /* rdi: the end of its stack, where its argument is */
        "mov %rdi, %rsi\n"
        "mov $0x50f00, %edi\n"
        "xor %edx, %edx\n"
        "xor %r10d, %r10d\n"
        "xor %r8d, %r8d\n"
        "mov $56, %eax\n"
        "syscall\n"
        "test %eax, %eax\n"
        "jnz 1f\n"
        "xor %ebp, %ebp\n"
        "mov (%rsp), %rdi\n"
        "call help\n"
        "1: ret\n");
#elif defined(__aarch64__)
enum { THREADS = ARM64_THREADS };
enum { SYS_ftruncate = 46, SYS_exit = 93, SYS_exit_group = 94, SYS_futex = 98, SYS_sched_getaffinity = 123, SYS_mmap = 222, SYS_memfd_create = 279, SYS_execveat = 281 };
static long call(long n, long a, long b, long c, long d, long e, long f) {
    register long x8 __asm__("x8") = n, x0 __asm__("x0") = a, x1 __asm__("x1") = b, x2 __asm__("x2") = c, x3 __asm__("x3") = d, x4 __asm__("x4") = e, x5 __asm__("x5") = f;
    __asm__ volatile("svc #0" : "+r"(x0) : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5) : "memory");
    return x0;
}
__asm__(".text\n"
        ".globl _start\n"
        "_start:\n"
        "ldr x0, [sp]\n"
        "add x1, sp, #8\n"
        "add x2, x1, x0, lsl #3\n"
        "add x2, x2, #8\n"
        "bl start\n"
        "start_thread:\n" /* x0: the end of its stack, where its argument is */
        "mov x1, x0\n"
        "mov x0, #0x0f00\n"
        "movk x0, #5, lsl #16\n"
        "mov x2, #0\n"
        "mov x3, #0\n"
        "mov x4, #0\n"
        "mov x8, #220\n"
        "svc #0\n"
        "cbnz x0, 1f\n"
        "mov x29, #0\n"
        "ldr x0, [sp]\n"
        "bl help\n"
        "1: ret\n");
#else
#error unsupported processor
#endif

extern const struct linux_pack pack __asm__("payload");
long start_thread(void *stack_end);

struct worker {
#if defined(__x86_64__)
    uint32_t words[BLOCK_WORDS];
#endif
    uint8_t stack[65536 - 16];
    struct shared *shared; /* where the thread finds it */
    uint64_t unused;
};

struct shared {
    uint32_t taken, ready, done; /* jobs handed out; parts of the model that are ready; blocks that are */
    uint8_t *file;
#if defined(__x86_64__)
    struct x86_op ops[2048];
#endif
    struct unpack_model model;
    struct worker workers[THREADS] __attribute__((aligned(16)));
};

/* For x86-64 block 0 is a part of the model, too. */
#if defined(__x86_64__)
enum { FIRST = 1, PARTS_OF_MODEL = SECTIONS + 1 };
#else
enum { FIRST = 0, PARTS_OF_MODEL = SECTIONS };
#endif

static __attribute__((noreturn, noinline)) void leave(int code) {
    for (;;) call(SYS_exit, code, 0, 0, 0, 0, 0);
}
/* Takes the other threads with it. */
static __attribute__((noreturn, noinline)) void fail(void) {
    for (;;) call(SYS_exit_group, 127, 0, 0, 0, 0, 0);
}

enum { WAIT = 128, WAKE = 129 }; /* FUTEX_PRIVATE_FLAG */
static void count(uint32_t *counter, uint32_t wanted) {
    if (__atomic_add_fetch(counter, 1, __ATOMIC_ACQ_REL) == wanted) call(SYS_futex, (long)counter, WAKE, THREADS, 0, 0, 0);
}
static void wait_for(uint32_t *counter, uint32_t wanted) {
    for (uint32_t n; (n = __atomic_load_n(counter, __ATOMIC_ACQUIRE)) < wanted;) call(SYS_futex, (long)counter, WAIT, n, 0, 0, 0);
}

#if defined(__aarch64__)
/* In a program bl holds a distance in instructions and adrp one in pages. As targets they repeat, and so pack better. This makes them distances
   again. */
static void unfilter(uint8_t *image, uint32_t pc, uint32_t end) {
    for (; pc < end; pc += 4) {
        uint32_t w = load32(image + pc);
        if (w >> 26 == 0x25) {
            w = 0x94000000 | ((w - (pc >> 2)) & 0x03ffffff);
        } else if ((w & 0x9f000000) == 0x90000000) {
            uint32_t page = ((w >> 29 & 3) | (w >> 3 & 0x1ffffc)) - (pc >> 12);
            w = (w & 0x9f00001f) | (page & 3) << 29 | (page & 0x1ffffc) << 3;
        } else {
            continue;
        }
        __builtin_memcpy(image + pc, &w, 4);
    }
}
#endif

static void unpack(struct shared *s, uint32_t i, struct worker *w) {
    const uint8_t *payload = (const uint8_t *)&pack;
    const struct linux_block *b = &pack.blocks[i];
    const uint8_t *src = payload + b->src;
    size_t n = b[1].src - b->src;
    uint8_t *to = s->file + b->at;
    (void)w;
    if (!b->words) {
#if defined(__x86_64__)
        if (i < FIRST) to = (uint8_t *)s->ops;
#endif
        if (!unpack_bytes(src + 1, n - 1, to, b->raw)) fail();
        return;
    }
    wait_for(&s->ready, PARTS_OF_MODEL);
#if defined(__x86_64__)
    const struct x86_layout layout = {pack.code, pack.globals};
    if (!unpack_instructions(&s->model, src + 1, n - 1, (uint8_t *)w->words, b->words * 4)) fail();
    if (x86_assemble(s->ops, &layout, w->words, b->words, to, b->raw, b->at + pack.address) != to + b->raw) fail();
#else
    if (!unpack_instructions(&s->model, src + 1, n - 1, to, b->raw)) fail();
    unfilter(s->file, b->at, b->at + b->raw);
#endif
}

static void work(struct shared *s, struct worker *w) {
    const uint8_t *payload = (const uint8_t *)&pack;
    for (uint32_t i; (i = __atomic_fetch_add(&s->taken, 1, __ATOMIC_RELAXED)) < SECTIONS + pack.nblocks;) {
        if (i < SECTIONS) {
            uint32_t end = i + 1 < SECTIONS ? pack.sections[i + 1] : pack.blocks[0].src;
            if (!unpack_section(&s->model, payload + pack.sections[i], end - pack.sections[i])) fail();
        } else {
            unpack(s, i - SECTIONS, w);
        }
        if (i < PARTS_OF_MODEL) count(&s->ready, PARTS_OF_MODEL);
        else count(&s->done, pack.nblocks - FIRST);
    }
}

__attribute__((noreturn, used)) void help(struct shared *s) {
    /* Its worker is the one whose stack this is on. */
    uintptr_t at = (uintptr_t)__builtin_frame_address(0);
    work(s, &s->workers[(at - (uintptr_t)s->workers) / sizeof *s->workers]);
    leave(0);
}

__attribute__((noreturn, used)) void start(long argc, char **argv, char **envp) {
    static const char name[] = "x";
    uint64_t processors[16] = {0};
    (void)argc;
    struct shared *s = (void *)call(SYS_mmap, 0, sizeof *s, 3, 0x22, -1, 0); /* private, anonymous */
    if ((uintptr_t)s > (uintptr_t)-4096) fail();
    long fd = call(SYS_memfd_create, (long)name, 0x11, 0, 0, 0, 0); /* closes on exec, may run */
    if (fd < 0) fd = call(SYS_memfd_create, (long)name, 1, 0, 0, 0, 0);
    if (fd < 0 || call(SYS_ftruncate, fd, pack.size, 0, 0, 0, 0) < 0) fail();
    s->file = (void *)call(SYS_mmap, 0, pack.size, 3, 1, fd, 0); /* shared */
    if ((uintptr_t)s->file > (uintptr_t)-4096) fail();

    uint32_t threads = 0;
    call(SYS_sched_getaffinity, 0, sizeof processors, (long)processors, 0, 0, 0);
    for (int i = 0; i < 16; i++) for (uint64_t p = processors[i]; p; p &= p - 1) threads++;
    /* one that does not start is no harm: the others do its work */
    for (uint32_t i = 1; i < THREADS && i < threads; i++) {
        s->workers[i].shared = s;
        start_thread(&s->workers[i].shared);
    }
    work(s, &s->workers[0]);
    wait_for(&s->done, pack.nblocks - FIRST);
    long rc = call(SYS_execveat, fd, (long)(name + 1), (long)argv, (long)envp, 0x1000, 0);
#if defined(__x86_64__)
    // Some x86 emulators report ENOENT for an empty path, even with AT_EMPTY_PATH.
    if (rc == -2) {
        char path[] = "/proc/self/fd/0000000000";
        char *p = path + sizeof("/proc/self/fd/") - 1;
        long place = 1;
        while (fd / place >= 10) place *= 10;
        for (; place; place /= 10) *p++ = (char)('0' + fd / place % 10);
        *p = 0;
        call(SYS_execve, (long)path, (long)argv, (long)envp, 0, 0, 0);
    }
#else
    (void)rc;
#endif
    fail();
}
