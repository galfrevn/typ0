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
    /* Of those it needs the last four from now on, and what it unpacks can take the place of the others. */
    for (int32_t i = -4; i < 0; i++) {
        work->words[i] = work->words[(int32_t)work->known + i];
        work->class_of[i] = work->class_of[(int32_t)work->known + i];
    }
    mix_unpack_instructions(m, work->src, work->words, work->class_of, work->n);
}
