#!/usr/bin/env node
// Renders the active-pipelines board and encrypts it to data/pipelines.enc.json.
//
// Reads every state/pipeline.json under the project roots listed in PROJECTS.
// Each pipeline runner owns its own state file and knows nothing about the hub;
// this script is the only thing that joins them together.
//
// Same envelope and master key as leads.enc.json, so the board unlocks with the
// hub's Touch ID / password / recovery key and nothing identifying lands in the
// public repo.
//
// Usage: node tools/build_pipelines.mjs && git push
import { webcrypto as wc } from "node:crypto";
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { join, dirname } from "node:path";
import { homedir } from "node:os";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..");
const KEY_PATH = join(homedir(), ".artemis", "hub-master-key");

const PROJECTS = [
  join(homedir(), "artemis-biolabs/scherer-utsw"),
];

const keyHex = readFileSync(KEY_PATH, "utf8").trim();
if (!/^[0-9a-f]{64}$/i.test(keyHex)) throw new Error(`${KEY_PATH} must be 64 hex chars`);

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

const pipelines = [];
for (const p of PROJECTS) {
  const f = join(p, "state", "pipeline.json");
  if (existsSync(f)) {
    try { pipelines.push(JSON.parse(readFileSync(f, "utf8"))); }
    catch { console.warn(`skipped unreadable ${f}`); }
  }
}

const STATUS = {
  done:      ["Done",      "#1F6F78"],
  running:   ["Running",   "#C77C2E"],
  blocked:   ["Blocked",   "#B3362B"],
  attention: ["Check",     "#B3362B"],
  delegated: ["Delegated", "#55707A"],
  pending:   ["Waiting",   "#9AB0B6"],
};

const ago = (iso) => {
  if (!iso) return "";
  const m = Math.round((Date.now() - Date.parse(iso)) / 60000);
  if (!Number.isFinite(m)) return "";
  if (m < 1) return "just now";
  if (m < 60) return `${m}m ago`;
  if (m < 1440) return `${Math.round(m / 60)}h ago`;
  return `${Math.round(m / 1440)}d ago`;
};

const card = (p) => {
  const d = p.design || {};
  const done = (p.stages || []).filter((s) => s.status === "done").length;
  const pct = p.stages?.length ? Math.round((done / p.stages.length) * 100) : 0;
  const rows = (p.stages || []).map((s) => {
    const [label, col] = STATUS[s.status] || STATUS.pending;
    return `<tr>
      <td class="st"><span class="dot" style="background:${col}"></span>${esc(label)}</td>
      <td class="nm">${esc(s.id)}</td>
      <td>${esc(s.label)}${s.detail ? `<div class="det">${esc(s.detail)}</div>` : ""}</td>
    </tr>`;
  }).join("");
  const meta = d.samples
    ? `${d.samples} samples · ${d.groups} groups · n=${d.replicates_per_group} · ${d.contrasts} pre-registered contrasts`
    : "";
  return `<article class="card">
    <div class="chead">
      <div>
        <h2>${esc(p.project)}</h2>
        <p class="sub">${esc(p.subtitle || "")}</p>
        <p class="cli">${esc(p.client || "")}</p>
      </div>
      <div class="pct"><b>${pct}%</b><span>${done}/${p.stages?.length || 0} stages</span></div>
    </div>
    ${meta ? `<p class="meta">${esc(meta)}</p>` : ""}
    ${p.blocked_on ? `<p class="blocked">Blocked on: ${esc(p.blocked_on)}</p>` : ""}
    <table>${rows}</table>
    <p class="foot">host caps ${esc(p.host?.max_threads)} threads · ${esc(p.host?.max_ram_gb)} GB ·
       ${esc(p.host?.free_disk_gb)} GB free &nbsp;·&nbsp; updated ${esc(ago(p.updated))}</p>
  </article>`;
};

const page = `<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Artemis · Active pipelines</title>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Source+Serif+4:wght@600;700&display=swap" rel="stylesheet">
<style>
:root{--ink:#0B1F2A;--brand:#1F6F78;--paper:#F4F8F8;--card:#fff;--mut:#55707A;--line:#D9E6E7;--err:#B3362B;--serif:"Source Serif 4",Georgia,serif;--sans:Inter,system-ui,sans-serif}
*{box-sizing:border-box}
body{margin:0;background:var(--paper);color:var(--ink);font:15px/1.55 var(--sans);padding:28px 20px 60px}
.wrap{max-width:900px;margin:0 auto}
.eyebrow{font:600 11px var(--sans);letter-spacing:.16em;text-transform:uppercase;color:var(--mut)}
h1{font:700 30px var(--serif);letter-spacing:-.015em;margin:6px 0 24px}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:22px;margin-bottom:18px;box-shadow:0 1px 2px rgba(11,31,42,.06)}
.chead{display:flex;justify-content:space-between;gap:18px;align-items:flex-start}
h2{font:700 19px var(--serif);margin:0}
.sub{margin:3px 0 0;color:var(--mut);font-size:13.5px}
.cli{margin:2px 0 0;color:var(--mut);font-size:12.5px}
.pct{text-align:right;white-space:nowrap}
.pct b{display:block;font:700 22px var(--serif);color:var(--brand)}
.pct span{font-size:11.5px;color:var(--mut)}
.meta{margin:14px 0 0;font-size:13px;color:var(--mut)}
.blocked{margin:12px 0 0;padding:9px 12px;border-radius:8px;background:#FBEFED;color:var(--err);font-size:13.5px;font-weight:600}
table{width:100%;border-collapse:collapse;margin-top:14px;font-size:13.5px}
td{padding:9px 8px;border-top:1px solid var(--line);vertical-align:top}
.st{white-space:nowrap;width:104px;color:var(--mut);font-size:12.5px}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:7px;vertical-align:middle}
.nm{font-weight:600;width:88px}
.det{color:var(--mut);font-size:12.5px;margin-top:3px}
.foot{margin:14px 0 0;font-size:12px;color:var(--mut)}
.empty{color:var(--mut)}
@media (max-width:620px){.st{width:84px}.nm{width:auto;display:block}}
</style></head><body><div class="wrap">
<p class="eyebrow">Artemis Biolabs · Internal</p>
<h1>Active pipelines</h1>
${pipelines.length ? pipelines.map(card).join("") : '<p class="empty">No pipeline state files found.</p>'}
</div></body></html>`;

const iv = wc.getRandomValues(new Uint8Array(12));
const key = await wc.subtle.importKey("raw", Buffer.from(keyHex, "hex"), "AES-GCM", false, ["encrypt"]);
const ct = new Uint8Array(await wc.subtle.encrypt({ name: "AES-GCM", iv }, key, new TextEncoder().encode(page)));

writeFileSync(join(ROOT, "data/pipelines.enc.json"), JSON.stringify({
  v: 1,
  kind: "pipelines-board-html",
  iv: Buffer.from(iv).toString("base64"),
  ct: Buffer.from(ct).toString("base64"),
}));
console.log(`pipelines.enc.json written: ${pipelines.length} pipeline(s), ${(ct.length / 1024).toFixed(1)} KB ciphertext`);
