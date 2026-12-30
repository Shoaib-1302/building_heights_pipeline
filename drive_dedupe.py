"""Find identical files (same md5) inside each district folder; keep the oldest, trash the rest.
  python drive_dedupe.py --folder-id <id>            # preview
  python drive_dedupe.py --folder-id <id> --apply    # move extras to the Drive trash
"""
import argparse
from collections import defaultdict

import upload_to_tiers as u
from drive_district_restore import kids


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--folder-id", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    d = u.connect()
    extra, n_dirs = [], 0
    for st in kids(d, a.folder_id):
        if st["mimeType"] != u.FOLDER:
            continue
        for di in kids(d, st["id"]):
            if di["mimeType"] != u.FOLDER:
                continue
            n_dirs += 1
            groups = defaultdict(list)
            for f in kids(d, di["id"]):
                if f["mimeType"] != u.FOLDER and f.get("md5Checksum"):
                    groups[f["md5Checksum"]].append(f)
            for g in groups.values():
                if len(g) > 1:
                    g.sort(key=lambda f: f["createdTime"])
                    extra += [(st["name"], di["name"], f) for f in g[1:]]
    gb = sum(int(f.get("size", 0)) for _, _, f in extra) / 1e9
    print(f"{n_dirs} district folders checked; {len(extra)} duplicate files ({gb:,.1f} GB)")
    for s_, d_, f in extra[:15]:
        print(f"  {s_} / {d_}: {f['name']}")
    if not a.apply:
        print("Preview only.")
        return
    for k, (_, _, f) in enumerate(extra, 1):
        d.files().update(fileId=f["id"], body={"trashed": True}, supportsAllDrives=True).execute()
        if k % 100 == 0:
            print(k, "trashed", flush=True)
    print("done")


if __name__ == "__main__":
    main()
