// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-PackageHomePage: https://github.com/noon92/pushraker
// SPDX-FileCopyrightText: Copyright (c) 2026 @noon92
//
// Pushraker's diagnostics relay, a Cloudflare Worker with one private R2
// bucket (bound as BUCKET). Pushraker's "Send to Pushraker team" button
// posts a diagnostics package here; it is stored where nobody can read it
// from the internet, and a short code is given back for the user to paste
// into a GitHub issue.
//
// Nothing here can be read back through this Worker except by whoever
// holds ADMIN_KEY (a secret set on the Worker, never in Pushraker): that
// is how the project's own computer collects the packages and deletes
// them.
//
//   POST /upload?code=K7M2QX&part=1&parts=2&name=<file name>
//        header X-Upload-Token: <from part 1> (on the parts after it)
//        body: that part's bytes  -> {"code": "K7M2QX", "token": ...}
//
// The code is the file's own identifier: Pushraker makes it when the
// diagnostics file is made (six letters and digits, from a checksum of
// what is in the file) and writes it into the file and its name, so a
// file here says which GitHub issue it belongs to. A package is kept as
// packages/<code>/<file name> (in parts: <file name>.part-1-of-2).
//
//   GET    /admin/list                      (X-Admin-Key)  -> [{key,size,uploaded}]
//   GET    /admin/get?key=<key>             (X-Admin-Key)  -> the object
//   DELETE /admin/delete?key=<key>          (X-Admin-Key)
//
// Limits (anyone can post here, so they are what keeps it from filling):
// a part at most PART_MAX, a file at most PARTS_MAX parts, DAILY uploads
// a day from one address, and TOTAL_MAX in the bucket at once. The bucket
// itself deletes everything 60 days after it arrived (a lifecycle rule set
// on the bucket, not here). NTFY_TOKEN (optional secret): the access
// token of an ntfy server that asks for one. NTFY_URL
// (optional secret): a line posted there when a package is complete.

const PART_MAX = 75 * 1024 * 1024;
const PARTS_MAX = 8;
const DAILY = 6;
// (R2's free 10 GB, less room for uploads that arrive at the same moment)
const TOTAL_MAX = Math.floor(9.7 * 1024 * 1024 * 1024);
const ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789";
const RX_CODE = /^[A-HJKMNP-TV-Z2-9]{6}$/;

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
}

function random(n) {
  const bytes = crypto.getRandomValues(new Uint8Array(n));
  let out = "";
  for (const b of bytes) out += ALPHABET[b % ALPHABET.length];
  return out;
}

async function sha(text) {
  const d = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text));
  return [...new Uint8Array(d)].map(b => b.toString(16).padStart(2, "0")).join("");
}

// The bytes the bucket holds in packages: counted from the bucket itself,
// so files the bucket's own 60-day rule deleted stop counting
async function held(bucket) {
  let total = 0, cursor;
  do {
    const got = await bucket.list({ prefix: "packages/", cursor });
    for (const o of got.objects) total += o.size;
    cursor = got.truncated ? got.cursor : undefined;
  } while (cursor);
  return total;
}

async function count(bucket, prefix, limit) {
  const got = await bucket.list({ prefix, limit });
  return got.objects.length;
}

async function upload(request, env, url) {
  const q = url.searchParams;
  const part = parseInt(q.get("part") || "1", 10);
  const parts = parseInt(q.get("parts") || "1", 10);
  const length = parseInt(request.headers.get("Content-Length") || "0", 10);
  if (!(parts >= 1 && parts <= PARTS_MAX && part >= 1 && part <= parts))
    return json({ error: "the relay doesn't take a file in that many parts" }, 400);
  if (!(length > 0)) return json({ error: "nothing was sent" }, 400);
  if (length > PART_MAX) return json({ error: "the file is too large for the relay" }, 413);
  const day = new Date().toISOString().slice(0, 10);
  const who = (await sha((request.headers.get("CF-Connecting-IP") || "") + day + (env.SALT || ""))).slice(0, 16);
  const code = (q.get("code") || "").toUpperCase();
  let token = request.headers.get("X-Upload-Token") || "";
  if (!RX_CODE.test(code)) return json({ error: "the file has no identifier: download diagnostics again" }, 400);
  const name = (q.get("name") || `pushraker-diagnostics-${code}.zip`).replace(/[^A-Za-z0-9._-]/g, "_").slice(0, 120);
  const key = `packages/${code}/${name}` + (parts > 1 ? `.part-${part}-of-${parts}` : "");
  const meta = { name, day, version: (request.headers.get("User-Agent") || "").slice(0, 40) };
  // The bucket takes no more once it holds TOTAL_MAX (asked for every part)
  if ((await held(env.BUCKET)) + length > TOTAL_MAX)
    return json({ error: "the relay is full: tell the Pushraker team in your issue" }, 507);
  if (part === 1) {
    // A new package: one address may start only so many a day
    if (await count(env.BUCKET, `limits/${day}/${who}/`, DAILY + 1) >= DAILY)
      return json({ error: "too many sent from here today: try again tomorrow" }, 429);
    // (an identifier is one file's: a second file can't be put under it.
    // One begun and stopped before anything was stored can begin again)
    if (await count(env.BUCKET, `packages/${code}/`, 1))
      return json({ error: "its identifier is already used: download diagnostics again, then send" }, 409);
    token = random(24);
    await env.BUCKET.put(`tokens/${code}`, await sha(token));
    await env.BUCKET.put(`limits/${day}/${who}/${code}`, "");
  } else {
    const kept = await env.BUCKET.get(`tokens/${code}`);
    if (!kept || (await kept.text()) !== (await sha(token)))
      return json({ error: "no such package" }, 404);
    if (await env.BUCKET.head(key)) return json({ error: "that part was already sent" }, 409);
  }
  await env.BUCKET.put(key, request.body, { customMetadata: meta });
  if (part === parts && env.NTFY_URL) {
    try {
      await fetch(env.NTFY_URL, { method: "POST", headers: env.NTFY_TOKEN ? { Authorization: `Bearer ${env.NTFY_TOKEN}` } : {}, body: `Diagnostics ${code}: ${name}` + (parts > 1 ? ` (${parts} parts)` : "") });
    } catch (e) { /* the package is stored either way */ }
  }
  return json({ code, token });
}

async function admin(request, env, url) {
  const key = request.headers.get("X-Admin-Key") || "";
  if (!env.ADMIN_KEY || key.length !== env.ADMIN_KEY.length || (await sha(key)) !== (await sha(env.ADMIN_KEY)))
    return json({ error: "not found" }, 404);
  const what = url.pathname.slice("/admin/".length);
  if (what === "list" && request.method === "GET") {
    const out = [];
    let cursor;
    do {
      const got = await env.BUCKET.list({ prefix: "packages/", cursor });
      for (const o of got.objects)
        out.push({ key: o.key, code: o.key.split("/")[1], size: o.size, uploaded: o.uploaded });
      cursor = got.truncated ? got.cursor : undefined;
    } while (cursor);
    return json(out);
  }
  const k = url.searchParams.get("key") || "";
  if (!/^packages\/[A-Z0-9]{6}\/[A-Za-z0-9._-]+$/.test(k)) return json({ error: "not found" }, 404);
  if (what === "get" && request.method === "GET") {
    const o = await env.BUCKET.get(k);
    if (!o) return json({ error: "not found" }, 404);
    return new Response(o.body, { headers: { "Content-Type": "application/octet-stream", "Content-Length": String(o.size) } });
  }
  if (what === "delete" && request.method === "DELETE") {
    const o = await env.BUCKET.head(k);
    await env.BUCKET.delete(k);
    if (o) {
      // (the package's last part gone: its identifier is free again)
      const code = k.split("/")[1];
      const left = await env.BUCKET.list({ prefix: `packages/${code}/`, limit: 1 });
      if (!left.objects.length) await env.BUCKET.delete(`tokens/${code}`);
    }
    return json({ deleted: k });
  }
  return json({ error: "not found" }, 404);
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    try {
      if (url.pathname === "/upload" && request.method === "POST") return await upload(request, env, url);
      if (url.pathname.startsWith("/admin/")) return await admin(request, env, url);
    } catch (e) {
      return json({ error: "the relay failed: try again later" }, 500);
    }
    return json({ error: "not found" }, 404);
  },
};
