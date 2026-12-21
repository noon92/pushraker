#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92
#
# The sources the FFmpeg plugin's programs are built from
# (tools/ffmpeg/VERSIONS), each checked: FFmpeg from its own git at the
# tag's commit (a tag can move), Mbed TLS's release file against its
# published checksum.
#
#   tools/ffmpeg/sources.sh DEST
#
# Writes DEST/FFmpeg-n<version> and DEST/mbedtls-<version>.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
# shellcheck source=/dev/null
. "$HERE/VERSIONS"
mkdir -p "$1"
cd "$1"
git -c advice.detachedHead=false clone -q --depth 1 \
    --branch "$FFMPEG_TAG" "$FFMPEG_GIT" "FFmpeg-n$FFMPEG"
got=$(git -C "FFmpeg-n$FFMPEG" rev-parse HEAD)
if [ "$got" != "$FFMPEG_COMMIT" ]; then
    echo "::error::$FFMPEG_TAG is $got, not $FFMPEG_COMMIT"
    exit 1
fi
curl -fsSL -o mbedtls.tar.bz2 "$MBEDTLS_URL"
if command -v sha256sum >/dev/null 2>&1; then
    echo "$MBEDTLS_SHA256  mbedtls.tar.bz2" | sha256sum -c -
else
    echo "$MBEDTLS_SHA256  mbedtls.tar.bz2" | shasum -a 256 -c -
fi
tar xjf mbedtls.tar.bz2
ls
