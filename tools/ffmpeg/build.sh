#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92
#
# The FFmpeg plugin's program: a small FFmpeg that does one thing, take
# one picture from an RTSP or RTSPS camera (H.264, H.265 or MJPEG) and
# write it as a JPEG. Built for each kind of computer
# (.github/workflows/ffmpeg.yml): Linux static (no libraries needed on the
# machine) with a musl cross compiler; macOS with the Mac's own compiler
# (only the system's own libraries); Windows static, with MinGW.
#
#   tools/ffmpeg/build.sh FFMPEG_SRC MBEDTLS_SRC OUT_DIR [CROSS_PREFIX]
#
# FFMPEG_SRC: FFmpeg's source (the version in VERSIONS); MBEDTLS_SRC:
# Mbed TLS's (for RTSPS); CROSS_PREFIX: the cross compiler's prefix
# (aarch64-linux-musl-, x86_64-w64-mingw32-), none for this machine.
# FF_OS: linux (the default), darwin or mingw32. Writes OUT_DIR/ffmpeg
# (ffmpeg.exe for Windows).
#
# Licences: FFmpeg is LGPL 2.1+ (built --enable-version3 for Mbed TLS:
# LGPL 3+), Mbed TLS Apache 2.0. Their sources are linked in
# docs/plugins.md#ffmpeg with these settings, as the licences ask.
set -eu
FF=$(cd "$1" && pwd)
TLS=$(cd "$2" && pwd)
OUT=$(mkdir -p "$3" && cd "$3" && pwd)
CROSS=${4:-}
JOBS=$(nproc 2>/dev/null || echo 2)
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT
OS=${FF_OS:-linux}
CC="${CROSS}gcc"
AR="${CROSS}ar"
STRIP="${CROSS}strip"
EXE=ffmpeg
# (small over fast: one picture now and then)
CFLAGS="-Os -ffunction-sections -fdata-sections ${EXTRA_CFLAGS:-}"
LDFLAGS="-static -Wl,--gc-sections"
LIBS="-lmbedtls -lmbedx509 -lmbedcrypto"
TLS_MAKE=""
case "$OS" in
    darwin)
        # The Mac's own clang; macOS has no fully static programs, so
        # only Mbed TLS is linked in and the system's libraries are used
        CC=clang AR=ar STRIP=strip
        CFLAGS="-Os ${EXTRA_CFLAGS:-}"
        LDFLAGS="-Wl,-dead_strip ${EXTRA_CFLAGS:-}"
        JOBS=$(sysctl -n hw.ncpu 2>/dev/null || echo 2) ;;
    mingw32)
        # Windows: sockets and the system's random numbers (Mbed TLS)
        EXE=ffmpeg.exe
        LIBS="$LIBS -lws2_32 -lbcrypt"
        TLS_MAKE="WINDOWS=1" ;;
esac

# Mbed TLS: the static libraries only
# (its generated files as they come: GEN_FILES off, times kept)
cp -a "$TLS" "$WORK/mbedtls"
# shellcheck disable=SC2086
make -C "$WORK/mbedtls" -j"$JOBS" CC="$CC" AR="$AR" GEN_FILES= $TLS_MAKE \
    CFLAGS="$CFLAGS" lib >/dev/null
mkdir -p "$WORK/prefix/lib" "$WORK/prefix/include"
cp "$WORK"/mbedtls/library/*.a "$WORK/prefix/lib/"
cp -r "$WORK"/mbedtls/include/* "$WORK/prefix/include/"

ARCH_ARGS=""
if [ -n "$CROSS" ]; then
    ARCH_ARGS="--enable-cross-compile --cross-prefix=$CROSS \
        --arch=${FF_ARCH:?FF_ARCH} --target-os=$OS"
fi
mkdir "$WORK/build"
cd "$WORK/build"
# shellcheck disable=SC2086
"$FF/configure" $ARCH_ARGS \
    --cc="$CC" --pkg-config=false \
    --extra-cflags="$CFLAGS -I$WORK/prefix/include" \
    --extra-ldflags="$LDFLAGS -L$WORK/prefix/lib" \
    --extra-libs="$LIBS" \
    --disable-everything --disable-autodetect --disable-asm \
    --disable-doc --disable-debug --disable-ffplay --disable-ffprobe \
    --disable-avdevice --disable-swresample --disable-postproc \
    --enable-small --enable-static --disable-shared \
    --enable-version3 --enable-mbedtls --enable-network \
    --enable-protocol=tcp,udp,tls,rtp,file,pipe \
    --enable-demuxer=rtsp,rtp,sdp \
    --enable-parser=h264,hevc,mjpeg \
    --enable-decoder=h264,hevc,mjpeg \
    --enable-encoder=mjpeg \
    --enable-muxer=image2,image2pipe,mjpeg,mp4 \
    --enable-bsf=extract_extradata \
    --enable-filter=scale,format,null,buffer,buffersink \
    --enable-swscale >/dev/null
make -j"$JOBS" "$EXE" >/dev/null
# (FFmpeg's build names the Windows program ffmpeg.exe)
if [ "$OS" = darwin ]; then
    cp ffmpeg "$OUT/$EXE" && "$STRIP" "$OUT/$EXE"
else
    "$STRIP" -o "$OUT/$EXE" "$EXE"
fi
ls -l "$OUT/$EXE"
