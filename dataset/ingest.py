#!/usr/bin/env python3
"""Load phone photos into the WECCA crack-detection dataset.

Sort the photos into one folder per zone, then run `add` once:

  cast2-after/
    zone01/   20261201_124317.jpg  20261201_124325.jpg ...
    zone02/   ...

  python dataset/ingest.py add --incoming cast2-after --cast 2 --stage after --root "<dataset folder>"

Each photo is copied into raw/ under a new name and gets a row in manifest.csv.

Commands:
  init   Create the dataset folders and an empty manifest.
  add    Copy photos from zone folders into the dataset.
  check  Check that manifest.csv and the files in raw/ agree.

Standard library only. Paths are always passed in; nothing is tied to one laptop.
See dataset/README.md for the folder layout and naming scheme.
"""
import argparse
import csv
import hashlib
import os
import re
import shutil
import stat
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import NoReturn

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".tif", ".tiff"}
STAGES = ("before", "after")
SUBFOLDERS = ("raw", "labels", "tiles")
MANIFEST = "manifest.csv"
MANIFEST_COLUMNS = [
    "image_id",       # file name without extension; labels and tiles link back to this
    "file_name",
    "path",           # relative to the dataset root
    "cast",
    "stage",          # before / after (sanding)
    "zone",
    "taken_at",       # ISO 8601, local phone time
    "original_name",  # name the phone gave it
    "sha256",         # used to skip photos that are already loaded
    "added_at",
    "notes",
]

# Phone names such as 20261114_124317.jpg, IMG_20261114_124317.jpg, PXL_20261114_124317123.jpg
_TIME_RE = re.compile(r"(\d{8})_(\d{6})")
# Zone folder names such as zone01, Zone 4, z4, 4
_ZONE_DIR_RE = re.compile(r"^(?:zone|z)?[\s_-]*(\d+)$", re.IGNORECASE)


# --------------------------------------------------------------------------- helpers

def taken_at_from_name(name: str) -> datetime | None:
    """Return the capture time encoded in a phone file name, or None."""
    m = _TIME_RE.search(name)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
    except ValueError:
        return None


def zone_from_folder(name: str) -> int | None:
    m = _ZONE_DIR_RE.match(name.strip())
    return int(m.group(1)) if m and int(m.group(1)) > 0 else None


def make_image_id(cast: int, stage: str, zone: int, taken_at: datetime) -> str:
    """c2_after_z04_20261201-124317"""
    return f"c{cast}_{stage}_z{zone:02d}_{taken_at:%Y%m%d-%H%M%S}"


def is_photo(p: Path) -> bool:
    return p.is_file() and p.suffix.lower() in IMAGE_EXTS and not p.name.startswith(".")


def sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def read_manifest(root: Path) -> tuple[list[str], list[dict]]:
    path = root / MANIFEST
    if not path.exists():
        return list(MANIFEST_COLUMNS), []
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        columns = list(reader.fieldnames or [])
    # Keep any columns people added by hand, after the standard ones.
    columns = MANIFEST_COLUMNS + [c for c in columns if c not in MANIFEST_COLUMNS]
    return columns, rows


def write_csv_atomic(path: Path, columns: list[str], rows: list[dict]) -> None:
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp_", suffix=".csv")
    try:
        with os.fdopen(fd, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
            w.writeheader()
            w.writerows(rows)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def die(msg: str) -> NoReturn:
    sys.exit(f"error: {msg}")


def check_root(root: Path) -> None:
    if not (root / "raw").is_dir():
        die(f"{root} is not a dataset root (no raw/ folder). Run `init` first, or check the path.")


def positive_int(value: str) -> int:
    n = int(value)
    if n <= 0:
        raise argparse.ArgumentTypeError(f"must be a positive whole number, got {value}")
    return n


# --------------------------------------------------------------------------- planning

def find_photos(incoming: Path, zone: int | None = None) -> tuple[list[tuple[Path, int]], list[str]]:
    """Return ([(photo, zone), ...], errors).

    With `zone`, every photo directly in `incoming` is that zone.
    Without it, `incoming` must hold one folder per zone and no loose photos.
    """
    if zone is not None:
        return [(p, zone) for p in sorted(incoming.iterdir()) if is_photo(p)], []

    found, errors = [], []
    for entry in sorted(incoming.iterdir()):
        if entry.name.startswith("."):
            continue
        if is_photo(entry):
            errors.append(f"{entry.name}: not in a zone folder (move it into zone01/, zone02/, ...)")
        elif entry.is_dir():
            z = zone_from_folder(entry.name)
            if z is None:
                errors.append(f"{entry.name}/: can't tell the zone from this folder name (use zone01, zone02, ...)")
                continue
            found += [(p, z) for p in sorted(entry.iterdir()) if is_photo(p)]
    return found, errors


def plan(photos: list[tuple[Path, int]], cast: int, stage: str, existing: list[dict],
         names_on_disk: set[str] = frozenset()) -> tuple[list[dict], list[str]]:
    """Turn (photo, zone) pairs into manifest rows. Returns (rows_to_add, skipped)."""
    known_hashes = {r.get("sha256") for r in existing}
    used_names = {r.get("file_name") for r in existing} | names_on_disk
    planned, skipped = [], []

    for src, zone in sorted(photos, key=lambda pz: (pz[1], pz[0].name)):
        digest = sha256(src)
        if digest in known_hashes:
            skipped.append(f"{src.parent.name}/{src.name}: already in the dataset")
            continue
        known_hashes.add(digest)

        taken_at, notes = taken_at_from_name(src.name), ""
        if taken_at is None:
            taken_at = datetime.fromtimestamp(src.stat().st_mtime).replace(microsecond=0)
            notes = "time from file date, not file name"

        base, ext = make_image_id(cast, stage, zone, taken_at), src.suffix.lower()
        image_id, n = base, 2
        while image_id + ext in used_names:  # two shots in the same second
            image_id, n = f"{base}_{n}", n + 1
        name = image_id + ext
        used_names.add(name)

        planned.append({
            "_source": src,
            "image_id": image_id,
            "file_name": name,
            "path": f"raw/cast{cast}/{stage}/{name}",
            "cast": cast,
            "stage": stage,
            "zone": zone,
            "taken_at": taken_at.isoformat(),
            "original_name": src.name,
            "sha256": digest,
            "added_at": "",
            "notes": notes,
        })
    return planned, skipped


# --------------------------------------------------------------------------- commands

def cmd_init(args) -> None:
    root = Path(args.root).expanduser()
    for sub in SUBFOLDERS:
        (root / sub).mkdir(parents=True, exist_ok=True)
    manifest = root / MANIFEST
    if not manifest.exists():
        write_csv_atomic(manifest, MANIFEST_COLUMNS, [])
    print(f"Dataset ready at {root}")


def cmd_add(args) -> None:
    root = Path(args.root).expanduser()
    check_root(root)
    incoming = Path(args.incoming).expanduser()
    if not incoming.is_dir():
        die(f"{incoming} is not a folder")

    photos, errors = find_photos(incoming, args.zone)
    if errors:
        print("Nothing was copied. Fix these and run again:", file=sys.stderr)
        for m in errors:
            print(f"  {m}", file=sys.stderr)
        sys.exit(1)
    if not photos:
        die(f"no photos found in {incoming}")

    columns, existing = read_manifest(root)
    on_disk = {p.name for p in (root / "raw").rglob("*") if p.is_file()}
    planned, skipped = plan(photos, args.cast, args.stage, existing, on_disk)
    for m in skipped:
        print(f"  {m}")

    if args.dry_run:
        for p in planned:
            print(f"  would copy {p['_source'].parent.name}/{p['original_name']}  ->  {p['path']}")
        print(f"Dry run: {len(planned)} photos would be added. Nothing was changed.")
        return

    now = datetime.now().replace(microsecond=0).isoformat()
    added = []
    try:
        for p in planned:
            dest = root / p["path"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p["_source"], dest)
            # Originals are never edited: make the copy read-only.
            dest.chmod(dest.stat().st_mode & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
            p["added_at"] = now
            added.append(p)
            print(f"  {p['_source'].parent.name}/{p['original_name']}  ->  {p['path']}")
    finally:
        # Record whatever was copied, even if a later copy failed.
        if added:
            write_csv_atomic(root / MANIFEST, columns, existing + added)
    print(f"Added {len(added)} photos. Manifest now has {len(existing) + len(added)} rows.")


def cmd_check(args) -> None:
    root = Path(args.root).expanduser()
    check_root(root)
    _, rows = read_manifest(root)
    problems = []

    in_manifest = set()
    seen_ids = set()
    for r in rows:
        in_manifest.add(r["path"])
        if r["image_id"] in seen_ids:
            problems.append(f"duplicate image_id in manifest: {r['image_id']}")
        seen_ids.add(r["image_id"])
        if not (root / r["path"]).is_file():
            problems.append(f"in manifest but missing on disk: {r['path']}")

    for p in (root / "raw").rglob("*"):
        if is_photo(p):
            rel = p.relative_to(root).as_posix()
            if rel not in in_manifest:
                problems.append(f"in raw/ but not in manifest: {rel}")

    if problems:
        for m in problems:
            print(f"  {m}")
        print(f"{len(problems)} problem(s) in {len(rows)} manifest rows.")
        sys.exit(1)
    print(f"OK: {len(rows)} photos, manifest and raw/ agree.")


# --------------------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="create the dataset folders and an empty manifest")
    p.add_argument("--root", required=True, help="dataset folder on the Drive")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("add", help="copy photos from zone folders into the dataset")
    p.add_argument("--incoming", required=True, help="folder holding zone01/, zone02/, ... of photos")
    p.add_argument("--cast", required=True, type=positive_int, help="cast number, e.g. 2")
    p.add_argument("--stage", required=True, choices=STAGES, help="before or after sanding")
    p.add_argument("--root", required=True, help="dataset folder on the Drive")
    p.add_argument("--zone", type=positive_int,
                   help="the photos sit directly in --incoming and are all this zone (no zone folders)")
    p.add_argument("--dry-run", action="store_true", help="show what would happen, change nothing")
    p.set_defaults(func=cmd_add)

    p = sub.add_parser("check", help="check that manifest.csv and raw/ agree")
    p.add_argument("--root", required=True, help="dataset folder on the Drive")
    p.set_defaults(func=cmd_check)

    args = ap.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
