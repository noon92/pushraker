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

const text = k => new TextDecoder().decode(env.BUCKET.objects.get(k).bytes);
const NAME = "pushraker-diagnostics-20261223-1200-K7M2QX.zip";
let r = await call("POST", `/upload?code=K7M2QX&part=1&parts=1&name=${NAME}`, { body: bytes(1000) });
check("one part: stored under the file's own identifier and name, a token back",
  r.status === 200 && r.data.code === "K7M2QX" && r.data.token.length === 24
  && env.BUCKET.objects.has(`packages/K7M2QX/${NAME}`), JSON.stringify(r));
check("...the token kept only as a hash", text("tokens/K7M2QX") !== r.data.token);
env.BUCKET.objects.set("tokens/SSSSSS", { bytes: new TextEncoder().encode("x"), meta: {}, uploaded: new Date() });
r = await call("POST", "/upload?code=SSSSSS&part=1&parts=1&name=s-SSSSSS.zip", { body: bytes(10), ip: "203.0.113.80" });
check("a send begun and stopped before anything was stored: it can begin again", r.status === 200 && env.BUCKET.objects.has("packages/SSSSSS/s-SSSSSS.zip"), JSON.stringify(r));
r = await call("POST", `/upload?code=K7M2QX&part=1&parts=1&name=other.zip`, { body: bytes(10), ip: "203.0.113.77" });
check("an identifier is one file's: a second under it is refused, with what to do", r.status === 409 && /download diagnostics again/.test(r.data.error), JSON.stringify(r));
for (const bad of ["", "K7M2Q", "K7M2QXX", "k7m2q!", "O0I1LU", "../../x"]) {
  r = await call("POST", `/upload?code=${encodeURIComponent(bad)}&part=1&parts=1`, { body: bytes(10), ip: "203.0.113.78" });
  check(`not an identifier (${JSON.stringify(bad)}): refused`, r.status === 400, JSON.stringify(r));
}
r = await call("POST", `/upload?code=k7m2qz&part=1&parts=1&name=a b/../c.zip`, { body: bytes(10), ip: "203.0.113.79" });
check("small letters are read as capitals; a name can't leave its folder", r.status === 200 && env.BUCKET.objects.has("packages/K7M2QZ/a_b_.._c.zip"), [...env.BUCKET.objects.keys()].filter(k => k.includes("K7M2QZ")).join());

r = await call("POST", "/upload?code=BBBBBB&part=1&parts=2&name=big-BBBBBB.zip", { body: bytes(500) });
const two = r.data;
let bad2 = await call("POST", "/upload?code=BBBBBB&part=2&parts=2&name=big-BBBBBB.zip", { body: bytes(300), headers: { "X-Upload-Token": "wrong" } });
check("a later part without the first part's token: no such package", bad2.status === 404, JSON.stringify(bad2));
r = await call("POST", "/upload?code=BBBBBB&part=2&parts=2&name=big-BBBBBB.zip", { body: bytes(300), headers: { "X-Upload-Token": two.token } });
check("two parts under one identifier, each named as a part", r.status === 200 && env.BUCKET.objects.has("packages/BBBBBB/big-BBBBBB.zip.part-1-of-2") && env.BUCKET.objects.has("packages/BBBBBB/big-BBBBBB.zip.part-2-of-2"), JSON.stringify(r));
r = await call("POST", "/upload?code=BBBBBB&part=2&parts=2&name=big-BBBBBB.zip", { body: bytes(300), headers: { "X-Upload-Token": two.token } });
check("the same part twice: refused", r.status === 409, JSON.stringify(r));

r = await call("POST", "/upload?code=CCCCCC&part=1&parts=99", { body: bytes(10) });
check("too many parts: refused", r.status === 400);
r = await call("POST", "/upload?code=CCCCCC&part=1&parts=1", { body: bytes(10), headers: { "Content-Length": String(80 * 1024 * 1024) } });
check("a part above the limit: refused by its size", r.status === 413, JSON.stringify(r));
r = await call("GET", "/upload");
check("nothing can be read from /upload", r.status === 404);
r = await call("GET", `/packages/K7M2QX/${NAME}`);
check("...nor by a package's name", r.status === 404);

const ids = ["DDDDDD", "EEEEEE", "FFFFFF", "GGGGGG", "HHHHHH", "JJJJJJ", "KKKKKK"];
for (let i = 0; i < 6; i++) await call("POST", `/upload?code=${ids[i]}&part=1&parts=1`, { body: bytes(10), ip: "198.51.100.9" });
r = await call("POST", `/upload?code=${ids[6]}&part=1&parts=1`, { body: bytes(10), ip: "198.51.100.9" });
check("one address, more than six in a day: refused, with why", r.status === 429 && /tomorrow/.test(r.data.error), JSON.stringify(r));
r = await call("POST", `/upload?code=${ids[6]}&part=1&parts=1`, { body: bytes(10), ip: "198.51.100.10" });
check("...another address still can", r.status === 200);

let told = [];
const realFetch = globalThis.fetch;
globalThis.fetch = async (u, o) => { told.push([String(u), o.body, o.headers.Authorization || ""]); return new Response("ok"); };
env.NTFY_URL = "https://ntfy.test/topic";
await call("POST", "/upload?code=MMMMMM&part=1&parts=1&name=pushraker-diagnostics-MMMMMM.zip", { body: bytes(10), ip: "198.51.100.12" });
env.NTFY_TOKEN = "tk_fake";
await call("POST", "/upload?code=QQQQQQ&part=1&parts=1", { body: bytes(10), ip: "198.51.100.13" });
check("an ntfy server that asks for a token: sent as its bearer token, and only when set", told.length === 2 && told[0][2] === "" && told[1][2] === "Bearer tk_fake", JSON.stringify(told));
told.pop();
delete env.NTFY_TOKEN;
globalThis.fetch = realFetch;
delete env.NTFY_URL;
check("a whole package arrived: one line to the project's ntfy, with its identifier and name", told.length === 1 && told[0][0] === "https://ntfy.test/topic" && /MMMMMM/.test(told[0][1]) && /pushraker-diagnostics-MMMMMM\.zip/.test(told[0][1]), JSON.stringify(told));

r = await call("GET", "/admin/list");
check("the list without the admin key: not found", r.status === 404);
r = await call("GET", "/admin/list", { headers: { "X-Admin-Key": "admin-key-for-the-tesT" } });
check("...with a wrong one: not found", r.status === 404);
r = await call("GET", "/admin/list", { headers: { "X-Admin-Key": env.ADMIN_KEY } });
check("...with it: every file with its identifier, nothing else", r.status === 200 && r.data.some(o => o.key === `packages/K7M2QX/${NAME}` && o.code === "K7M2QX") && r.data.every(o => o.key.startsWith("packages/")), JSON.stringify(r.data).slice(0, 200));
r = await call("GET", "/admin/get?key=tokens/K7M2QX", { headers: { "X-Admin-Key": env.ADMIN_KEY } });
check("...a package's token can't be fetched", r.status === 404);
r = await call("GET", `/admin/get?key=packages/K7M2QX/${NAME}`, { headers: { "X-Admin-Key": env.ADMIN_KEY } });
check("...a file fetched whole", r.status === 200 && r.data.length === 1000, String(r.status));
r = await call("DELETE", `/admin/delete?key=packages/K7M2QX/${NAME}`, { headers: { "X-Admin-Key": env.ADMIN_KEY } });
check("...deleted: the file and its token", r.status === 200 && !env.BUCKET.objects.has(`packages/K7M2QX/${NAME}`) && !env.BUCKET.objects.has("tokens/K7M2QX"), JSON.stringify(r));

const big = { bytes: { length: Math.floor(9.7 * 1024 * 1024 * 1024) }, meta: {}, uploaded: new Date() };
env.BUCKET.objects.set("packages/PPPPPP/big.zip", big);
r = await call("POST", "/upload?code=NNNNNN&part=1&parts=1", { body: bytes(10), ip: "198.51.100.11" });
check("the bucket full: refused, with what to do", r.status === 507 && /full/.test(r.data.error), JSON.stringify(r));
r = await call("POST", "/upload?code=BBBBBB&part=2&parts=2&name=x.zip", { body: bytes(10), headers: { "X-Upload-Token": two.token } });
check("...a later part of a file already begun too", r.status === 507, JSON.stringify(r));
env.BUCKET.objects.set("packages/PPPPPP/big.zip", { bytes: { length: 9 * 1024 * 1024 * 1024 }, meta: {}, uploaded: new Date() });
r = await call("POST", "/upload?code=RRRRRR&part=1&parts=1", { body: bytes(10), ip: "198.51.100.14" });
check("...9 GB held: still taken", r.status === 200, JSON.stringify(r));
env.BUCKET.objects.delete("packages/PPPPPP/big.zip");
r = await call("POST", "/upload?code=NNNNNN&part=1&parts=1", { body: bytes(10), ip: "198.51.100.11" });
check("...files gone from the bucket (its 60-day rule) stop counting: taken again", r.status === 200, JSON.stringify(r));

console.log(`${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
