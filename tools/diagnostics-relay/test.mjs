// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-PackageHomePage: https://github.com/noon92/pushraker
// SPDX-FileCopyrightText: Copyright (c) 2026 @noon92
//
// The relay (worker.js) against a bucket kept in memory: node test.mjs.
// Prints one line per check ("ok ..." / "FAIL ..."), then "N passed, M failed".
import worker from "./worker.js";

class Bucket {
  constructor() { this.objects = new Map(); this.puts = 0; }
  async put(key, value, opts = {}) {
    let bytes;
    if (typeof value === "string") bytes = new TextEncoder().encode(value);
    else if (value && typeof value.getReader === "function") bytes = new Uint8Array(await new Response(value).arrayBuffer());
    else bytes = new Uint8Array(value || []);
    this.objects.set(key, { bytes, meta: opts.customMetadata || {}, uploaded: new Date() });
    // (R2's receipt: a version no two puts share)
    return { key, size: bytes.length, version: "v" + (++this.puts) + "-" + Math.random().toString(36).slice(2) };
  }
  async get(key) {
    const o = this.objects.get(key);
    if (!o) return null;
    return { size: o.bytes.length, body: new Blob([o.bytes]).stream(), text: async () => new TextDecoder().decode(o.bytes) };
  }
  async head(key) { const o = this.objects.get(key); return o ? { size: o.bytes.length } : null; }
  async delete(key) { this.objects.delete(key); }
  async list({ prefix = "", limit = 1000 } = {}) {
    const objects = [...this.objects.entries()].filter(([k]) => k.startsWith(prefix)).slice(0, limit)
      .map(([key, o]) => ({ key, size: o.bytes.length, uploaded: o.uploaded }));
    return { objects, truncated: false };
  }
}

let passed = 0, failed = 0;
function check(name, ok, detail = "") {
  if (ok) { passed++; console.log("ok    " + name); }
  else { failed++; console.log("FAIL  " + name + "  " + detail); }
}
const env = { BUCKET: new Bucket(), ADMIN_KEY: "admin-key-for-the-test", SALT: "s" };
const call = async (method, path, { body, headers = {}, ip = "203.0.113.5" } = {}) => {
  const h = new Headers(headers);
  h.set("CF-Connecting-IP", ip);
  if (body && !h.has("Content-Length")) h.set("Content-Length", String(body.length));
  const r = await worker.fetch(new Request("https://relay.test" + path, { method, headers: h, body, duplex: body ? "half" : undefined }), env);
  let data = null;
  const text = await r.text();
  try { data = JSON.parse(text); } catch (e) { data = text; }
  return { status: r.status, data };
};
const bytes = n => new Uint8Array(n).fill(7);

let r = await call("POST", "/upload?part=1&parts=1&name=pushraker-diagnostics-1.zip", { body: bytes(1000) });
const code = r.data.code;
check("one part: stored, a six-character code (no look-alikes, no marks) and a token back", r.status === 200 && /^[A-HJKMNP-TV-Z2-9]{6}$/.test(code) && r.data.token.length === 24, JSON.stringify(r));
const text = k => new TextDecoder().decode(env.BUCKET.objects.get(k).bytes);
const id = text(`codes/${code}`);
check("...in the bucket in a folder of its own, found by its code, the token kept only as a hash",
  env.BUCKET.objects.has(`packages/${id}/part-1-of-1`) && text(`packages/${id}/code`) === code
  && text(`packages/${id}/token`) !== r.data.token, id);
const again = await call("POST", "/upload?part=1&parts=1&name=pushraker-diagnostics-1.zip", { body: bytes(1000), ip: "203.0.113.77" });
check("the same file sent again: another code (the code is the upload's, by R2's receipt, not the file's)",
  again.status === 200 && again.data.code !== code, again.data.code);

r = await call("POST", "/upload?part=1&parts=2&name=big.zip", { body: bytes(500) });
const two = r.data;
let bad = await call("POST", `/upload?part=2&parts=2&code=${two.code}`, { body: bytes(300), headers: { "X-Upload-Token": "wrong" } });
check("a later part without the first part's token: no such package", bad.status === 404, JSON.stringify(bad));
r = await call("POST", `/upload?part=2&parts=2&code=${two.code}`, { body: bytes(300), headers: { "X-Upload-Token": two.token } });
check("two parts under one code", r.status === 200 && r.data.code === two.code && env.BUCKET.objects.has(`packages/${text(`codes/${two.code}`)}/part-2-of-2`), JSON.stringify(r));
r = await call("POST", `/upload?part=2&parts=2&code=${two.code}`, { body: bytes(300), headers: { "X-Upload-Token": two.token } });
check("the same part twice: refused", r.status === 409, JSON.stringify(r));

r = await call("POST", "/upload?part=1&parts=99", { body: bytes(10) });
check("too many parts: refused", r.status === 400);
r = await call("POST", "/upload?part=1&parts=1", { body: bytes(10), headers: { "Content-Length": String(80 * 1024 * 1024) } });
check("a part above the limit: refused by its size", r.status === 413 || r.status === 400, JSON.stringify(r));
r = await call("GET", "/upload");
check("nothing can be read from /upload", r.status === 404);
r = await call("GET", `/packages/${id}/part-1-of-1`);
check("...nor by a package's name", r.status === 404);

for (let i = 0; i < 6; i++) await call("POST", "/upload?part=1&parts=1", { body: bytes(10), ip: "198.51.100.9" });
r = await call("POST", "/upload?part=1&parts=1", { body: bytes(10), ip: "198.51.100.9" });
check("one address, more than six in a day: refused, with why", r.status === 429 && /tomorrow/.test(r.data.error), JSON.stringify(r));
r = await call("POST", "/upload?part=1&parts=1", { body: bytes(10), ip: "198.51.100.10" });
check("...another address still can", r.status === 200);

r = await call("GET", "/admin/list");
check("the list without the admin key: not found", r.status === 404);
r = await call("GET", "/admin/list", { headers: { "X-Admin-Key": "admin-key-for-the-tesT" } });
check("...with a wrong one: not found", r.status === 404);
r = await call("GET", "/admin/list", { headers: { "X-Admin-Key": env.ADMIN_KEY } });
check("...with it: every part with its code, nothing else", r.status === 200 && r.data.some(o => o.key === `packages/${id}/part-1-of-1` && o.code === code) && r.data.every(o => /part-\d+-of-\d+$/.test(o.key)), JSON.stringify(r.data).slice(0, 200));
r = await call("GET", `/admin/get?key=packages/${id}/token`, { headers: { "X-Admin-Key": env.ADMIN_KEY } });
check("...a package's token can't be fetched", r.status === 404);
r = await call("GET", `/admin/get?key=packages/${id}/part-1-of-1`, { headers: { "X-Admin-Key": env.ADMIN_KEY } });
check("...a part fetched whole", r.status === 200 && r.data.length === 1000, String(r.status));
r = await call("GET", "/admin/get?key=limits/usage", { headers: { "X-Admin-Key": env.ADMIN_KEY } });
check("...only packages can be fetched", r.status === 404);
const before = parseInt(new TextDecoder().decode(env.BUCKET.objects.get("limits/usage").bytes), 10);
r = await call("DELETE", `/admin/delete?key=packages/${id}/part-1-of-1`, { headers: { "X-Admin-Key": env.ADMIN_KEY } });
const after = parseInt(new TextDecoder().decode(env.BUCKET.objects.get("limits/usage").bytes), 10);
check("...deleted: the part, its token, its code, and its room given back", r.status === 200 && !env.BUCKET.objects.has(`packages/${id}/part-1-of-1`) && !env.BUCKET.objects.has(`packages/${id}/token`) && !env.BUCKET.objects.has(`codes/${code}`) && before - after === 1000, `${before} ${after}`);

env.BUCKET.objects.set("limits/usage", { bytes: new TextEncoder().encode(String(8 * 1024 * 1024 * 1024)), meta: {}, uploaded: new Date() });
r = await call("POST", "/upload?part=1&parts=1", { body: bytes(10), ip: "198.51.100.11" });
check("the bucket full: refused, with what to do", r.status === 507 && /full/.test(r.data.error), JSON.stringify(r));

console.log(`${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
