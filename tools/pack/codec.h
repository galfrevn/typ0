#include <compression.h>
#include <stddef.h>
#include <stdint.h>

static int unpack_block(const uint8_t *src, size_t n, uint8_t *dst, size_t raw) {
    return compression_decode_buffer(dst, raw, src, n, NULL, COMPRESSION_BROTLI) == raw;
}
