/* probe.c -- checks the Rattle exports round trip before codecbench links them
 * Copyright (C) 2026 Nathan Moinvaziri
 * For conditions of distribution and use, see copyright notice in zlib.h
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

size_t rattle_deflate(const uint8_t *data, size_t data_len, uint8_t level, uint8_t *out, size_t out_len);
size_t rattle_inflate(const uint8_t *in, size_t in_len, uint8_t *out, size_t out_len);

int main(void) {
    enum { SIZE = 1 << 20 };
    size_t bound = SIZE + 5 * (SIZE / 65535 + 1);
    uint8_t *data = malloc(SIZE), *packed = malloc(bound), *back = malloc(SIZE);
    if (!data || !packed || !back)
        return 1;

    /* Text-like input with repeats at many distances */
    uint32_t seed = 1;
    for (size_t i = 0; i < SIZE; i++) {
        seed = seed * 1103515245 + 12345;
        data[i] = (seed >> 16) % 7 ? (uint8_t)('a' + (seed >> 20) % 16) : data[i / 2];
    }

    for (int level = 0; level <= 10; level++) {
        size_t len = rattle_deflate(data, SIZE, (uint8_t)level, packed, bound);
        size_t got = rattle_inflate(packed, len, back, SIZE);
        if (len == 0 || got != SIZE || memcmp(data, back, SIZE) != 0) {
            fprintf(stderr, "level %d: %zu bytes, %zu back\n", level, len, got);
            return 2;
        }
        printf("level %d: %zu bytes\n", level, len);
    }
    if (rattle_deflate(data, SIZE, 6, packed, SIZE) != 0)
        return 3;
    return 0;
}
