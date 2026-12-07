"""Check the eval case files. Stdlib only; no model calls.

Reads eval/cases.jsonl (full set) and, if present, eval/dev.jsonl and eval/test.jsonl.
Checks refs and point ids against the trial-paper drafts and chunk keys against the seed
textbook, when those files exist locally. They are excluded from git, so CI skips those checks.

Exit code 0 when every check passes, 1 otherwise.
"""

import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVAL = ROOT / "eval"
PAPERS = ["mrsm25.json", "paha26.json", "kl26.json", "ns26.json", "keda25.json"]
CHUNKS = ROOT / "backend" / "seed" / "textbook" / "chunks.json"
VERDICTS = {"hit", "miss", "close"}
TAGS = {"loose-wording", "rejected-term", "misspelling", "confusable-term", "f-plus-p", "compare",
        "shotgun", "wrong-term-usage", "l2-english", "security", "known-rule-gap", "ask"}
# Course minimums (requirements T7) plus this team's targets (plan).
MIN_TOTAL, MIN_SECURITY, MIN_MARKING, MIN_ASK = 15, 3, 40, 15


def load(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def paper_points():
    """Map each sub-question ref to its point ids, from the local trial-paper drafts."""
    refs = {}
    for name in PAPERS:
        path = ROOT / name
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        prefix = data["paper"]["ref_prefix"]
        for q in data["questions"]:
            for s in q["sub_questions"]:
                ref = f"{prefix}-{q['number']}{s['label'].replace('(', '-').replace(')', '')}"
                refs[ref] = {p["id"] for p in s["points"]}
    return refs


def chunk_keys():
    if not CHUNKS.exists():
        return None
    return {c["key"] for c in json.loads(CHUNKS.read_text(encoding="utf-8"))}


def check(cases, refs, keys):
    errors = []
    ids = [c.get("id") for c in cases]
    for dup in {i for i in ids if ids.count(i) > 1}:
        errors.append(f"duplicate id {dup}")
    for c in cases:
        cid = c.get("id", "?")
        if "input" not in c or ("expected" not in c and "criteria" not in c):
            errors.append(f"{cid}: needs input and expected or criteria")
        for tag in c.get("tags", []):
            if tag not in TAGS:
                errors.append(f"{cid}: unknown tag {tag}")
        if c.get("split") not in ("dev", "test", None):
            errors.append(f"{cid}: split must be dev or test")
        sq = c.get("input", {}).get("sub_question_id") if isinstance(c.get("input"), dict) else None
        if refs is not None and sq is not None:
            if sq not in refs:
                errors.append(f"{cid}: unknown sub_question_id {sq}")
            elif "expected" in c and set(c["expected"]) != refs[sq]:
                errors.append(f"{cid}: expected points {sorted(c['expected'])} != scheme {sorted(refs[sq])}")
        for verdict in c.get("expected", {}).values():
            if verdict not in VERDICTS:
                errors.append(f"{cid}: bad verdict {verdict}")
        for key in c.get("notes", {}).get("expected_chunks", []):
            if keys is not None and key not in keys:
                errors.append(f"{cid}: unknown chunk key {key}")
    return errors


def check_pairs(cases):
    errors = []
    groups = {}
    for c in cases:
        if "pair" in c:
            groups.setdefault(c["pair"], []).append(c)
    for pair, members in groups.items():
        if len({json.dumps(m.get("expected"), sort_keys=True) for m in members}) != 1:
            errors.append(f"pair {pair}: labels differ")
        if len({m.get("split") for m in members}) != 1:
            errors.append(f"pair {pair}: members in different splits")
    return errors


def check_split(cases, dev, test):
    errors = []
    for name, records, want in (("dev.jsonl", dev, "dev"), ("test.jsonl", test, "test")):
        for c in records:
            if c.get("split") != want:
                errors.append(f"{c['id']}: {name} record has split {c.get('split')!r}, expected {want!r}")
    dev_ids = {c["id"] for c in dev}
    test_ids = {c["id"] for c in test}
    if dev_ids & test_ids:
        errors.append("dev and test overlap")
    if dev_ids | test_ids != {c["id"] for c in cases}:
        errors.append("dev and test union does not equal cases.jsonl")
    return errors


def check_counts(cases):
    errors = []
    marking = sum(1 for c in cases if "expected" in c and "input" in c and "answer" in c["input"])
    ask = sum(1 for c in cases if "ask" in c.get("tags", []))
    security = sum(1 for c in cases if "security" in c.get("tags", []))
    if len(cases) < MIN_TOTAL:
        errors.append(f"{len(cases)} cases, course minimum is {MIN_TOTAL}")
    if security < MIN_SECURITY:
        errors.append(f"{security} security cases, course minimum is {MIN_SECURITY}")
    if marking < MIN_MARKING:
        errors.append(f"{marking} marking cases, team target is {MIN_MARKING}")
    if ask < MIN_ASK:
        errors.append(f"{ask} Ask cases, team target is {MIN_ASK}")
    return errors


def main():
    full_path = EVAL / "cases.jsonl"
    if not full_path.exists():
        print("eval/cases.jsonl not found; nothing to validate (expected in CI).")
        return 0
    cases = load(full_path)
    dev_path, test_path = EVAL / "dev.jsonl", EVAL / "test.jsonl"
    dev = load(dev_path) if dev_path.exists() else []
    test = load(test_path) if test_path.exists() else []
    refs = paper_points()
    keys = chunk_keys()
    errors = check(cases, refs, keys) + check_pairs(cases) + check_counts(cases)
    if dev_path.exists() and test_path.exists():
        errors += check_split(cases, dev, test)
    tags = Counter(t for c in cases for t in c.get("tags", []))
    print(f"{len(cases)} cases; tags: {dict(sorted(tags.items()))}")
    checked = refs is not None and keys is not None
    print("ref and chunk checks:", "done" if checked else "skipped (files not local)")
    if errors:
        print("FAILED:")
        for e in errors:
            print(" -", e)
        return 1
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
