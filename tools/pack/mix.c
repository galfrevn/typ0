/* The decoder of mix.h, as the launcher calls it: with no library, and nothing else that it would need from the program. */
#include "mix.h"

void mix_unpack(const struct mix_work *work) {
    struct mixer *m = work->memory;
    mix_start(m);
    if (work->text) {
        mix_unpack_bytes(m, work->src, work->known_text, work->known, work->text, work->n);
        return;
    }
    mix_read_classes(m, work->classes, work->classes_end);
    mix_prime(m, work->words, work->class_of, work->known);
    mix_unpack_instructions(m, work->src, work->words + work->known, work->class_of + work->known, work->n);
}
