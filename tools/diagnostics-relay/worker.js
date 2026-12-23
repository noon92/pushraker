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
//   POST /upload?part=1&parts=2&size=<whole file>&name=<file name>
//        [&code=<from part 1>]   header X-Upload-Token: <from part 1>
//        body: that part's bytes  -> {"code": "K7M2QX", "token": ...}
//
// The code is made from the receipt R2 gives for the first part it
// stores (that object's version, which no two uploads share), so it
// names something that is really in the bucket. A package's parts are
// kept in a folder of its own (packages/<id>/), with the code beside
// them (packages/<id>/code) and the way back from a code (codes/<code>).
//   GET    /admin/list                      (X-Admin-Key)  -> [{key,size,uploaded}]
//   GET    /admin/get?key=<key>             (X-Admin-Key)  -> the object
//   DELETE /admin/delete?key=<key>          (X-Admin-Key)
//
// Limits (anyone can post here, so they are what keeps it from filling):
// a part at most PART_MAX, a file at most PARTS_MAX parts, DAILY uploads
// a day from one address, and TOTAL_MAX in the bucket at once. NTFY_URL
// (optional secret): a line posted there when a package is complete.

const PART_MAX = 75 * 1024 * 1024;
const PARTS_MAX = 8;
const DAILY = 6;
const TOTAL_MAX = 8 * 1024 * 1024 * 1024;
const ALPHABET = "ABCDEFGHJKMNPQRSTVWXYZ23456789";
const CODE_LENGTH = 6;
const RX_CODE = /^[A-Z0-9]{6}$/;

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

// A code from R2's receipt for a stored object: six letters and digits
// a person can read out and type (none that look alike: no 0 O 1 I L U)
async function codeFrom(receipt) {
  const d = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(receipt)));
  let out = "";
  for (let i = 0; i < CODE_LENGTH; i++) out += ALPHABET[d[i] % ALPHABET.length];
  return out;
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
  let code = q.get("code") || "", token = request.headers.get("X-Upload-Token") || "";
  const name = (q.get("name") || "diagnostics.zip").replace(/[^A-Za-z0-9._-]/g, "_").slice(0, 80);
  const meta = { name, day, version: (request.headers.get("User-Agent") || "").slice(0, 40) };
  if (part === 1) {
    // A new package: one address may start only so many a day, and the
    // bucket takes no more once it holds TOTAL_MAX
    if (await count(env.BUCKET, `limits/${day}/${who}/`, DAILY + 1) >= DAILY)
      return json({ error: "too many sent from here today: try again tomorrow" }, 429);
    const usage = await env.BUCKET.get("limits/usage");
    const used = usage ? parseInt(await usage.text(), 10) || 0 : 0;
    if (used + length > TOTAL_MAX)
      return json({ error: "the relay is full: tell the Pushraker team in your issue" }, 507);
    const id = `${day}-${random(12)}`;
    token = random(24);
    await env.BUCKET.put(`limits/${day}/${who}/${id}`, "");
    const stored = await env.BUCKET.put(`packages/${id}/part-1-of-${parts}`, request.body, { customMetadata: meta });
    // (R2's own receipt for it; its etag where a store gives no version)
    code = await codeFrom(String(stored.version || stored.etag || id));
    // (taken already, one chance in hundreds of millions: another from it)
    for (let n = 0; n < 5 && await env.BUCKET.head(`codes/${code}`); n++) code = await codeFrom(id + code + n);
    await env.BUCKET.put(`codes/${code}`, id);
    await env.BUCKET.put(`packages/${id}/code`, code);
    await env.BUCKET.put(`packages/${id}/token`, await sha(token));
  } else {
    code = code.toUpperCase();
    if (!RX_CODE.test(code)) return json({ error: "no such package" }, 404);
    const where = await env.BUCKET.get(`codes/${code}`);
    const id = where ? await where.text() : "";
    const kept = id ? await env.BUCKET.get(`packages/${id}/token`) : null;
    if (!kept || (await kept.text()) !== (await sha(token)))
      return json({ error: "no such package" }, 404);
    if (await env.BUCKET.head(`packages/${id}/part-${part}-of-${parts}`))
      return json({ error: "that part was already sent" }, 409);
    await env.BUCKET.put(`packages/${id}/part-${part}-of-${parts}`, request.body, { customMetadata: meta });
  }
  const usage = await env.BUCKET.get("limits/usage");
  const used = usage ? parseInt(await usage.text(), 10) || 0 : 0;
  await env.BUCKET.put("limits/usage", String(used + length));
  if (part === parts && env.NTFY_URL) {
    try {
      await fetch(env.NTFY_URL, { method: "POST", body: `Diagnostics ${code}: ${parts} part(s), ${name}` });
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
      const codes = {};
      for (const o of got.objects)
        if (o.key.endsWith("/code")) codes[o.key.split("/")[1]] = await (await env.BUCKET.get(o.key)).text();
      for (const o of got.objects)
        if (/\/part-\d+-of-\d+$/.test(o.key))
          out.push({ key: o.key, code: codes[o.key.split("/")[1]] || "", size: o.size, uploaded: o.uploaded });
      cursor = got.truncated ? got.cursor : undefined;
    } while (cursor);
    return json(out);
  }
  const k = url.searchParams.get("key") || "";
  if (!/^packages\/[A-Za-z0-9-]+\/part-\d+-of-\d+$/.test(k)) return json({ error: "not found" }, 404);
  if (what === "get" && request.method === "GET") {
    const o = await env.BUCKET.get(k);
    if (!o) return json({ error: "not found" }, 404);
    return new Response(o.body, { headers: { "Content-Type": "application/octet-stream", "Content-Length": String(o.size) } });
  }
  if (what === "delete" && request.method === "DELETE") {
    const o = await env.BUCKET.head(k);
    await env.BUCKET.delete(k);
    if (o) {
      const usage = await env.BUCKET.get("limits/usage");
      const used = usage ? parseInt(await usage.text(), 10) || 0 : 0;
      await env.BUCKET.put("limits/usage", String(Math.max(0, used - o.size)));
      // (the package's last part gone: its token and its code go too)
      const id = k.split("/")[1];
      const left = await env.BUCKET.list({ prefix: `packages/${id}/part-`, limit: 1 });
      if (!left.objects.length) {
        const c = await env.BUCKET.get(`packages/${id}/code`);
        if (c) await env.BUCKET.delete(`codes/${await c.text()}`);
        await env.BUCKET.delete(`packages/${id}/code`);
        await env.BUCKET.delete(`packages/${id}/token`);
      }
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
