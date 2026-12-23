#include <compression.h>
#include <dlfcn.h>
#include <errno.h>
#include <libkern/OSCacheControl.h>
#include <mach-o/fixup-chains.h>
#include <mach-o/loader.h>
#include <pthread.h>
#include <pthread/qos.h>
#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

#define PACK_MAGIC 0x4b434150u
#define MAX_BLOCKS 64
#define MAX_IMPORTS 1024

struct pack_block {
    uint32_t comp;
    uint32_t dest;
    uint32_t raw;
};

struct pack_desc {
    uint32_t magic;
    uint32_t raw_size;
    uint32_t nblocks;
    uint32_t unused;
};

_Static_assert(sizeof(struct pack_desc) == 16, "pack descriptor size");
_Static_assert(sizeof(struct pack_block) == 12, "pack block size");

extern const unsigned char payload_start[] __asm("section$start$__TEXT$__payload");
extern const unsigned char payload_end[] __asm("section$end$__TEXT$__payload");

struct tlv_desc {
    void *(*func)(struct tlv_desc *);
    uintptr_t key;
    uintptr_t offset;
};

static void *tls_base;
static const void *tls_init;
static size_t tls_data;
static size_t tls_size;

void *pack_tlv_slow(struct tlv_desc *desc);

__asm__(
    ".text\n"
    ".p2align 2\n"
    ".globl _pack_tlv\n"
    "_pack_tlv:\n"
    "sub sp, sp, #432\n"
    "stp x1, x2, [sp, #0]\n"
    "stp x3, x4, [sp, #16]\n"
    "stp x5, x6, [sp, #32]\n"
    "stp x7, x8, [sp, #48]\n"
    "stp x9, x10, [sp, #64]\n"
    "stp x11, x12, [sp, #80]\n"
    "stp x13, x14, [sp, #96]\n"
    "stp x15, x16, [sp, #112]\n"
    "stp x17, x18, [sp, #128]\n"
    "mrs x9, nzcv\n"
    "str x9, [sp, #144]\n"
    "stp q0, q1, [sp, #160]\n"
    "stp q2, q3, [sp, #176]\n"
    "stp q4, q5, [sp, #192]\n"
    "stp q6, q7, [sp, #208]\n"
    "stp q8, q9, [sp, #224]\n"
    "stp q10, q11, [sp, #240]\n"
    "stp q12, q13, [sp, #256]\n"
    "stp q14, q15, [sp, #272]\n"
    "stp q16, q17, [sp, #288]\n"
    "stp q18, q19, [sp, #304]\n"
    "stp q20, q21, [sp, #320]\n"
    "stp q22, q23, [sp, #336]\n"
    "stp q24, q25, [sp, #352]\n"
    "stp q26, q27, [sp, #368]\n"
    "stp q28, q29, [sp, #384]\n"
    "stp q30, q31, [sp, #400]\n"
    "stp x29, x30, [sp, #416]\n"
    "bl _pack_tlv_slow\n"
    "ldp x29, x30, [sp, #416]\n"
    "ldp q30, q31, [sp, #400]\n"
    "ldp q28, q29, [sp, #384]\n"
    "ldp q26, q27, [sp, #368]\n"
    "ldp q24, q25, [sp, #352]\n"
    "ldp q22, q23, [sp, #336]\n"
    "ldp q20, q21, [sp, #320]\n"
    "ldp q18, q19, [sp, #304]\n"
    "ldp q16, q17, [sp, #288]\n"
    "ldp q14, q15, [sp, #272]\n"
    "ldp q12, q13, [sp, #256]\n"
    "ldp q10, q11, [sp, #240]\n"
    "ldp q8, q9, [sp, #224]\n"
    "ldp q6, q7, [sp, #208]\n"
    "ldp q4, q5, [sp, #192]\n"
    "ldp q2, q3, [sp, #176]\n"
    "ldp q0, q1, [sp, #160]\n"
    "ldr x9, [sp, #144]\n"
    "msr nzcv, x9\n"
    "ldp x17, x18, [sp, #128]\n"
    "ldp x15, x16, [sp, #112]\n"
    "ldp x13, x14, [sp, #96]\n"
    "ldp x11, x12, [sp, #80]\n"
    "ldp x9, x10, [sp, #64]\n"
    "ldp x7, x8, [sp, #48]\n"
    "ldp x5, x6, [sp, #32]\n"
    "ldp x3, x4, [sp, #16]\n"
    "ldp x1, x2, [sp, #0]\n"
    "add sp, sp, #432\n"
    "ret\n"
);

extern void *pack_tlv(void *desc);

void *pack_tlv_slow(struct tlv_desc *desc) {
    uint8_t *base = tls_base;
    if (!base) {
        if (!tls_size) _exit(127);
        base = mmap(NULL, tls_size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
        if (base == MAP_FAILED) _exit(127);
        const uint8_t *src = tls_init;
        for (size_t i = 0; i < tls_data; i++) base[i] = src[i];
        tls_base = base;
    }
    return base + desc->offset;
}

static uint64_t name_word(const char *p) {
    uint64_t v;
    __builtin_memcpy(&v, p, 8);
    return v;
}

static int name_is_text(const char *p) {
    return name_word(p) == 0x0000545845545f5fULL && name_word(p + 8) == 0;
}

static int name_is_init_offsets(const char *p) {
    return name_word(p) == 0x6f5f74696e695f5fULL &&
           name_word(p + 8) == 0x0000737465736666ULL;
}

static int name_is_thread_data(const char *p) {
    return name_word(p) == 0x6461657268745f5fULL &&
           name_word(p + 8) == 0x000000617461645fULL;
}

static int name_is_thread_bss(const char *p) {
    return name_word(p) == 0x6461657268745f5fULL &&
           name_word(p + 8) == 0x000000007373625fULL;
}

static int name_is_tlv_bootstrap(const char *p) {
    return name_word(p) == 0x6f625f766c745f5fULL &&
           name_word(p + 8) == 0x007061727473746fULL;
}

static void *bind_symbol(const char *name) {
    if (name_is_tlv_bootstrap(name)) return (void *)pack_tlv;
    void *sym = dlsym(RTLD_DEFAULT, name[0] == '_' ? name + 1 : name);
    if (!sym) _exit(127);
    return sym;
}

static int resolve_imports(const uint8_t *blob, size_t len, void **bound,
                           uint32_t *nimports_out) {
    if (len < sizeof(struct dyld_chained_fixups_header)) return 0;
    const struct dyld_chained_fixups_header *hdr = (const void *)blob;
    if (hdr->imports_format != DYLD_CHAINED_IMPORT) return 0;
    if (hdr->imports_count > MAX_IMPORTS) return 0;
    if (hdr->starts_offset > len) return 0;
    if (hdr->imports_offset > len ||
        (size_t)hdr->imports_count * sizeof(struct dyld_chained_import) >
            len - hdr->imports_offset) return 0;
    if (hdr->symbols_offset >= len) return 0;
    const uint8_t *imports = blob + hdr->imports_offset;
    const char *syms = (const char *)(blob + hdr->symbols_offset);
    size_t symcap = len - hdr->symbols_offset;
    for (uint32_t i = 0; i < hdr->imports_count; i++) {
        uint32_t w;
        __builtin_memcpy(&w, imports + (size_t)i * 4, 4);
        uint32_t off = w >> 9;
        if (off >= symcap) return 0;
        size_t k = off;
        while (k < symcap && syms[k]) k++;
        if (k >= symcap) return 0;
        bound[i] = bind_symbol(syms + off);
    }
    *nimports_out = hdr->imports_count;
    return 1;
}

static int apply_fixups(uint8_t *map, size_t maplen, const uint8_t *blob,
                        size_t len, void *const *bound, uint32_t nimports) {
    if (len < sizeof(struct dyld_chained_fixups_header)) return 0;
    const struct dyld_chained_fixups_header *hdr = (const void *)blob;
    if (hdr->imports_format != DYLD_CHAINED_IMPORT) return 0;
    if (hdr->starts_offset > len || len - hdr->starts_offset < 4) return 0;
    const uint8_t *start_bytes = blob + hdr->starts_offset;
    const struct dyld_chained_starts_in_image *image = (const void *)start_bytes;
    if ((size_t)image->seg_count * 4 > len - hdr->starts_offset - 4) return 0;
    uint64_t steps = 0;
    for (uint32_t seg = 0; seg < image->seg_count; seg++) {
        uint32_t off = image->seg_info_offset[seg];
        if (!off) continue;
        if (off > len - hdr->starts_offset || len - hdr->starts_offset - off < 22) return 0;
        const struct dyld_chained_starts_in_segment *info =
            (const void *)(start_bytes + off);
        if (info->pointer_format != DYLD_CHAINED_PTR_64_OFFSET) return 0;
        if ((size_t)info->page_count * 2 > len - hdr->starts_offset - off - 22) return 0;
        for (uint32_t page = 0; page < info->page_count; page++) {
            uint16_t start = info->page_start[page];
            if (start == DYLD_CHAINED_PTR_START_NONE) continue;
            if (start & DYLD_CHAINED_PTR_START_MULTI) return 0;
            uint64_t base = info->segment_offset +
                            (uint64_t)page * info->page_size + start;
            if (base + 8 > maplen) return 0;
            uint64_t *loc = (uint64_t *)(map + base);
            for (;;) {
                if (++steps > maplen / 4) return 0;
                uint64_t value = *loc;
                uint32_t next = (uint32_t)((value >> 51) & 0xFFF);
                if (value >> 63) {
                    uint32_t idx = (uint32_t)(value & 0xFFFFFF);
                    if (idx >= nimports) return 0;
                    int8_t addend = (int8_t)((value >> 24) & 0xFF);
                    *loc = (uint64_t)bound[idx] + addend;
                } else {
                    uint64_t target = value & (((uint64_t)1 << 36) - 1);
                    if (target >= maplen) return 0;
                    uint64_t high8 = (value >> 36) & 0xFF;
                    *loc = (uint64_t)(map + target) | (high8 << 56);
                }
                if (!next) break;
                loc = (uint64_t *)((uint8_t *)loc + next * 4);
            }
        }
    }
    return 1;
}

/* How far the unpacking is, in the page after the image. */
enum { STARTED, FIXUPS_READY, READY, FAILED };

struct job {
    uint8_t *map;
    const uint8_t *payload;
    const struct pack_block *blocks;
    const uint32_t *src;
    uint32_t nblocks;
    atomic_int next;
    atomic_int fail;
    atomic_int *state;
};

/* The packer turns the targets of bl and adrp into absolute ones, which repeat and so compress. This undoes it. */
static void unfilter(uint8_t *map, uint32_t from, uint32_t len) {
    uint32_t end = (from + len) & ~3u;
    for (uint32_t pc = (from + 3) & ~3u; pc < end; pc += 4) {
        uint32_t *at = (uint32_t *)(map + pc), w = *at;
        if (w >> 26 == 0x25) {
            *at = 0x94000000u | ((w - (pc >> 2)) & 0x03ffffffu);
        } else if ((w & 0x9f000000u) == 0x90000000u) {
            uint32_t page = ((w >> 29) & 3) | ((w >> 3) & 0x1ffffcu);
            page -= pc >> 12;
            *at = (w & 0x9f00001fu) | (page & 3) << 29 | (page & 0x1ffffcu) << 3;
        }
    }
}

static int decode(const struct job *j, uint32_t i) {
    const struct pack_block *b = &j->blocks[i];
    return compression_decode_buffer(j->map + b->dest, b->raw, j->payload + j->src[i],
                                     b->comp, NULL, COMPRESSION_BROTLI) == b->raw;
}

static void *work(void *arg) {
    struct job *j = arg;
    for (;;) {
        uint32_t i = (uint32_t)atomic_fetch_add(&j->next, 1);
        if (i >= j->nblocks) return NULL;
        if (decode(j, i)) unfilter(j->map, j->blocks[i].dest, j->blocks[i].raw);
        else atomic_store(&j->fail, 1);
    }
}

/* Block 0 holds the fixups; the parent looks its symbols up while the others unpack. */
static void unpack(struct job *j) {
    pthread_t tids[MAX_BLOCKS];
    pthread_attr_t attr;
    pthread_attr_init(&attr);
    pthread_attr_set_qos_class_np(&attr, QOS_CLASS_USER_INTERACTIVE, 0);
    uint32_t made = 0;
    for (uint32_t i = 2; i < j->nblocks; i++) {
        if (pthread_create(&tids[made], &attr, work, j) == 0) made++;
    }
    atomic_store(j->state, decode(j, 0) ? FIXUPS_READY : FAILED);
    work(j);
    for (uint32_t i = 0; i < made; i++) pthread_join(tids[i], NULL);
    if (atomic_load(&j->fail)) atomic_store(j->state, FAILED);
    else if (atomic_load(j->state) == FIXUPS_READY) atomic_store(j->state, READY);
}

/* Waits less than a millisecond, so it spins; the child is looked at now and then in case it died. */
static int wait_for(atomic_int *state, int wanted, pid_t child) {
    for (uint32_t spins = 1;; spins++) {
        int now = atomic_load(state);
        if (now == FAILED) return 0;
        if (now >= wanted) return 1;
        if (spins % 65536 == 0 && waitpid(child, NULL, WNOHANG) == child) return atomic_load(state) == READY;
        __asm__ volatile("yield");
    }
}

struct raw_info {
    uint64_t text_vmaddr;
    uint64_t text_vmsize;
    uint64_t entry_off;
    uint64_t init_addr;
    uint64_t init_size;
    uint64_t tls_addr;
    uint64_t tls_data;
    uint64_t tls_bss;
    uint32_t fixup_off;
    uint32_t fixup_size;
};

static int parse_macho(uint8_t *map, size_t maplen, struct raw_info *ri) {
    if (maplen < sizeof(struct mach_header_64)) return 0;
    struct mach_header_64 *mh = (struct mach_header_64 *)map;
    if (mh->magic != MH_MAGIC_64 || mh->filetype != MH_EXECUTE) return 0;
    if (mh->sizeofcmds > maplen - sizeof(*mh)) return 0;
    const uint8_t *p = map + sizeof(*mh);
    const uint8_t *end = p + mh->sizeofcmds;
    for (uint32_t c = 0; c < mh->ncmds; c++) {
        if ((size_t)(end - p) < sizeof(struct load_command)) return 0;
        const struct load_command *cmd = (const void *)p;
        if (cmd->cmdsize < sizeof(*cmd) || cmd->cmdsize > (size_t)(end - p)) return 0;
        if (cmd->cmd == LC_SEGMENT_64) {
            if (cmd->cmdsize < sizeof(struct segment_command_64)) return 0;
            const struct segment_command_64 *seg = (const void *)cmd;
            if (cmd->cmdsize < sizeof(*seg) +
                (size_t)seg->nsects * sizeof(struct section_64)) return 0;
            if (name_is_text(seg->segname)) {
                ri->text_vmaddr = seg->vmaddr;
                ri->text_vmsize = seg->vmsize;
            }
            const struct section_64 *sec = (const struct section_64 *)(seg + 1);
            for (uint32_t s = 0; s < seg->nsects; s++, sec++) {
                if (name_is_init_offsets(sec->sectname)) {
                    ri->init_addr = sec->addr;
                    ri->init_size = sec->size;
                } else if (name_is_thread_data(sec->sectname)) {
                    ri->tls_addr = sec->addr;
                    ri->tls_data = sec->size;
                } else if (name_is_thread_bss(sec->sectname)) {
                    ri->tls_bss = sec->size;
                }
            }
        } else if (cmd->cmd == LC_DYLD_CHAINED_FIXUPS) {
            if (cmd->cmdsize < sizeof(struct linkedit_data_command)) return 0;
            const struct linkedit_data_command *ld = (const void *)cmd;
            ri->fixup_off = ld->dataoff;
            ri->fixup_size = ld->datasize;
        } else if (cmd->cmd == LC_MAIN) {
            if (cmd->cmdsize < sizeof(struct entry_point_command)) return 0;
            const struct entry_point_command *ep = (const void *)cmd;
            ri->entry_off = ep->entryoff;
        }
        p += cmd->cmdsize;
    }
    return ri->text_vmaddr && ri->entry_off && ri->fixup_off;
}

int main(int argc, char **argv, char **envp) {
    const uint8_t *payload = payload_start;
    size_t plen = (size_t)(payload_end - payload_start);
    if (plen < sizeof(struct pack_desc)) return 127;
    const struct pack_desc *desc = (const void *)payload;
    if (desc->magic != PACK_MAGIC || desc->nblocks == 0 ||
        desc->nblocks > MAX_BLOCKS) return 127;
    uint32_t nblocks = desc->nblocks;
    size_t hdr_len = sizeof(*desc) + (size_t)nblocks * sizeof(struct pack_block);
    if (hdr_len > plen) return 127;
    const struct pack_block *blocks = (const void *)(payload + sizeof(*desc));
    uint32_t src_off[MAX_BLOCKS];
    uint64_t cur = hdr_len;
    for (uint32_t i = 0; i < nblocks; i++) {
        const struct pack_block *b = &blocks[i];
        if (!b->comp || !b->raw || b->dest > desc->raw_size ||
            b->raw > desc->raw_size - b->dest) return 127;
        if (cur > plen || b->comp > plen - cur) return 127;
        src_off[i] = (uint32_t)cur;
        cur += b->comp;
    }
    const size_t page = 0x4000;
    size_t maplen = ((size_t)desc->raw_size + page - 1) & ~(page - 1);
    uint8_t *map = mmap(NULL, maplen + page, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANON, -1, 0);
    if (map == MAP_FAILED) return 127;

    struct job j = {map, payload, blocks, src_off, nblocks, 1, 0, (atomic_int *)(map + maplen)};
    /* A child unpacks: the megabyte that the decoders keep goes away with it. The program reaps it. */
    pid_t child = fork();
    if (child <= 0) unpack(&j);
    if (child == 0) _exit(0);
    const struct pack_block *fb = &blocks[0];
    const uint8_t *blob = map + fb->dest;
    void *bound[MAX_IMPORTS];
    uint32_t nimports = 0;
    if (!wait_for(j.state, FIXUPS_READY, child)) return 127;
    if (!resolve_imports(blob, fb->raw, bound, &nimports)) return 127;
    if (!wait_for(j.state, READY, child)) return 127;
    while (waitpid(child, NULL, 0) < 0 && errno == EINTR) {}
    sys_icache_invalidate(map, maplen);

    struct raw_info ri = {0};
    if (!parse_macho(map, maplen, &ri)) return 127;
    if (ri.fixup_off != fb->dest || ri.fixup_size > fb->raw) return 127;
    if (!apply_fixups(map, maplen, blob, fb->raw, bound, nimports)) return 127;

    tls_size = (size_t)ri.tls_data + (size_t)ri.tls_bss;
    tls_init = map + (ri.tls_addr - ri.text_vmaddr);
    tls_data = (size_t)ri.tls_data;

    if (ri.text_vmsize > maplen) ri.text_vmsize = maplen;
    if (mprotect(map, (size_t)ri.text_vmsize, PROT_READ | PROT_EXEC)) return 127;

    if (ri.init_size) {
        const uint32_t *offs = (const uint32_t *)(map + (ri.init_addr - ri.text_vmaddr));
        for (uint64_t i = 0; i < ri.init_size / 4; i++) {
            ((void (*)(void))(map + offs[i]))();
        }
    }
    int (*entry)(int, char **, char **, char **) = (void *)(map + ri.entry_off);
    return entry(argc, argv, envp, NULL);
}
