#!/usr/bin/env python3
"""Add the Hugging Face Spaces that the hub does not yet list to data/labs.json.

Proposal from HUB_HF_RECONCILE.md (4 Dec 2026). Do not run with --apply until
Logan has approved the decision table in that file.

What it does:
  * appends report cards to existing labs (Schuele, Thakor), adds a Forsyth lab,
    and adds two pseudo-labs in the style of the existing "leads" pseudo-lab:
    "demos" (public-data outreach demos for labs with no relationship yet) and
    "internal" (internal tools and private drafts);
  * superseded versions are added with archived=True + archivedNote, the same
    fields the Young organiser's archive section renders;
  * never edits or removes an existing lab or report; it asserts this before
    writing;
  * skips any card whose Space is already referenced anywhere in labs.json and
    any card id already present in its lab, so re-running it is a no-op;
  * backs up labs.json OUTSIDE the repo (~/.artemis/hub-backups/), because
    labs.json is plaintext client data and only data/labs.json itself is
    gitignored.

Usage:
  python3 tools/reconcile_labs.py                # dry run: print the plan, write nothing
  python3 tools/reconcile_labs.py --apply        # back up, then write data/labs.json
  python3 tools/reconcile_labs.py --labs X.json  # operate on another copy (testing)
Then: node tools/encrypt_data.mjs   (do NOT run tools/build_data.py, it is stale)
"""
import argparse
import copy
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HF_USER = "logan-9726"
BACKUP_DIR = Path.home() / ".artemis" / "hub-backups"

ARTEMIS_INSTITUTION = {"name": "Artemis Biolabs", "short": "Artemis", "mark": "A", "color": "#0b4f3f"}

NEW_LABS = {
    "forsyth": {
        "id": "forsyth", "name": "Forsyth Lab", "pi": "Peter A. Forsyth, MD",
        "dept": "Neuro-Oncology", "inst": "moffitt", "focus": "Leptomeningeal disease",
        "client": False,
        "note": "Pilot built from the lab's public GEO deposit (GSE354242).",
        "institution": {"name": "Moffitt Cancer Center", "short": "Moffitt", "mark": "M", "color": "#40505F"},
        "photo": None, "photoSource": None,
    },
    "demos": {
        "id": "demos", "name": "Demos", "inst": "artemis",
        "focus": "Public-data outreach demos, labs with no relationship yet",
        "client": True,
        "note": "Independent demos built from public data. Not affiliated with or endorsed by the labs or companies named.",
        "institution": ARTEMIS_INSTITUTION, "pi": "Logan Beharry", "dept": "Outreach",
        "photo": None, "photoSource": None,
    },
    "internal": {
        "id": "internal", "name": "Internal", "inst": "artemis",
        "focus": "Internal tools and private drafts. Internal only",
        "client": False,
        "note": "Internal tools. Private Spaces open only when signed in to Hugging Face as logan-9726. Never share with clients.",
        "institution": ARTEMIS_INSTITUTION, "pi": "Logan Beharry", "dept": "Operations",
        "photo": None, "photoSource": None,
    },
}

SPATIAL = re.compile(r"xenium|visium|banksy|merfish|cosmx|slideseq|seqfish|geomx|spatial", re.I)

# (space, lab, pi / audience, title, desc, data source, archivedNote or None, private?)
CARDS = [
    # ---- existing client labs -------------------------------------------------
    ("artemis-schuele-organoid-portal", "schuele", "Birgitt Sch\u00fcle, MD", "KOLF2.1J organoid portal, v1",
     "First version of the KOLF2.1J forebrain organoid single-cell portal.", "Public KOLF2.1J data (CELLxGENE)",
     "superseded by the v2 organoid portal", False),
    ("artemis-review-06d3ae6047", "thakor", "Avnesh S. Thakor, MD, PhD", "Lung portal (brief v3.2)",
     "Client portal built from the Artemis brief v3.2 (21 Nov 2026): public lung datasets.",
     "GSE116485, GSE151974, GSE163426, GSE18341", None, False),
    ("artemis-thakor-lps-portal", "thakor", "Avnesh S. Thakor, MD, PhD", "LPS lung states",
     "Juvenile and adult LPS lung states in public data.",
     "GSE114922, GSE116485, GSE151974, GSE163426, E-MTAB-13318, E-MTAB-16258", None, False),
    ("artemis-thakor-portal", "thakor", "Avnesh S. Thakor, MD, PhD", "Evidence and pilot portal",
     "PRISMA-style evidence map of ultrasound-augmented MSC therapy, plus a reanalysis of the lab's deposited mouse kidney RNA-seq.",
     "GSE262787, GSE316041 (lab's public deposits)", None, False),
    ("artemis-forsyth-lmd-csf", "demos", "Peter A. Forsyth, MD (Moffitt)", "Leptomeningeal disease CSF portal",
     "CSF immune remodelling after intrathecal DC1 in LMD, patient by patient.", "GSE354242", None, False),
    # ---- demos: companies ----------------------------------------------------
    ("artemis-azora-ahr-uc", "demos", "Azora Therapeutics (Julie Saiki)", "CYP1A1 as an AhR readout in UC biopsies",
     "Placebo test-retest for AhR biopsy readouts in UC.", "GSE92415, GSE73661, GSE16879, GSE206285", None, False),
    ("artemis-equillium-ahr-uc", "demos", "Equillium", "Equillium AhR UC reanalysis",
     "AhR readouts in public UC trial cohorts.", "GSE16879, GSE206285, GSE312415, GSE312420", None, False),
    ("artemis-endeavor-ipf-hedgehog", "demos", "Endeavor BioMedicines", "Hedgehog cells in the IPF lung",
     "SMO, PTCH1, GLI1 and myofibroblasts in the IPF lung.", "GSE136831", None, False),
    ("artemis-oorja-ipf-integrin", "demos", "Oorja Bio", "Beta-1 integrin in the IPF lung",
     "ITGB1, AT2 loss and ORBIT-IPF biomarkers.", "GSE136831", None, False),
    ("artemis-pliant-nsclc-integrin", "demos", "Pliant Therapeutics", "avb8 and avb1 in NSCLC",
     "Integrin beta-8 and beta-1 cell sources in human NSCLC.", "LuCA atlas (CELLxGENE Census)", None, False),
    ("artemis-kiragen-gbm-tme-v2", "demos", "KiraGen Bio", "Suppressive signals in glioblastoma, v2",
     "Which suppressive signals a T cell meets in human glioblastoma.", "GBmap (CELLxGENE Census)", None, False),
    ("artemis-kiragen-gbm-tme", "demos", "KiraGen Bio", "Suppressive signals in glioblastoma, v1",
     "First version of the KiraGen GBM portal.", "GBmap (CELLxGENE Census)", "superseded by v2", False),
    ("artemis-noveome-st266-nec", "demos", "Noveome Biotherapeutics", "ST266 NEC reanalysis",
     "Public NEC datasets reanalysed for ST266 targets.", "GSE46619, GSE193177, GSE268423, GSE278973", None, False),
    ("artemis-kidney-atlas", "demos", "Companies named on the page", "Kidney atlas: SMOC2 and ADPKD delivery",
     "SMOC2 state, ECM and ADPKD delivery map.", "GSE185948, CELLxGENE", None, False),
    ("artemis-pah-kynurenine", "demos", "Companies named on the page", "PAH kynurenine reanalysis",
     "Kynurenine and AhR in pulmonary hypertension lung single-cell data.", "GSE169471, GSE244781, GSE293580", None, False),
    ("artemis-sarcoidosis-pbmc", "demos", "Companies named on the page", "Sarcoidosis blood reanalysis",
     "Sarcoidosis PBMC single-cell reanalysis.", "GSE132338", None, False),
    # ---- demos: labs ---------------------------------------------------------
    ("artemis-andreasson-ido1-ahr", "demos", "Andreasson Lab", "IDO1 and AhR explorer", "IDO1 and AhR signalling.", "GSE245823", None, False),
    ("artemis-basu-gca-geomx", "demos", "Basu Lab", "GCA temporal arteries GeoMx reanalysis", "Giant-cell arteritis GeoMx claim check.", "GSE299070", None, False),
    ("artemis-billiar-redgreen-sepsis", "demos", "Billiar Lab", "Red-to-green shift in sepsis", "Red-to-green monocyte modules tested in sepsis.", "GSE65682, GSE54514, GSE36809", None, False),
    ("artemis-bose-banksy", "demos", "Bose Lab", "BCBM IL34 Visium BANKSY reanalysis", "BANKSY domains in breast cancer brain metastasis.", "GSE325996", None, False),
    ("artemis-bulun-banksy", "demos", "Bulun Lab", "LAM progesterone Xenium BANKSY reanalysis", "BANKSY domains in LAM.", "GSE288663", None, False),
    ("artemis-burda-banksy", "demos", "Burda Lab", "Spinal cord lesion Visium BANKSY reanalysis", "Lesion versus remote spinal cord domains.", "GSE312910", None, False),
    ("artemis-chandra-gba-cortex", "demos", "Chandra Lab", "GBA cortex explorer", "GBA cortex single-cell explorer.", "GSE283187", None, False),
    ("artemis-chung-ovary-slideseq", "demos", "Chung Lab", "Ovarian aging, Slide-seqV2", "Immune signal in ageing ovary pucks.", "GSE329112, CELLxGENE", None, False),
    ("artemis-cichowski-crpc-ar", "demos", "Cichowski Lab", "CRPC combination explorer", "CRPC combination response.", "GSE297894, GSE297897", None, False),
    ("artemis-decarvalho-plasma-cell-pilot", "demos", "de Carvalho Lab", "Plasma cell longevity pilot", "Long-lived versus newer bone marrow plasma cells.", "GSE196924, GSE207979, GSE221251, GSE230689", None, False),
    ("artemis-delpoeta-banksy", "demos", "Del Poeta Lab", "Cryptococcal granuloma Xenium BANKSY reanalysis", "Granuloma foci and rings.", "GSE328931", None, False),
    ("artemis-dpn-drg-spatial", "demos", "No lab named (Shiers et al. 2025)", "Nageotte nodules in DPN DRG Visium", "Public Visium reanalysis of Nageotte nodules in DPN DRG.", "GSE295206", None, False),
    ("artemis-dulac-brain-merfish", "demos", "Dulac Lab", "Brain aging and LPS, MERFISH", "Cdkn1a and vessel distance in ageing brain.", "CELLxGENE", None, False),
    ("artemis-dulai-ibd-spatial", "demos", "Dulai Lab (Parambir S. Dulai)", "What a spatial panel can place in IBD tissue", "Gene-level detection limits in IBD spatial panels.", "GSE312415, GSE312420", None, False),
    ("artemis-eoe-genetic-risk", "demos", "No lab named", "EoE inherited risk", "EoE genetic risk mapped to cell types.", "GSE201153, GSE201154, GSE256088", None, False),
    ("artemis-grant-choroid-amd", "demos", "Grant Lab", "Choroid macrophages across AMD stages", "FOLR2+ choroid macrophages across AMD stages.", "GSE291614", None, False),
    ("artemis-grohar-banksy", "demos", "Grohar Lab", "SARC037 Visium HD BANKSY reanalysis", "BANKSY domains in sarcoma.", "GSE322640", None, False),
    ("artemis-huang-apoe", "demos", "Huang Lab (Gladstone / UCSF)", "APOE4 interneuron reanalysis", "APOE4 interneuron loss across the lab's public datasets.", "GSE167497, GSE279550, GSE221215, GSE338530", None, False),
    ("artemis-jani-martin-hibernating-kidney", "demos", "Jani and Martin Labs", "Hibernating kidney portal", "Pre-registered reanalysis of hibernating kidney data.", "GSE227101", None, False),
    ("artemis-kalsotra-mbnl-portal", "demos", "Kalsotra Lab", "MBNL rescue of Mff and Dnm1l", "MBNL rescue of Mff and Dnm1l splicing in DM1 heart.", "GSE283998", None, False),
    ("artemis-kapitsinou-kidney-portal", "demos", "Kapitsinou Lab", "Endothelial PHD3 and MCT4 in human AKI", "Kidney endothelial PHD3, MCT4 and inflammation.", "GSE139061, GSE30718", None, False),
    ("artemis-kuonen-bcc-cosmx", "demos", "Kuonen Lab", "BCC biopsy wounding CosMx reanalysis", "CAF programmes after biopsy wounding in BCC.", "Zenodo 10.5281/zenodo.14330690", None, False),
    ("artemis-kurihara-isr-clad", "demos", "Kurihara Lab", "Integrated stress response in CLAD", "ISR in CLAD lung epithelium.", "GSE325801", None, False),
    ("artemis-lamantia-banksy", "demos", "LaMantia Lab", "LgDel NAC cortex Xenium BANKSY reanalysis", "Dosage domains in LgDel cortex.", "GSE342913", None, False),
    ("artemis-leuven-ahr-uc", "demos", "Vermeire / Leuven IBD group", "Does the AhR axis reset when the mucosa heals?", "AhR axis after mucosal healing in UC biopsies.", "GSE16879, GSE206285, GSE312415, GSE312420", None, False),
    ("artemis-powell-ahr-uc", "demos", "Powell Lab", "AhR axis in UC (Powell copy)", "AhR readouts in UC; a per-audience copy of the Leuven page.", "GSE16879, GSE206285, GSE312415, GSE312420", None, False),
    ("artemis-lieberman-sbma-protac", "demos", "Lieberman Lab", "SBMA PROTAC explorer", "SBMA PROTAC response.", "GSE297069", None, False),
    ("artemis-liu-graphene-seq", "demos", "Liu Lab (Harvard)", "Graphene-seq portal", "Pre-registered reanalysis of in situ graphene-seq files.", "GSE210513, Zenodo, S-BIAD3370", None, False),
    ("artemis-mariani-rib-portal", "demos", "Mariani Lab", "Rib regeneration portal", "Young versus mature rib callus single-cell reanalysis.", "GSE250200, GSE234451", None, False),
    ("artemis-mcbrayer-glioma-gbmap", "demos", "McBrayer Lab", "Where glioma makes its GAA", "Glioma GAA single-cell portal.", "GSE343542, GBmap", None, False),
    ("artemis-mcmahon-kidney-seqfish", "demos", "McMahon Lab", "Kidney AKI seqFISH reanalysis", "Fibroblast distance and injury programmes.", "Zenodo 10.5281/zenodo.12709329", None, False),
    ("artemis-molofsky-banksy", "demos", "Molofsky Lab", "Brain injury fibroblast Visium BANKSY reanalysis", "Fibroblast depth and switch domains.", "GSE254161", None, False),
    ("artemis-peng-hhip-portal", "demos", "Peng Lab", "HHIP and basal metaplasia in lung fibrosis", "HHIP and basal metaplasia in IPF lungs.", "GSE150910, GSE32537, GSE47460", None, False),
    ("artemis-pflugfelder-dry-eye-ifn", "demos", "Pflugfelder Lab", "Dry-eye conjunctiva explorer", "Interferon signal in dry-eye conjunctiva.", "GSE311496, GSE242382", None, False),
    ("artemis-pierce-osm-portal", "demos", "Pierce Lab", "OSM and the human capillary barrier", "OSM in sepsis blood and lung endothelium.", "GSE65682, GSE66099, GSE26440", None, False),
    ("artemis-quadrato-cerebellar-organoid", "demos", "Quadrato Lab (USC)", "Cerebellar organoid portal", "Reanalysis of public cerebellar organoid data.", "GSE247974", None, False),
    ("artemis-rangarajan-ucp2-portal", "demos", "Rangarajan Lab", "UCP2 in human IPF fibroblasts", "UCP2 in IPF fibroblasts, by the aims of R01HL184900.", "GSE130727, GSE136831, GSE150910, GSE301181", None, False),
    ("artemis-roy-bam-dfu", "demos", "Roy Lab", "BAM macrophage markers in diabetic foot ulcers", "MARCO/PLIN2/MERTK macrophages in DFU.", "GSE165816", None, False),
    ("artemis-saban-microglia-lactate", "demos", "Saban Lab", "Subretinal microglia fuel portal", "Subretinal microglia as lactate exporters.", "GSE126783, GSE195891, GSE208434", None, False),
    ("artemis-sandulache-banksy", "demos", "Sandulache Lab", "HNSCC gedatolisib Xenium BANKSY reanalysis", "BANKSY domains in HNSCC.", "GSE302128", None, False),
    ("artemis-sigurdson-prpc-neurons", "demos", "Sigurdson Lab", "PrPC signalling explorer", "PrPC signalling in neurons.", "GSE327330", None, False),
    ("artemis-weisman-banksy", "demos", "Weisman Lab", "IL14 sialadenitis Visium BANKSY reanalysis", "Core and edge domains in sialadenitis.", "GSE298921", None, False),
    ("artemis-wirka-twist1-portal", "demos", "Wirka Lab", "TWIST1 and SMC fate in human plaque", "TWIST1 and SMC programmes in human plaque.", "GSE120521, GSE163154, GSE28829, GSE43292", None, False),
    ("artemis-wong-banksy", "demos", "Wong Lab", "BCC imiquimod Xenium BANKSY reanalysis", "BANKSY domains in BCC after imiquimod.", "GSE320484", None, False),
    ("artemis-zeng-caf-bcell", "demos", "Zeng Lab (Weill Cornell)", "CAF steroid program in CRC", "CAF steroid genes and B-cell output in CRC.", "GSE178341, GSE132465, GSE144735", None, False),
    # ---- demos: product showcases (public data) -------------------------------
    ("artemis-agent-workspace", "demos", "Artemis product demo", "Artemis agent workspace", "Four public use cases with an in-browser grounded chat.", "GEO, Zenodo, E-MTAB (labelled per use case)", None, False),
    ("artemis-btbr-dti-workspace", "demos", "Artemis product demo", "DTI workspace, BTBR autism model", "Nextflow-style DTI workspace over the public BTBR cohort.", "figshare 10.6084/m9.figshare.c.4350803.v3", None, False),
    ("artemis-btbr-dti-investigator", "demos", "Artemis product demo", "BTBR DTI investigator", "Agentic DTI investigation over the public BTBR cohort.", "figshare 10.6084/m9.figshare.c.4350803.v3", "superseded by the DTI workspace", False),
    ("artemis-gbm-xenium-demo", "demos", "Artemis product demo", "GBM Xenium demo", "De-branded copy of the Young GBM v2 portal (1,691 of 1,698 shared files identical).", "S-BIAD2898", "duplicate of the Young GBM v2 portal", False),
    # ---- internal ------------------------------------------------------------
    ("artemis-internal-hub-v2", "internal", "Logan Beharry", "Internal hub", "Encrypted internal hub. Opens with an enrolled passkey.", "Internal", None, True),
    ("artemis-internal-hub", "internal", "Logan Beharry", "Internal hub (retired copy)", "Hit the 1 GB Space cap; kept private as-is.", "Internal", "retired, replaced by internal-hub-v2", True),
    ("artemis-client-hub", "internal", "Logan Beharry", "Client hub (HF copy)", "Private single-file copy of the client hub for the Hugging Face frame.", "Internal", None, True),
    ("ARTEMIS_Engine", "internal", "Logan Beharry", "ARTEMIS Engine", "Static demo build of the Integrated Bioinformatics Environment.", "Public data only", None, True),
    ("artemis-widman-mrd-edge", "internal", "Widman (concept)", "MRD-EDGE portal concept", "Animated concept of ML-guided ctDNA enrichment; values from published supplements.", "Published supplementary tables", None, True),
    ("artemis-padmanabhan-brd4-heart", "internal", "Padmanabhan Lab (draft)", "BRD4 heart reanalysis, v3", "Private draft demo.", "GSE48112, GSE96566, GSE138210, GSE141910", None, True),
    ("artemis-huang-clonal-waves", "internal", "Huang cohort (draft)", "Clonal waves re-opened", "Private draft demo on GSE272993.", "GSE272993", None, True),
    ("artemis-scherer-kusminski-gipr", "internal", "Christine Kusminski, PhD and Philipp Scherer, PhD", "GIPR human translation (private copy)",
     "Client brief PDF and internal technical report. Made private on 4 Dec 2026 (P0-1). Clients use the encrypted Projects 1\u20133 portal.",
     "Client deliverable (public GEO inputs)", None, True),
    ("artemis-zeng-caf-steroid", "internal", "Zeng Lab (draft)", "CAF steroid program in CRC (private draft)", "Earlier private copy.", "GSE178341", "superseded by artemis-zeng-caf-bcell", True),
    ("artemis-thakor-lung-portal", "internal", "Avnesh S. Thakor, MD, PhD", "Thakor lung portal (private copy)", "Private twin of the public brief v3.2 portal (27 of 29 files identical).", "Public data only", "superseded by artemis-review-06d3ae6047", True),
    ("artemis-biolabs-deck", "internal", "Logan Beharry", "Artemis Biolabs deck (empty)", "Unedited Hugging Face static-Space template; no content.", "None", "empty placeholder", False),
]

# Internal cards that are hub pages rather than Spaces.
PAGE_CARDS = [
    {"lab": "internal", "id": "lead-board", "title": "Lead Board", "url": "leads.html",
     "desc": "Gated lead dossier. Same page as the Lead Engine card.", "pi": "Logan Beharry"},
]


def space_url(name):
    return f"https://huggingface.co/spaces/{HF_USER}/{name}"


def static_url(name):
    return f"https://{HF_USER}-{name.lower().replace('_', '-')}.static.hf.space/"


def card_id(name):
    return re.sub(r"^artemis-", "", name.lower().replace("_", "-"))


def build_card(space, pi, title, desc, source, archived_note, private):
    spatial = bool(SPATIAL.search(space + " " + title))
    internal = source == "Internal"
    card = {
        "id": card_id(space), "title": title,
        "kind": "Internal tool" if internal else ("Spatial portal" if spatial else "Portal"),
        "icon": "grid" if internal else ("spatial" if spatial else "report"),
        "overline": pi, "desc": desc, "url": static_url(space), "space": space_url(space),
        "status": "live", "accession": source, "citation": None, "subject": desc.rstrip("."), "stats": [],
        "pills": [{"label": "Private Space" if private else "Public data", "on": True}],
        "note": ("Private Space: opens only when signed in to Hugging Face as logan-9726." if private
                 else "Built from public data only."),
        "pi": pi,
    }
    if archived_note:
        card["archived"] = True
        card["archivedNote"] = archived_note
    return card


def page_card(p):
    return {"id": p["id"], "title": p["title"], "kind": "Internal tool", "icon": "grid", "overline": "Internal",
            "desc": p["desc"], "url": p["url"], "space": None, "status": "live", "accession": None,
            "citation": None, "subject": p["desc"].rstrip("."), "stats": [], "pills": [], "note": "Internal only.", "pi": p["pi"]}


def referenced_spaces(data):
    text = json.dumps(data)
    return {c[0] for c in CARDS if re.search(rf"{HF_USER}[-/]{re.escape(c[0])}(?![\w-])", text, re.I)}


def reconcile(data):
    before = copy.deepcopy(data)
    labs = {lab["id"]: lab for lab in data["labs"]}
    already = referenced_spaces(data)
    added, skipped = [], []
    for lab_id in ("demos", "internal"):  # G2: Forsyth moved to Demos (no confirmed relationship)
        if lab_id not in labs:
            lab = dict(copy.deepcopy(NEW_LABS[lab_id]), reports=[])
            data["labs"].append(lab)
            labs[lab_id] = lab
            added.append(("lab", lab_id, ""))
    for space, lab_id, pi, title, desc, source, archived_note, private in CARDS:
        lab = labs[lab_id]
        cid = card_id(space)
        if space in already or any(r["id"] == cid for r in lab["reports"]):
            skipped.append((lab_id, space))
            continue
        lab["reports"].append(build_card(space, pi, title, desc, source, archived_note, private))
        added.append(("card", lab_id, space + (" [archived]" if archived_note else "")))
    for p in PAGE_CARDS:
        lab = labs[p["lab"]]
        if any(r["id"] == p["id"] for r in lab["reports"]):
            skipped.append((p["lab"], p["id"]))
            continue
        lab["reports"].append(page_card(p))
        added.append(("card", p["lab"], p["id"]))
    # Preserve every existing lab and report exactly.
    after = {lab["id"]: lab for lab in data["labs"]}
    for old in before["labs"]:
        new = after.get(old["id"])
        if new is None:
            raise SystemExit(f"refusing to write: lab {old['id']} lost")
        if {k: v for k, v in new.items() if k != "reports"} != {k: v for k, v in old.items() if k != "reports"}:
            raise SystemExit(f"refusing to write: lab {old['id']} fields changed")
        if new["reports"][: len(old["reports"])] != old["reports"]:
            raise SystemExit(f"refusing to write: lab {old['id']} reports changed")
    return added, skipped


def counts(data):
    return len(data["labs"]), sum(len(lab["reports"]) for lab in data["labs"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write the file (default: dry run)")
    ap.add_argument("--labs", default=str(ROOT / "data" / "labs.json"))
    args = ap.parse_args()
    path = Path(args.labs)
    data = json.loads(path.read_text())
    labs0, reports0 = counts(data)
    spaces0 = len(referenced_spaces(data))
    added, skipped = reconcile(data)
    labs1, reports1 = counts(data)
    for kind, lab_id, what in added:
        print(f"+ {kind:4} {lab_id:9} {what}")
    print(f"skipped (already present): {len(skipped)}")
    print(f"labs {labs0} -> {labs1}; reports {reports0} -> {reports1}; "
          f"CARDS Spaces referenced {spaces0} -> {len(referenced_spaces(data))}")
    if not added:
        print("nothing to do")
        return
    if not args.apply:
        print("dry run: nothing written (use --apply after approval)")
        return
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(BACKUP_DIR, 0o700)
    backup = BACKUP_DIR / f"labs-{time.strftime('%Y%m%d-%H%M%S')}.json"
    shutil.copy2(path, backup)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n")
    tmp.replace(path)
    print(f"backup: {backup}\nwrote: {path}\nnext: node tools/encrypt_data.mjs")


if __name__ == "__main__":
    sys.exit(main())
