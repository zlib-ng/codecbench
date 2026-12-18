/* codecs/rattle.h -- Rattle whole-buffer codec backend
 * Copyright (C) 2026 Nathan Moinvaziri
 * For conditions of distribution and use, see copyright notice in zlib.h
 *
 * Calls the raw deflate and inflate of the verified zlib in Rattle's
 * examples/zlib, through the C exports in rattle/src/lib.rt. The image is
 * joined with the variant's code after linking, see scripts/rattle_kit.sh.
 * Only compiled when BENCH_RATTLE selects this backend.
 */
#ifndef BENCHMARK_CODECS_RATTLE_H
#define BENCHMARK_CODECS_RATTLE_H

#include <stddef.h>
#include <stdint.h>

/* Each Rattle slice is a pointer and a length in C */
extern "C" {
size_t rattle_deflate(const uint8_t *data, size_t data_len, uint8_t level, uint8_t *out, size_t out_len);
size_t rattle_inflate(const uint8_t *in, size_t in_len, uint8_t *out, size_t out_len);
}

struct rattle_codec_compressor {
    uint8_t level;

    bool init(int level) {
        this->level = (uint8_t)level;
        return level >= 0 && level <= 10;
    }

    /* Stored blocks of at most 65535 bytes, 5 header bytes each */
    size_t bound(size_t in_size) {
        return in_size + 5 * (in_size / 65535 + 1);
    }

    /* Returns compressed size, 0 on failure */
    size_t compress(const uint8_t *in, size_t in_size, uint8_t *out, size_t out_size) {
        return rattle_deflate(in, in_size, level, out, out_size);
    }

    void end() {}
};

struct rattle_codec_decompressor {
    bool init() {
        return true;
    }

    /* Returns decompressed size, 0 on failure */
    size_t decompress(const uint8_t *in, size_t in_size, uint8_t *out, size_t out_size) {
        return rattle_inflate(in, in_size, out, out_size);
    }

    void end() {}
};

/* Level 0 stores, 1 to 10 compress */
#define CODEC_LEVELS { 0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 }

typedef rattle_codec_compressor   codec_compressor;
typedef rattle_codec_decompressor codec_decompressor;

#endif
