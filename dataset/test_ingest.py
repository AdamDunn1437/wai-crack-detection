"""Run with: python -m unittest dataset/test_ingest.py"""
import csv
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import ingest  # noqa: E402


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)


class NamingTests(unittest.TestCase):
    def test_time_from_phone_names(self):
        want = datetime(2026, 11, 14, 12, 43, 17)
        for name in ["20261114_124317.jpg", "IMG_20261114_124317.jpg", "PXL_20261114_124317123.jpg"]:
            self.assertEqual(ingest.taken_at_from_name(name), want, name)
        self.assertIsNone(ingest.taken_at_from_name("IMG_1234.HEIC"))

    def test_image_id(self):
        t = datetime(2026, 12, 1, 12, 43, 17)
        self.assertEqual(ingest.make_image_id(2, "after", 4, t), "c2_after_z04_20261201-124317")

    def test_zone_folder_names(self):
        for name, want in [("zone01", 1), ("Zone 4", 4), ("z12", 12), ("zone_3", 3), ("7", 7),
                           ("zone0", None), ("misc", None), ("zone 4 redo", None)]:
            self.assertEqual(ingest.zone_from_folder(name), want, name)


class EndToEndTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.root = base / "dataset"
        self.incoming = base / "cast2-after"
        self.make_photos({
            "zone01": ["20261201_100000.jpg", "20261201_100010.jpg"],
            "zone02": ["20261201_100100.jpg"],
        })
        ingest.main(["init", "--root", str(self.root)])

    def tearDown(self):
        self.tmp.cleanup()

    def make_photos(self, layout):
        for folder, names in layout.items():
            d = self.incoming / folder
            d.mkdir(parents=True, exist_ok=True)
            for name in names:
                (d / name).write_bytes(f"{folder}/{name}".encode())

    def add(self, *extra):
        ingest.main(["add", "--incoming", str(self.incoming), "--cast", "2", "--stage", "after",
                     "--root", str(self.root), *extra])

    def manifest(self):
        return read_csv(self.root / "manifest.csv")

    def test_zone_folders_land_in_raw(self):
        self.add()
        self.assertEqual([r["file_name"] for r in self.manifest()], [
            "c2_after_z01_20261201-100000.jpg",
            "c2_after_z01_20261201-100010.jpg",
            "c2_after_z02_20261201-100100.jpg",
        ])
        for r in self.manifest():
            self.assertTrue((self.root / r["path"]).is_file())
            self.assertTrue(r["path"].startswith("raw/cast2/after/"))
        ingest.main(["check", "--root", str(self.root)])

    def test_dry_run_changes_nothing(self):
        self.add("--dry-run")
        self.assertEqual(self.manifest(), [])
        self.assertFalse((self.root / "raw" / "cast2").exists())

    def test_rerun_skips_already_loaded(self):
        self.add()
        self.add()
        self.assertEqual(len(self.manifest()), 3)

    def test_loose_photo_copies_nothing(self):
        (self.incoming / "20261201_100200.jpg").write_bytes(b"loose")
        with self.assertRaises(SystemExit):
            self.add()
        self.assertEqual(self.manifest(), [])

    def test_unrecognised_folder_copies_nothing(self):
        self.make_photos({"blurry": ["20261201_100300.jpg"]})
        with self.assertRaises(SystemExit):
            self.add()
        self.assertEqual(self.manifest(), [])

    def test_single_zone_flag(self):
        flat = self.incoming / "zone02"
        ingest.main(["add", "--incoming", str(flat), "--cast", "2", "--stage", "after",
                     "--root", str(self.root), "--zone", "5"])
        self.assertEqual([r["zone"] for r in self.manifest()], ["5"])

    def test_hand_added_manifest_columns_survive(self):
        self.add()
        rows = self.manifest()
        rows[0]["labelled_by"] = "Ben"
        write_csv(self.root / "manifest.csv", rows)

        self.make_photos({"zone03": ["20261201_100400.jpg"]})
        self.add()
        rows = self.manifest()
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]["labelled_by"], "Ben")


if __name__ == "__main__":
    unittest.main()
