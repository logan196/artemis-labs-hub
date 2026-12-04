#!/usr/bin/env node
// Young Lab (UCSF) page: young.html. Opens with the Young Lab password, which wraps a Young-only AES-GCM key
// (~/.artemis/young-key). It is NOT the hub master key, so this password can never open any other lab.
//
// Writes:
//   data/young/pass.json        PBKDF2-SHA256 (600k) wrap of the Young key under the password
//   data/young/index.enc        encrypted manifest: page text, portal links, document list
//   data/young/<random id>.enc  12-byte IV || AES-GCM ciphertext of each PDF (random ids; nothing identifying in the repo)
// Password: env YOUNG_PASSWORD (required).
// Sources: ~/artemis-biolabs/young-ucsf/current/ (see its README.md).
// Usage: YOUNG_PASSWORD=... node tools/build_young_reports.mjs
import { webcrypto as wc, createHash, randomBytes } from "node:crypto";
import { readFileSync, writeFileSync, existsSync, mkdirSync, chmodSync } from "node:fs";
import { join, dirname } from "node:path";
import { homedir } from "node:os";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const OUT = join(ROOT, "data/young");
const CUR = join(homedir(), "artemis-biolabs/young-ucsf/current");
const KEY_PATH = join(homedir(), ".artemis", "young-key");
const ITER = 600000;

const PORTALS = [
  { title: "GliaBench results", desc: "Peer-reviewed figures and leaderboard: 12 annotation methods, 17 Xenium sections, 8 tumours.",
    url: "https://logan-9726-artemis-young-gbm-viewer.static.hf.space/gliabench/index.html", tag: "Results" },
  { title: "GBM immune architecture portal", desc: "Interactive portal for the Young Lab: workflow canvas and Ask-the-data.",
    url: "https://logan-9726-artemis-young-gbm-v2.static.hf.space/index.html", tag: "Portal" },
  { title: "17-section BANKSY explorer", desc: "Spatial domains on every GBM-Space Xenium section.",
    url: "https://logan-9726-artemis-young-gbm-viewer.static.hf.space/banksy/workspace/index.html", tag: "Explorer" },
  { title: "GliaBench public demo", desc: "In-browser demo on two public sections. This is the version safe to share.",
    url: "https://logan-9726-artemis-spatial-glia-bench.static.hf.space/", tag: "Public demo" },
];
const DOCS = [
  { key: "manuscript", title: "Manuscript draft v2.3", desc: "27 pages with the peer-reviewed figures. Unpublished; please don't forward.",
    src: "manuscript/GliaBench_manuscript_v2.3.pdf", download: "GliaBench_manuscript_draft_v2.3.pdf" },
  { key: "briefing", title: "One-page briefing", desc: "GliaBench summary and proposed next steps.",
    src: "briefing/GliaBench_briefing_1page.pdf", download: "GliaBench_briefing.pdf" },
  { key: "figures-review", title: "All figures", desc: "Every main and supplementary figure at print size (33 pages).",
    src: "figures_v2/FIGURES_REVIEW.pdf", download: "GliaBench_figures.pdf" },
  { key: "supp-per-tumour", title: "Every method in each tumour", desc: "Supplementary Fig. S3, 8 pages.",
    src: "figures_v2/supplementary_per_tumour.pdf", download: "GliaBench_S3_per_tumour.pdf" },
  { key: "supp-all-sections", title: "Every method in every section", desc: "Supplementary Fig. S4, 17 pages.",
    src: "figures_v2/supplementary_all_sections.pdf", download: "GliaBench_S4_all_sections.pdf" },
];

const password = process.env.YOUNG_PASSWORD;
if (!password) throw new Error("set YOUNG_PASSWORD");

let keyHex;
if (existsSync(KEY_PATH)) keyHex = readFileSync(KEY_PATH, "utf8").trim();
else {
  keyHex = randomBytes(32).toString("hex");
  mkdirSync(dirname(KEY_PATH), { recursive: true });
  writeFileSync(KEY_PATH, keyHex + "\n");
  chmodSync(KEY_PATH, 0o600);
}
if (!/^[0-9a-f]{64}$/i.test(keyHex)) throw new Error("young-key must be 64 hex chars");
const raw = Buffer.from(keyHex, "hex");
const key = await wc.subtle.importKey("raw", raw, "AES-GCM", false, ["encrypt", "decrypt"]);

const seal = async (bytes) => {
  const iv = wc.getRandomValues(new Uint8Array(12));
  const ct = new Uint8Array(await wc.subtle.encrypt({ name: "AES-GCM", iv }, key, bytes));
  return Buffer.concat([Buffer.from(iv), Buffer.from(ct)]);
};
const open = async (buf) => Buffer.from(await wc.subtle.decrypt({ name: "AES-GCM", iv: buf.subarray(0, 12) }, key, buf.subarray(12)));

mkdirSync(OUT, { recursive: true });

// Password wrap of the Young key.
const salt = wc.getRandomValues(new Uint8Array(16));
const base = await wc.subtle.importKey("raw", new TextEncoder().encode(password), "PBKDF2", false, ["deriveKey"]);
const kek = await wc.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt, iterations: ITER }, base,
  { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
const wrapIv = wc.getRandomValues(new Uint8Array(12));
const wrapped = new Uint8Array(await wc.subtle.encrypt({ name: "AES-GCM", iv: wrapIv }, kek, raw));
const b64 = (u) => Buffer.from(u).toString("base64");
writeFileSync(join(OUT, "pass.json"), JSON.stringify({ v: 1, kdf: "PBKDF2-SHA256", iter: ITER, salt: b64(salt), wrapIv: b64(wrapIv), wrappedKey: b64(wrapped) }));

// Documents. Blobs sealed under an older key cannot be reused, so reuse only those that decrypt under this key.
const manifestPath = join(OUT, "index.enc");
let previous = { docs: [] };
if (existsSync(manifestPath)) { try { previous = JSON.parse(await open(readFileSync(manifestPath))); } catch { previous = { docs: [] }; } }
const docs = [];
for (const d of DOCS) {
  const bytes = readFileSync(join(CUR, d.src));
  if (!bytes.subarray(0, 5).equals(Buffer.from("%PDF-"))) throw new Error(`${d.src} is not a PDF`);
  const sha256 = createHash("sha256").update(bytes).digest("hex");
  const old = previous.docs.find((x) => x.key === d.key);
  const reuse = old && old.sha256 === sha256 && existsSync(join(OUT, `${old.id}.enc`));
  const id = reuse ? old.id : randomBytes(8).toString("hex");
  if (!reuse) writeFileSync(join(OUT, `${id}.enc`), await seal(bytes));
  docs.push({ key: d.key, id, title: d.title, desc: d.desc, download: d.download, bytes: bytes.length, sha256 });
  console.log(`${reuse ? "kept   " : "sealed "} ${d.key.padEnd(18)} ${(bytes.length / 1048576).toFixed(1)} MB`);
}
const page = {
  lab: "Young Lab · UCSF Neurological Surgery",
  heading: "GliaBench",
  sub: "Benchmarking spatial cell-type annotation in glioblastoma",
  note: "Draft materials are unpublished. Please don't share them outside the lab until authorship is agreed; the public demo is the shareable version.",
};
writeFileSync(manifestPath, await seal(Buffer.from(JSON.stringify({ v: 2, built: new Date().toISOString(), ...page, portals: PORTALS, docs }))));

// Round-trip checks: the password unwraps the key, and every blob decrypts to its source bytes.
let pj;
try { pj = JSON.parse(readFileSync(join(OUT, "pass.json"), "utf8")); }
catch (e) { throw new Error(`cannot re-read data/young/pass.json: ${e.message}`); }
const kek2 = await wc.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt: Buffer.from(pj.salt, "base64"), iterations: pj.iter }, base,
  { name: "AES-GCM", length: 256 }, false, ["decrypt"]);
const un = Buffer.from(await wc.subtle.decrypt({ name: "AES-GCM", iv: Buffer.from(pj.wrapIv, "base64") }, kek2, Buffer.from(pj.wrappedKey, "base64")));
if (!un.equals(raw)) throw new Error("password wrap round-trip failed");
for (const d of docs) {
  const back = await open(readFileSync(join(OUT, `${d.id}.enc`)));
  if (createHash("sha256").update(back).digest("hex") !== d.sha256) throw new Error(`round-trip failed for ${d.key}`);
}
const stale = previous.docs.filter((x) => !docs.some((d) => d.id === x.id)).map((x) => `data/young/${x.id}.enc`);
console.log(`data/young: pass.json + manifest + ${docs.length} documents, round-trip verified.` + (stale.length ? ` Unreferenced: ${stale.join(" ")}` : ""));
