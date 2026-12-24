/* As much of <elf.h> as pack.c needs, as macOS has none. */
enum { ELF_X86_64 = 62, ELF_ARM64 = 183, ELF_LOAD = 1, ELF_TLS = 7, ELF_SYMBOLS = 2, ELF_RELOCATIONS = 4, ELF_NOTHING = 8, ELF_WRITABLE = 1, ELF_IN_MEMORY = 2, ELF_CODE = 4 };
typedef struct {
    uint8_t name[16];
    uint16_t type, machine;
    uint32_t version;
    uint64_t entry, segments, sections;
    uint32_t flags;
    uint16_t size, segment_size, segment_count, section_size, section_count, names;
} elf_header;
typedef struct { uint32_t type, flags; uint64_t offset, address, physical, size, memory, align; } elf_segment;
typedef struct { uint32_t name, type; uint64_t flags, address, offset, size; uint32_t link, info; uint64_t align, entry_size; } elf_section;
typedef struct { uint32_t name; uint8_t info, other; uint16_t section; uint64_t value, size; } elf_symbol;
typedef struct { uint64_t offset, info; int64_t addend; } elf_relocation;
