#include <compression.h>
#include <dlfcn.h>
#include <libkern/OSCacheControl.h>
#include <mach-o/fixup-chains.h>
#include <mach-o/loader.h>
#include <pthread.h>
#include <pthread/qos.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/types.h>
#include <unistd.h>

#define MAX_BLOCKS 12
#define MAX_SPANS 3
#define MAX_THREADS 8

struct pack_span {
    uint32_t off;
    uint32_t len;
};

struct pack_block {
    uint32_t src;
    uint32_t comp;
    uint32_t dest;
    uint32_t raw;
};

struct pack_desc {
    uint32_t magic;
    uint32_t raw_size;
    uint32_t nblocks;
    uint32_t nspans;
    uint32_t threads;
    uint32_t pad[3];
    struct pack_span spans[MAX_SPANS];
    struct pack_block blocks[MAX_BLOCKS];
    uint32_t tail[2];
};

_Static_assert(sizeof(struct pack_desc) == 256, "pack descriptor size");

extern const struct pack_desc pack_desc;
extern const struct mach_header_64 _mh_execute_header;
extern const unsigned char payload_start[] __asm("section$start$__TEXT$__payload");

struct tlv_desc {
    void *(*func)(struct tlv_desc *);
    uintptr_t key;
    uintptr_t offset;
};

static pthread_key_t tls_key;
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
    char *base = pthread_getspecific(tls_key);
    if (!base) {
        base = calloc(1, tls_size);
        if (!base) _exit(127);
        if (tls_data) memcpy(base, tls_init, tls_data);
        pthread_setspecific(tls_key, base);
    }
    return base + desc->offset;
}

static void *bind_symbol(const char *name) {
    if (!strcmp(name, "__tlv_bootstrap")) return (void *)pack_tlv;
    void *sym = dlsym(RTLD_DEFAULT, name[0] == '_' ? name + 1 : name);
    if (!sym) _exit(127);
    return sym;
}

static void apply_fixups(uint8_t *map, const uint8_t *blob) {
    const struct dyld_chained_fixups_header *hdr = (const void *)blob;
    const struct dyld_chained_starts_in_image *image = (const void *)(blob + hdr->starts_offset);
    for (uint32_t seg = 0; seg < image->seg_count; seg++) {
        uint32_t off = image->seg_info_offset[seg];
        if (!off) continue;
        const struct dyld_chained_starts_in_segment *info = (const void *)((const uint8_t *)image + off);
        if (info->pointer_format != DYLD_CHAINED_PTR_64_OFFSET) _exit(127);
        for (uint32_t page = 0; page < info->page_count; page++) {
            uint16_t start = info->page_start[page];
            if (start == DYLD_CHAINED_PTR_START_NONE) continue;
            if (start & DYLD_CHAINED_PTR_START_MULTI) _exit(127);
            uint8_t *base = map + info->segment_offset + (uint64_t)page * info->page_size;
            uint64_t *loc = (uint64_t *)(base + start);
            for (;;) {
                uint64_t value = *loc;
                uint32_t next = (uint32_t)((value >> 51) & 0xFFF);
                if (value >> 63) {
                    const struct dyld_chained_import *imp =
                        (const void *)((const uint8_t *)(blob + hdr->imports_offset) +
                                       (value & 0xFFFFFF) * sizeof(struct dyld_chained_import));
                    if (hdr->imports_format != DYLD_CHAINED_IMPORT) _exit(127);
                    const char *name = (const char *)(blob + hdr->symbols_offset + imp->name_offset);
                    int8_t addend = (int8_t)((value >> 24) & 0xFF);
                    *loc = (uint64_t)bind_symbol(name) + addend;
                } else {
                    uint64_t target = value & (((uint64_t)1 << 36) - 1);
                    uint64_t high8 = (value >> 36) & 0xFF;
                    *loc = (uint64_t)(map + target) | (high8 << 56);
                }
                if (!next) break;
                loc = (uint64_t *)((uint8_t *)loc + next * 4);
            }
        }
    }
}

struct job {
    uint8_t *map;
    uintptr_t base;
    atomic_int next;
    atomic_int done;
    atomic_int fail;
};

static void decode_block(struct job *j, uint32_t i) {
    const struct pack_block *b = &pack_desc.blocks[i];
    if ((uint64_t)b->dest + b->raw > pack_desc.raw_size) {
        atomic_store(&j->fail, 1);
        return;
    }
    const void *src = (const void *)(payload_start + b->src);
    size_t got = compression_decode_buffer(j->map + b->dest, b->raw, src, b->comp, NULL, COMPRESSION_LZMA);
    if (got != b->raw) atomic_store(&j->fail, 1);
}

static void work_loop(struct job *j) {
    for (;;) {
        int i = atomic_fetch_add(&j->next, 1);
        if (i >= (int)pack_desc.nblocks) break;
        decode_block(j, (uint32_t)i);
        atomic_fetch_add(&j->done, 1);
    }
}

static void *worker_main(void *arg) {
    struct job *j = arg;
    work_loop(j);
    return NULL;
}

int main(int argc, char **argv, char **envp) {
    if (pack_desc.magic != 0x4b434150u || pack_desc.nblocks == 0 ||
        pack_desc.nblocks > MAX_BLOCKS || pack_desc.nspans > MAX_SPANS) {
        return 127;
    }
    size_t n = pack_desc.raw_size;
    for (uint32_t i = 0; i < pack_desc.nspans; i++) {
        const struct pack_span *s = &pack_desc.spans[i];
        if ((uint64_t)s->off + s->len > n) return 127;
    }
    for (uint32_t i = 0; i < pack_desc.nblocks; i++) {
        const struct pack_block *b = &pack_desc.blocks[i];
        if ((uint64_t)b->dest + b->raw > n || (uint64_t)b->src + b->comp > n) return 127;
    }
    const size_t page = 0x4000;
    size_t maplen = ((size_t)n + page - 1) & ~(page - 1);
    uint8_t *map = mmap(NULL, maplen, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (map == MAP_FAILED) return 127;

    struct job j;
    j.map = map;
    j.base = (uintptr_t)&_mh_execute_header;
    atomic_init(&j.next, 0);
    atomic_init(&j.done, 0);
    atomic_init(&j.fail, 0);

    uint32_t threads = pack_desc.threads;
    if (threads == 0) threads = 1;
    if (threads > MAX_THREADS) threads = MAX_THREADS;
    if (threads > pack_desc.nblocks) threads = pack_desc.nblocks;
    pthread_t tids[MAX_THREADS];
    pthread_attr_t attr;
    int made = 0;
    if (threads > 1 && pthread_attr_init(&attr) == 0) {
        pthread_attr_setstacksize(&attr, 128 * 1024);
        pthread_attr_set_qos_class_np(&attr, QOS_CLASS_USER_INTERACTIVE, 0);
        for (uint32_t i = 1; i < threads; i++) {
            if (pthread_create(&tids[made], &attr, worker_main, &j) == 0) made++;
        }
        pthread_attr_destroy(&attr);
    }
    work_loop(&j);
    for (int i = 0; i < made; i++) pthread_join(tids[i], NULL);
    if (atomic_load(&j.fail)) return 127;

    struct mach_header_64 *mh = (struct mach_header_64 *)map;
    if (mh->magic != MH_MAGIC_64 || mh->filetype != MH_EXECUTE) return 127;
    uint64_t text_vmaddr = 0, text_vmsize = 0;
    uint32_t fixup_off = 0;
    uint64_t entry_off = 0;
    uint64_t init_addr = 0, init_size = 0;
    uint64_t tls_addr = 0, tls_bss = 0;
    uint8_t *cmd_ptr = map + sizeof(struct mach_header_64);
    for (uint32_t c = 0; c < mh->ncmds; c++) {
        struct load_command *cmd = (struct load_command *)cmd_ptr;
        if (cmd->cmd == LC_SEGMENT_64) {
            struct segment_command_64 *seg = (struct segment_command_64 *)cmd;
            if (!strncmp(seg->segname, "__TEXT", 16)) {
                text_vmaddr = seg->vmaddr;
                text_vmsize = seg->vmsize;
            }
            struct section_64 *sec = (struct section_64 *)(seg + 1);
            for (uint32_t s = 0; s < seg->nsects; s++, sec++) {
                if (!strncmp(sec->sectname, "__init_offsets", 16)) {
                    init_addr = sec->addr;
                    init_size = sec->size;
                } else if (!strncmp(sec->sectname, "__thread_data", 16)) {
                    tls_addr = sec->addr;
                    tls_data = (size_t)sec->size;
                } else if (!strncmp(sec->sectname, "__thread_bss", 16)) {
                    tls_bss = sec->size;
                }
            }
        } else if (cmd->cmd == LC_DYLD_CHAINED_FIXUPS) {
            fixup_off = ((struct linkedit_data_command *)cmd)->dataoff;
        } else if (cmd->cmd == LC_MAIN) {
            entry_off = ((struct entry_point_command *)cmd)->entryoff;
        }
        cmd_ptr += cmd->cmdsize;
    }
    if (!text_vmaddr || !entry_off) return 127;
    uint8_t *blob = map + fixup_off;
    apply_fixups(map, blob);

    tls_size = tls_data + (size_t)tls_bss;
    tls_init = map + (tls_addr - text_vmaddr);
    if (pthread_key_create(&tls_key, free)) return 127;

    if (text_vmsize > maplen) text_vmsize = maplen;
    if (mprotect(map, (size_t)text_vmsize, PROT_READ | PROT_EXEC)) return 127;
    sys_icache_invalidate(map, (size_t)text_vmsize);

    if (init_size) {
        uint32_t *offs = (uint32_t *)(map + (init_addr - text_vmaddr));
        for (uint64_t i = 0; i < init_size / 4; i++) ((void (*)(void))(map + offs[i]))();
    }
    int (*entry)(int, char **, char **, char **) = (void *)(map + entry_off);
    return entry(argc, argv, envp, NULL);
}
