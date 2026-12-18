# codecbench -- whole-buffer deflate benchmarks across implementations
#
# Builds one benchmark executable per codec backend from the same source so
# every binary registers identical benchmark names over the corpora files and
# synthetic data types, ready for comparison with scripts/compare_runs.py.
cmake_minimum_required(VERSION 3.28)

project(codecbench LANGUAGES C CXX)
if(NOT WIN32)
    # ISA-L enables it only in its own directory, too late for the generator
    enable_language(ASM)
endif()

if(NOT DEFINED CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE Release)
endif()

set(CMAKE_C_STANDARD 11)
set(CMAKE_CXX_STANDARD 14)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

include(FeatureSummary)
include(FetchContent)

# Every fetched backend links statically into its benchmark executable. Set
# before the first fetch, a dependency's option() would otherwise seed the
# cache and flip Google Benchmark to a DLL on the next configure. CMP0077
# keeps option() calls in older dependencies (ISA-L) from overriding it.
set(CMAKE_POLICY_DEFAULT_CMP0077 NEW)
set(BUILD_SHARED_LIBS OFF)
set(BUILD_TESTING OFF)

# Resolve a backend's version string, git describe of its checkout when
# available, the pinned tag otherwise. Baked into each benchmark binary and
# reported in its JSON context as codec_version.
function(codec_git_version dir fallback outvar)
    set(ver "${fallback}")
    find_package(Git QUIET)
    if(GIT_FOUND AND EXISTS "${dir}/.git")
        execute_process(COMMAND ${GIT_EXECUTABLE} -C "${dir}" describe --tags --always --dirty
            OUTPUT_VARIABLE out OUTPUT_STRIP_TRAILING_WHITESPACE
            ERROR_QUIET RESULT_VARIABLE res)
        if(res EQUAL 0 AND out)
            set(ver "${out}")
        endif()
    endif()
    set(${outvar} "${ver}" PARENT_SCOPE)
endfunction()

#============================================================================
# Google Benchmark
#============================================================================
find_package(benchmark 1.9.2 QUIET)
if(NOT benchmark_FOUND)
    if(NOT DEFINED GBENCHMARK_REPOSITORY)
        set(GBENCHMARK_REPOSITORY https://github.com/google/benchmark.git)
    endif()
    if(NOT DEFINED GBENCHMARK_TAG)
        set(GBENCHMARK_TAG v1.9.5)
    endif()

    set(BENCHMARK_ENABLE_TESTING OFF)
    set(BENCHMARK_ENABLE_INSTALL OFF)

    FetchContent_Declare(benchmark
        GIT_REPOSITORY ${GBENCHMARK_REPOSITORY}
        GIT_TAG ${GBENCHMARK_TAG}
        EXCLUDE_FROM_ALL)
    FetchContent_MakeAvailable(benchmark)
endif()

#============================================================================
# zlib-ng, the reference codec
#
# Always built with the native prefixed API (ZLIB_COMPAT=OFF) so the stock
# zlib backends, which export the standard unprefixed symbols, can coexist.
# Set ZLIBNG_SOURCE_DIR to a local checkout to benchmark work in progress.
#============================================================================
if(NOT DEFINED ZLIBNG_REPOSITORY)
    set(ZLIBNG_REPOSITORY https://github.com/zlib-ng/zlib-ng.git)
endif()
if(NOT DEFINED ZLIBNG_TAG)
    set(ZLIBNG_TAG 2.3.3)
endif()
set(ZLIBNG_SOURCE_DIR "" CACHE PATH "Local zlib-ng source directory overriding the fetched release")

set(ZLIB_COMPAT OFF)
set(ZLIB_ALIASES OFF)

if(ZLIBNG_SOURCE_DIR)
    FetchContent_Declare(zlib_ng
        SOURCE_DIR ${ZLIBNG_SOURCE_DIR}
        EXCLUDE_FROM_ALL)
else()
    FetchContent_Declare(zlib_ng
        GIT_REPOSITORY ${ZLIBNG_REPOSITORY}
        GIT_TAG ${ZLIBNG_TAG}
        EXCLUDE_FROM_ALL)
endif()
FetchContent_MakeAvailable(zlib_ng)
codec_git_version("${zlib_ng_SOURCE_DIR}" "${ZLIBNG_TAG}" ZLIBNG_VERSION)

#============================================================================
# libdeflate
#============================================================================
option(WITH_LIBDEFLATE "Add libdeflate codec benchmarks" ON)
if(WITH_LIBDEFLATE)
    if(NOT DEFINED LIBDEFLATE_REPOSITORY)
        set(LIBDEFLATE_REPOSITORY https://github.com/ebiggers/libdeflate.git)
    endif()
    if(NOT DEFINED LIBDEFLATE_TAG)
        set(LIBDEFLATE_TAG v1.27)
    endif()

    set(LIBDEFLATE_BUILD_SHARED_LIB OFF)
    set(LIBDEFLATE_BUILD_GZIP OFF)
    set(LIBDEFLATE_BUILD_TESTS OFF)

    FetchContent_Declare(libdeflate
        GIT_REPOSITORY ${LIBDEFLATE_REPOSITORY}
        GIT_TAG ${LIBDEFLATE_TAG}
        EXCLUDE_FROM_ALL)
    FetchContent_MakeAvailable(libdeflate)

    # Third-party sources are not held to this project's warning set
    if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang|LCC")
        target_compile_options(libdeflate_static PRIVATE -w)
    endif()
    codec_git_version("${libdeflate_SOURCE_DIR}" "${LIBDEFLATE_TAG}" LIBDEFLATE_VERSION)
endif()

#============================================================================
# ISA-L (Intel igzip), needs nasm on x86
#============================================================================
option(WITH_ISAL "Add Intel ISA-L codec benchmarks" ON)
if(WITH_ISAL AND CMAKE_SYSTEM_PROCESSOR MATCHES "x86_64|AMD64|i.86")
    find_program(NASM_EXECUTABLE nasm)
    if(NOT NASM_EXECUTABLE)
        message(WARNING "Skipping ISA-L codec benchmarks, nasm not found")
        set(WITH_ISAL OFF)
    endif()
endif()
if(WITH_ISAL)
    find_package(isal QUIET)
    if(NOT isal_FOUND)
        if(NOT DEFINED ISAL_REPOSITORY)
            set(ISAL_REPOSITORY https://github.com/intel/isa-l.git)
        endif()
        if(NOT DEFINED ISAL_TAG)
            set(ISAL_TAG v2.32.1)
        endif()

        FetchContent_Declare(isal
            GIT_REPOSITORY ${ISAL_REPOSITORY}
            GIT_TAG ${ISAL_TAG}
            EXCLUDE_FROM_ALL)
        FetchContent_MakeAvailable(isal)

        # C sources only, nasm reads a bare -w as a warning option that
        # swallows the dependency file arguments
        if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang|LCC")
            target_compile_options(isal PRIVATE $<$<COMPILE_LANGUAGE:C>:-w>)
        endif()

        # zlib-ng exports a function of the same name on ARM
        target_compile_definitions(isal PRIVATE adler32_neon=isal_adler32_neon)
    endif()
    codec_git_version("${isal_SOURCE_DIR}" "${ISAL_TAG}" ISAL_VERSION)
endif()

#============================================================================
# libslz (Willy Tarreau), compress-only. Ships no CMake, so its sources are
# compiled into the codec executable directly.
#============================================================================
option(WITH_ZSTD "Add zstd codec benchmarks for format context" ON)
if(WITH_ZSTD)
    if(NOT DEFINED ZSTD_REPOSITORY)
        set(ZSTD_REPOSITORY https://github.com/facebook/zstd.git)
    endif()
    if(NOT DEFINED ZSTD_TAG)
        set(ZSTD_TAG v1.6.0)
    endif()
    set(ZSTD_BUILD_PROGRAMS OFF CACHE BOOL "" FORCE)
    set(ZSTD_BUILD_SHARED OFF CACHE BOOL "" FORCE)
    set(ZSTD_BUILD_TESTS OFF CACHE BOOL "" FORCE)
    set(ZSTD_LEGACY_SUPPORT OFF CACHE BOOL "" FORCE)
    FetchContent_Declare(zstd
        GIT_REPOSITORY ${ZSTD_REPOSITORY}
        GIT_TAG ${ZSTD_TAG}
        SOURCE_SUBDIR build/cmake
        EXCLUDE_FROM_ALL)
    FetchContent_MakeAvailable(zstd)
    codec_git_version("${zstd_SOURCE_DIR}" "${ZSTD_TAG}" ZSTD_VERSION)
endif()

option(WITH_SLZ "Add libslz codec benchmarks" ON)
if(WITH_SLZ)
    if(NOT DEFINED SLZ_REPOSITORY)
        set(SLZ_REPOSITORY https://github.com/wtarreau/libslz.git)
    endif()
    if(NOT DEFINED SLZ_TAG)
        set(SLZ_TAG master)
    endif()
    FetchContent_Declare(slz
        GIT_REPOSITORY ${SLZ_REPOSITORY}
        GIT_TAG ${SLZ_TAG}
        EXCLUDE_FROM_ALL)
    FetchContent_MakeAvailable(slz)
    codec_git_version("${slz_SOURCE_DIR}" "${SLZ_TAG}" SLZ_VERSION)
endif()

#============================================================================
# miniz, the single-file DEFLATE implementation embedded across many projects
#============================================================================
option(WITH_MINIZ "Add miniz codec benchmarks" ON)
if(WITH_MINIZ)
    if(NOT DEFINED MINIZ_REPOSITORY)
        set(MINIZ_REPOSITORY https://github.com/richgel999/miniz.git)
    endif()
    if(NOT DEFINED MINIZ_TAG)
        set(MINIZ_TAG 3.1.2)
    endif()
    FetchContent_Declare(miniz
        GIT_REPOSITORY ${MINIZ_REPOSITORY}
        GIT_TAG ${MINIZ_TAG}
        EXCLUDE_FROM_ALL)
    # miniz 3.0.2 declares a cmake_minimum_required older than CMake accepts
    set(CMAKE_POLICY_VERSION_MINIMUM 3.5)
    FetchContent_MakeAvailable(miniz)
    unset(CMAKE_POLICY_VERSION_MINIMUM)
    codec_git_version("${miniz_SOURCE_DIR}" "${MINIZ_TAG}" MINIZ_VERSION)
endif()

#============================================================================
# Apple Compression framework, the deflate implementation shipped with macOS
#============================================================================
if(APPLE)
    option(WITH_LIBCOMPRESSION "Add Apple libcompression codec benchmarks" ON)
else()
    set(WITH_LIBCOMPRESSION OFF)
endif()
if(WITH_LIBCOMPRESSION)
    execute_process(COMMAND sw_vers -productVersion
        OUTPUT_VARIABLE MACOS_VERSION OUTPUT_STRIP_TRAILING_WHITESPACE)
    set(LIBCOMPRESSION_VERSION "macOS ${MACOS_VERSION}")
endif()

#============================================================================
# Chromium zlib, the zlib shipped in Chrome. Built as an external project so
# its target names stay out of this build.
#============================================================================
option(WITH_CHROMIUM_ZLIB "Add Chromium zlib codec benchmarks" ON)
if(WITH_CHROMIUM_ZLIB)
    include(ExternalProject)

    if(NOT DEFINED CHROMIUM_ZLIB_REPOSITORY)
        set(CHROMIUM_ZLIB_REPOSITORY https://chromium.googlesource.com/chromium/src/third_party/zlib)
    endif()
    if(NOT DEFINED CHROMIUM_ZLIB_TAG)
        # Chromium zlib tracks the Chromium tree and tags no releases, so a
        # recent commit is pinned.
        set(CHROMIUM_ZLIB_TAG 285e94b8fa95ad3b7d16b80798ec8dce6febb8c8)
    endif()

    if(WIN32)
        set(CHROMIUM_ZLIB_NAME zs)
    else()
        set(CHROMIUM_ZLIB_NAME z)
    endif()
    set(CHROMIUM_ZLIB_LIB_NAME
        ${CMAKE_STATIC_LIBRARY_PREFIX}${CHROMIUM_ZLIB_NAME}${CMAKE_STATIC_LIBRARY_SUFFIX})

    # Chromium's CMake keys its x86-64 SIMD defines on the processor name
    # x86_64 while Windows reports AMD64, so on Windows the defines Chrome
    # ships with are passed directly, with the Windows cpu feature detection
    set(CHROMIUM_ZLIB_C_FLAGS "")
    if(WIN32 AND CMAKE_SYSTEM_PROCESSOR MATCHES "AMD64|x86_64")
        string(JOIN " " CHROMIUM_ZLIB_C_FLAGS
            -DDEFLATE_COMPARE256_64LE -DDEFLATE_CHUNK_WRITE_64LE -DDEFLATE_SLIDE_HASH_SSE2
            -DINFLATE_CHUNK_SIMD_SSE2 -DINFLATE_CHUNK_READ_64LE
            -DADLER32_SIMD_SSSE3 -DCRC32_SIMD_SSE42_PCLMUL -DX86_WINDOWS)
    endif()

    # ENABLE_SIMD_OPTIMIZATIONS selects the configuration Chrome ships, not
    # the plain C fallback
    ExternalProject_Add(chromium_zlib
        GIT_REPOSITORY ${CHROMIUM_ZLIB_REPOSITORY}
        GIT_TAG ${CHROMIUM_ZLIB_TAG}
        CMAKE_ARGS
            -DCMAKE_C_COMPILER=${CMAKE_C_COMPILER}
            -DCMAKE_C_FLAGS=${CHROMIUM_ZLIB_C_FLAGS}
            -DCMAKE_BUILD_TYPE=Release
            -DCMAKE_OSX_ARCHITECTURES=${CMAKE_OSX_ARCHITECTURES}
            -DZLIB_BUILD_TESTING=OFF
            -DZLIB_BUILD_SHARED=OFF
            -DZLIB_BUILD_STATIC=ON
            -DZLIB_INSTALL=OFF
            -DENABLE_SIMD_OPTIMIZATIONS=ON
        # Only the static library is wanted, the default build also makes
        # zlib_bench which needs the disabled shared target
        BUILD_COMMAND ${CMAKE_COMMAND} --build <BINARY_DIR> --target zlibstatic
        BUILD_BYPRODUCTS <BINARY_DIR>/${CHROMIUM_ZLIB_LIB_NAME}
        INSTALL_COMMAND ""
        )

    ExternalProject_Get_Property(chromium_zlib SOURCE_DIR BINARY_DIR)
    set(CHROMIUM_ZLIB_LIB ${BINARY_DIR}/${CHROMIUM_ZLIB_LIB_NAME})
    # zconf.h is generated into the external binary dir, zlib.h stays in source
    set(CHROMIUM_ZLIB_INCLUDE_DIRS ${BINARY_DIR} ${SOURCE_DIR})
endif()

#============================================================================
# madler zlib, stock upstream zlib as the baseline. Built as an external
# project so its target names stay out of this build.
#============================================================================
option(WITH_MADLER_ZLIB "Add madler zlib codec benchmarks" ON)
if(WITH_MADLER_ZLIB)
    include(ExternalProject)

    if(NOT DEFINED MADLER_ZLIB_REPOSITORY)
        set(MADLER_ZLIB_REPOSITORY https://github.com/madler/zlib.git)
    endif()
    if(NOT DEFINED MADLER_ZLIB_TAG)
        set(MADLER_ZLIB_TAG v1.4)
    endif()

    if(WIN32)
        set(MADLER_ZLIB_LIB_NAME zs${CMAKE_STATIC_LIBRARY_SUFFIX})
    else()
        set(MADLER_ZLIB_LIB_NAME ${CMAKE_STATIC_LIBRARY_PREFIX}z${CMAKE_STATIC_LIBRARY_SUFFIX})
    endif()

    ExternalProject_Add(madler_zlib
        GIT_REPOSITORY ${MADLER_ZLIB_REPOSITORY}
        GIT_TAG ${MADLER_ZLIB_TAG}
        CMAKE_ARGS
            -DCMAKE_C_COMPILER=${CMAKE_C_COMPILER}
            -DCMAKE_BUILD_TYPE=Release
            -DCMAKE_OSX_ARCHITECTURES=${CMAKE_OSX_ARCHITECTURES}
            -DZLIB_BUILD_EXAMPLES=OFF
        # Only the static library is wanted
        BUILD_COMMAND ${CMAKE_COMMAND} --build <BINARY_DIR> --target zlibstatic
        BUILD_BYPRODUCTS <BINARY_DIR>/${MADLER_ZLIB_LIB_NAME}
        INSTALL_COMMAND ""
        )

    ExternalProject_Get_Property(madler_zlib SOURCE_DIR BINARY_DIR)
    set(MADLER_ZLIB_LIB ${BINARY_DIR}/${MADLER_ZLIB_LIB_NAME})
    # zconf.h is generated into the external binary dir, zlib.h stays in source
    set(MADLER_ZLIB_INCLUDE_DIRS ${BINARY_DIR} ${SOURCE_DIR})
endif()

#============================================================================
# zlib-rs, trifectatech's memory-safe Rust implementation of the zlib API.
# Its libz-rs-sys-cdylib crate builds the C ABI static library with cargo.
#============================================================================
option(WITH_ZLIB_RS "Add zlib-rs codec benchmarks" ON)
if(WITH_ZLIB_RS)
    find_program(CARGO_EXECUTABLE cargo)
    if(NOT CARGO_EXECUTABLE)
        message(WARNING "Skipping zlib-rs codec benchmarks, cargo not found")
        set(WITH_ZLIB_RS OFF)
    endif()
endif()
if(WITH_ZLIB_RS)
    include(ExternalProject)

    if(NOT DEFINED ZLIB_RS_REPOSITORY)
        set(ZLIB_RS_REPOSITORY https://github.com/trifectatechfoundation/zlib-rs.git)
    endif()
    if(NOT DEFINED ZLIB_RS_TAG)
        set(ZLIB_RS_TAG v0.6.10)
    endif()

    set(ZLIB_RS_LIB_NAME ${CMAKE_STATIC_LIBRARY_PREFIX}z_rs${CMAKE_STATIC_LIBRARY_SUFFIX})

    # The default crate features select the C allocator and runtime SIMD
    # feature detection, the configuration of a drop-in libz replacement
    ExternalProject_Add(zlib_rs
        GIT_REPOSITORY ${ZLIB_RS_REPOSITORY}
        GIT_TAG ${ZLIB_RS_TAG}
        CONFIGURE_COMMAND ""
        BUILD_COMMAND ${CARGO_EXECUTABLE} build --release
            --manifest-path <SOURCE_DIR>/libz-rs-sys-cdylib/Cargo.toml
            --target-dir <BINARY_DIR>
        BUILD_BYPRODUCTS <BINARY_DIR>/release/${ZLIB_RS_LIB_NAME}
        INSTALL_COMMAND ""
        )

    ExternalProject_Get_Property(zlib_rs SOURCE_DIR BINARY_DIR)
    set(ZLIB_RS_LIB ${BINARY_DIR}/release/${ZLIB_RS_LIB_NAME})
    # The cdylib crate's include directory is a symlink to the sys crate's,
    # which a Windows checkout turns into a plain file, so the target is used
    set(ZLIB_RS_INCLUDE_DIRS ${SOURCE_DIR}/libz-rs-sys/include)
endif()

#============================================================================
# Rattle, the verified zlib in Rattle's examples/zlib. Rattle builds only on
# x86-64 Linux and its compiler bootstraps in 4 to 6 hours, so it is off by
# default. RATTLE_SOURCE_DIR takes a checkout whose compiler is built already.
#============================================================================
set(WITH_RATTLE_VARIANTS OFF CACHE STRING
    "Rattle variants to benchmark: ON for every one this machine runs, or a list such as faster;lean-zip")
set(RATTLE_SOURCE_DIR "" CACHE PATH "Local Rattle checkout overriding the fetched commit")
if(WITH_RATTLE_VARIANTS)
    if(NOT (CMAKE_SYSTEM_NAME STREQUAL "Linux" AND CMAKE_SYSTEM_PROCESSOR MATCHES "x86_64|AMD64"))
        message(WARNING "Skipping Rattle codec benchmarks, Rattle builds only on x86-64 Linux")
        set(WITH_RATTLE_VARIANTS OFF)
    endif()
endif()
if(WITH_RATTLE_VARIANTS)
    find_program(BAZEL_EXECUTABLE NAMES bazel bazelisk)
    if(NOT BAZEL_EXECUTABLE)
        message(WARNING "Skipping Rattle codec benchmarks, bazel not found")
        set(WITH_RATTLE_VARIANTS OFF)
    endif()
endif()
if(WITH_RATTLE_VARIANTS)
    string(TOUPPER "${WITH_RATTLE_VARIANTS}" rattle_choice)
    if(rattle_choice MATCHES "^(ON|YES|TRUE|Y|1)$")
        set(RATTLE_VARIANTS faster lean-zip)
        # The assembly variant runs only with these AVX-512 extensions
        file(READ /proc/cpuinfo cpuinfo)
        set(runs_assembly ON)
        foreach(flag avx512vl avx512vbmi avx512_vbmi2 avx512_vnni avx512_vpopcntdq)
            if(NOT cpuinfo MATCHES "[ \t]${flag}[ \n]")
                set(runs_assembly OFF)
            endif()
        endforeach()
        if(runs_assembly)
            list(APPEND RATTLE_VARIANTS assembly)
        else()
            message(STATUS "Leaving out Rattle's assembly variant, this processor can't run it")
        endif()
    else()
        set(RATTLE_VARIANTS ${WITH_RATTLE_VARIANTS})
    endif()
    foreach(variant ${RATTLE_VARIANTS})
        if(NOT variant MATCHES "^(faster|lean-zip|assembly)$")
            message(FATAL_ERROR "Rattle has no variant ${variant}, only faster, lean-zip and assembly")
        endif()
    endforeach()

    if(NOT DEFINED RATTLE_REPOSITORY)
        set(RATTLE_REPOSITORY https://github.com/anthropics/rattle.git)
    endif()
    if(NOT DEFINED RATTLE_TAG)
        set(RATTLE_TAG 3237c1496bb7566637d2bacf51c67d8c984d4e56)
    endif()

    if(RATTLE_SOURCE_DIR)
        FetchContent_Declare(rattle
            SOURCE_DIR ${RATTLE_SOURCE_DIR}
            )
    else()
        FetchContent_Declare(rattle
            GIT_REPOSITORY ${RATTLE_REPOSITORY}
            GIT_TAG ${RATTLE_TAG}
            )
    endif()
    # The checkout has no CMake project, so this only populates it
    FetchContent_MakeAvailable(rattle)
    codec_git_version("${rattle_SOURCE_DIR}" "${RATTLE_TAG}" RATTLE_VERSION)

    set(RATTLE_COMPILER ${rattle_SOURCE_DIR}/rattle/build/rattle)
    # Ninja reruns a rule for an output it didn't build, and bootstrap.sh deletes the compiler first
    if(NOT EXISTS ${RATTLE_COMPILER})
        add_custom_command(OUTPUT ${RATTLE_COMPILER}
            COMMAND ${CMAKE_COMMAND} -E chdir ${rattle_SOURCE_DIR}/antt
                rustup target add x86_64-unknown-linux-musl
            COMMAND ./bootstrap.sh
            WORKING_DIRECTORY ${rattle_SOURCE_DIR}/rattle
            COMMENT "Bootstrapping the Rattle compiler, which takes 4 to 6 hours"
            USES_TERMINAL
            )
    endif()
endif()

#============================================================================
# Codec benchmark executables, the same sources built once per backend
#============================================================================
set(BENCH_CODEC_SRCS
    benchmark_codec.cc
    benchmark_data_types.cc
    benchmark_main.cc
    )

add_executable(codecbench_zlibng ${BENCH_CODEC_SRCS})
target_compile_definitions(codecbench_zlibng PRIVATE CODEC_VERSION="${ZLIBNG_VERSION}")

set(BENCH_CODEC_TARGETS codecbench_zlibng)

if(WITH_LIBDEFLATE)
    add_executable(codecbench_libdeflate ${BENCH_CODEC_SRCS})
    target_compile_definitions(codecbench_libdeflate PRIVATE BENCH_LIBDEFLATE=1
        CODEC_VERSION="${LIBDEFLATE_VERSION}")
    target_link_libraries(codecbench_libdeflate libdeflate::libdeflate_static)
    list(APPEND BENCH_CODEC_TARGETS codecbench_libdeflate)
endif()

if(WITH_ISAL)
    add_executable(codecbench_isal ${BENCH_CODEC_SRCS})
    target_compile_definitions(codecbench_isal PRIVATE BENCH_ISAL=1
        CODEC_VERSION="${ISAL_VERSION}")
    target_link_libraries(codecbench_isal isal)
    list(APPEND BENCH_CODEC_TARGETS codecbench_isal)
endif()

if(WITH_ZSTD)
    add_executable(codecbench_zstd ${BENCH_CODEC_SRCS})
    target_compile_definitions(codecbench_zstd PRIVATE BENCH_ZSTD=1
        CODEC_VERSION="${ZSTD_VERSION}")
    target_include_directories(codecbench_zstd PRIVATE ${zstd_SOURCE_DIR}/lib)
    target_link_libraries(codecbench_zstd libzstd_static)
    list(APPEND BENCH_CODEC_TARGETS codecbench_zstd)
endif()

if(WITH_SLZ)
    add_executable(codecbench_slz ${BENCH_CODEC_SRCS} ${slz_SOURCE_DIR}/src/slz.c ${slz_SOURCE_DIR}/src/slz_common.c)
    target_compile_definitions(codecbench_slz PRIVATE BENCH_SLZ=1
        CODEC_VERSION="${SLZ_VERSION}")
    target_include_directories(codecbench_slz PRIVATE ${slz_SOURCE_DIR}/src)
    if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang|LCC")
        set_source_files_properties(${slz_SOURCE_DIR}/src/slz.c ${slz_SOURCE_DIR}/src/slz_common.c PROPERTIES COMPILE_OPTIONS "-w;-std=gnu11")
    endif()
    if(WIN32 AND CMAKE_C_COMPILER_ID MATCHES "Clang")
        # __builtin_cpu_supports lives in compiler-rt, which the MSVC ABI
        # link line assembles without
        execute_process(COMMAND ${CMAKE_C_COMPILER} --rtlib=compiler-rt -print-libgcc-file-name
            OUTPUT_VARIABLE CLANG_RT_BUILTINS OUTPUT_STRIP_TRAILING_WHITESPACE)
        target_link_libraries(codecbench_slz "${CLANG_RT_BUILTINS}")
    endif()
    list(APPEND BENCH_CODEC_TARGETS codecbench_slz)
endif()

if(WITH_MINIZ)
    add_executable(codecbench_miniz ${BENCH_CODEC_SRCS})
    target_compile_definitions(codecbench_miniz PRIVATE BENCH_MINIZ=1
        MINIZ_NO_ZLIB_COMPATIBLE_NAMES=1
        CODEC_VERSION="${MINIZ_VERSION}")
    target_link_libraries(codecbench_miniz miniz)
    list(APPEND BENCH_CODEC_TARGETS codecbench_miniz)
endif()

if(WITH_LIBCOMPRESSION)
    add_executable(codecbench_libcompression ${BENCH_CODEC_SRCS})
    target_compile_definitions(codecbench_libcompression PRIVATE BENCH_LIBCOMPRESSION=1
        CODEC_VERSION="${LIBCOMPRESSION_VERSION}")
    target_link_libraries(codecbench_libcompression compression)
    list(APPEND BENCH_CODEC_TARGETS codecbench_libcompression)
endif()

if(WITH_CHROMIUM_ZLIB)
    # The shim is the only TU compiled against Chromium's headers, they
    # cannot coexist with zlib-ng.h
    add_library(chromium_zlib_shim OBJECT codecs/zlib_shim.c)
    target_include_directories(chromium_zlib_shim PRIVATE ${CHROMIUM_ZLIB_INCLUDE_DIRS})
    add_dependencies(chromium_zlib_shim chromium_zlib)

    add_executable(codecbench_chromium_zlib ${BENCH_CODEC_SRCS})
    string(SUBSTRING "${CHROMIUM_ZLIB_TAG}" 0 12 CHROMIUM_ZLIB_VERSION)
    target_compile_definitions(codecbench_chromium_zlib PRIVATE BENCH_CHROMIUM_ZLIB=1
        CODEC_VERSION="${CHROMIUM_ZLIB_VERSION}")
    target_link_libraries(codecbench_chromium_zlib chromium_zlib_shim ${CHROMIUM_ZLIB_LIB})
    list(APPEND BENCH_CODEC_TARGETS codecbench_chromium_zlib)
endif()

if(WITH_MADLER_ZLIB)
    # The shim is the only TU compiled against madler zlib's headers, they
    # cannot coexist with zlib-ng.h
    add_library(madler_zlib_shim OBJECT codecs/zlib_shim.c)
    target_include_directories(madler_zlib_shim PRIVATE ${MADLER_ZLIB_INCLUDE_DIRS})
    add_dependencies(madler_zlib_shim madler_zlib)

    add_executable(codecbench_madler_zlib ${BENCH_CODEC_SRCS})
    target_compile_definitions(codecbench_madler_zlib PRIVATE BENCH_MADLER_ZLIB=1
        CODEC_VERSION="${MADLER_ZLIB_TAG}")
    target_link_libraries(codecbench_madler_zlib madler_zlib_shim ${MADLER_ZLIB_LIB})
    list(APPEND BENCH_CODEC_TARGETS codecbench_madler_zlib)
endif()

if(WITH_ZLIB_RS)
    # The shim is the only TU compiled against zlib-rs's headers, they
    # cannot coexist with zlib-ng.h
    add_library(zlib_rs_shim OBJECT codecs/zlib_shim.c)
    target_include_directories(zlib_rs_shim PRIVATE ${ZLIB_RS_INCLUDE_DIRS})
    add_dependencies(zlib_rs_shim zlib_rs)

    add_executable(codecbench_zlib_rs ${BENCH_CODEC_SRCS})
    target_compile_definitions(codecbench_zlib_rs PRIVATE BENCH_ZLIB_RS=1
        CODEC_VERSION="${ZLIB_RS_TAG}")
    target_link_libraries(codecbench_zlib_rs zlib_rs_shim ${ZLIB_RS_LIB})
    if(UNIX AND NOT APPLE)
        # The Rust standard library staticlib needs these on Linux
        target_link_libraries(codecbench_zlib_rs pthread dl m)
    elseif(WIN32)
        # rustc --print native-static-libs for x86_64-pc-windows-msvc
        target_link_libraries(codecbench_zlib_rs kernel32 ntdll userenv ws2_32 dbghelp synchronization)
    endif()
    list(APPEND BENCH_CODEC_TARGETS codecbench_zlib_rs)
endif()

if(WITH_RATTLE_VARIANTS)
    # Each variant's image links its exports, and Rattle's linker then joins
    # the variant's code to it. Only the joined file runs.
    set(rattle_after ${RATTLE_COMPILER})
    set(RATTLE_JOINED)
    foreach(variant ${RATTLE_VARIANTS})
        string(REPLACE "-" "_" name "${variant}")
        set(kit ${CMAKE_BINARY_DIR}/rattle/${variant})
        set(kit_files ${kit}/exports.o ${kit}/foreign.a ${kit}/codec.rts)
        set(image codecbench_rattle_${name}_image)
        set(joined ${CMAKE_BINARY_DIR}/codecbench_rattle_${name})

        # One variant at a time, a bazel build replaces the last variant's outputs
        add_custom_command(OUTPUT ${kit_files}
            COMMAND ${CMAKE_COMMAND} -E env BAZEL=${BAZEL_EXECUTABLE}
                ${PROJECT_SOURCE_DIR}/scripts/rattle_kit.sh ${rattle_SOURCE_DIR} ${kit} ${variant}
            DEPENDS ${rattle_after} scripts/rattle_kit.sh
                rattle/BUILD.bazel rattle/probe.c rattle/src/lib.rt
            COMMENT "Building Rattle's ${variant} variant"
            USES_TERMINAL
            )
        add_custom_target(rattle_kit_${name} DEPENDS ${kit_files})
        set(rattle_after ${kit_files})

        add_executable(${image} ${BENCH_CODEC_SRCS})
        add_dependencies(${image} rattle_kit_${name})
        target_compile_definitions(${image} PRIVATE BENCH_RATTLE=1
            CODEC_VERSION="${RATTLE_VERSION} ${variant}")
        target_link_libraries(${image} ${kit}/exports.o ${kit}/foreign.a -lc -Wl,-z,nodelete)
        set_property(TARGET ${image} APPEND PROPERTY LINK_DEPENDS ${kit}/exports.o ${kit}/foreign.a)
        list(APPEND BENCH_CODEC_TARGETS ${image})

        add_custom_command(OUTPUT ${joined}
            COMMAND ${RATTLE_COMPILER} link --crate-name codecbench_rattle_${name} --output ${joined}
                --unproved --image $<TARGET_FILE:${image}> ${kit}/codec.rts
            DEPENDS ${image} ${kit}/codec.rts
            COMMENT "Joining Rattle's ${variant} variant into codecbench_rattle_${name}"
            )
        list(APPEND RATTLE_JOINED ${joined})
    endforeach()
    add_custom_target(codecbench_rattle ALL DEPENDS ${RATTLE_JOINED})
endif()

foreach(codec_target ${BENCH_CODEC_TARGETS})
    target_compile_definitions(${codec_target} PRIVATE
        -DTEST_DATA_DIR="${PROJECT_SOURCE_DIR}/test/data")
    if(MINGW)
        target_compile_definitions(${codec_target} PRIVATE -D_WIN32_WINNT=_WIN32_WINNT_WIN10)
    endif()
    target_include_directories(${codec_target} PRIVATE
        ${zlib_ng_SOURCE_DIR}
        ${zlib_ng_BINARY_DIR})
    target_link_libraries(${codec_target} zlib-ng benchmark::benchmark)
    if(WIN32)
        target_link_libraries(${codec_target} shlwapi)
    endif()
endforeach()

#============================================================================
# Config summary
#============================================================================
add_feature_info(WITH_LIBDEFLATE WITH_LIBDEFLATE "Add libdeflate codec benchmarks")
add_feature_info(WITH_ISAL WITH_ISAL "Add Intel ISA-L codec benchmarks")
add_feature_info(WITH_SLZ WITH_SLZ "Add libslz codec benchmarks")
add_feature_info(WITH_CHROMIUM_ZLIB WITH_CHROMIUM_ZLIB "Add Chromium zlib codec benchmarks")
add_feature_info(WITH_MADLER_ZLIB WITH_MADLER_ZLIB "Add madler zlib codec benchmarks")
add_feature_info(WITH_ZLIB_RS WITH_ZLIB_RS "Add zlib-rs codec benchmarks")
add_feature_info(WITH_RATTLE_VARIANTS WITH_RATTLE_VARIANTS "Add Rattle codec benchmarks")
add_feature_info(ZLIBNG_SOURCE_DIR ZLIBNG_SOURCE_DIR "Benchmark a local zlib-ng checkout instead of the pinned release")

feature_summary(WHAT ALL INCLUDE_QUIET_PACKAGES)
