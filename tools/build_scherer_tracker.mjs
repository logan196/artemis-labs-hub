#!/usr/bin/env node
// Encrypts the Scherer pipeline tracker to data/scherer.enc.json using the hub
// master key — same envelope as pipelines/leads, so it unlocks with Touch ID,
// the hub password, or the recovery key. Nothing readable lands in the repo.
// Usage: node tools/build_scherer_tracker.mjs
import { webcrypto as wc } from "node:crypto";
import { readFileSync, writeFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { homedir } from "node:os";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const SRC = join(homedir(), "artemis-biolabs/scherer-utsw/tracker/index.html");
const keyHex = readFileSync(join(homedir(), ".artemis", "hub-master-key"), "utf8").trim();
if (!/^[0-9a-f]{64}$/i.test(keyHex)) throw new Error("hub-master-key must be 64 hex chars");

const raw = readFileSync(SRC, "utf8");
const split = raw.indexOf('<div class="wrap">');
if (split < 0) throw new Error("could not find body start in tracker source");
const head = raw.slice(0, split).trim();
const body = raw.slice(split).trim();

const page = `<!doctype html><html lang="en"><head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<meta name="referrer" content="no-referrer">
${head}
</head><body>
${body}
</body></html>`;

const iv = wc.getRandomValues(new Uint8Array(12));
const key = await wc.subtle.importKey("raw", Buffer.from(keyHex, "hex"), "AES-GCM", false, ["encrypt"]);
const ct = new Uint8Array(await wc.subtle.encrypt({ name: "AES-GCM", iv }, key, new TextEncoder().encode(page)));

writeFileSync(join(ROOT, "data/scherer.enc.json"), JSON.stringify({
  v: 1, kind: "scherer-tracker-html",
  iv: Buffer.from(iv).toString("base64"),
  ct: Buffer.from(ct).toString("base64"),
}));
console.log(`scherer.enc.json written: ${(ct.length / 1024).toFixed(1)} KB ciphertext (plaintext ${(page.length/1024).toFixed(1)} KB)`);
