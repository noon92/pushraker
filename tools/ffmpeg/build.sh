#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92
#
# The FFmpeg plugin's program: a small FFmpeg that does one thing, take
# one picture from an RTSP or RTSPS camera (H.264, H.265 or MJPEG) and
# write it as a JPEG. Static (no libraries needed on the machine), built
# with a musl cross compiler for each kind of computer
# (.github/workflows/ffmpeg.yml).
#
#   tools/ffmpeg/build.sh FFMPEG_SRC MBEDTLS_SRC OUT_DIR [CROSS_PREFIX]
#
# FFMPEG_SRC: FFmpeg's source (the version in VERSIONS); MBEDTLS_SRC:
# Mbed TLS's (for RTSPS); CROSS_PREFIX: the cross compiler's prefix
# (aarch64-linux-musl-), none for this machine. Writes OUT_DIR/ffmpeg.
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
CC="${CROSS}gcc"
AR="${CROSS}ar"
# (small over fast: one picture now and then)
CFLAGS="-Os -ffunction-sections -fdata-sections ${EXTRA_CFLAGS:-}"

# Mbed TLS: the static libraries only
# (its generated files as they come: GEN_FILES off, times kept)
cp -a "$TLS" "$WORK/mbedtls"
make -C "$WORK/mbedtls" -j"$JOBS" CC="$CC" AR="$AR" GEN_FILES= \
    CFLAGS="$CFLAGS" lib >/dev/null
mkdir -p "$WORK/prefix/lib" "$WORK/prefix/include"
cp "$WORK"/mbedtls/library/*.a "$WORK/prefix/lib/"
cp -r "$WORK"/mbedtls/include/* "$WORK/prefix/include/"

ARCH_ARGS=""
if [ -n "$CROSS" ]; then
    ARCH_ARGS="--enable-cross-compile --cross-prefix=$CROSS \
        --arch=${FF_ARCH:?FF_ARCH} --target-os=linux"
fi
mkdir "$WORK/build"
cd "$WORK/build"
# shellcheck disable=SC2086
"$FF/configure" $ARCH_ARGS \
    --cc="$CC" --pkg-config=false \
    --extra-cflags="$CFLAGS -I$WORK/prefix/include" \
    --extra-ldflags="-static -Wl,--gc-sections -L$WORK/prefix/lib" \
    --extra-libs="-lmbedtls -lmbedx509 -lmbedcrypto" \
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
    --enable-muxer=image2,image2pipe,mjpeg \
    --enable-filter=scale,format,null,buffer,buffersink \
    --enable-swscale >/dev/null
make -j"$JOBS" ffmpeg >/dev/null
"${CROSS}strip" -o "$OUT/ffmpeg" ffmpeg
ls -l "$OUT/ffmpeg"
