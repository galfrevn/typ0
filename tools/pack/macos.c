/* The start of the packed program on macOS.
   The data is unpacked before the program runs, because it may pass any of it to the kernel, which fails on pages that are not there. Code is
   unpacked when it first runs: until then its pages have no access, and the handler of the fault unpacks the block that it hit. Two threads
   unpack what always runs in the meantime. The packer has checked the layout, so nothing is checked here. */
#include <dlfcn.h>
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/mman.h>
#include <sys/ucontext.h>
#include "codec.h"

#define PAGE 0x4000u
#define MAX_IMPORTS 256
#define MAX_BLOCKS 64
#define CALL(type, name) ((type)find(name))

/* All offsets are from the start of the image: first code, up to `code_end`, then constants, then from `writable` on the data. Block 0 is the
   data, block 1 the constants with the page that they share with the code, then comes the rest of the code, what runs first in the first ones.
   Every block starts on a page and ends where the next one starts in the file. */
enum { DATA, CONSTANTS, CODE };

struct block {
    uint32_t at, raw, src;
};

struct pack {
    uint32_t size, writable, code_end;
    uint32_t entry, inits, inits_size;
    uint32_t pointers, names, names_end;
    uint32_t nblocks;
    struct block blocks[];
};

extern const struct pack pack __asm("section$start$__TEXT$__payload");

typedef int (*protect_fn)(void *, size_t, int);
typedef int (*sigaction_fn)(int, const struct sigaction *, struct sigaction *);

enum { PACKED, BUSY, READY };

static uint8_t *image;
static protect_fn protect;
static sigaction_fn set_action;
static int (*send)(int);
static pid_t (*process)(void);
static pid_t owner;
static atomic_uchar state[MAX_BLOCKS];
static atomic_uint taken;
static uint32_t last;
/* What the program wants done on SIGSEGV and SIGBUS. It takes effect at the first fault that is not about packed code. */
static struct sigaction theirs[2];
static atomic_uchar given_back;

static void *find(const char *name) {
    void *symbol = dlsym(RTLD_NEXT, name);
    if (!symbol) __builtin_trap();
    return symbol;
}

/* The packer turns the targets of bl and adrp into absolute ones, which repeat and so compress. This undoes it. */
static void unfilter(uint32_t pc, uint32_t end) {
    for (; pc < end; pc += 4) {
        uint32_t *at = (uint32_t *)(image + pc), w = *at;
        if (w >> 26 == 0x25) {
            *at = 0x94000000u | ((w - (pc >> 2)) & 0x03ffffffu);
        } else if ((w & 0x9f000000u) == 0x90000000u) {
            uint32_t page = ((w >> 29) & 3) | ((w >> 3) & 0x1ffffcu);
            page -= pc >> 12;
            *at = (w & 0x9f00001fu) | (page & 3) << 29 | (page & 0x1ffffcu) << 3;
        }
    }
}

/* Makes a block ready, or waits until the thread that is at it has done so. Until then no other thread can run any of it. */
static void load(uint32_t i) {
    for (;;) {
        unsigned char seen = PACKED;
        if (atomic_compare_exchange_strong(&state[i], &seen, BUSY)) break;
        if (seen == READY) return;
        /* A fork copies the blocks that other threads were at, but not the threads: the child starts those over. */
        if (process() != owner) {
            owner = process();
            for (uint32_t k = 0; k < pack.nblocks; k++) {
                seen = BUSY;
                atomic_compare_exchange_strong(&state[k], &seen, PACKED);
            }
        }
        __asm__ volatile("yield");
    }
    const struct block *b = &pack.blocks[i];
    uint8_t *p = image + b->at;
    size_t size = (b->raw + PAGE - 1) & ~(PAGE - 1);
    protect(p, size, PROT_READ | PROT_WRITE);
    if (!unpack_block((const uint8_t *)&pack + b->src, b[1].src - b->src, p, b->raw)) __builtin_trap();
    if (i != DATA) {
        uint32_t end = i == CONSTANTS ? pack.code_end : b->at + b->raw;
        unfilter(b->at, end);
        for (uint32_t at = b->at; at < end; at += 64) __asm__ volatile("dc cvau, %0" :: "r"(image + at));
        __asm__ volatile("dsb ish");
        for (uint32_t at = b->at; at < end; at += 64) __asm__ volatile("ic ivau, %0" :: "r"(image + at));
        __asm__ volatile("dsb ish\nisb");
        protect(p, size, PROT_READ | PROT_EXEC);
    }
    atomic_store(&state[i], READY);
}

/* The queue of the blocks to unpack ahead: the constants, the first code, and then from the last one back, as that is the biggest. */
static void work(void) {
    uint32_t n;
    while ((n = atomic_fetch_add(&taken, 1)) < last) load(n < CODE ? n + 1 : last + CODE - n);
}

/* No signal may land on a helper: its handler could be in the very block that the helper is unpacking. */
static void *help(void *unused) {
    sigset_t all = ~0u;
    CALL(int (*)(int, const sigset_t *, sigset_t *), "pthread_sigmask")(SIG_SETMASK, &all, NULL);
    CALL(int (*)(pthread_t), "pthread_detach")(CALL(pthread_t (*)(void), "pthread_self")());
    work();
    return unused;
}

/* Runs with all signals blocked, for the same reason. */
static void on_fault(int sig, siginfo_t *info, void *context) {
    (void)info;
    int saved = errno;
    const _STRUCT_MCONTEXT64 *cpu = ((const ucontext_t *)context)->uc_mcontext;
    uint64_t at = cpu->__es.__far - (uint64_t)image;
    /* 0x20: an instruction could not be fetched. A stale report of an older fault has another pc. */
    if (cpu->__es.__esr >> 26 == 0x20 && cpu->__es.__far == cpu->__ss.__pc && at < pack.blocks[CONSTANTS].at) {
        uint32_t i = CODE;
        while (i + 1 < pack.nblocks && at >= pack.blocks[i + 1].at) i++;
        load(i);
    } else {
        /* A crash, or a signal that somebody sent, and nothing tells which: the kernel reports the address of an older fault with a sent one. Both
           are the program's own matter from now on. Its handler may be in any block, and gets the signal as soon as this one returns. */
        for (uint32_t i = CODE; i < pack.nblocks; i++) load(i);
        atomic_store(&given_back, 1);
        set_action(SIGSEGV, &theirs[0], NULL);
        set_action(SIGBUS, &theirs[1], NULL);
        send(sig);
    }
    errno = saved;
}

/* What the program calls as sigaction, so that it does not replace on_fault. */
static int hook_sigaction(int sig, const struct sigaction *new, struct sigaction *old) {
    if ((sig != SIGSEGV && sig != SIGBUS) || atomic_load(&given_back)) return set_action(sig, new, old);
    struct sigaction *t = &theirs[sig == SIGBUS];
    struct sigaction before = *t;
    if (new) *t = *new;
    if (old) *old = before;
    return 0;
}

/* Where the program asks for a thread variable. All threads share one set, in the data: the packer has put the addresses in the descriptors. */
extern char thread_variable[] __asm("_thread_variable");
__asm__(".text\n.p2align 2\n_thread_variable:\nldr x0, [x0, #16]\nret\n");

/* Fills in the pointers of the data. */
static void bind(void) {
    void *imports[MAX_IMPORTS];
    char *name = (char *)image + pack.names;
    for (uint32_t i = 0; name < (char *)image + pack.names_end; i++) {
        /* The packer writes 1 and 2 for the two that are ours. */
        imports[i] = *name == 1 ? (void *)thread_variable : *name == 2 ? (void *)hook_sigaction : find(name);
        /* The program expects zeros where the names are. */
        while (*name) *name++ = 0;
        name++;
    }
    /* Each holds what it points to, the distance to the next one, and in the top bit whether it is an import. */
    uint8_t *at = image + pack.pointers;
    for (uint32_t step = 1; step;) {
        uint64_t value = *(uint64_t *)at;
        step = value >> 32 & 0x7fffffff;
        *(void **)at = value >> 63 ? imports[(uint32_t)value] : image + (uint32_t)value;
        at += step;
    }
}

int main(int argc, char **argv, char **envp) {
    protect = CALL(protect_fn, "mprotect");
    set_action = CALL(sigaction_fn, "sigaction");
    send = CALL(int (*)(int), "raise");
    process = CALL(pid_t (*)(void), "getpid");
    owner = process();
    image = CALL(void *(*)(void *, size_t, int, int, int, off_t), "mmap")(NULL, pack.size, PROT_NONE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (image == MAP_FAILED) return 127;
    protect(image + pack.writable, pack.size - pack.writable, PROT_READ | PROT_WRITE);

    /* Options answer and leave, the screen needs the second block of code too, and a prompt nearly everything. */
    last = argc < 2 ? CODE + 1 : argv[1][0] == '-' ? CODE : pack.nblocks - 1;
    if (last >= pack.nblocks) last = pack.nblocks - 1;
    for (int i = 0; i < 2; i++) {
        pthread_t thread;
        CALL(int (*)(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *), "pthread_create")(&thread, NULL, help, NULL);
    }
    load(DATA);
    bind();
    work();
    load(CONSTANTS);

    struct sigaction ours = {.sa_mask = ~0u, .sa_flags = SA_SIGINFO};
    ours.sa_sigaction = on_fault;
    set_action(SIGSEGV, &ours, NULL);
    set_action(SIGBUS, &ours, NULL);
    for (uint32_t i = 0; i < pack.inits_size; i += 4) ((void (*)(void))(image + *(uint32_t *)(image + pack.inits + i)))();
    return ((int (*)(int, char **, char **))(image + pack.entry))(argc, argv, envp);
}
