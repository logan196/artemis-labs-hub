#!/usr/bin/env python3
"""Put each demo card's PI headshot on its report in the Demos lab.

Reads data/demo_pi_photos.json (card_id -> name, institution, official photo page;
gitignored like data/labs.json because it names prospects)
and, for every card whose image exists at assets/pi/demo/<card_id>.webp, sets
  r.photo       = "assets/pi/demo/<card_id>.webp"
  r.photoSource = <official page URL>
  r.pi          = "<Full Name>, <Institution>"
on the matching report in the "demos" lab only. Idempotent; backs up
data/labs.json to ~/.artemis/hub-backups/ before writing. Asserts the lab IDs
and every non-demos report are byte-identical before and after.

Usage: python3 tools/add_demo_photos.py && node tools/encrypt_data.mjs
"""
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABS = ROOT / "data" / "labs.json"
PHOTOS = ROOT / "data" / "demo_pi_photos.json"
BACKUPS = Path.home() / ".artemis" / "hub-backups"
DEMOS = "demos"


def dump(v):
    return json.dumps(v, ensure_ascii=False, sort_keys=True)


def frozen(data):
    """Lab IDs plus a serialisation of every report outside the demos lab."""
    ids = [L["id"] for L in data["labs"]]
    others = {L["id"]: dump({k: v for k, v in L.items() if k != "reports"}) + dump(L["reports"])
              for L in data["labs"] if L["id"] != DEMOS}
    return ids, others


def main():
    data = json.loads(LABS.read_text(encoding="utf-8"))
    photos = json.loads(PHOTOS.read_text(encoding="utf-8"))
    before = frozen(data)

    demos = next(L for L in data["labs"] if L["id"] == DEMOS)
    by_id = {r["id"]: r for r in demos["reports"]}
    changed = 0
    for card_id, p in photos.items():
        rel = f"assets/pi/demo/{card_id}.webp"
        if card_id not in by_id:
            sys.exit(f"card {card_id} not found in the demos lab")
        if not (ROOT / rel).exists():
            continue
        want = {"photo": rel, "photoSource": p["photoSource"], "pi": f"{p['name']}, {p['institution']}"}
        r = by_id[card_id]
        if any(r.get(k) != v for k, v in want.items()):
            r.update(want)
            changed += 1

    after = frozen(data)
    # Explicit checks (not assert) so they still run under python -O.
    if after[0] != before[0]:
        sys.exit("lab IDs changed; refusing to write")
    if after[1] != before[1]:
        sys.exit("a non-demos lab or report changed; refusing to write")

    if not changed:
        print("no changes (already applied)")
        return
    BACKUPS.mkdir(parents=True, exist_ok=True)
    backup = BACKUPS / f"labs.{datetime.now():%Y%m%d-%H%M%S}.before-demo-photos.json"
    shutil.copy2(LABS, backup)
    # Match the existing file's serialisation (indent=1, ASCII escapes, no trailing newline)
    # so lines outside the demos reports stay byte-identical in the file too.
    LABS.write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(f"{changed} demo reports updated; backup at {backup}")


if __name__ == "__main__":
    main()
