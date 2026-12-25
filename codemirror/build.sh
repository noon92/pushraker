#!/bin/sh
# Builds the CodeMirror plugin's two files, plugins/codemirror/
# pushraker-codemirror.js (one file, minified) and LICENSE.txt (the licences
# of everything in it), from the versions pinned in package-lock.json.
# After a change: raise the plugin's version (its plugin.json, whose
# description also says CodeMirror's own) and run tools/catalog.py.
#
# pushraker-codemirror.js and LICENSE.txt in this folder are not built any
# more, and must stay as they are: Pushraker up to 0.5.0b2, from before
# CodeMirror was a plugin, downloads them from this address on main and
# checks them against a checksum of its own. Moved, changed or deleted, its
# Install CodeMirror would fail.
set -e
cd "$(dirname "$0")"
to=../plugins/codemirror
npm ci --no-audit --no-fund
npx esbuild entry.js --bundle --minify --format=iife --legal-comments=none \
  --outfile="$to/pushraker-codemirror.js"
{
  echo "pushraker-codemirror.js bundles these packages, each under the MIT licence:"
  echo
  for d in $(find node_modules -name package.json -path '*node_modules/*/package.json' \
             -not -path '*/esbuild*' | sort); do
    dir=$(dirname "$d")
    lic=$(ls "$dir"/LICENSE* 2>/dev/null | head -1)
    [ -n "$lic" ] || continue
    name=$(node -p "require('./$d').name + ' ' + require('./$d').version")
    echo "==== $name"
    cat "$lic"
    echo
  done
} > "$to/LICENSE.txt"
sha256sum "$to/pushraker-codemirror.js"
wc -c "$to/pushraker-codemirror.js"
