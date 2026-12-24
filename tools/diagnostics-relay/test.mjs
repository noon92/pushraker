// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-PackageHomePage: https://github.com/noon92/pushraker
// SPDX-FileCopyrightText: Copyright (c) 2026 @noon92
//
// The relay (worker.js) against a bucket kept in memory: node test.mjs.
// Prints one line per check ("ok ..." / "FAIL ..."), then "N passed, M failed".
import worker, { sweep } from "./worker.js";

// (each call takes a moment, as R2's do, so requests at once interleave; a
// conditional put is decided in one step)
const moment = () => new Promise(ok => setTimeout(ok, Math.random() * 2));
class Bucket {
  constructor() { this.objects = new Map(); this.puts = 0; this.most = 0; }
  held() { let n = 0; for (const [k, o] of this.objects) if (k.startsWith("packages/")) n += o.bytes.length; return n; }
  async put(key, value, opts = {}) {
    await moment();
    let bytes;
    if (typeof value === "string") bytes = new TextEncoder().encode(value);
    else if (value && typeof value.getReader === "function") bytes = new Uint8Array(await new Response(value).arrayBuffer());
    else bytes = new Uint8Array(value || []);
    if (opts.onlyIf && opts.onlyIf.get("If-None-Match") === "*" && this.objects.has(key)) return null;
    this.objects.set(key, { bytes, meta: opts.customMetadata || {}, uploaded: new Date() });
    this.most = Math.max(this.most, this.held());
    if (!key.startsWith("packages/")) this.puts--;      // (counted: files)
    // (R2's receipt: a version no two puts share)
    return { key, size: bytes.length, version: "v" + (++this.puts) + "-" + Math.random().toString(36).slice(2) };
  }
  async get(key) {
    await moment();
    const o = this.objects.get(key);
    if (!o) return null;
    return { size: o.bytes.length, body: new Blob([o.bytes]).stream(), text: async () => new TextDecoder().decode(o.bytes) };
  }
  async head(key) { const o = this.objects.get(key); return o ? { size: o.bytes.length } : null; }
  async delete(key) { this.objects.delete(key); }
  async list({ prefix = "", limit = 1000 } = {}) {
    await moment();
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
const T1 = "a".repeat(64), T2 = "b".repeat(64);
const call = async (method, path, { body, headers = {}, ip = "203.0.113.5" } = {}) => {
  const h = new Headers(headers);
  h.set("CF-Connecting-IP", ip);
  if (body && !h.has("Content-Length")) h.set("Content-Length", String(body.length));
  // (the file's own token: every upload carries one)
  if (!h.has("X-Upload-Token") && path.startsWith("/upload")) h.set("X-Upload-Token", T1);
  const r = await worker.fetch(new Request("https://relay.test" + path, { method, headers: h, body, duplex: body ? "half" : undefined }), env);
  let data = null;
  const text = await r.text();
  try { data = JSON.parse(text); } catch (e) { data = text; }
  return { status: r.status, data };
};
const bytes = n => new Uint8Array(n).fill(7);

const text = k => new TextDecoder().decode(env.BUCKET.objects.get(k).bytes);
const NAME = "pushraker-diagnostics-20261223-1200-K7M2QX.zip";
let r = await call("POST", "/upload?code=K7M2QX&parts=1&check=1");
check("asked first what is here: nothing, and nothing stored by asking", r.status === 200 && r.data.have.length === 0 && env.BUCKET.objects.size === 0, JSON.stringify(r));
r = await call("POST", `/upload?code=K7M2QX&part=1&parts=1&name=${NAME}`, { body: bytes(1000) });
check("one part: stored under the file's own identifier and name",
  r.status === 200 && r.data.code === "K7M2QX" && String(r.data.have) === "1"
  && env.BUCKET.objects.has(`packages/K7M2QX/${NAME}`), JSON.stringify(r));
check("...the file's token kept only as a hash", !text("tokens/K7M2QX").includes(T1) && JSON.parse(text("tokens/K7M2QX")).token.length === 64);
r = await call("POST", "/upload?code=K7M2QX&parts=1&check=1");
check("the same file asked about again (Pushraker restarted, or Send pressed twice): found whole", r.status === 200 && String(r.data.have) === "1", JSON.stringify(r));
r = await call("POST", `/upload?code=K7M2QX&part=1&parts=1&name=${NAME}`, { body: bytes(1000) });
check("...and sent again: said to be here, not stored twice", r.status === 200 && String(r.data.have) === "1" && env.BUCKET.puts === 1, String(env.BUCKET.puts));
r = await call("POST", "/upload?code=K7M2QX&part=1&parts=1&name=other.zip", { body: bytes(10), ip: "203.0.113.77", headers: { "X-Upload-Token": T2 } });
check("another file under that identifier: refused, with what to do", r.status === 409 && /download diagnostics again/.test(r.data.error) && !env.BUCKET.objects.has("packages/K7M2QX/other.zip"), JSON.stringify(r));
r = await call("POST", "/upload?code=K7M2QX&parts=1&check=1", { headers: { "X-Upload-Token": T2 } });
check("...and it isn't told what is there", r.status === 409, JSON.stringify(r));
r = await call("POST", "/upload?code=TTTTTT&part=1&parts=1", { body: bytes(10), headers: { "X-Upload-Token": "short" } });
check("no proper token (an older Pushraker): refused, saying to update", r.status === 400 && /update/.test(r.data.error), JSON.stringify(r));
for (const bad of ["", "K7M2Q", "K7M2QXX", "k7m2q!", "O0I1LU", "../../x"]) {
  r = await call("POST", `/upload?code=${encodeURIComponent(bad)}&part=1&parts=1`, { body: bytes(10), ip: "203.0.113.78" });
  check(`not an identifier (${JSON.stringify(bad)}): refused`, r.status === 400, JSON.stringify(r));
}
r = await call("POST", `/upload?code=k7m2qz&part=1&parts=1&name=a b/../c.zip`, { body: bytes(10), ip: "203.0.113.79" });
check("small letters are read as capitals; a name can't leave its folder", r.status === 200 && env.BUCKET.objects.has("packages/K7M2QZ/a_b_.._c.zip"), [...env.BUCKET.objects.keys()].filter(k => k.includes("K7M2QZ")).join());

let told = [];
const realFetch = globalThis.fetch;
globalThis.fetch = async (u, o) => { told.push([String(u), o.body, o.headers.Authorization || ""]); return new Response("ok"); };
env.NTFY_URL = "https://ntfy.test/topic";
r = await call("POST", "/upload?code=BBBBBB&part=1&parts=3&name=big-BBBBBB.zip", { body: bytes(500) });
r = await call("POST", "/upload?code=BBBBBB&part=2&parts=3&name=big-BBBBBB.zip", { body: bytes(300), headers: { "X-Upload-Token": T2 } });
check("a later part with another file's token: refused", r.status === 409, JSON.stringify(r));
r = await call("POST", "/upload?code=BBBBBB&part=3&parts=3&name=big-BBBBBB.zip", { body: bytes(300) });
check("parts under one identifier, each named as a part; not whole yet: nobody told", r.status === 200 && String(r.data.have) === "1,3" && env.BUCKET.objects.has("packages/BBBBBB/big-BBBBBB.zip.part-1-of-3") && told.length === 0, JSON.stringify(r));
r = await call("POST", "/upload?code=BBBBBB&parts=3&check=1");
check("a send cut off partway (its Pushraker restarted): asked again with the file's token, told which parts are here", r.status === 200 && String(r.data.have) === "1,3", JSON.stringify(r));
r = await call("POST", "/upload?code=BBBBBB&part=2&parts=3&name=big-BBBBBB.zip", { body: bytes(300) });
check("...the missing part sent: whole, and the project's ntfy told once, with its identifier and name", r.status === 200 && String(r.data.have) === "1,2,3" && told.length === 1 && told[0][0] === "https://ntfy.test/topic" && /BBBBBB/.test(told[0][1]) && /big-BBBBBB\.zip \(3 parts\)/.test(told[0][1]) && told[0][2] === "", JSON.stringify(told));
r = await call("POST", "/upload?code=BBBBBB&part=2&parts=3&name=big-BBBBBB.zip", { body: bytes(300) });
check("...a part sent twice: said to be here, nobody told again", r.status === 200 && told.length === 1, JSON.stringify(r));
env.NTFY_TOKEN = "tk_fake";
await call("POST", "/upload?code=QQQQQQ&part=1&parts=1", { body: bytes(10), ip: "198.51.100.13" });
check("an ntfy server that asks for a token: sent as its bearer token", told.length === 2 && told[1][2] === "Bearer tk_fake", JSON.stringify(told));
delete env.NTFY_TOKEN;
globalThis.fetch = realFetch;
delete env.NTFY_URL;
env.BUCKET.objects.set("tokens/SSSSSS", { bytes: new TextEncoder().encode("0".repeat(64)), meta: {}, uploaded: new Date() });
r = await call("POST", "/upload?code=SSSSSS&part=1&parts=1&name=s-SSSSSS.zip", { body: bytes(10), ip: "203.0.113.80", headers: { "X-Upload-Token": T2 } });
check("(a token is compared by its hash)", r.status === 409, JSON.stringify(r));

r = await call("POST", "/upload?code=CCCCCC&part=1&parts=99", { body: bytes(10) });
check("too many parts: refused", r.status === 400);
r = await call("POST", "/upload?code=CCCCCC&part=1&parts=1", { body: bytes(10), headers: { "Content-Length": String(80 * 1024 * 1024) } });
check("a part above the limit: refused by its size", r.status === 413, JSON.stringify(r));
r = await call("GET", "/upload");
check("nothing can be read from /upload", r.status === 404);
r = await call("GET", `/packages/K7M2QX/${NAME}`);
check("...nor by a package's name", r.status === 404);

// One identifier holds one file
let stored = env.BUCKET.objects.size;
for (const q of ["parts=1&name=f1.zip", "parts=1&name=f2.zip", `parts=2&name=${NAME}`, `part=2&parts=8&name=${NAME}`]) {
  r = await call("POST", `/upload?code=K7M2QX&${q}`, { body: bytes(10) });
  check(`the same identifier and token with another name or number of parts (${q}): refused, nothing stored`, r.status === 409 && env.BUCKET.objects.size === stored, JSON.stringify(r));
}
const old = async (code, keys) => { env.BUCKET.objects.set(`tokens/${code}`, { bytes: env.BUCKET.objects.get("tokens/BBBBBB") && new TextEncoder().encode(JSON.parse(text("tokens/BBBBBB")).token), meta: {}, uploaded: new Date() }); for (const k of keys) await env.BUCKET.put(`packages/${code}/${k}`, "x"); };
await old("BBBBB2", ["o-BBBBB2.zip.part-1-of-2"]);
r = await call("POST", "/upload?code=BBBBB2&part=1&parts=1&name=p.zip", { body: bytes(10) });
check("a package from before that rule: its stored part says its name and parts", r.status === 409, JSON.stringify(r));
r = await call("POST", "/upload?code=BBBBB2&part=2&parts=2&name=o-BBBBB2.zip", { body: bytes(10) });
check("...and the rest of it is still taken", r.status === 200 && String(r.data.have) === "1,2", JSON.stringify(r));
await old("BBBBB3", []);
await call("POST", "/upload?code=BBBBB3&part=1&parts=1&name=p.zip", { body: bytes(10) });
r = await call("POST", "/upload?code=BBBBB3&part=1&parts=1&name=q.zip", { body: bytes(10) });
check("...one with nothing stored: fixed by the first file", r.status === 409, JSON.stringify(r));
delete env.SALT;
r = await call("POST", "/upload?code=BBBBB4&part=1&parts=1", { body: bytes(10), ip: "198.51.100.20" });
check("without SALT: nothing is taken, no address kept", r.status === 503 && !env.BUCKET.objects.has("tokens/BBBBB4"), JSON.stringify(r));
env.SALT = "s";

const ids = ["DDDDDD", "EEEEEE", "FFFFFF", "GGGGGG", "HHHHHH", "JJJJJJ", "KKKKKK"];
for (let i = 0; i < 6; i++) await call("POST", `/upload?code=${ids[i]}&part=1&parts=1`, { body: bytes(10), ip: "198.51.100.9" });
r = await call("POST", `/upload?code=${ids[6]}&part=1&parts=1`, { body: bytes(10), ip: "198.51.100.9" });
check("one address, more than six in a day: refused, with why", r.status === 429 && /tomorrow/.test(r.data.error), JSON.stringify(r));
r = await call("POST", `/upload?code=${ids[6]}&part=1&parts=1`, { body: bytes(10), ip: "198.51.100.10" });
check("...another address still can", r.status === 200);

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
env.BUCKET.objects.set("packages/PPPPPP/big.zip", { bytes: { length: 9 * 1024 * 1024 * 1024 }, meta: {}, uploaded: new Date() });
r = await call("POST", "/upload?code=RRRRRR&part=1&parts=1", { body: bytes(10), ip: "198.51.100.14" });
check("...9 GB held: still taken", r.status === 200, JSON.stringify(r));
env.BUCKET.objects.delete("packages/PPPPPP/big.zip");
r = await call("POST", "/upload?code=NNNNNN&part=1&parts=1", { body: bytes(10), ip: "198.51.100.11" });
check("...files gone from the bucket (its 60-day rule) stop counting: taken again", r.status === 200, JSON.stringify(r));

// Many requests at the same moment
const files = p => [...env.BUCKET.objects.keys()].filter(k => k.startsWith(p));
let all = await Promise.all([...Array(20).keys()].map(i => call("POST", `/upload?code=S2S2S2&name=f${i}.zip`, { body: bytes(10), ip: "198.51.100.20" })));
check("20 names under one identifier at once: one file kept, the others refused", files("packages/S2S2S2/").length === 1 && all.filter(x => x.status === 200).length === 1, files("packages/S2S2S2/").join());
const today = new Date().toISOString().slice(0, 10);
check("...and one place of the day used, no more", files(`limits/${today}/`).filter(k => env.BUCKET.objects.get(k)).length > 0 && (await Promise.all([1, 2, 3, 4, 5, 6].map(i => call("POST", `/upload?code=S2${"ABCDEF"[i - 1]}2S2`, { body: bytes(10), ip: "198.51.100.20" })))).filter(x => x.status === 200).length === 5);
all = await Promise.all(["TTTTTT", "TTTTTA", "TTTTTB", "TTTTTC", "TTTTTD", "TTTTTE", "TTTTTF", "TTTTTG", "TTTTTH", "TTTTTJ", "TTTTTK", "TTTTTM"].map(c => call("POST", `/upload?code=${c}`, { body: bytes(10), ip: "198.51.100.21" })));
check("12 files from one address at once: six taken, not one more", all.filter(x => x.status === 200).length === 6 && all.filter(x => x.status === 429).length === 6, all.map(x => x.status).join());
all = await Promise.all([1, 2, 3].map(n => call("POST", `/upload?code=TTTTTN&part=${n}&parts=3&name=p.zip`, { body: bytes(10), ip: "198.51.100.22" })));
check("one file's parts at once: all taken, as one file of the day", all.every(x => x.status === 200) && files("packages/TTTTTN/").length === 3, all.map(x => x.status).join());
all = await Promise.all([T1, T2].map(t => call("POST", "/upload?code=TTTTTP&name=p.zip", { body: bytes(10), ip: "198.51.100.23", headers: { "X-Upload-Token": t } })));
check("two senders, one identifier, at once: one of them has it", all.map(x => x.status).sort().join() === "200,409", all.map(x => x.status).join());
const total = Math.floor(9.7 * 1024 * 1024 * 1024);
env.BUCKET.objects.set("packages/PPPPPP/big.zip", { bytes: { length: total - env.BUCKET.held() - 2500 }, meta: {}, uploaded: new Date() });
env.BUCKET.most = 0;
all = await Promise.all([...Array(12).keys()].map(i => call("POST", `/upload?code=UUUUU${"ABCDEFGHJKMN"[i]}`.replaceAll("U", "V"), { body: bytes(1000), ip: `198.51.100.${30 + i}` })));
check("the bucket nearly full, 12 files at once: never more than its limit", env.BUCKET.most <= total && all.every(x => x.status === 200 || x.status === 507) && all.some(x => x.status === 507), `${env.BUCKET.most - total} ` + all.map(x => x.status).join());
r = await call("POST", "/upload?code=VVVVVP", { body: bytes(100), ip: "198.51.100.50" });
check("...what is left can still be used; nothing stays reserved", r.status === 200 && files("reserved/").length === 0, JSON.stringify(r));
env.BUCKET.objects.delete("packages/PPPPPP/big.zip");

// Packages that never became whole
const at = h => new Date(Date.now() - h * 3600 * 1000);
const put = (k, h) => env.BUCKET.objects.set(k, { bytes: new Uint8Array(5), meta: {}, uploaded: at(h) });
put("packages/VVVVVV/v-VVVVVV.zip.part-1-of-2", 13); put("tokens/VVVVVV", 13);
put("packages/WWWWWW/w-WWWWWW.zip.part-1-of-2", 11); put("tokens/WWWWWW", 11);
put("packages/XXXXXX/x-XXXXXX.zip.part-1-of-2", 30); put("packages/XXXXXX/x-XXXXXX.zip.part-2-of-2", 30); put("tokens/XXXXXX", 30);
put("packages/YYYYYY/y-YYYYYY.zip", 40); put("tokens/YYYYYY", 40);
put("packages/ZZZZZZ/z-ZZZZZZ.zip.part-1-of-3", 20); put("packages/ZZZZZZ/z-ZZZZZZ.zip.part-2-of-3", 1); put("tokens/ZZZZZZ", 20);
put("tokens/AAAAAA", 13); put("tokens/CCCCCC", 2);
put("reserved/AAAAAA.1.x.5", 2); put("reserved/CCCCCC.1.x.5", 0);
env.BUCKET.objects.set("limits/2026-01-01/abc/K7M2QX", { bytes: new Uint8Array(0), meta: {}, uploaded: new Date() });
const todays = [...env.BUCKET.objects.keys()].filter(k => k.startsWith("limits/")).length - 1;
let waited = null;
await worker.scheduled({}, env, { waitUntil: p => { waited = p; } });
const gone = await waited;
const has = k => env.BUCKET.objects.has(k);
check("a package still missing parts 12 hours after its last one: deleted with its token, on the Worker's schedule", gone === 1 && !has("packages/VVVVVV/v-VVVVVV.zip.part-1-of-2") && !has("tokens/VVVVVV"), String(gone));
check("...one missing parts for less than that, or whose last part is recent: kept", has("packages/WWWWWW/w-WWWWWW.zip.part-1-of-2") && has("tokens/WWWWWW") && has("packages/ZZZZZZ/z-ZZZZZZ.zip.part-1-of-3") && has("tokens/ZZZZZZ"));
check("...whole packages, however old: kept", has("packages/XXXXXX/x-XXXXXX.zip.part-1-of-2") && has("packages/XXXXXX/x-XXXXXX.zip.part-2-of-2") && has("packages/YYYYYY/y-YYYYYY.zip") && has("tokens/YYYYYY"));
check("...the token of a send that stored nothing, after 12 hours: deleted; a recent one kept", !has("tokens/AAAAAA") && has("tokens/CCCCCC"));

check("space reserved by a request that was cut off: free again after an hour", !has("reserved/AAAAAA.1.x.5") && has("reserved/CCCCCC.1.x.5"));
check("who sent how many on earlier days: deleted; today's kept", !has("limits/2026-01-01/abc/K7M2QX") && todays > 0 && [...env.BUCKET.objects.keys()].filter(k => k.startsWith("limits/")).length === todays);

console.log(`${passed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
