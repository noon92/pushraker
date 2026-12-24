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
//        header X-Upload-Token: the file's own token (64 hex)
//        body: that part's bytes  -> {"code": "K7M2QX", "have": [1]}
//   POST /upload?code=K7M2QX&parts=2&check=1   (same header, no body)
//        -> {"code": "K7M2QX", "have": [...]}: the parts here already,
//        so a send that stopped goes on from there
//
// The code is the file's own identifier: Pushraker makes it when the
// diagnostics file is made (six letters and digits, from a checksum of
// what is in the file) and writes it into the file and its name, so a
// file here says which GitHub issue it belongs to. A package is kept as
// packages/<code>/<file name> (in parts: <file name>.part-1-of-2). The
// first request that stores something under a code fixes the file's name
// and number of parts with its token; nothing else is taken under it.
//
//   GET    /admin/list                      (X-Admin-Key)  -> [{key,size,uploaded}]
//   GET    /admin/get?key=<key>             (X-Admin-Key)  -> the object
//   DELETE /admin/delete?key=<key>          (X-Admin-Key)
//
// Limits (anyone can post here, so they are what keeps it from filling):
// a part at most PART_MAX, a file at most PARTS_MAX parts, DAILY uploads
// a day from one address, and TOTAL_MAX in the bucket at once. The bucket
// itself deletes everything 60 days after it arrived (a lifecycle rule set
// on the bucket, not here), and a package that never became whole 12
// hours after its last part (the Worker's hourly schedule). SALT (a
// secret, required): mixed into the addresses' hashes that DAILY is
// counted by, which are deleted once their day is over. NTFY_TOKEN (optional secret): the access
// token of an ntfy server that asks for one. NTFY_URL
// (optional secret): a line posted there when a package is complete.

const PART_MAX = 75 * 1024 * 1024;
const PARTS_MAX = 8;
const DAILY = 6;
// (R2's free 10 GB, with some to spare)
const TOTAL_MAX = Math.floor(9.7 * 1024 * 1024 * 1024);
const ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789";
const RX_CODE = /^[A-HJKMNP-TV-Z2-9]{6}$/;

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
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

// Stored only if nothing is there yet, decided by the bucket in one step:
// of requests that arrive at the same moment, one gets it
async function claim(bucket, key, value) {
  return (await bucket.put(key, value, { onlyIf: new Headers({ "If-None-Match": "*" }) })) !== null;
}

// One of an address's DAILY places for today ("" when all are taken)
async function place(bucket, prefix) {
  if ((await bucket.list({ prefix, limit: DAILY })).objects.length >= DAILY) return "";
  for (let n = 1; n <= DAILY; n++)
    if (await claim(bucket, `${prefix}${n}`, "")) return `${prefix}${n}`;
  return "";
}

// Bytes on their way: each part is written down here before the bucket's
// total is asked, so parts that arrive together count for each other. The
// size is in the key: reserved/<code>.<part>.<random>.<bytes>
async function reserved(bucket) {
  let total = 0, cursor;
  do {
    const got = await bucket.list({ prefix: "reserved/", cursor });
    for (const o of got.objects) total += parseInt(o.key.split(".").pop(), 10) || 0;
    cursor = got.truncated ? got.cursor : undefined;
  } while (cursor);
  return total;
}

// A package that never became whole (a send that failed partway and was
// not sent again) is deleted STALE after its last part arrived, by the
// Worker's hourly schedule; so is the token of a send that stored nothing
const STALE = 12 * 3600 * 1000;

async function sweep(bucket, now) {
  const groups = new Map();
  let cursor;
  do {
    const got = await bucket.list({ prefix: "packages/", cursor });
    for (const o of got.objects) {
      const code = o.key.split("/")[1];
      const m = /\.part-\d+-of-(\d+)$/.exec(o.key);
      const g = groups.get(code) || { keys: [], want: m ? parseInt(m[1], 10) : 1, newest: 0 };
      g.keys.push(o.key);
      g.newest = Math.max(g.newest, new Date(o.uploaded).getTime());
      groups.set(code, g);
    }
    cursor = got.truncated ? got.cursor : undefined;
  } while (cursor);
  let gone = 0;
  for (const [code, g] of groups) {
    if (g.keys.length >= g.want || now - g.newest <= STALE) continue;
    for (const k of g.keys) await bucket.delete(k);
    await bucket.delete(`tokens/${code}`);
    gone++;
  }
  do {
    const got = await bucket.list({ prefix: "tokens/", cursor });
    for (const o of got.objects)
      if (!groups.has(o.key.split("/")[1]) && now - new Date(o.uploaded).getTime() > STALE) await bucket.delete(o.key);
    cursor = got.truncated ? got.cursor : undefined;
  } while (cursor);
  // (of a request that was cut off)
  do {
    const got = await bucket.list({ prefix: "reserved/", cursor });
    for (const o of got.objects) if (now - new Date(o.uploaded).getTime() > 3600 * 1000) await bucket.delete(o.key);
    cursor = got.truncated ? got.cursor : undefined;
  } while (cursor);
  // Who sent how many, of the days before (who is a hash; only today's
  // counts)
  const today = new Date(now).toISOString().slice(0, 10);
  do {
    const got = await bucket.list({ prefix: "limits/", cursor });
    for (const o of got.objects) if (o.key.split("/")[1] < today) await bucket.delete(o.key);
    cursor = got.truncated ? got.cursor : undefined;
  } while (cursor);
  return gone;
}

// What was fixed with a package's token: {token: its hash, name, parts}.
// null: no such package yet
async function registered(bucket, code) {
  const got = await bucket.get(`tokens/${code}`);
  if (!got) return null;
  const said = await got.text();
  if (said.startsWith("{")) return JSON.parse(said);
  // (one from before the name and parts were kept: the file's stored part
  // says them; nothing stored, and the next request does)
  const first = (await bucket.list({ prefix: `packages/${code}/`, limit: 1 })).objects[0];
  if (!first) return { token: said };
  const m = /^(.*?)(?:\.part-\d+-of-(\d+))?$/.exec(first.key.split("/")[2]);
  return { token: said, name: m[1], parts: parseInt(m[2] || "1", 10) };
}

// The parts of a package the bucket holds (a file sent whole: [1])
async function partsHeld(bucket, code) {
  const got = await bucket.list({ prefix: `packages/${code}/` });
  return got.objects.map(o => { const m = /\.part-(\d+)-of-\d+$/.exec(o.key); return m ? parseInt(m[1], 10) : 1; }).sort((a, b) => a - b);
}

async function upload(request, env, url) {
  // (without it an address could be worked out from its hash)
  if (!env.SALT) return json({ error: "the relay isn't set up: tell the Pushraker team in your issue" }, 503);
  const q = url.searchParams;
  const part = parseInt(q.get("part") || "1", 10);
  const parts = parseInt(q.get("parts") || "1", 10);
  const length = parseInt(request.headers.get("Content-Length") || "0", 10);
  if (!(parts >= 1 && parts <= PARTS_MAX && part >= 1 && part <= parts))
    return json({ error: "the relay doesn't take a file in that many parts" }, 400);
  const code = (q.get("code") || "").toUpperCase();
  if (!RX_CODE.test(code)) return json({ error: "the file has no identifier: download diagnostics again" }, 400);
  // The file's own token (Pushraker makes it from the file, so it has it
  // again after a restart): what lets a send go on where it stopped, and
  // keeps anyone else from adding to the package
  const token = request.headers.get("X-Upload-Token") || "";
  if (!/^[a-f0-9]{64}$/.test(token)) return json({ error: "this Pushraker is too old to send to the relay: update it" }, 400);
  let kept = await registered(env.BUCKET, code);
  const other = () => json({ error: "another file has this identifier: download diagnostics again, then send" }, 409);
  if (kept && kept.token !== (await sha(token))) return other();
  // What of it is here already, asked before sending (nothing stored)
  if (q.get("check")) return json({ code, have: kept ? await partsHeld(env.BUCKET, code) : [] });
  if (!(length > 0)) return json({ error: "nothing was sent" }, 400);
  if (length > PART_MAX) return json({ error: "the file is too large for the relay" }, 413);
  const day = new Date().toISOString().slice(0, 10);
  const who = (await sha((request.headers.get("CF-Connecting-IP") || "") + day + env.SALT)).slice(0, 16);
  const name = (q.get("name") || `pushraker-diagnostics-${code}.zip`).replace(/[^A-Za-z0-9._-]/g, "_").slice(0, 120);
  const key = `packages/${code}/${name}` + (parts > 1 ? `.part-${part}-of-${parts}` : "");
  const meta = { name, day, version: (request.headers.get("User-Agent") || "").slice(0, 40) };
  // One file under one code: the same token with another name or number of
  // parts would store any number of files past the daily limit
  if (kept && kept.name !== undefined && (kept.name !== name || kept.parts !== parts)) return other();
  // (a part that is here already: said, not stored twice)
  if (kept && await env.BUCKET.head(key)) return json({ code, have: await partsHeld(env.BUCKET, code) });
  // The bucket takes no more once it holds TOTAL_MAX (asked for every part)
  const space = `reserved/${code}.${part}.${crypto.randomUUID()}.${length}`;
  await env.BUCKET.put(space, "");
  try {
    if ((await reserved(env.BUCKET)) + (await held(env.BUCKET)) > TOTAL_MAX)
      return json({ error: "the relay is full: tell the Pushraker team in your issue" }, 507);
    const mine = JSON.stringify({ token: await sha(token), name, parts });
    if (!kept) {
      // A new package: one address may start only so many a day
      const taken = await place(env.BUCKET, `limits/${day}/${who}/`);
      if (!taken) return json({ error: "too many sent from here today: try again tomorrow" }, 429);
      if (!(await claim(env.BUCKET, `tokens/${code}`, mine))) {
        // Another request was first: only the same file goes on
        await env.BUCKET.delete(taken);
        kept = await registered(env.BUCKET, code);
        if (!kept || kept.token !== (await sha(token)) || kept.name !== name || kept.parts !== parts) return other();
      }
    } else if (kept.name === undefined) await env.BUCKET.put(`tokens/${code}`, mine);
    await env.BUCKET.put(key, request.body, { customMetadata: meta });
  } finally {
    await env.BUCKET.delete(space);
  }
  const have = await partsHeld(env.BUCKET, code);
  // (the whole package here, whichever part came last)
  if (have.length === parts && env.NTFY_URL) {
    try {
      await fetch(env.NTFY_URL, { method: "POST", headers: env.NTFY_TOKEN ? { Authorization: `Bearer ${env.NTFY_TOKEN}` } : {}, body: `Diagnostics ${code}: ${name}` + (parts > 1 ? ` (${parts} parts)` : "") });
    } catch (e) { /* the package is stored either way */ }
  }
  return json({ code, have });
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

export { sweep };

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(sweep(env.BUCKET, Date.now()));
  },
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
