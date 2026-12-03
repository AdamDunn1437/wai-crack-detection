# Dataset (WAI-5)

Every photo goes in one folder on the Drive, and `manifest.csv` says what each photo is.
`ingest.py` copies photos in and keeps the manifest up to date. It uses only the Python standard library, so there is nothing to install.

## Layout on the Drive

```
WECCA Dataset/
├── manifest.csv              one row per photo (open it in Sheets or Excel)
├── raw/                      original photos, never edited
│   └── cast2/
│       ├── before/
│       └── after/
│           ├── c2_after_z01_20261201-124317.jpg
│           └── ...
├── labels/                   Ben (WAI-10)
└── tiles/                    January
```

## File names

```
c2_after_z04_20261201-124317.jpg
│  │     │   └── when it was taken (from the phone's file name): 2026-12-01 12:43:17
│  │     └────── zone 4
│  │
│  └──────────── stage: before / after sanding
└─────────────── cast 2
```

The file name without `.jpg` is the **image_id**. Labels, tiles and splits should refer to photos by image_id.
If two photos were taken in the same second, the second one gets `_2` on the end.

## manifest.csv columns

| Column | Example | Notes |
|---|---|---|
| image_id | `c2_after_z04_20261201-124317` | Unique. Use this to link labels and tiles to a photo |
| file_name | `c2_after_z04_20261201-124317.jpg` | |
| path | `raw/cast2/after/c2_after_z04_...jpg` | Relative to the dataset folder |
| cast | `2` | |
| stage | `after` | `before` or `after` sanding |
| zone | `4` | |
| taken_at | `2026-12-01T12:43:17` | Phone's local time |
| original_name | `20261201_124317.jpg` | Name off the phone |
| sha256 | | Used to skip photos that are already loaded |
| added_at | | When the script copied it in |
| notes | | Free text. Edit by hand if you like |

To answer "which photos are zone 4 after sanding?", filter `stage = after` and `zone = 4`.
You can add your own columns to the manifest; the script keeps them. Save it as **CSV** if you edit it, and don't rename files in `raw/` by hand.

## Loading photos

Use a local copy of the dataset folder: either Google Drive for desktop, or download, run the script, then upload.

**1. Sort the photos into one folder per zone.** The zone card is in frame, so this is quick in Finder.
Delete blurry or duplicate shots.

```
cast2-after/
├── zone01/    20261201_124317.jpg  20261201_124325.jpg ...
├── zone02/
└── ...
```

Folder names like `zone01`, `Zone 4`, `z4` or just `4` all work.

**2. Run `add` once.** Try `--dry-run` first to see what it will do.

```bash
# Once, to create the folders and an empty manifest
python dataset/ingest.py init --root "/path/to/WECCA Dataset"

python dataset/ingest.py add --incoming ~/Downloads/cast2-after --cast 2 --stage after \
    --root "/path/to/WECCA Dataset" --dry-run
python dataset/ingest.py add --incoming ~/Downloads/cast2-after --cast 2 --stage after \
    --root "/path/to/WECCA Dataset"

# Any time: check that manifest.csv and raw/ agree
python dataset/ingest.py check --root "/path/to/WECCA Dataset"
```

| Flag | What it is | Changed by the script? |
|---|---|---|
| `--incoming` | Folder of zone folders, straight off the phone | No, only read |
| `--root` | The dataset folder on the Drive | Yes: photos copied into `raw/`, rows added to `manifest.csv` |

If a folder of photos is all one zone, skip the zone folders and pass `--zone 4`.
If there is a loose photo or a folder the script can't read a zone from, nothing is copied and it tells you what to fix.
Running `add` twice is safe: photos already in the dataset are skipped.

Tests: `python -m unittest dataset/test_ingest.py`

## Open questions

- **Zones (Connor):** photos need sorting into one folder per zone. If Connor can save each zone as its own album or folder while shooting, step 1 is already done.
- **Labels (Ben):** the plan is for labels to link to photos by `image_id` (e.g. `labels/<image_id>.json` or `.png`). Confirm once the labelling tool is picked.
