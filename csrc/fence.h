// What proc.c needs of fence.c. src/sandbox.blood decides what a fence allows; here the kernel gets to know it.
#ifndef FENCE_H
#define FENCE_H
#include <stddef.h>
#include <stdint.h>
struct fence;
const struct fence *fence_of(const uint8_t *text, size_t len);  // NULL when this system cannot enforce it
int fence_enter(const struct fence *f);  // in a forked child: only system calls. 0 ok, and then there is no way back
const char *fence_wrapper(const struct fence *f);  // macOS: the profile, when commands have to go through sandbox-exec
const char *fence_temp(void);  // macOS: "TMPDIR=..." for commands behind a fence, NULL to leave it
#endif
