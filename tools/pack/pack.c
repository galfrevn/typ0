/* Turns a program into the payload of a launcher (macos.c, linux.c), and a linked launcher into the file to ship. pack.sh runs it.
   usage: pack macos PROGRAM PAYLOAD CUTS USES   CUTS: where the groups of code start after the first, a slash, and where mix_unpack is; USES:
                                                 a file with the constants that each function can get at; both as hot.sh prints them
          pack macos-finish LAUNCHER        drops what the launcher does not need and signs it
          pack linux PROGRAM PAYLOAD
          pack linux-finish LAUNCHER        cuts what no segment has */
#include "encode.h"
#include "mix_encode.h"
#include "layout.h"
#include "x86_words.h"

static bytes read_file(const char *path) {
    bytes b = {0};
    char chunk[1 << 16];
    FILE *f = fopen(path, "rb");
    if (!f) die("cannot open the input");
    for (size_t n; (n = fread(chunk, 1, sizeof chunk, f)) > 0;) put(&b, chunk, n);
    if (ferror(f)) die("cannot read the input");
    fclose(f);
    return b;
}

static void write_file(const char *path, const bytes *b) {
    FILE *f = fopen(path, "wb");
    if (!f || fwrite(b->p, 1, b->n, f) != b->n || fclose(f)) die("cannot write the output");
}

enum { MIXED_PAGES = 8, FAST_BLOCK = 0x4000, MOST_GROUPS = 16 }; /* a mixed block has up to 128 KB: the first use of any of it waits for all of it */
typedef struct { uint32_t at, size; } range;

/* A pointer in the data: to a place in the image, or to an import. */
typedef struct { uint32_t at, import, value; } pointer;

/* The program as it lies in memory, and what the packer wants to know of it. */
typedef struct {
    uint8_t *image;
    pointer *pointers;
    int npointers;
    range code, calls, constants; /* calls: at the end of the code, those to libraries */
    uint32_t page;
    x86_table *x86;               /* or none */
    uint32_t *words;              /* of all code */
    int *starts, nwords;          /* x86-64: the offset in the code of the instruction that each word belongs to */
    struct pack h;
} program;

typedef struct {
    block of[MAX_BLOCKS];
    struct packed_block table[MAX_BLOCKS + 1];
    struct block_ends ends[MAX_BLOCKS];
    uint32_t n;
} block_list;

static uint32_t rounded_up(uint32_t v, uint32_t to) { return (v + to - 1) & ~(to - 1); }

static uint32_t add_block(block_list *l, const uint8_t *bytes, uint32_t size, uint32_t at, uint32_t raw, uint32_t words) {
    if (l->n == MAX_BLOCKS) die("too many blocks");
    if (size < 8) die("a block is too small");
    l->of[l->n] = (block){.bytes = bytes, .size = (int)size, .unit = words ? 4 : 1};
    l->table[l->n] = (struct packed_block){.at = at, .raw = raw, .words = words};
    return l->n++;
}

static void add_bytes(block_list *l, const program *p, uint32_t from, uint32_t to) {
    while (to > from + 8 && !p->image[to - 1]) to--;
    add_block(l, p->image + from, to - from, from, to - from, 0);
}

static void add_code(block_list *l, const program *p, uint32_t from, uint32_t to) {
    uint32_t base = p->code.at, a = 0, b;
    if (!p->x86) {
        add_block(l, (const uint8_t *)(p->words + (from - base) / 4), to - from, from, to - from, (to - from) / 4);
        return;
    }
    while ((int)a < p->nwords && (uint32_t)p->starts[a] < from - base) a++;
    for (b = a; (int)b < p->nwords && (uint32_t)p->starts[b] < to - base; b++) {}
    if (b <= a) die("a block without an instruction");
    uint32_t i = add_block(l, (const uint8_t *)(p->words + a), (b - a) * 4, from, to - from, b - a), tail = 1;
    struct block_ends *e = &l->ends[i];
    while (tail < b - a && p->starts[b - 1 - tail] == p->starts[b - 1]) tail++;
    e->tail = (uint8_t)tail;
    e->head = (uint8_t)((uint32_t)p->starts[a] - (from - base));
    if (e->head > sizeof e->first) die("an instruction is too long");
    memcpy(e->first, p->image + from, e->head);

    /* As in lazy.h. */
    uint8_t *back = need(to - from + 32), rest[32], *at = back + e->head;
    at = x86_assemble(p->x86->op, &p->x86->layout, p->words + a, b - a - tail, at, to - from - e->head, from + e->head);
    uint8_t *end = x86_assemble(p->x86->op, &p->x86->layout, p->words + b - tail, tail, rest, sizeof rest, from + (uint32_t)(at - back));
    memcpy(back, e->first, e->head);
    if (at + (end - rest) < back + (to - from)) die("a block lacks its end");
    memcpy(at, rest, (size_t)(back + (to - from) - at));
    if (memcmp(back, p->image + from, to - from)) die("a block does not assemble back");
    free(back);
}

/* bl holds a distance in instructions and adrp one in pages. As targets they repeat, and so pack better; the launcher undoes this. */
static void filter_arm64(uint32_t *words, uint32_t pc, uint32_t n) {
    for (uint32_t i = 0; i < n; i++, pc += 4) {
        uint32_t w = words[i];
        if (w >> 26 == 0x25) w = 0x94000000 | ((w + (pc >> 2)) & 0x03ffffff);
        if ((w & 0x9f000000) == 0x90000000) {
            uint32_t page = ((w >> 29 & 3) | (w >> 3 & 0x1ffffc)) + (pc >> 12);
            w = (w & 0x9f00001f) | (page & 3) << 29 | (page & 0x1ffffc) << 3;
        }
        words[i] = w;
    }
}

static void make_words(program *p) {
    uint32_t n = p->code.size;
    p->words = need(sizeof(uint32_t) * (size_t)(n + 16));
    if (!p->x86) {
        memcpy(p->words, p->image + p->code.at, n);
        filter_arm64(p->words, p->code.at, n / 4);
        return;
    }
    p->starts = need(sizeof(int) * (size_t)(n + 16));
    p->h.code = p->code.at;
    p->h.globals = p->h.writable - p->code.at;
    p->x86->layout = (struct x86_layout){p->h.code, p->h.globals};
    put_words(p->x86, p->image + p->code.at, (int)n, p->code.at, p->words, p->starts);
    p->x86->n = keep_common(p->x86);
    p->nwords = put_words(p->x86, p->image + p->code.at, (int)n, p->code.at, p->words, p->starts);
}

/* A list that goes along with the blocks. */
static uint32_t add_list(bytes *payload, const void *p, size_t n) {
    size_t room = LIST_ROOM(n);
    uint8_t *list = need(room), *back = need(room);
    block b = {.bytes = list, .size = (int)room, .unit = 1};
    uint32_t at = (uint32_t)payload->n;
    if (!n) return at;
    memcpy(list, p, n);
    pack_bytes(&b);
    if (!unpack_block(b.packed, b.packed_size, back, room) || memcmp(back, list, room)) die("a list does not read back");
    put(payload, b.packed, b.packed_size);
    free(list); free(back);
    return at;
}

/* When something is there: from the start, or with the groups PROMPT or TOOLS, or with the others. */
enum { AT_START, WITH_PROMPT, WITH_TOOLS, WITH_OTHERS };
static uint32_t when(uint32_t group) { return group < PROMPT ? AT_START : group == PROMPT ? WITH_PROMPT : group == TOOLS ? WITH_TOOLS : WITH_OTHERS; }

/* The code that is there at that time uses this address of the constants or the data. */
typedef struct { uint32_t at, when; } use;
typedef struct { use *p; int n, room; } uses;

static void add_use(uses *l, uint32_t at, uint32_t when) {
    if (l->n == l->room && !(l->p = realloc(l->p, sizeof(use) * (size_t)(l->room = l->room * 2 + 4096)))) die("out of memory");
    l->p[l->n++] = (use){at, when};
}

static int by_address(const void *a, const void *b) {
    const use *x = a, *y = b;
    return x->at != y->at ? (x->at > y->at) - (x->at < y->at) : (x->when > y->when) - (x->when < y->when);
}

static void find_uses(const program *p, uint32_t from, uint32_t to, uint32_t when, uses *l) {
    if (p->x86) {
        for (uint32_t at = from; at < to;) {
            uint8_t in[32] = {0};
            instruction x;
            memcpy(in, p->image + at, to - at < 16 ? to - at : 16);
            int known = read_instruction(in, (int)(to - at), &x);
            if (known && x.has_modrm && (x.modrm & 0xc7) == 5) add_use(l, at + (uint32_t)x.size + (uint32_t)x.distance, when);
            at += known ? (uint32_t)x.size : 1;
        }
        return;
    }
    uint32_t page[32] = {0}; /* what adrp put into each register, plus one */
    for (uint32_t at = from; at < to; at += 4) {
        uint32_t w = p->words[(at - p->code.at) / 4], base = page[w >> 5 & 31], offset = w >> 10 & 0xfff;
        if ((w & 0x9f000000) == 0x90000000) {
            page[w & 31] = (((w >> 29 & 3) | (w >> 3 & 0x1ffffc)) << 12) + 1;
            add_use(l, page[w & 31] - 1, when); /* the page itself, as what follows may escape this */
            continue;
        }
        if (base && (w & 0xffc00000) == 0x91000000) add_use(l, base - 1 + offset, when);
        if (base && (w & 0x3b000000) == 0x39000000) add_use(l, base - 1 + (offset << ((w & 0x04800000) == 0x04800000 ? 4 : w >> 30)), when);
        if (w >> 26 == 0x25) memset(page, 0, 18 * sizeof *page);
        else if (w >> 26 == 5 || (w & 0xfffffc1f) == 0xd65f0000) memset(page, 0, sizeof page);
        else if ((w & 0x3b400000) != 0x39000000 && (w & 0x3a400000) != 0x28000000) page[w & 31] = 0;
    }
}

/* When the thing that this address is in must be there. Things go up to the next use. */
static uint32_t when_used(const uses *l, uint32_t at) {
    int from = 0, to = l->n;
    while (from < to) {
        int middle = (from + to) / 2;
        if (l->p[middle].at <= at) from = middle + 1; else to = middle;
    }
    if (!from) return AT_START;
    while (from > 1 && l->p[from - 2].at == l->p[from - 1].at) from--;
    return l->p[from - 1].when;
}

/* For each page of the constants, when it must be there: the kernel fails on a text that is not, and does not say so by a fault. */
static uint8_t *time_constants(const program *p, const uint32_t *groups, uint32_t ngroups, uint32_t last_page) {
    uint32_t from = p->constants.at, to = from + p->constants.size, page = p->page;
    uint8_t *times = need((to - from) / page + 2);
    uses l = {0};
    find_uses(p, last_page, p->code.at + p->code.size, AT_START, &l);
    for (uint32_t g = 0; g < ngroups; g++) {
        uint32_t end = last_page;
        for (uint32_t i = 0; i < ngroups; i++) if (groups[i] > groups[g] && groups[i] < end) end = groups[i];
        if (groups[g] < end) find_uses(p, groups[g], end, when(g), &l);
    }
    /* Pointers in the data are as those that use them, over up to three steps. */
    for (int step = 0; step < 3; step++) {
        qsort(l.p, (size_t)l.n, sizeof *l.p, by_address);
        int n = l.n;
        uses known = {l.p, n, 0};
        for (int i = 0; i < p->npointers; i++) if (!p->pointers[i].import) {
            uint32_t w = when_used(&known, p->pointers[i].at);
            add_use(&l, p->pointers[i].value, w);
            known.p = l.p;
        }
    }
    qsort(l.p, (size_t)l.n, sizeof *l.p, by_address);
    memset(times, WITH_OTHERS, (to - from) / page + 2);
    times[0] = AT_START;
    for (int i = 0; i < l.n; i++) if (l.p[i].at >= from && l.p[i].at < to) {
        uint32_t end = i + 1 < l.n && l.p[i + 1].at < to ? l.p[i + 1].at : to, w = l.p[i].when;
        for (uint32_t k = (l.p[i].at - from) / page; k * page + from < end || k == (l.p[i].at - from) / page; k++) if (times[k] > w) times[k] = (uint8_t)w;
    }
    free(l.p);
    return times;
}

/* Adds the pages of constants of one time. */
static void add_constants(block_list *l, const program *p, const uint8_t *times, uint32_t when, uint32_t from) {
    uint32_t end = p->constants.at + p->constants.size;
    for (uint32_t to; from < end; from = to) {
        for (to = from + p->page; to < end && (times[(to - p->constants.at) / p->page] == when) == (times[(from - p->constants.at) / p->page] == when);) to += p->page;
        if (times[(from - p->constants.at) / p->page] == when) add_bytes(l, p, from, to < end ? to : end);
    }
}

static uint32_t block_with(const block_list *l, uint32_t at) {
    uint32_t i = 0;
    while (i < l->n && at - l->table[i].at >= rounded_up(l->table[i].raw, PAGE)) i++;
    return i;
}

/* find_uses guesses where things end and which pointers belong together. This knows it from the compiler, and stops a build with a guess that is
   wrong: the kernel would fail on such constants, and other threads could read them half unpacked. */
static void check_uses(const block_list *l, const program *p, uint32_t needed, const char *path) {
    FILE *f = fopen(path, "r");
    unsigned code, at, size;
    if (!f) die("cannot open the uses");
    while (fscanf(f, "%u %u %u", &code, &at, &size) == 3) {
        if (at < p->constants.at || at >= p->constants.at + p->constants.size) continue;
        for (uint32_t page = at & ~(p->page - 1); page < at + size; page += p->page) {
            uint32_t i = block_with(l, page);
            if (i >= needed && i >= block_with(l, code)) die("code would run before its constants are there");
        }
    }
    if (!feof(f)) die("cannot read the uses");
    fclose(f);
}

/* Makes the blocks in the order that layout.h gives, packs them and writes the payload. */
static void write_payload(program *p, const char *cuts, const char *uses, const char *out) {
    static block_list l;
    struct pack h = p->h;
    const uint32_t page = p->page, code_end = p->code.at + p->code.size;
    uint32_t groups[MOST_GROUPS] = {p->code.at}, ngroups = 1, last_page = p->calls.at & ~(page - 1), first = p->constants.at;
    if (last_page < p->code.at) last_page = p->code.at;
    while (*cuts && *cuts != '/' && ngroups < MOST_GROUPS) groups[ngroups++] = rounded_up((uint32_t)strtoul(cuts, (char **)&cuts, 10), page), cuts += *cuts == ',';
    if (*cuts == '/') h.mixer = (uint32_t)strtoul(cuts + 1, NULL, 10);
    if (first % page) die("the constants do not start on a page of their own");
    make_words(p);
    const uint8_t *times = time_constants(p, groups, ngroups, last_page);
    while (first < p->constants.at + p->constants.size && times[(first - p->constants.at) / page] == AT_START) first += page;
    uint32_t middle = rounded_up(p->constants.at + (first - p->constants.at) / 2, page);
    add_bytes(&l, p, h.writable, h.names_end);
    add_bytes(&l, p, p->constants.at, middle);
    add_bytes(&l, p, middle, first);
    h.constants = p->constants.at;
    h.constants_end = l.table[2].at + l.table[2].raw;
    add_code(&l, p, last_page, code_end);
    add_constants(&l, p, times, AT_START, first);
    h.needed = l.n;
    for (uint32_t group = 0; group < ngroups || group <= GROUPS_AHEAD; group++) {
        /* A group goes up to the next one in the image, which need not be the next one here. */
        uint32_t at = group < ngroups ? groups[group] : last_page, end = last_page;
        for (uint32_t i = 0; i < ngroups; i++) if (groups[i] > at && groups[i] < end) end = groups[i];
        if (group == TOOLS) h.mixed = l.n;
        if (group >= PROMPT && group <= GROUPS_AHEAD) add_constants(&l, p, times, when(group), first);
        uint32_t size = FAST_BLOCK, pages = (end - (at & ~(page - 1)) + page - 1) / page, most = MIXED_PAGES * 0x4000 / page;
        if (group >= TOOLS && end > at) size = (pages + (pages + most - 1) / most - 1) / ((pages + most - 1) / most) * page;
        for (uint32_t to; at < end; at = to) {
            to = (at & ~(page - 1)) + size;
            if (to > end) to = end;
            add_code(&l, p, at, to);
        }
        if (group < GROUPS_AHEAD) h.ahead[group] = l.n;
    }
    h.nblocks = l.n;
    check_uses(&l, p, h.needed, uses);
    /* The mixer learns from the code before. More of it packs up to 1% better, but each mixed block then takes 3 ms more to unpack. */
    h.learned = p->x86 ? CODE : h.ahead[KEYS];
    h.learned_end = h.mixed;

    bytes sections[SECTIONS], payload = {0}, classes = {0}, fast = {0}, rest = {0};
    int plain = (int)h.mixed;
    most_tables = 32;
    compress(l.of, plain, sections);
    for (uint32_t i = CODE; i < l.n; i++) if (l.table[i].words) {
        if (i >= h.mixed) put(&rest, l.of[i].bytes, (size_t)l.of[i].size);
        else if (i >= h.learned && i < h.learned_end) put(&fast, l.of[i].bytes, (size_t)l.of[i].size);
    }
    if (rest.n) {
        if (!h.mixer) die("the program has no mix_unpack");
        for (int i = plain; i < (int)l.n; i++) if (h.mixer >= l.table[i].at && h.mixer < l.table[i].at + l.table[i].raw) die("mix_unpack is not in the code that unpacks fast");
        classes = choose_patterns((const uint32_t *)(void *)rest.p, (int)(rest.n / 4));
        if (LIST_ROOM(classes.n) > sizeof(struct mix_list)) die("the list of classes is too long");
    }
    for (int i = plain; i < (int)l.n; i++) {
        block *b = &l.of[i];
        bytes o = l.table[i].words ? mix_instructions(&classes, (const uint32_t *)(void *)fast.p, (uint32_t)fast.n / 4, (const uint32_t *)(const void *)b->bytes, l.table[i].words)
            : mix_bytes(p->image + h.constants, h.constants_end - h.constants, b->bytes, (uint32_t)b->size);
        b->packed = o.p;
        b->packed_size = o.n;
    }

    put(&payload, &h, sizeof h);
    put(&payload, l.table, sizeof *l.table * (size_t)(l.n + 1));
    h.ends = (uint32_t)payload.n;
    if (p->x86) put(&payload, l.ends, sizeof *l.ends * (size_t)l.n);
    for (int s = 0; s < SECTIONS; s++) h.sections[s] = (uint32_t)payload.n, put(&payload, sections[s].p, sections[s].n);
    h.operations_size = p->x86 ? (uint32_t)p->x86->n * (uint32_t)sizeof *p->x86->op : 0;
    h.operations = add_list(&payload, p->x86 ? p->x86->op : NULL, h.operations_size);
    h.classes_size = (uint32_t)classes.n;
    h.classes = add_list(&payload, classes.p, classes.n);
    for (uint32_t i = 0; i <= l.n; i++) {
        l.table[i].src = (uint32_t)payload.n;
        if (i < l.n) put(&payload, l.of[i].packed, l.of[i].packed_size), l.table[i].check = check_of(p->image + l.table[i].at, l.table[i].raw);
    }
    memcpy(payload.p, &h, sizeof h);
    memcpy(payload.p + sizeof h, l.table, sizeof *l.table * (size_t)(l.n + 1));
    if (getenv("VERBOSE")) for (uint32_t i = 0; i < l.n; i++)
        fprintf(stderr, "%3u %s%s at %6x: %6u to %5zu\n", i, i < h.mixed ? "" : "mixed ", l.table[i].words ? "code" : "bytes", l.table[i].at, l.table[i].raw, l.of[i].packed_size);
    fprintf(stderr, "%zu bytes in %u blocks, %u of them mixed, and lists of %u, from %u\n", payload.n, l.n, l.n - h.mixed, l.table[0].src, h.size);
    put(&payload, "\0\0\0\0\0\0\0", 8); /* the decoders read a little more than there is */
    write_file(out, &payload);
}

/* The pointers in the data become a chain: each holds the number of the import or how far its place is
   from the one of the last pointer, the distance to the next one, and in the top bit whether it is an import. Most are of texts, which have their
   length behind the pointer and lie one after the other, so that length counts too. */
static int by_place(const void *a, const void *b) { return (((const pointer *)a)->at > ((const pointer *)b)->at) - (((const pointer *)a)->at < ((const pointer *)b)->at); }

static void chain_pointers(program *p, pointer *list, int n) {
    if (!n) die("no pointers");
    qsort(list, (size_t)n, sizeof *list, by_place);
    for (int i = 0, last = -1; i < n; i++) {
        uint64_t v = (uint64_t)list[i].import << 63 | (uint64_t)(i + 1 < n ? list[i + 1].at - list[i].at : 0) << 32;
        uint32_t value = list[i].value;
        if (!list[i].import) {
            if (last >= 0) value -= list[last].value + (list[i].at - list[last].at > 8 ? load32(p->image + list[last].at + 8) : 0);
            last = i;
        }
        v |= value;
        memcpy(p->image + list[i].at, &v, 8);
    }
    p->h.pointers = list[0].at;
    p->pointers = list;
    p->npointers = n;
}

/* The names of the imports lie behind the data, where the program expects zeros. The launcher clears them. */
static void add_name(program *p, const char *name) {
    static const struct { const char *name; char ours[2]; } known[] = {{"sigaction", {OUR_SIGACTION}}, {"pthread_create", {OUR_THREAD}}};
    if (!p->h.names) {
        p->h.names = p->h.size;
        while (!p->image[p->h.names - 1]) p->h.names--;
        p->h.names_end = p->h.names;
    }
    for (size_t i = 0; i < sizeof known / sizeof *known; i++) if (!strcmp(name, known[i].name)) name = known[i].ours;
    size_t size = strlen(name) + 1;
    if (p->h.names_end + size > p->h.size) die("no room for the names of the imports");
    memcpy(p->image + p->h.names_end, name, size);
    p->h.names_end += (uint32_t)size;
}

#ifdef __APPLE__
#include <CommonCrypto/CommonDigest.h>
#include <mach-o/fixup-chains.h>
#include <mach-o/loader.h>

/* A Mach-O file. Ranges count from the start of the image in memory. */
typedef struct {
    uint8_t *data;
    size_t size;
    struct segment_command_64 *text, *writable, *linkedit;
    range code, stubs, inits, unwind, frames, constants;
    uint32_t entry;
    const uint8_t *fixups;
    uint32_t fixups_size;
} mach_program;

static int is_named(const char *name, const char *want) { return !strncmp(name, want, 16); }

static mach_program read_mach(const char *path) {
    bytes b = read_file(path);
    mach_program p = {.data = b.p, .size = b.n};
    const struct mach_header_64 *h = (const void *)b.p;
    if (b.n < sizeof *h || h->magic != MH_MAGIC_64 || h->filetype != MH_EXECUTE) die("not a 64-bit Mach-O program");
    uint8_t *at = b.p + sizeof *h;
    for (uint32_t i = 0; i < h->ncmds; i++, at += ((struct load_command *)at)->cmdsize) {
        uint32_t cmd = ((struct load_command *)at)->cmd;
        if (cmd == LC_MAIN) p.entry = (uint32_t)((struct entry_point_command *)at)->entryoff;
        if (cmd == LC_DYLD_CHAINED_FIXUPS) {
            const struct linkedit_data_command *c = (const void *)at;
            p.fixups = b.p + c->dataoff;
            p.fixups_size = c->datasize;
        }
        if (cmd != LC_SEGMENT_64) continue;
        struct segment_command_64 *s = (void *)at;
        if (is_named(s->segname, "__TEXT")) p.text = s;
        else if (is_named(s->segname, "__DATA")) p.writable = s;
        else if (is_named(s->segname, "__LINKEDIT")) p.linkedit = s;
        else if (!is_named(s->segname, "__PAGEZERO") && s->filesize) die("a segment that the launcher does not know");
        const struct section_64 *c = (const void *)(s + 1);
        for (uint32_t k = 0; k < s->nsects; k++, c++) {
            static const struct { const char *name; size_t where; } known[] = {
                {"__text", offsetof(mach_program, code)}, {"__stubs", offsetof(mach_program, stubs)}, {"__init_offsets", offsetof(mach_program, inits)},
                {"__unwind_info", offsetof(mach_program, unwind)}, {"__eh_frame", offsetof(mach_program, frames)}, {"__const", offsetof(mach_program, constants)},
            };
            range r = {(uint32_t)(c->addr - p.text->vmaddr), (uint32_t)c->size};
            for (size_t j = 0; j < sizeof known / sizeof *known; j++) if (is_named(s->segname, "__TEXT") && is_named(c->sectname, known[j].name)) memcpy((char *)&p + known[j].where, &r, sizeof r);
            if (is_named(c->sectname, "__thread_vars")) die("the launcher does not know thread variables");
            if (is_named(s->segname, "__TEXT") && (is_named(c->sectname, "__cstring") || !strncmp(c->sectname, "__literal", 9))) die("constants outside of __const, where the start would not find them");
        }
    }
    if (!p.text || !p.writable || !p.linkedit || !p.fixups || !p.entry || !p.code.size) die("a part of the program is missing");
    return p;
}

static int read_pointers(const mach_program *p, const uint8_t *image, uint32_t size, pointer **out) {
    const struct dyld_chained_fixups_header *h = (const void *)p->fixups;
    const struct dyld_chained_starts_in_image *all = (const void *)(p->fixups + h->starts_offset);
    if (h->imports_format != DYLD_CHAINED_IMPORT) die("unknown format of imports");
    pointer *list = need(sizeof(pointer) * (size / 8));
    int n = 0;
    for (uint32_t s = 0; s < all->seg_count; s++) {
        if (!all->seg_info_offset[s]) continue;
        const struct dyld_chained_starts_in_segment *c = (const void *)((const uint8_t *)all + all->seg_info_offset[s]);
        if (c->pointer_format != DYLD_CHAINED_PTR_64_OFFSET) die("unknown format of pointers");
        for (uint32_t i = 0; i < c->page_count; i++) {
            if (c->page_start[i] == DYLD_CHAINED_PTR_START_NONE) continue;
            uint32_t at = (uint32_t)c->segment_offset + i * c->page_size + c->page_start[i];
            for (uint32_t step = 1; step; at += step) {
                uint64_t v = load64(image + at);
                uint32_t import = v >> 63;
                if (import ? v >> 24 & 0x7ffffff : v >> 32 & 0x7ffff) die("a pointer with an addend or a tag");
                list[n++] = (pointer){at, import, (uint32_t)v & (import ? 0xffffff : 0xffffffff)};
                step = (v >> 51 & 0xfff) * 4;
            }
        }
    }
    *out = list;
    return n;
}

static void pack_macos(const char *in, const char *out, const char *cuts, const char *uses) {
    mach_program m = read_mach(in);
    uint32_t writable = (uint32_t)(m.writable->vmaddr - m.text->vmaddr);
    program p = {.page = 0x4000, .h = {.size = writable + (uint32_t)m.writable->vmsize, .writable = writable, .entry = m.entry, .inits = m.inits.at, .inits_size = m.inits.size}};
    p.image = need(p.h.size);
    memcpy(p.image, m.data + m.text->fileoff, m.text->filesize);
    memcpy(p.image + writable, m.data + m.writable->fileoff, m.writable->filesize);
    /* Nobody reads the load commands and the unwind tables. */
    memset(p.image, 0, m.code.at);
    memset(p.image + m.unwind.at, 0, m.unwind.size);
    memset(p.image + m.frames.at, 0, m.frames.size);
    p.code.at = m.code.at & ~(p.page - 1);
    p.code.size = m.stubs.at + m.stubs.size - p.code.at;
    p.calls = m.stubs;
    p.constants = (range){m.constants.at, writable - m.constants.at};

    pointer *pointers;
    int n = read_pointers(&m, p.image, p.h.size, &pointers);
    chain_pointers(&p, pointers, n);
    const struct dyld_chained_fixups_header *f = (const void *)m.fixups;
    int has_sigaction = 0;
    if (f->imports_count > MAX_IMPORTS) die("too many imports");
    for (uint32_t i = 0; i < f->imports_count; i++) {
        const char *name = (const char *)m.fixups + f->symbols_offset + (load32(m.fixups + f->imports_offset + 4 * i) >> 9) + 1;
        has_sigaction |= !strcmp(name, "sigaction");
        add_name(&p, name);
    }
    if (!has_sigaction) die("the program does not import sigaction, so it could take the faults on packed code away from the launcher");
    write_payload(&p, cuts, uses, out);
}

static void put_network(bytes *b, uint64_t v, int n) {
    while (n--) put(b, &(uint8_t){n < 8 ? (uint8_t)(v >> n * 8) : 0}, 1);
}

static void put_hash(bytes *b, const void *p, size_t n) {
    uint8_t hash[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(p, (CC_LONG)n, hash);
    put(b, hash, sizeof hash);
}

/* Drops the writable data, which is all zeros, and the symbols. */
static bytes strip_launcher(bytes in) {
    struct mach_header_64 h = *(const struct mach_header_64 *)in.p;
    uint32_t text = 0, linkedit = 0, end = 0, first_section = 0, count = h.ncmds;
    const uint8_t *at = in.p + sizeof h;
    bytes out = {0};
    if (h.magic != MH_MAGIC_64) die("the launcher is not a 64-bit Mach-O");
    put(&out, &h, sizeof h);
    for (h.ncmds = 0; count--; h.ncmds++) {
        struct load_command c = *(const struct load_command *)at;
        if (c.cmd == LC_SEGMENT_64) {
            struct segment_command_64 s = *(const struct segment_command_64 *)at;
            if (is_named(s.segname, "__TEXT")) {
                text = end = (uint32_t)s.filesize;
                first_section = ((const struct section_64 *)(at + sizeof s))->offset;
            } else if (is_named(s.segname, "__LINKEDIT")) {
                linkedit = (uint32_t)s.fileoff;
                s.fileoff = text;
            } else {
                s.fileoff = s.filesize = 0;
            }
            put(&out, &s, sizeof s);
            put(&out, at + sizeof s, c.cmdsize - sizeof s);
        } else if (c.cmd == LC_DYLD_INFO_ONLY) {
            uint32_t info[sizeof(struct dyld_info_command) / 4];
            memcpy(info, at, sizeof info);
            for (int k = 2; k < 12; k += 2) if (info[k]) { /* pairs of an offset and a size */
                info[k] -= linkedit - text;
                if (info[k] + info[k + 1] > end) end = info[k] + info[k + 1];
            }
            put(&out, info, sizeof info);
        } else if (c.cmd == LC_SYMTAB || c.cmd == LC_DYSYMTAB || c.cmd == LC_DATA_IN_CODE) {
            h.ncmds--;
        } else if (c.cmd == LC_LOAD_DYLINKER || c.cmd == LC_UUID || c.cmd == LC_BUILD_VERSION || c.cmd == LC_MAIN || c.cmd == LC_LOAD_DYLIB) {
            put(&out, at, c.cmdsize);
        } else {
            die("a load command that the packer does not know");
        }
        at += c.cmdsize;
    }
    if (!text || !linkedit) die("the launcher lacks a segment");
    for (uint32_t i = text; i < linkedit; i++) if (in.p[i]) die("the launcher has data that is not zero");
    h.sizeofcmds = (uint32_t)(out.n - sizeof h);
    if (out.n + sizeof(struct linkedit_data_command) > first_section) die("no room for the load commands");
    memcpy(out.p, &h, sizeof h);
    memset(in.p, 0, first_section);
    memcpy(in.p, out.p, out.n);
    out.n = 0;
    put(&out, in.p, text);
    put(&out, in.p + linkedit, end - text);
    put(&out, "\0\0\0\0\0\0\0", -end & 7);
    return out;
}

/* Adds an ad-hoc signature: a directory with the hashes of all pages, empty requirements and no certificate. */
static void sign(bytes *b) {
    static const char name[] = "typ0";
    uint32_t limit = (uint32_t)b->n, pages = (limit + PAGE - 1) / PAGE, hashes = ((88 + sizeof name + 7) & ~7u) + 2 * 32, size = hashes + pages * 32;
    uint32_t all = 36 + size + 12 + 8;
    struct mach_header_64 *h = (void *)b->p;
    struct segment_command_64 *text = NULL;
    struct linkedit_data_command command = {LC_CODE_SIGNATURE, sizeof command, limit, all};
    uint8_t *at = b->p + sizeof *h;
    for (uint32_t i = 0; i < h->ncmds; i++, at += ((struct load_command *)at)->cmdsize) {
        struct segment_command_64 *s = (void *)at;
        if (s->cmd == LC_SEGMENT_64 && is_named(s->segname, "__TEXT")) text = s;
        if (s->cmd != LC_SEGMENT_64 || !is_named(s->segname, "__LINKEDIT")) continue;
        s->filesize = limit + all - s->fileoff;
        s->vmsize = (s->filesize + PAGE - 1) & ~(PAGE - 1ull);
    }
    memcpy(at, &command, sizeof command);
    h->ncmds++;
    h->sizeofcmds += sizeof command;

    bytes d = {0}, s = {0};
    static const uint8_t requirements[] = {0xfa, 0xde, 0x0c, 0x01, 0, 0, 0, 12, 0, 0, 0, 0}, none[32];
    put_network(&d, 0xfade0c02, 4); /* the directory */
    put_network(&d, size, 4);
    put_network(&d, 0x20400, 4); /* version */
    put_network(&d, 2, 4);       /* ad-hoc */
    put_network(&d, hashes, 4);
    put_network(&d, 88, 4); /* where the name is */
    put_network(&d, 2, 4);  /* hashes before the pages: of the requirements and, none, of an Info.plist */
    put_network(&d, pages, 4);
    put_network(&d, limit, 4);
    put_network(&d, 32 << 24 | 2 << 16 | 14, 4); /* SHA-256, over pages of 1 << 14 */
    put_network(&d, 0, 24);
    put_network(&d, 0, 8);
    put_network(&d, text->filesize, 8);
    put_network(&d, 1, 8); /* the main program */
    put(&d, name, sizeof name);
    put_network(&d, 0, (int)(hashes - 64 - d.n));
    put_hash(&d, requirements, sizeof requirements);
    put(&d, none, sizeof none);
    for (uint32_t i = 0; i < limit; i += PAGE) put_hash(&d, b->p + i, limit - i < PAGE ? limit - i : PAGE);

    put_network(&s, 0xfade0cc0, 4); /* three parts: their kinds and places */
    put_network(&s, all, 4);
    put_network(&s, 3, 4);
    put_network(&s, 0, 4);
    put_network(&s, 36, 4);
    put_network(&s, 2, 4);
    put_network(&s, 36 + size, 4);
    put_network(&s, 0x10000, 4);
    put_network(&s, 36 + size + 12, 4);
    put(&s, d.p, d.n);
    put(&s, requirements, sizeof requirements);
    put_network(&s, 0xfade0b01, 4);
    put_network(&s, 8, 4);
    put(b, s.p, s.n);
}

static void finish_macos(const char *path) {
    bytes b = strip_launcher(read_file(path));
    sign(&b);
    write_file(path, &b);
}
#endif

/* ---- Linux ---- */
#include "linux.h"

enum { ELF_X86_64 = 62, ELF_ARM64 = 183, ELF_LOAD = 1, ELF_CAN_RUN = 1, ELF_CAN_WRITE = 2 };
typedef struct { uint8_t name[16]; uint16_t type, machine; uint32_t version; uint64_t entry, segments, sections; uint32_t flags; uint16_t size, segment_size, segment_count, section_size, section_count, names; } elf_header;
typedef struct { uint32_t type, flags; uint64_t offset, address, physical, size, memory, align; } elf_segment;

/* Nobody reads the sections of a program that runs. */
static bytes read_elf(const char *path) {
    bytes b = read_file(path);
    elf_header *h = (void *)b.p;
    if (b.n < sizeof *h || memcmp(h->name, "\177ELF\2\1", 6) || h->segment_size != sizeof(elf_segment)) die("not a 64-bit ELF program");
    const elf_segment *s = (const void *)(b.p + h->segments);
    size_t end = h->segments + h->segment_count * sizeof *s;
    for (int i = 0; i < h->segment_count; i++) if (s[i].type == ELF_LOAD && s[i].offset + s[i].size > end) end = s[i].offset + s[i].size;
    if (end > b.n) die("the program is cut off");
    h->sections = 0;
    h->section_count = h->names = 0;
    b.n = end;
    return b;
}

typedef struct { struct linux_block of[LINUX_BLOCKS]; block b[LINUX_BLOCKS]; int n; } linux_blocks;

static void add_linux_block(linux_blocks *l, const void *p, uint32_t at, uint32_t raw, uint32_t words) {
    if (l->n == LINUX_BLOCKS) die("too many blocks");
    l->of[l->n] = (struct linux_block){.at = at, .raw = raw, .words = words};
    l->b[l->n++] = (block){.bytes = p, .size = (int)(words ? words * 4 : raw), .unit = words ? 4 : 1};
}

static void add_linux_bytes(linux_blocks *l, const uint8_t *file, uint32_t from, uint32_t to) {
    uint32_t parts = (to - from + BLOCK_BYTES - 1) / BLOCK_BYTES;
    for (uint32_t i = 0; i < parts; i++) {
        uint32_t a = from + (to - from) / parts * i, b = i + 1 < parts ? from + (to - from) / parts * (i + 1) : to;
        add_linux_block(l, file + a, a, b - a, 0);
    }
}

static void pack_linux(const char *in, const char *out) {
    bytes file = read_elf(in), sections[SECTIONS], payload = {0};
    const elf_header *e = (const void *)file.p;
    const elf_segment *s = (const void *)(file.p + e->segments), *code = NULL, *data = NULL;
    for (int i = 0; i < e->segment_count; i++) if (s[i].type == ELF_LOAD) {
        if (s[i].flags & ELF_CAN_RUN) code = &s[i];
        if (s[i].flags & ELF_CAN_WRITE) data = &s[i];
    }
    if (!code || !data) die("the program lacks a segment");
    static linux_blocks l;
    struct linux_pack h = {.size = (uint32_t)file.n, .code = (uint32_t)code->address, .globals = (uint32_t)(data->address - code->address), .address = (uint32_t)(code->address - code->offset)};
    uint32_t from = (uint32_t)code->offset, to = from + (uint32_t)code->size;
    if (e->machine == ELF_X86_64) {
        static x86_table t;
        uint32_t *words = need(sizeof(uint32_t) * (size_t)(to - from + 16));
        int *starts = need(sizeof(int) * (size_t)(to - from + 16)), n = 0;
        t.layout = (struct x86_layout){h.code, h.globals};
        put_words(&t, file.p + from, (int)(to - from), h.code, words, starts);
        t.n = keep_common(&t);
        n = put_words(&t, file.p + from, (int)(to - from), h.code, words, starts);
        starts[n] = (int)(to - from);
        add_linux_block(&l, t.op, 0, (uint32_t)t.n * (uint32_t)sizeof *t.op, 0);
        add_linux_bytes(&l, file.p, 0, from);
        for (int a = 0, b; a < n; a = b) {
            for (b = a + BLOCK_WORDS < n ? a + BLOCK_WORDS : n; b < n && starts[b] == starts[b - 1]; b--) {}
            uint32_t at = from + (uint32_t)starts[a], raw = (uint32_t)(starts[b] - starts[a]);
            uint8_t *back = need(raw + 16);
            if (x86_assemble(t.op, &t.layout, words + a, (uint32_t)(b - a), back, raw, at + h.address) != back + raw || memcmp(back, file.p + at, raw)) die("a block does not assemble back");
            free(back);
            add_linux_block(&l, words + a, at, raw, (uint32_t)(b - a));
        }
    } else if (e->machine == ELF_ARM64) {
        to &= ~3u;
        add_linux_bytes(&l, file.p, 0, from);
        filter_arm64((uint32_t *)(void *)(file.p + from), from, (to - from) / 4);
        for (uint32_t a = from, b; a < to; a = b) {
            b = to - a > BLOCK_WORDS * 4 ? a + BLOCK_WORDS * 4 : to;
            add_linux_block(&l, file.p + a, a, b - a, (b - a) / 4);
        }
    } else {
        die("unknown processor");
    }
    add_linux_bytes(&l, file.p, to, h.size);

    compress(l.b, l.n, sections);
    uint32_t src = (uint32_t)(sizeof h + sizeof(struct linux_block) * (size_t)(l.n + 1));
    h.nblocks = (uint32_t)l.n;
    for (int i = 0; i < SECTIONS; i++) h.sections[i] = src, src += (uint32_t)sections[i].n;
    for (int i = 0; i < l.n; i++) l.of[i].src = src, src += (uint32_t)l.b[i].packed_size;
    put(&payload, &h, sizeof h);
    put(&payload, l.of, sizeof(struct linux_block) * (size_t)l.n);
    put(&payload, &(struct linux_block){.src = src}, sizeof(struct linux_block));
    for (int i = 0; i < SECTIONS; i++) put(&payload, sections[i].p, sections[i].n);
    for (int i = 0; i < l.n; i++) put(&payload, l.b[i].packed, l.b[i].packed_size);
    put(&payload, "\0\0\0", 4);
    write_file(out, &payload);
    fprintf(stderr, "%u bytes in %d blocks, and a model of %u, from %u\n", src, l.n, l.of[0].src - h.sections[0], h.size);
}

int main(int argc, char **argv) {
#ifdef __APPLE__
    if (argc == 6 && !strcmp(argv[1], "macos")) return pack_macos(argv[2], argv[3], argv[4], argv[5]), 0;
    if (argc == 3 && !strcmp(argv[1], "macos-finish")) return finish_macos(argv[2]), 0;
#endif
    if (argc == 4 && !strcmp(argv[1], "linux")) return pack_linux(argv[2], argv[3]), 0;
    if (argc == 3 && !strcmp(argv[1], "linux-finish")) return write_file(argv[2], &(bytes[]){read_elf(argv[2])}[0]), 0;
    die("wrong arguments");
}
