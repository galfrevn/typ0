/* The start of the packed program on macOS.
   The data is unpacked before the program runs, because it may pass any of it to the kernel, which fails on pages that are not there. Code is
   unpacked when it first runs: until then its pages have no access, and the handler of the fault unpacks the block that it hit. So are the constants
   that only such code uses: they are there before it runs. Two threads unpack what always runs in the meantime. pack.c has checked the layout, so
   nothing is checked here. */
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
#include "macos.h"
#include "mix.h" /* only for what mix_unpack takes */

#define PAGE 0x4000u
#define MAX_IMPORTS 256
#define HELPERS 2
#define CALL(type, name) ((type)find(name))
#ifdef RECORD
#define RECORD_ROOM 0x10000u
#else
#define RECORD_ROOM 0
#endif

extern const struct pack pack __asm("section$start$__TEXT$__payload");

typedef int (*protect_fn)(void *, size_t, int);
typedef int (*sigaction_fn)(int, const struct sigaction *, struct sigaction *);

enum { PACKED, BUSY, READY };

static uint8_t *image;
static struct unpack_model model;
static atomic_uint unpacked_sections;
static protect_fn protect;
static sigaction_fn set_action;
static int (*send)(int);
static pid_t (*process)(void);
static pid_t owner;
static atomic_uchar state[MAX_BLOCKS];
static atomic_uint taken;
/* A helper sleeps on `wanted` until the first fault, which comes with the first key, and then unpacks what a prompt needs. */
static atomic_uint wanted;
static int (*_Atomic wake)(uint32_t, void *, uint64_t);
/* What the program wants done on SIGBUS, the signal for a page without access. It takes effect at the first one that is not about packed code. */
static struct sigaction theirs;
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

/* Unpacks a section of the model, which code needs. */
static void load_section(uint32_t i) {
    const uint8_t *src = (const uint8_t *)&pack + pack.sections[i];
    uint32_t end = i + 1 < SECTIONS ? pack.sections[i + 1] : pack.classes;
    if (!unpack_section(&model, src, end - pack.sections[i])) __builtin_trap();
    atomic_fetch_add(&unpacked_sections, 1);
}

static void *(*map)(void *, size_t, int, int, int, off_t);
static int (*unmap)(void *, size_t);
static void load(uint32_t i);

INLINE const uint8_t *source(uint32_t i) { return (const uint8_t *)&pack + pack.blocks[i].src; }
INLINE int is_code(uint32_t i) { return pack.blocks[i].at < pack.constants; }

/* The mixer is a part of the program that unpacks fast. It needs a few MB, only while it runs. */
static void unpack_mixed(uint32_t i) {
    const struct packed_block *b = &pack.blocks[i], *first = &pack.blocks[CONSTANTS + 1];
    struct mix_work work = {.src = source(i), .n = b->raw / 4};
    uint32_t known = 0;
    for (uint32_t k = CODE; k < pack.mixed; k++) known += pack.blocks[k].raw / 4, load(k);
    size_t size = sizeof(struct mixer) + sizeof(struct mix_list) + (known + work.n + 4) * 5;
    struct mixer *m = map(NULL, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (m == MAP_FAILED) __builtin_trap();
    work.memory = m;
    if (is_code(i)) {
        struct mix_list *list = (struct mix_list *)(m + 1);
        uint32_t *w = work.words = (uint32_t *)(list + 1) + 4;
        work.classes = list->bytes;
        work.classes_end = list->bytes + pack.classes_size;
        work.class_of = (uint8_t *)(w + known + work.n) + 4;
        work.known = known;
        /* It learns from the code before, as that was before `unfilter`. */
        for (uint32_t k = CODE; k < pack.mixed; w += pack.blocks[k++].raw / 4)
            if (!unpack_block(source(k), pack.blocks[k + 1].src - pack.blocks[k].src, (uint8_t *)w, pack.blocks[k].raw)) __builtin_trap();
        if (!unpack_block((const uint8_t *)&pack + pack.classes, pack.blocks[0].src - pack.classes, list->bytes, pack.classes_size)) __builtin_trap();
    } else {
        work.text = image + pack.constants;
        work.known = first->at + first->raw - pack.constants;
        work.from = b->at - pack.constants;
        work.to = work.from + b->raw;
    }
    ((void (*)(const struct mix_work *))(image + pack.mixer))(&work);
    if (is_code(i)) for (uint32_t k = 0; k < work.n; k++) ((uint32_t *)(image + b->at))[k] = work.words[known + k];
    unmap(m, size);
}

/* Makes a block ready that nobody has started. Until then no other thread can run any of it. */
static void unpack(uint32_t i) {
    unsigned char packed = PACKED;
    if (!atomic_compare_exchange_strong(&state[i], &packed, BUSY)) return;
    const struct packed_block *b = &pack.blocks[i];
    uint8_t *p = image + b->at;
    uint32_t end = b->at + b->raw;
    if (i >= CODE) protect(p, b->raw, PROT_READ | PROT_WRITE);
    while (is_code(i) && atomic_load(&unpacked_sections) < SECTIONS) __asm__ volatile("yield");
    if (i >= pack.mixed) unpack_mixed(i);
    else if (!unpack_block(source(i), b[1].src - b->src, p, b->raw)) __builtin_trap();
    if (is_code(i)) {
        unfilter(b->at, end);
        for (uint32_t at = b->at; at < end; at += 64) __asm__ volatile("dc cvau, %0" :: "r"(image + at));
        __asm__ volatile("dsb ish");
        for (uint32_t at = b->at; at < end; at += 64) __asm__ volatile("ic ivau, %0" :: "r"(image + at));
        __asm__ volatile("dsb ish\nisb");
        /* The constants that it uses, as it may give them to the kernel without looking at them. */
        for (uint32_t k = pack.mixed; k < i; k++) if (!is_code(k)) load(k);
    }
    if (i >= CODE) protect(p, b->raw, is_code(i) ? PROT_READ | PROT_EXEC : PROT_READ);
    atomic_store(&state[i], READY);
}

/* Makes a block ready, or waits until the thread that is at it has done so. */
static void load(uint32_t i) {
    for (unpack(i); atomic_load(&state[i]) != READY; unpack(i)) {
        /* A fork copies the blocks that other threads were at, but not the threads: the child starts those over. */
        if (process() != owner) {
            owner = process();
            for (uint32_t k = 0; k < pack.nblocks; k++) {
                unsigned char busy = BUSY;
                atomic_compare_exchange_strong(&state[k], &busy, PACKED);
            }
        }
        __asm__ volatile("yield");
    }
}

/* Works on the queue of what to unpack ahead, which is the model and then the blocks from the constants on, up to the end of a group. */
static void work(uint32_t group) {
    uint32_t n = atomic_load(&taken);
    while (n < SECTIONS + pack.ahead[group] - CONSTANTS) {
        if (!atomic_compare_exchange_weak(&taken, &n, n + 1)) continue;
        if (n < SECTIONS) load_section(n);
        else unpack(n - SECTIONS + CONSTANTS);
        n = atomic_load(&taken);
    }
}

/* No signal may land on a helper: its handler could be in the very block that the helper is unpacking. */
static void *help(void *group) {
    sigset_t all = ~0u;
    CALL(int (*)(int, const sigset_t *, sigset_t *), "pthread_sigmask")(SIG_SETMASK, &all, NULL);
    CALL(int (*)(pthread_t), "pthread_detach")(CALL(pthread_t (*)(void), "pthread_self")());
    work((uint32_t)(uintptr_t)group);
    if ((uintptr_t)group != KEYS || atomic_exchange(&wake, CALL(int (*)(uint32_t, void *, uint64_t), "__ulock_wake"))) return NULL;
    int (*sleep_on)(uint32_t, void *, uint64_t, uint32_t) = CALL(int (*)(uint32_t, void *, uint64_t, uint32_t), "__ulock_wait");
    while (!atomic_load(&wanted)) sleep_on(1, &wanted, 0, 0); /* 1: while it has this value, 0 */
    work(TOOLS);
    return NULL;
}

#ifdef RECORD
#include "record.h"
#endif

/* Runs with all signals blocked, for the same reason. */
static void on_fault(int sig, siginfo_t *info, void *context) {
    (void)info;
    int saved = errno;
    const _STRUCT_MCONTEXT64 *cpu = ((const ucontext_t *)context)->uc_mcontext;
    uint64_t at = cpu->__es.__far - (uint64_t)image;
#ifdef RECORD
    if (record_hit(at, context)) return;
#endif
    /* 0x20: an instruction could not be fetched. The report can be about an older fault, and then the pc is another one. 0x24: data, which only
       happens where code gets at constants in a way that the packer cannot see. */
    uint32_t i = CODE, kind = cpu->__es.__esr >> 26;
    if ((kind == 0x20 && cpu->__es.__far == cpu->__ss.__pc) || kind == 0x24) while (i < pack.nblocks && at - pack.blocks[i].at >= ((pack.blocks[i].raw + PAGE - 1) & ~(PAGE - 1))) i++;
    else i = pack.nblocks;
    if (i < pack.nblocks && (kind == 0x20 || atomic_load(&state[i]) != READY)) {
        if (i >= pack.mixed && !atomic_exchange(&wanted, 1) && atomic_load(&wake)) wake(1, &wanted, 0);
        load(i);
    } else {
        /* A crash, or a signal that somebody sent: nothing tells which. Both are the program's own matter from now on. Its handler may be in any
           block, and gets the signal as soon as this one returns. */
        for (i = CODE; i < pack.nblocks; i++) load(i);
        atomic_store(&given_back, 1);
        set_action(SIGBUS, &theirs, NULL);
        send(sig);
    }
    errno = saved;
}

/* What the program calls as sigaction, so that it does not replace on_fault. */
static int hook_sigaction(int sig, const struct sigaction *new, struct sigaction *old) {
    if (sig != SIGBUS || atomic_load(&given_back)) return set_action(sig, new, old);
    struct sigaction before = theirs;
    if (new) theirs = *new;
    if (old) *old = before;
    return 0;
}

/* Fills in the pointers of the data. */
static void bind(void) {
    void *imports[MAX_IMPORTS];
    char *name = (char *)image + pack.names;
    for (uint32_t i = 0; name < (char *)image + pack.names_end; i++) {
        imports[i] = *name == OURS ? (void *)hook_sigaction : find(name);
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
    unmap = CALL(int (*)(void *, size_t), "munmap");
    map = CALL(void *(*)(void *, size_t, int, int, int, off_t), "mmap");
    image = map(NULL, pack.size + RECORD_ROOM, PROT_NONE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (image == MAP_FAILED) return 127;
    uint32_t first_constants = pack.blocks[CONSTANTS + 1].at + pack.blocks[CONSTANTS + 1].raw - pack.constants;
    protect(image + pack.constants, first_constants, PROT_READ | PROT_WRITE);
    protect(image + pack.writable, pack.size - pack.writable, PROT_READ | PROT_WRITE);

    unpack_with = &model;
    /* The helpers go on with the code for the first keys while the screen comes up. */
    uint32_t group = argc < 2 ? SCREEN : argv[1][0] == '-' ? OPTION : PROMPT;
    uintptr_t further = group == SCREEN ? KEYS : group == PROMPT ? TOOLS : group;
    for (int i = 0; i < HELPERS; i++) {
        pthread_t thread;
        CALL(int (*)(pthread_t *, const pthread_attr_t *, void *(*)(void *), void *), "pthread_create")(&thread, NULL, help, (void *)further);
    }
    load(DATA);
    bind();
    work(group);
    for (uint32_t i = CONSTANTS; i < CODE; i++) load(i);
    protect(image + pack.constants, first_constants, PROT_READ);

    struct sigaction ours = {.sa_mask = ~0u, .sa_flags = SA_SIGINFO};
    ours.sa_sigaction = on_fault;
    set_action(SIGBUS, &ours, NULL);
#ifdef RECORD
    for (uint32_t i = CODE; i < pack.nblocks; i++) load(i);
    record_start();
#endif
    for (uint32_t i = 0; i < pack.inits_size; i += 4) ((void (*)(void))(image + *(uint32_t *)(image + pack.inits + i)))();
    return ((int (*)(int, char **, char **))(image + pack.entry))(argc, argv, envp);
}
