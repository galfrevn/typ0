/* What pack.c writes for macos.c. All places are offsets, in the image from its start and in the payload from the start of `struct pack`. */
#include <stdint.h>

enum {
    MAX_BLOCKS = 128,
    BLOCK_PAGES = 1,  /* the size of a block that unpacks fast */
    MIXED_PAGES = 8,  /* and the most that a mixed one has: the first use of any of it waits for all of it */
};

/* The groups of hot.txt: what an option needs, the first screen, the first keys, a first prompt, and the common tools. Those from PROMPT on are mixed
   (mix.h), as is the code that comes after them, by features. */
enum { OPTION, SCREEN, KEYS, PROMPT, TOOLS, GROUPS_AHEAD };

/* The image is code, then constants, then from `writable` on data. Block 0 is the data, blocks 1 and 2 the constants that the groups up to KEYS use.
   From CODE on come these groups, then the constants for the next two groups, those groups, the constants for the rest, and the rest. So a block of code
   may use the constants of all blocks before its own. Every block ends in the payload where the next one starts. */
enum { DATA, CONSTANTS, CODE = CONSTANTS + 2 };

/* Stands for the name of sigaction among the imports, as the launcher has its own. */
enum { OURS = 1 };

struct packed_block {
    uint32_t at, raw, src;
};

struct pack {
    uint32_t size, constants, writable;
    uint32_t entry, inits, inits_size;
    uint32_t pointers, names, names_end;
    uint32_t ahead[GROUPS_AHEAD]; /* where the blocks of each group end */
    uint32_t nblocks, mixed;      /* the first mixed block */
    uint32_t sections[3];         /* of the model */
    uint32_t mixer;               /* where mix_unpack is in the image */
    uint32_t classes, classes_size; /* the list for the mixer, packed as a block of bytes, up to the first block */
    struct packed_block blocks[];
};
