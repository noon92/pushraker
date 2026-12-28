#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-PackageHomePage: https://github.com/noon92/pushraker
# SPDX-FileCopyrightText: Copyright (c) 2026 @noon92

# A Docker image of Pushraker, started as the guide says:
#   sh tests/docker_image.sh <image> <version>
# Its page answers with that version, it doesn't run as root, and its data is
# still there in a new container (an update).
set -eu
image=$1 version=$2
name=pushraker-try-$$ data=pushraker-try-data-$$
at=http://127.0.0.1:14665

clean() {
    docker rm -f "$name" >/dev/null 2>&1 || true
    docker volume rm "$data" >/dev/null 2>&1 || true
}
trap clean EXIT

fail() {
    echo "FAIL  $1"
    docker logs "$name" 2>&1 | tail -40 || true
    exit 1
}

start() {
    docker rm -f "$name" >/dev/null 2>&1 || true
    docker run -d --name "$name" -p 127.0.0.1:14665:4665 -v "$data:/data" \
        "$image" >/dev/null
    n=0
    until curl -fsS -m 5 -o /dev/null "$at/" 2>/dev/null; do
        n=$((n + 1))
        [ "$n" -lt 60 ] || fail "its page doesn't answer within a minute"
        sleep 1
    done
}

start
echo "ok    its page answers"
got=$(docker exec "$name" python -c \
    'import pushraker; print(pushraker.__version__)')
[ "$got" = "$version" ] || fail "it is version $got, not $version"
echo "ok    version $got"
curl -fsS -m 10 "$at/api/printers" | grep -q "\"version\": *\"$version\"" ||
    fail "the page says another version"
echo "ok    the page says so"
who=$(docker exec "$name" sh -c 'stat -c %u /proc/1')
[ "$who" != 0 ] || fail "it runs as root"
echo "ok    it runs as user $who, not as root"
docker exec "$name" sh -c 'echo kept > /data/try && test -s /data/try' ||
    fail "it can't write to its data folder"
start
[ "$(docker exec "$name" cat /data/try)" = kept ] ||
    fail "the data isn't there in a new container"
echo "ok    the data is kept in a new container"
docker stop -t 20 "$name" >/dev/null
code=$(docker inspect -f '{{.State.ExitCode}}' "$name")
[ "$code" != 137 ] || fail "it had to be killed to stop"
echo "ok    it stops when told to ($code)"
