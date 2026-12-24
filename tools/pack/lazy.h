/* The part of a launcher that no system is special to: it unpacks the program into memory, and most of its code only when it first runs. The system
   calls that this needs are in macos.c, as is the handler of the faults (linux.c does not use this yet and unpacks everything at the start). layout.h
   says how all of it lies in memory and in the payload.
   The data is unpacked before the program runs, because it may pass any of it to the kernel, which fails on pages that are not there. Code that is not
   there yet has no access, and the handler of the fault unpacks the block that it hit. So are the constants that only such code uses: they are there
   before it runs. Two threads unpack what always runs in the meantime. pack.c has checked the layout, so all that is
   checked here is that each block came out as it was: code that is wrong must not run. */
#include <stdatomic.h>
#include "codec.h"
#include "layout.h"
#include "mix.h" /* only for what mix_unpack takes */

#define HELPERS 2
#define FIND(name) ((__typeof__(&name))find(#name))

/* BUSY: a thread is at it. AWAITED: and another one sleeps until it is done. */
enum { PACKED, BUSY, AWAITED, READY, FREE = PACKED };

static uint8_t *image;
static struct unpack_model model;
static atomic_uint unpacked_parts;
static atomic_uint state[MAX_BLOCKS];
static atomic_uint taken;
/* A helper sleeps on `wanted` until the first fault after the first keys, and then unpacks what a prompt needs. */
static atomic_uint wanted;
static atomic_uint mixing; /* the tools come after that, from one helper alone */
static atomic_uint mixer;  /* one thread at a time, as it needs 1 MB */
#if defined(__x86_64__)
#include "x86.h"
static struct x86_op operations[2048];
enum { MODEL_PARTS = SECTIONS + 1 }; /* the operations are one, too */
#else
enum { MODEL_PARTS = SECTIONS };
#endif

/* From macos.c. */
static __attribute__((noreturn)) void fail(void);
static void *find(const char *name);
static void *map(size_t size); /* new pages, all zeros */
static void unmap(void *at, size_t size);
static void sleep_while(atomic_uint *at, unsigned value);
static void wake_all(atomic_uint *at);
static int has_forked(void); /* 1 in a child, once */
/* Gives the memory to unpack a block of the image into, and puts it into place when it is done. Until then nobody else can use any of it. */
static uint8_t *open_block(uint32_t at, uint32_t size);
static void close_block(uint32_t at, uint32_t size, uint8_t *from, int is_code);
static void load(uint32_t i);

INLINE const uint8_t *source(uint32_t i) { return (const uint8_t *)&pack + pack.blocks[i].src; }
INLINE int is_code(uint32_t i) { return pack.blocks[i].words != 0; }

/* What pack.c wrote as a block of bytes: from `at` up to `end` in the payload. */
static void unpack_text(uint32_t at, uint32_t end, uint8_t *to, uint32_t size) {
    const uint8_t *src = (const uint8_t *)&pack + at;
    if (!unpack_bytes(src + 1, end - at - 1, to, size)) fail();
}

/* Unpacks a part of the model, which code needs. */
static void load_model(uint32_t i) {
    const uint8_t *payload = (const uint8_t *)&pack;
#if defined(__x86_64__)
    if (i == SECTIONS) {
        unpack_text(pack.operations, pack.classes, (uint8_t *)operations, LIST_ROOM(pack.operations_size));
    } else
#endif
    {
        uint32_t end = i + 1 < SECTIONS ? pack.sections[i + 1] : pack.operations;
        if (!unpack_section(&model, payload + pack.sections[i], end - pack.sections[i])) fail();
    }
    if (atomic_fetch_add(&unpacked_parts, 1) + 1 == MODEL_PARTS) wake_all(&unpacked_parts);
}

static void unpack_plain(uint32_t i, uint8_t *to, uint32_t size) {
    uint32_t at = pack.blocks[i].src, end = pack.blocks[i + 1].src;
    if (!is_code(i)) unpack_text(at, end, to, size);
    else if (!unpack_instructions(&model, source(i) + 1, end - at - 1, to, size)) fail();
}

/* The mixer is a part of the program that unpacks fast. It needs 1 MB, only while it runs. The instructions stay behind it, in memory that
   the caller gives back. */
static void unpack_mixed(uint32_t i, uint8_t *text, struct mix_work *work, uint8_t **memory, size_t *size) {
    const struct packed_block *b = &pack.blocks[i], *first = &pack.blocks[CONSTANTS + 1];
    uint32_t known = 0;
    for (uint32_t k = pack.learned; k < pack.learned_end; k++) known += pack.blocks[k].words;
    const uint32_t room = known > b->words ? known : b->words;
    /* The mixer is in these blocks, and its tables. Whoever took them from the queue need not be done. */
    for (uint32_t k = CONSTANTS; k < pack.ahead[KEYS]; k++) load(k);
    for (unsigned now = FREE; !atomic_compare_exchange_strong(&mixer, &now, BUSY); now = FREE)
        if (now == AWAITED || atomic_compare_exchange_strong(&mixer, &now, AWAITED)) sleep_while(&mixer, AWAITED);
    *size = sizeof(struct mixer) + sizeof(struct mix_list) + (room + 4) * 5;
    *memory = map(*size);
    work->memory = (struct mixer *)*memory;
    work->src = source(i);
    if (is_code(i)) {
        struct mix_list *list = (struct mix_list *)(work->memory + 1);
        uint32_t *w = work->words = (uint32_t *)(list + 1) + 4;
        work->classes = list->bytes;
        work->classes_end = list->bytes + pack.classes_size;
        work->class_of = (uint8_t *)(w + room) + 4;
        work->known = known;
        work->n = b->words;
        for (uint32_t k = pack.learned; k < pack.learned_end; w += pack.blocks[k++].words) if (is_code(k)) unpack_plain(k, (uint8_t *)w, pack.blocks[k].words * 4);
        unpack_text(pack.classes, pack.blocks[0].src, list->bytes, LIST_ROOM(pack.classes_size));
    } else {
        work->text = text;
        work->known_text = image + pack.constants;
        work->known = first->at + first->raw - pack.constants;
        work->n = b->raw;
    }
    ((void (*)(const struct mix_work *))(image + pack.mixer))(work);
}

/* Turns what a block of code unpacks to into what the processor runs. In the packer the targets of bl and adrp are absolute, as they repeat that way
   and so pack better, and x86-64 code is the words of x86.h. */
static void place_code(uint32_t i, const uint32_t *words, uint8_t *to) {
    const struct packed_block *b = &pack.blocks[i];
#if defined(__x86_64__)
    /* The first bytes can belong to an instruction that starts in the block before, and the last one can go on in the next block. */
    const struct block_ends *ends = (const struct block_ends *)((const uint8_t *)&pack + pack.ends) + i;
    const struct x86_layout layout = {pack.code, pack.globals};
    uint8_t rest[32], *end = to + b->raw, *at = to;
    while (at < to + ends->head) *at = ends->first[at - to], at++;
    at = x86_assemble(operations, &layout, words, b->words - ends->tail, at, (uint32_t)(end - at), b->at + ends->head);
    x86_assemble(operations, &layout, words + b->words - ends->tail, ends->tail, rest, sizeof rest, b->at + (uint32_t)(at - to));
    for (uint8_t *r = rest; at < end;) *at++ = *r++;
#else
    uint32_t *out = (uint32_t *)to;
    for (uint32_t pc = b->at, end = pc + b->raw; pc < end; pc += 4) {
        uint32_t w = *words++;
        if (w >> 26 == 0x25) {
            w = 0x94000000u | ((w - (pc >> 2)) & 0x03ffffffu);
        } else if ((w & 0x9f000000u) == 0x90000000u) {
            uint32_t page = ((w >> 29 & 3) | (w >> 3 & 0x1ffffcu)) - (pc >> 12);
            w = (w & 0x9f00001fu) | (page & 3) << 29 | (page & 0x1ffffcu) << 3;
        }
        *out++ = w;
    }
#endif
}

/* Makes a block ready that this thread has taken. */
static void unpack(uint32_t i) {
    const struct packed_block *b = &pack.blocks[i];
    if (i == DATA) {
        unpack_plain(i, image + b->at, b->raw);
        if (check_of(image + b->at, b->raw) != b->check) fail();
        return;
    }
    uint8_t *to = open_block(b->at, b->raw), *memory = NULL;
    size_t size = 0;
    if (is_code(i)) for (uint32_t n; (n = atomic_load(&unpacked_parts)) < MODEL_PARTS;) sleep_while(&unpacked_parts, n);
    struct mix_work work = {.words = (uint32_t *)to};
    if (i >= pack.mixed) {
        unpack_mixed(i, to, &work, &memory, &size);
    } else if (!is_code(i)) {
        unpack_plain(i, to, b->raw);
    } else {
#if defined(__x86_64__)
        memory = map(size = b->words * 4);
        work.words = (uint32_t *)memory;
#endif
        unpack_plain(i, (uint8_t *)work.words, b->words * 4);
    }
    if (is_code(i)) place_code(i, work.words, to);
    if (check_of(to, b->raw) != b->check) fail();
    if (memory) unmap(memory, size);
    if (i >= pack.mixed && atomic_exchange(&mixer, FREE) == AWAITED) wake_all(&mixer);
    /* The constants that it uses, as it may give them to the kernel without looking at them. */
    if (is_code(i)) for (uint32_t k = CODE; k < i; k++) if (!is_code(k)) load(k);
    close_block(b->at, b->raw, to, is_code(i));
}

/* Makes a block ready, or waits until the thread that is at it has done so. */
static void load(uint32_t i) {
    /* A fork copies the blocks that other threads were at, but not the threads: the child starts those over. */
    if (has_forked()) {
        for (uint32_t k = 0; k < pack.nblocks; k++) if (atomic_load(&state[k]) != READY) atomic_store(&state[k], PACKED);
        atomic_store(&mixer, FREE);
    }
    for (unsigned now; (now = atomic_load(&state[i])) != READY;) {
        if (now == PACKED) {
            if (!atomic_compare_exchange_strong(&state[i], &now, BUSY)) continue;
            unpack(i);
            if (atomic_exchange(&state[i], READY) == AWAITED) wake_all(&state[i]);
        } else if (now == AWAITED || atomic_compare_exchange_strong(&state[i], &now, AWAITED)) {
            sleep_while(&state[i], AWAITED);
        }
    }
}

/* Works on the queue of what to unpack ahead, which is the model and then the blocks from the constants on, up to the end of a group. */
static void work_ahead(uint32_t group) {
    uint32_t n = atomic_load(&taken);
    while (n < MODEL_PARTS + pack.ahead[group] - CONSTANTS) {
        if (!atomic_compare_exchange_weak(&taken, &n, n + 1)) continue;
        if (n < MODEL_PARTS) load_model(n);
        else load(n - MODEL_PARTS + CONSTANTS);
        n = atomic_load(&taken);
    }
}

/* What a helper does. No signal may land on it: the handler could be in the very block that it is unpacking. */
static void help(uint32_t group) {
    work_ahead(group);
    if (group < KEYS) return;
    while (group == KEYS && !atomic_load(&wanted)) sleep_while(&wanted, 0);
    work_ahead(PROMPT);
    if (!atomic_exchange(&mixing, 1)) work_ahead(TOOLS);
}

/* The block that an address of the image is in, or `nblocks`. Blocks end with their last page. */
static uint32_t block_of(uint64_t at) {
    uint32_t i = CODE;
    while (i < pack.nblocks && at - pack.blocks[i].at >= ((pack.blocks[i].raw + PAGE - 1) & ~(PAGE - 1))) i++;
    return i;
}

/* For the handler of the faults. The first key comes with one, and then the helpers go on with what a prompt needs. */
static void load_on_fault(uint32_t i) {
    if (i >= pack.ahead[KEYS] && !atomic_exchange(&wanted, 1)) wake_all(&wanted);
    load(i);
}

/* Fills in the pointers of the data. `ours` has the functions that take the place of imports, by the number that stands for the name. */
static void bind(void *const *ours) {
    void *imports[MAX_IMPORTS];
    char *name = (char *)image + pack.names;
    for (uint32_t i = 0; name < (char *)image + pack.names_end; i++) {
        imports[i] = *name < OURS_END ? ours[(int)*name] : find(name);
        /* The program expects zeros where the names are. */
        while (*name) *name++ = 0;
        name++;
    }
    /* See chain_pointers in pack.c. */
    uint8_t *at = image + pack.pointers, *last = NULL;
    uint32_t place = 0;
    for (uint32_t step = 1; step; at += step) {
        uint64_t value = *(uint64_t *)at;
        step = value >> 32 & 0x7fffffff;
        if (value >> 63) {
            *(void **)at = imports[(uint32_t)value];
            continue;
        }
        place += (uint32_t)value + (last && at - last > 8 ? *(uint32_t *)(last + 8) : 0);
        *(void **)at = image + place;
        last = at;
    }
}

/* Unpacks what the program needs to start: after an option, on a screen, or for a prompt. The helpers go on with what comes next. */
static uint32_t group_for(int argc, char **argv) { return argc < 2 ? SCREEN : argv[1][0] == '-' ? OPTION : PROMPT; }
static uint32_t group_ahead(uint32_t group) { return group == SCREEN ? KEYS : group; }

static void unpack_start(uint32_t group, void *const *ours) {
    load(DATA);
    bind(ours);
    work_ahead(group);
    for (uint32_t i = CONSTANTS; i < pack.needed; i++) load(i);
}
