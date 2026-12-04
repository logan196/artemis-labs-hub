#!/usr/bin/env python3
"""Move the hub's "Demos" pseudo-lab cards into proper labs in data/labs.json.

  python3 tools/demos_to_labs.py            # dry run: summary + checks, writes nothing
  python3 tools/demos_to_labs.py --diff-out /tmp/d2l.diff   # dry run + unified diff
  python3 tools/demos_to_labs.py --apply    # back up, then write labs.json + PI photos

* Academic PI cards -> one lab per PI ("<Surname> Lab", client: false).
* Company cards -> one entry per company (client: false, company: true).
* Artemis product demos with no target stay in the renamed "Artemis demos" lab (id "demos").
* Every moved card gets a revised title and desc (subject mirrors desc).

Idempotent: cards are collected from the demos lab and from any lab this script
creates, so a second run produces the same file. Refuses to write if any other
lab changes, if a card is lost or duplicated, or if the set of referenced
Hugging Face Spaces changes. Backups go to ~/.artemis/hub-backups/ (mode 700).
Logos must already be in assets/logos/ (sources recorded in the spec); PI photos are
copied from assets/pi/demo/<card>.webp to assets/pi/<lab>.webp.
Afterwards run: node tools/encrypt_data.mjs (not tools/build_data.py, which is stale).
"""
import argparse
import collections
import copy
import difflib
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABS = ROOT / "data" / "labs.json"
BACKUP_DIR = Path.home() / ".artemis" / "hub-backups"
DEMOS_ID = "demos"
TAIL_IDS = ["leads", "internal"]  # stay last, in this order


# The spec names prospects, so it lives in data/demos_to_labs.json, gitignored like
# data/labs.json: institutions (new institution objects with logo sources), academic
# (lab id -> name, pi, dept, inst, focus, photo_card, cards; pi/dept/inst as written
# on the official page in the card's photoSource), companies (id -> name, pi, focus,
# cards), artemis_demos, demos_lab_edits and card_text (card id -> title, desc).
# Existing institution objects are copied from the current labs so they stay identical.
SPEC = json.loads((ROOT / "data" / "demos_to_labs.json").read_text())
NEW_INST = SPEC["institutions"]
ACADEMIC = {k: (v["name"], v["pi"], v["dept"], v["inst"], v["focus"], v["photo_card"], v["cards"])
            for k, v in SPEC["academic"].items()}
COMPANIES = {k: (v["name"], v["pi"], v["focus"], v["cards"]) for k, v in SPEC["companies"].items()}
ARTEMIS_DEMOS = SPEC["artemis_demos"]
DEMOS_LAB_EDITS = SPEC["demos_lab_edits"]
CARD_TEXT = {k: (v["title"], v["desc"]) for k, v in SPEC["card_text"].items()}


def canon(v):
    return json.dumps(v, indent=1, ensure_ascii=True, sort_keys=False)


def space_refs(data):
    return collections.Counter(r["space"].rstrip("/") for L in data["labs"] for r in L["reports"] if r.get("space"))


def revise(card, pi=None, drop_photo=False):
    c = copy.deepcopy(card)
    title, desc = CARD_TEXT[c["id"]]
    c["title"], c["desc"], c["subject"] = title, desc, desc.rstrip(".")
    if pi is not None:
        c["pi"] = pi
    if drop_photo:  # the PI photo now sits on the lab itself, as in the existing labs
        c.pop("photo", None)
        c.pop("photoSource", None)
    return c


def build(data):
    labs = data["labs"]
    by_id = {L["id"]: L for L in labs}
    new_ids = set(ACADEMIC) | set(COMPANIES)
    # A new lab id may only exist already if a previous run created it (all its cards are ours).
    clash = [i for i in new_ids if i in by_id and not all(r["id"] in CARD_TEXT for r in by_id[i]["reports"])]
    if clash:
        sys.exit(f"REFUSING: new lab ids already used by existing labs: {clash}")
    # Cards come from the demos lab and from labs created by an earlier run.
    pool = {}
    for L in labs:
        if L["id"] == DEMOS_ID or L["id"] in new_ids:
            for r in L["reports"]:
                if r["id"] in pool:
                    sys.exit(f"REFUSING: card {r['id']} appears twice")
                pool[r["id"]] = r
    placed = [c for spec in ACADEMIC.values() for c in spec[6]] + [c for spec in COMPANIES.values() for c in spec[3]] + ARTEMIS_DEMOS
    if sorted(placed) != sorted(pool) or len(set(placed)) != len(placed):
        sys.exit(f"REFUSING: card placement does not match the demos cards. missing={sorted(set(pool)-set(placed))} unknown={sorted(set(placed)-set(pool))}")

    institutions = {L["inst"]: L["institution"] for L in labs if L["id"] not in new_ids | {DEMOS_ID} | set(TAIL_IDS)}
    institutions.update(NEW_INST)

    # Photo source per card: recorded on the demo card (official page); after a first run, on the lab.
    photo_src = {cid: r.get("photoSource") for cid, r in pool.items()}
    for lid in ACADEMIC:
        if lid in by_id and by_id[lid].get("photoSource"):
            photo_src[ACADEMIC[lid][5]] = by_id[lid]["photoSource"]

    academic = []
    for lid in sorted(ACADEMIC, key=lambda k: ACADEMIC[k][0].replace("de ", "De ").lower()):
        name, pi, dept, ikey, focus, photo_card, cards = ACADEMIC[lid]
        academic.append({
            "id": lid, "name": name, "pi": pi, "dept": dept, "inst": ikey, "focus": focus, "client": False,
            "reports": [revise(pool[c], pi=pi, drop_photo=True) for c in cards],
            "institution": copy.deepcopy(institutions[ikey]),
            "photo": f"assets/pi/{lid}.webp" if photo_card else None,
            "photoSource": photo_src[photo_card] if photo_card else None,
            "hero": None,
        })
    companies = []
    for cid in sorted(COMPANIES, key=lambda k: COMPANIES[k][0].lower()):
        name, pi, focus, cards = COMPANIES[cid]
        companies.append({
            "id": cid, "name": name, "pi": pi, "dept": None, "inst": cid, "focus": focus,
            "client": False, "company": True,
            "reports": [revise(pool[c], drop_photo=True) for c in cards],
            "institution": copy.deepcopy(institutions[cid]),
            "photo": None, "photoSource": None, "hero": None,
        })
    demos = copy.deepcopy(by_id[DEMOS_ID])
    demos.update(DEMOS_LAB_EDITS)
    demos["reports"] = [revise(pool[c]) for c in ARTEMIS_DEMOS]

    head = [L for L in labs if L["id"] not in new_ids | {DEMOS_ID} | set(TAIL_IDS)]
    tail = [by_id[t] for t in TAIL_IDS]
    out = dict(data)
    out["labs"] = head + academic + companies + [demos] + tail
    return out


def check(before, after):
    problems = []
    b = {L["id"]: L for L in before["labs"]}
    a = {L["id"]: L for L in after["labs"]}
    moved = set(ACADEMIC) | set(COMPANIES) | {DEMOS_ID}
    for lid, L in b.items():
        if lid in moved:
            continue
        if lid not in a:
            problems.append(f"lab {lid} removed")
        elif canon(a[lid]) != canon(L):
            problems.append(f"lab {lid} changed")
    if {k: v for k, v in before.items() if k != "labs"} != {k: v for k, v in after.items() if k != "labs"}:
        problems.append("top-level keys changed")
    if space_refs(before) != space_refs(after):
        problems.append("HF Space references changed")
    cards_b = sorted(r["id"] + "@" + r["space"] for L in before["labs"] for r in L["reports"] if r.get("space"))
    cards_a = sorted(r["id"] + "@" + r["space"] for L in after["labs"] for r in L["reports"] if r.get("space"))
    if cards_b != cards_a:
        problems.append("card id -> Space mapping changed")
    for L in after["labs"]:
        for p in [L.get("photo"), L["institution"].get("logo"), L["institution"].get("logoMark")]:
            if p and p.startswith("assets/") and not (ROOT / p).exists() and not (p.startswith("assets/pi/") and L["id"] in ACADEMIC):
                problems.append(f"{L['id']}: missing asset {p}")
    return problems


def counts(data):
    labs = data["labs"]
    cards = [r for L in labs for r in L["reports"]]
    return {"labs": len(labs), "cards": len(cards), "archived": sum(1 for r in cards if r.get("archived")),
            "space_refs": sum(space_refs(data).values()), "unique_spaces": len(space_refs(data)),
            "demos_lab_cards": len(next(L for L in labs if L["id"] == DEMOS_ID)["reports"])}


def main():
    ap = argparse.ArgumentParser(description="Move the hub's Demos cards into proper labs in data/labs.json.")
    ap.add_argument("--apply", action="store_true", help="write data/labs.json (default: dry run)")
    ap.add_argument("--diff-out", help="write a unified diff of labs.json to this path")
    args = ap.parse_args()

    raw = LABS.read_text()
    before = json.loads(raw)
    if canon(before) != raw:
        sys.exit("REFUSING: labs.json is not in the expected json.dumps(indent=1) form")
    after = build(before)
    new_raw = canon(after)
    problems = check(before, after)

    print("before:", counts(before))
    print("after: ", counts(after))
    print("lab order:", ", ".join(L["id"] for L in after["labs"]))
    old_cards = {r["id"]: r for L in before["labs"] for r in L["reports"]}
    for L in after["labs"]:
        if L["id"] not in set(ACADEMIC) | set(COMPANIES) | {DEMOS_ID}:
            continue
        for r in L["reports"]:
            o = old_cards[r["id"]]
            if (o["title"], o["desc"]) != (r["title"], r["desc"]):
                print(f"  [{L['id']}] {r['id']}: {o['title']!r} -> {r['title']!r}")
    if args.diff_out:
        Path(args.diff_out).write_text("".join(difflib.unified_diff(
            raw.splitlines(True), new_raw.splitlines(True), "labs.json (before)", "labs.json (after)")))
        print("diff written:", args.diff_out)
    if problems:
        print("REFUSING:", *problems, sep="\n  ")
        sys.exit(1)
    print("checks: other labs byte-identical, card->Space mapping and Space set unchanged")
    if new_raw == raw:
        print("no change (already applied)")
    if not args.apply:
        print("dry run: nothing written (use --apply)")
        return

    if new_raw != raw:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        os.chmod(BACKUP_DIR, 0o700)
        bak = BACKUP_DIR / f"labs-{datetime.now():%Y%m%d-%H%M%S}-pre-demos-to-labs.json"
        bak.write_text(raw)
        os.chmod(bak, 0o600)
        print("backup:", bak)
    for lid, spec in ACADEMIC.items():
        if spec[5]:
            src, dst = ROOT / f"assets/pi/demo/{spec[5]}.webp", ROOT / f"assets/pi/{lid}.webp"
            if not dst.exists():
                shutil.copyfile(src, dst)
    missing = [p for L in after["labs"] for p in [L.get("photo")] if p and p.startswith("assets/") and not (ROOT / p).exists()]
    if missing:
        sys.exit(f"REFUSING: missing photos {missing}")
    if new_raw != raw:
        LABS.write_text(new_raw)
        print("wrote", LABS)
    print("next: node tools/encrypt_data.mjs")


if __name__ == "__main__":
    main()
