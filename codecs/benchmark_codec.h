/* benchmark_codec.h -- codec backend selection for the codec benchmarks
 * Copyright (C) 2026 Nathan Moinvaziri
 * For conditions of distribution and use, see copyright notice in zlib.h
 *
 * Selects one whole-buffer codec backend at compile time and exposes it as
 * codec_compressor / codec_decompressor with the level set it supports. The
 * zlib-ng reference codec is always available for producing and verifying the
 * streams every backend shares. Include after the zlib-ng headers.
 */
#ifndef BENCHMARK_CODEC_H
#define BENCHMARK_CODEC_H

/* Reference codec plus reference_compress() / verify_compressed(), always
   compiled regardless of which backend is benchmarked. */
#include "zlib_ng.h"

#if defined(BENCH_LIBDEFLATE)
#  include "libdeflate.h"
#elif defined(BENCH_ISAL)
#  include "isal.h"
#elif defined(BENCH_SLZ)
#  include "slz.h"
#elif defined(BENCH_CHROMIUM_ZLIB)
#  include "chromium_zlib.h"
#elif defined(BENCH_MADLER_ZLIB)
#  include "madler_zlib.h"
#elif defined(BENCH_ZLIB_RS)
#  include "zlib_rs.h"
#elif defined(BENCH_MINIZ)
#  include "miniz_codec.h"
#elif defined(BENCH_ZSTD)
#  include "zstd_codec.h"
#elif defined(BENCH_LIBCOMPRESSION)
#  include "libcompression.h"
#elif defined(BENCH_RATTLE)
#  include "rattle.h"
#else
/* zlib-ng is both the reference and the default backend. */
typedef zng_codec_compressor   codec_compressor;
typedef zng_codec_decompressor codec_decompressor;
#define CODEC_HAS_CHUNKED_INFLATE 1
#  define CODEC_LEVELS { 0, 1, 2, 3, 4, 5, 6, 7, 8, 9 }
/* Deflate strategies from the zlib API, also declared by the stock zlib
   backends. libdeflate, isal, and slz have no equivalent. */
#  define CODEC_STRATEGIES { {"filtered", Z_FILTERED}, {"huffman", Z_HUFFMAN_ONLY}, \
                             {"rle", Z_RLE}, {"fixed", Z_FIXED} }
/* Standard deflate windowBits range plus the 256 byte window zlib-ng
   supports through its distance cap. miniz rejects anything but 15,
   libdeflate, igzip, slz, and libcompression have no window parameter,
   and the stock zlib backends silently substitute a 512 byte window
   for windowBits 8, so only zlib-ng registers it. */
#  define CODEC_WBITS { 8, 9, 10, 11, 12, 13, 14, 15 }
#  define CODEC_HAS_MEM 1

#  define CODEC_HAS_CRC32 1
static inline uint32_t codec_crc32(uint32_t crc, const uint8_t *buf, size_t len) {
    return zng_crc32_z(crc, buf, len);
}
#  define CODEC_HAS_ADLER32 1
static inline uint32_t codec_adler32(uint32_t adler, const uint8_t *buf, size_t len) {
    return zng_adler32_z(adler, buf, len);
}
#endif

static const int codec_levels[] = CODEC_LEVELS;

#endif
