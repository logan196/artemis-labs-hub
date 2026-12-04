#!/usr/bin/env node
// Encrypts the private Young Lab (UCSF) GliaBench documents for young-gliabench.html using the hub master key — the
// same AES-GCM key as payload/leads/scherer, so the page unlocks with Touch ID, the hub password, or the recovery key.
//
// Writes data/young/<random id>.enc, binary: 12-byte IV || AES-GCM ciphertext (PDFs are too large for base64 JSON),
// plus data/young/index.enc, the encrypted manifest (titles, download names, sizes, plaintext SHA-256). Blob ids are
// random, so no identifying filename or plaintext byte lands in the repo. A document whose plaintext SHA-256 is
// unchanged keeps its existing blob, so re-running does not rewrite tens of MB of ciphertext.
// Sources: the canonical copies in ~/artemis-biolabs/young-ucsf/current/ (see its README.md).
// Usage: node tools/build_young_reports.mjs
import { webcrypto as wc, createHash, randomBytes } from "node:crypto";
import { readFileSync, writeFileSync, existsSync, mkdirSync } from "node:fs";
import { join, dirname } from "node:path";
import { homedir } from "node:os";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const OUT = join(ROOT, "data/young");
const CUR = join(homedir(), "artemis-biolabs/young-ucsf/current");
const DOCS = [
  { key: "manuscript", title: "GliaBench manuscript draft v2.3", desc: "27 pages, with the peer-reviewed figures. Unpublished: not for sharing outside the Young Lab until authorship is agreed.",
    src: "manuscript/GliaBench_manuscript_v2.3.pdf", download: "GliaBench_manuscript_draft_v2.3.pdf" },
  { key: "briefing", title: "One-page briefing", desc: "The GliaBench summary sent to Dr. Young.",
    src: "briefing/GliaBench_briefing_1page.pdf", download: "GliaBench_briefing.pdf" },
  { key: "figures-review", title: "Figures for review", desc: "Every main and supplementary figure, one per page, at true print size (33 pages).",
    src: "figures_v2/FIGURES_REVIEW.pdf", download: "GliaBench_FIGURES_REVIEW.pdf" },
  { key: "supp-per-tumour", title: "Supplementary Fig. S3: every method in each tumour", desc: "8 pages, one per tumour.",
    src: "figures_v2/supplementary_per_tumour.pdf", download: "GliaBench_supplementary_S3_per_tumour.pdf" },
  { key: "supp-all-sections", title: "Supplementary Fig. S4: every method in every section", desc: "17 pages, one per Xenium section.",
    src: "figures_v2/supplementary_all_sections.pdf", download: "GliaBench_supplementary_S4_all_sections.pdf" },
];

const keyHex = readFileSync(join(homedir(), ".artemis", "hub-master-key"), "utf8").trim();
if (!/^[0-9a-f]{64}$/i.test(keyHex)) throw new Error("hub-master-key must be 64 hex chars");
const key = await wc.subtle.importKey("raw", Buffer.from(keyHex, "hex"), "AES-GCM", false, ["encrypt", "decrypt"]);

const seal = async (bytes) => {
  const iv = wc.getRandomValues(new Uint8Array(12));
  const ct = new Uint8Array(await wc.subtle.encrypt({ name: "AES-GCM", iv }, key, bytes));
  return Buffer.concat([Buffer.from(iv), Buffer.from(ct)]);
};
const open = async (buf) => Buffer.from(await wc.subtle.decrypt({ name: "AES-GCM", iv: buf.subarray(0, 12) }, key, buf.subarray(12)));

mkdirSync(OUT, { recursive: true });
const manifestPath = join(OUT, "index.enc");
const previous = existsSync(manifestPath) ? JSON.parse(await open(readFileSync(manifestPath))) : { docs: [] };

const docs = [];
for (const d of DOCS) {
  const bytes = readFileSync(join(CUR, d.src));
  if (!bytes.subarray(0, 5).equals(Buffer.from([0x25, 0x50, 0x44, 0x46, 0x2d]))) throw new Error(`${d.src} is not a PDF`);  // PDF magic bytes
  const sha256 = createHash("sha256").update(bytes).digest("hex");
  const old = previous.docs.find((x) => x.key === d.key);
  const reuse = old && old.sha256 === sha256 && existsSync(join(OUT, `${old.id}.enc`));
  const id = reuse ? old.id : randomBytes(8).toString("hex");
  if (!reuse) writeFileSync(join(OUT, `${id}.enc`), await seal(bytes));
  docs.push({ key: d.key, id, title: d.title, desc: d.desc, download: d.download, bytes: bytes.length, sha256 });
  console.log(`${reuse ? "kept   " : "sealed "} ${d.key.padEnd(18)} ${(bytes.length / 1048576).toFixed(1)} MB`);
}
const page = {
  eyebrow: "Artemis Biolabs · Young Lab, UCSF · private",
  heading: "GliaBench: manuscript draft and figures",
  note: "Unpublished. Dr. Young asked for authorship to be agreed before anything is shared with another group. " +
    "Do not forward these files; the public results page and the public demo are the shareable versions.",
  back: "./#/lab/young",
};
writeFileSync(manifestPath, await seal(Buffer.from(JSON.stringify({ v: 1, kind: "young-gliabench-docs", built: new Date().toISOString(), ...page, docs }))));

// Round-trip check: every blob decrypts to the source bytes.
for (const d of docs) {
  const back = await open(readFileSync(join(OUT, `${d.id}.enc`)));
  if (createHash("sha256").update(back).digest("hex") !== d.sha256) throw new Error(`round-trip failed for ${d.key}`);
}
const stale = previous.docs.filter((x) => !docs.some((d) => d.id === x.id)).map((x) => `data/young/${x.id}.enc`);
console.log(`data/young: manifest + ${docs.length} documents, round-trip verified.` +
  (stale.length ? ` No longer referenced (left in place; git rm if wanted): ${stale.join(" ")}` : ""));
