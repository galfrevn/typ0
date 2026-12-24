/* With -DRECORD the launcher writes down which functions run, for hot.sh. The first instruction of each becomes a branch to an address of its own
   where nothing is, and the fault puts the instruction back. */
#include <fcntl.h>
#include <stdlib.h>
#include <sys/stat.h>

/* The file that RECORD names. record.c fills in `at`, the launcher the rest. */
struct record {
    uint32_t at, ran, first;
};

static struct record *records;

static void record_write(uint32_t at, uint32_t instruction) {
    uint8_t *page = image + (at & ~(PAGE - 1));
    protect(page, PAGE, PROT_READ | PROT_WRITE);
    *(uint32_t *)(image + at) = instruction;
    __asm__ volatile("dc cvau, %0\ndsb ish\nic ivau, %0\ndsb ish\nisb" :: "r"(image + at));
    protect(page, PAGE, PROT_READ | PROT_EXEC);
}

static void record_start(void) {
    struct stat file;
    int fd = open(getenv("RECORD"), O_RDWR | O_CLOEXEC);
    if (fd < 0 || fstat(fd, &file)) __builtin_trap();
    records = mmap(NULL, (size_t)file.st_size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (records == MAP_FAILED || file.st_size / 12 > RECORD_ROOM / 4) __builtin_trap();
    for (uint32_t i = 0; i < file.st_size / 12; i++) {
        records[i].first = *(uint32_t *)(image + records[i].at);
        record_write(records[i].at, 0x14000000u | (((pack.size - records[i].at) / 4 + i) & 0x03ffffffu));
    }
}

/* Any thread may get here, also two for the same function: they write the same. */
static int record_hit(uint64_t at, void *context) {
    if (at < pack.size || at >= pack.size + RECORD_ROOM) return 0;
    struct record *r = &records[(at - pack.size) / 4];
    r->ran = 1;
    record_write(r->at, r->first);
    ((ucontext_t *)context)->uc_mcontext->__ss.__pc = (uint64_t)image + r->at;
    return 1;
}
