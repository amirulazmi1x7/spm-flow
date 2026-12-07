"""Fingerprint a content pack without committing its textbook text or page images.

    python backend/scripts/content_pack_snapshot.py --write docs/content-pack-snapshot.json
    python backend/scripts/content_pack_snapshot.py --check docs/content-pack-snapshot.json

The fingerprint covers the sorted list of relative paths, byte sizes and file SHA-256s.
It is independent of the machine's paths and database IDs. A different pack must get a new
snapshot; this command refuses to replace an existing, different snapshot.
"""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def snapshot(pack: Path) -> dict:
    root = pack.resolve()
    if not root.is_dir():
        raise ValueError("content pack directory does not exist")
    required = ("topics.json", "papers", "textbook/pages.json", "textbook/chunks.json",
                "textbook/scheme_point_pages.json", "textbook/scheme_point_explanations.json")
    for relative in required:
        if not (root / relative).exists():
            raise ValueError(f"content pack is missing {relative}")
    records = []
    for path in sorted(root.rglob("*")):
        if not path.resolve().is_relative_to(root):
            raise ValueError("content pack contains a path outside its directory")
        if path.is_symlink():
            raise ValueError("content pack snapshot requires regular files, without symbolic links")
        if path.is_file():
            records.append({"path": path.relative_to(root).as_posix(), "bytes": path.stat().st_size,
                            "sha256": file_sha256(path)})
    encoded = json.dumps(records, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return {
        "format_version": 1,
        "algorithm": "sha256 of UTF-8 canonical JSON files array; sorted keys; compact separators",
        "pack_sha256": hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
        "file_count": len(records),
        "total_bytes": sum(row["bytes"] for row in records),
        "files": records,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--pack", type=Path, default=ROOT / "content" / "pack")
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--write", type=Path, help="record a new snapshot (hashes and paths only)")
    action.add_argument("--check", type=Path, help="verify a previously recorded snapshot")
    args = parser.parse_args(argv)
    try:
        actual = snapshot(args.pack)
        target = args.check or args.write
        if args.check or target.exists():
            expected = json.loads(target.read_text(encoding="utf-8"))
            if actual != expected:
                raise ValueError("pack differs from the recorded snapshot; preserve the original revision")
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(actual, indent=2, ensure_ascii=False) + "\n")
    except (OSError, ValueError) as exc:
        # File names can be shown; pack contents are never included in errors.
        print(f"Snapshot failed: {type(exc).__name__}: {exc}")
        return 1
    print(json.dumps({key: actual[key] for key in ("pack_sha256", "file_count", "total_bytes")}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
