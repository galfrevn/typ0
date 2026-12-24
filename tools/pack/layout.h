/* What pack.c writes for the launchers. All places are offsets, in the image from its start and in the payload from the start of `struct pack`. */
#include <stdint.h>

enum { MAX_BLOCKS = 128, MAX_IMPORTS = 256 };
#if defined(__x86_64__) || defined(PACK_X86_64)
#define PAGE 0x1000u /* blocks start on pages of this size */
#else
#define PAGE 0x4000u
#endif

/* The groups of hot.txt: what an option needs, the first screen, the first keys, a first prompt with its answer, and the common tools. These are mixed
   (mix.h), as is the code that comes after them, by features. */
enum { OPTION, SCREEN, KEYS, PROMPT, TOOLS, GROUPS_AHEAD };

/* The image is, in the order of the system, code, constants and data. Block 0 is the data; for x86-64 the operations of x86.h come next. Then the
   constants that the groups up to KEYS use, in two halves, and from CODE on the code: first its last page, which has the calls to libraries, then
   these groups. Then the constants for PROMPT and that group, the same for TOOLS, and the same for the rest. So a block of code may use the constants
   of all blocks before its own. Every block ends in the payload where the next one starts. */
enum { DATA, CONSTANTS, CODE = CONSTANTS + 2 };

/* Lists have zeros at their end, as a block of bytes needs room for whole rounds of literals. */
#define LIST_ROOM(n) (((n) + LITERAL_ROUND - 1) / LITERAL_ROUND * LITERAL_ROUND)

/* These stand for names among the imports, as the launchers have their own. */
enum { OUR_SIGACTION = 1, OUR_THREAD, OURS_END };

struct packed_block {
    uint32_t at, raw, src;
    uint32_t words; /* of code: the instructions, or the words of x86.h */
    uint32_t check; /* check_of what is in the image when the block is ready */
};

/* Two sums, so that the order counts too. Reads up to 7 bytes after the end: a block ends with its last page, and nothing but zeros is there. */
static inline uint32_t check_of(const uint8_t *p, uint32_t size) {
    uint64_t sum = 0, sums = 0, v;
    for (const uint8_t *end = p + size; p < end; p += 8) {
        __builtin_memcpy(&v, p, 8);
        sums += sum += v;
    }
    return (uint32_t)((sum + sums * 0x9E3779B97F4A7C15ull) >> 32);
}

/* x86-64: the bytes of an instruction that starts in the block before, and the words of one that goes on in the next. */
struct block_ends {
    uint8_t head, tail, first[14];
};

struct pack {
    uint32_t size, writable;           /* of the image, and where its data starts */
    uint32_t constants, constants_end; /* the ones that are there from the start */
    uint32_t entry, inits, inits_size;
    uint32_t pointers, names, names_end;
    uint32_t code, globals;       /* x86-64: see x86_layout */
    uint32_t ahead[GROUPS_AHEAD]; /* where the blocks of each group end */
    uint32_t needed;              /* the blocks before this one are there when the program starts */
    uint32_t nblocks, mixed;      /* and the first mixed one */
    uint32_t learned, learned_end; /* the blocks of code that the mixer learns from */
    uint32_t mixer;               /* where mix_unpack is in the image */
    uint32_t sections[3];         /* of the model */
    uint32_t operations, operations_size; /* x86-64: a block of bytes, up to the classes */
    uint32_t classes, classes_size;       /* the list for the mixer, a block of bytes, up to the first block */
    uint32_t ends;                        /* x86-64: a list of block_ends, for each block */
    struct packed_block blocks[];
};
