/* The start of the packed program on macOS; see lazy.h. */
#include <dlfcn.h>
#include <errno.h>
#include <mach-o/loader.h>
#include <pthread.h>
#include <signal.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/mman.h>
#include <sys/ucontext.h>

extern const struct pack pack __asm("section$start$__TEXT$__payload");
#include "lazy.h"

#ifdef RECORD
#define RECORD_ROOM 0x10000u
#else
#define RECORD_ROOM 0
#endif
#define FIND(name) ((__typeof__(&name))find(#name))

int __ulock_wait(uint32_t operation, void *at, uint64_t value, uint32_t timeout);
int __ulock_wake(uint32_t operation, void *at, uint64_t value);
enum { COMPARE_AND_WAIT = 1, WAKE_ALL = 0x100 };

static __typeof__(&mmap) map_memory;
static __typeof__(&munmap) unmap_memory;
static __typeof__(&mprotect) protect;
static __typeof__(&sigaction) set_action;
static __typeof__(&raise) send;
static __typeof__(&__ulock_wait) sleep_on;
static __typeof__(&__ulock_wake) wake;
/* What the program wants done on SIGBUS, the signal for a page without access. It takes effect at the first one that is not about packed code. */
static struct sigaction theirs;
static atomic_uchar given_back;

/* A trap would not end the program where signals are blocked: such a thread would hang instead. */
static void fail(void) {
    ((void (*)(int))dlsym(RTLD_NEXT, "_exit"))(127);
    __builtin_trap();
}

static void *find(const char *name) {
    void *symbol = dlsym(RTLD_NEXT, name);
    if (!symbol) fail();
    return symbol;
}

static void *map(size_t size) {
    void *at = map_memory(NULL, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (at == MAP_FAILED) fail();
    return at;
}

static void unmap(void *at, size_t size) { unmap_memory(at, size); }
static void sleep_while(atomic_uint *at, unsigned value) { sleep_on(COMPARE_AND_WAIT, at, value, 0); }
static void wake_all(atomic_uint *at) { wake(COMPARE_AND_WAIT | WAKE_ALL, at, 0); }

/* Without memory for this the same fault would come again and again. */
static void allow(uint32_t at, uint32_t size, int access) {
    if (protect(image + at, size, access)) fail();
}

/* Blocks unpack where they belong. Until that is done, code cannot run there, and only code that comes later uses the constants. */
static uint8_t *open_block(uint32_t at, uint32_t size) {
    allow(at, size, PROT_READ | PROT_WRITE);
    return image + at;
}

static void close_block(uint32_t at, uint32_t size, uint8_t *from, int is_code) {
    if (is_code) {
        for (uint32_t k = 0; k < size; k += 64) __asm__ volatile("dc cvau, %0" :: "r"(from + k));
        __asm__ volatile("dsb ish");
        for (uint32_t k = 0; k < size; k += 64) __asm__ volatile("ic ivau, %0" :: "r"(from + k));
        __asm__ volatile("dsb ish\nisb");
    }
    allow(at, size, is_code ? PROT_READ | PROT_EXEC : PROT_READ);
}

/* All signals but those of a crash: with them blocked, macOS would try the instruction that crashed again for ever, and the program would hang. */
#define BIT(signal) (1u << (signal - 1))
enum { NO_CRASH = ~(BIT(SIGSEGV) | BIT(SIGBUS) | BIT(SIGILL) | BIT(SIGTRAP)) };

static void *start_helper(void *group) {
    sigset_t most = (sigset_t)NO_CRASH;
    FIND(pthread_sigmask)(SIG_SETMASK, &most, NULL);
    FIND(pthread_detach)(FIND(pthread_self)());
    help((uint32_t)(uintptr_t)group);
    return NULL;
}

#ifdef RECORD
#include "record.h"
#endif

/* Runs with all other signals blocked, as the handler of another one could be in the very block that this is unpacking. */
static void on_fault(int sig, siginfo_t *info, void *context) {
    (void)info;
    int saved = errno;
    const _STRUCT_MCONTEXT64 *cpu = ((const ucontext_t *)context)->uc_mcontext;
    uint64_t at = cpu->__es.__far - (uint64_t)image, pc = cpu->__ss.__pc;
    uint32_t i = block_of(at), kind = cpu->__es.__esr >> 26;
    /* When the unpacking itself gets at something that is not there, that is a mistake in here: waiting for its own block it would hang. The mixer
       takes 0x1600 bytes. */
    if (kind == 0x24 && ((uint64_t)&pack - pc < 0x4000 || pc - (uint64_t)image - pack.mixer < 0x1600)) fail();
#ifdef RECORD
    if (record_hit(at, context)) return;
#endif
    /* An instruction that could not be fetched, 0x20, or read, 0x24 without the bit for writes, which happens only where code gets at constants in a
       way that the packer cannot see. By now another thread may have made the block ready. The pc says nothing: when SIGINT comes with the fault, its
       handler is entered first, and the pc is there. */
    if (i < pack.nblocks && (is_code(i) ? kind == 0x20 : kind == 0x24 && !(cpu->__es.__esr & 0x40))) {
        load_on_fault(i);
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

/* What the program calls as sigaction, so that it does not replace on_fault, and none of its handlers keeps this signal out. */
static int our_sigaction(int sig, const struct sigaction *new, struct sigaction *old) {
    struct sigaction action, before = theirs;
    if (new) {
        action = *new;
        action.sa_mask &= ~BIT(SIGBUS);
        new = &action;
    }
    if (sig != SIGBUS || atomic_load(&given_back)) return set_action(sig, new, old);
    if (new) theirs = action;
    if (old) *old = before;
    return 0;
}

int main(int argc, char **argv, char **envp) {
    map_memory = FIND(mmap);
    unmap_memory = FIND(munmap);
    protect = FIND(mprotect);
    set_action = FIND(sigaction);
    send = FIND(raise);
    sleep_on = FIND(__ulock_wait);
    wake = FIND(__ulock_wake);
    FIND(pthread_atfork)(NULL, NULL, start_over);
    image = map_memory(NULL, pack.size + RECORD_ROOM, PROT_NONE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (image == MAP_FAILED) return 127;
    allow(pack.writable, pack.size - pack.writable, PROT_READ | PROT_WRITE);

    uint32_t group = group_for(argc, argv);
    for (int i = 0; i < HELPERS; i++) {
        pthread_t thread;
        FIND(pthread_create)(&thread, NULL, start_helper, (void *)(uintptr_t)group_ahead(group));
    }
    void *ours[OURS_END];
    ours[OUR_SIGACTION] = (void *)our_sigaction;
    unpack_start(group, ours);

    struct sigaction action = {.sa_mask = (sigset_t)NO_CRASH, .sa_flags = SA_SIGINFO | SA_NODEFER};
    action.sa_sigaction = on_fault;
    set_action(SIGBUS, &action, NULL);
#ifdef RECORD
    for (uint32_t i = CODE; i < pack.nblocks; i++) load(i);
    record_start();
#endif
    for (uint32_t i = 0; i < pack.inits_size; i += 4) ((void (*)(void))(image + *(uint32_t *)(image + pack.inits + i)))();
    return ((int (*)(int, char **, char **))(image + pack.entry))(argc, argv, envp);
}
