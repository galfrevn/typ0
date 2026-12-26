/* What pack.c writes for linux.c: the program file in blocks. Places are offsets, in the file and in the payload. */
#include <stdint.h>

/* Copies stay within a block. Use one large code block per x86 thread and two smaller ones per ARM thread. */
enum { X86_64_THREADS = 3, ARM64_THREADS = 4, BLOCK_WORDS = 1 << 17, BLOCK_BYTES = 1 << 17, LINUX_BLOCKS = 128 };

/* In a block of code `words` says how many instructions, or words of x86.h, unpack to its `raw` bytes; it is 0 in a block of bytes.
   For x86-64 block 0 is not of the file but the operations of x86.h. */
struct linux_block {
    uint32_t at, raw, src, words;
};

struct linux_pack {
    uint32_t size, nblocks;
    uint32_t sections[3]; /* of the model; each ends where the next one starts, and so do the blocks */
    uint32_t code, globals, address; /* for x86-64: see x86_layout, and how far addresses of code are from offsets */
    struct linux_block blocks[];
};
