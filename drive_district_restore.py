"""Compare the Drive district folder with the staged districts; optionally upload what is missing.
  python drive_district_restore.py --folder-id <id>            # audit only, writes drive_district_audit.csv
  python drive_district_restore.py --folder-id <id> --apply    # upload the missing files
Files are matched by size. Uploaded files get the prefix BHD-6.7_ (the portal's naming rule).
"""
import argparse
import csv
import re
from pathlib import Path

from googleapiclient.http import MediaFileUpload

import upload_to_tiers as u



def kids(d, fid):
    out, tok = [], None
    while True:
        r = d.files().list(q=f"'{fid}' in parents and trashed = false",
                           fields="nextPageToken, files(id,name,mimeType,size,md5Checksum,createdTime)", pageSize=1000,
                           pageToken=tok, supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
        out += r["files"]
        tok = r.get("nextPageToken")
        if not tok:
            return out

def norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def folder(d, parent, name):
    safe = name.replace("'", "\\'")
    q = f"'{parent}' in parents and name = '{safe}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    r = d.files().list(q=q, fields="files(id)", supportsAllDrives=True, includeItemsFromAllDrives=True).execute()["files"]
    if r:
        return r[0]["id"]
    return d.files().create(body={"name": name, "mimeType": "application/vnd.google-apps.folder", "parents": [parent]}, fields="id", supportsAllDrives=True).execute()["id"]


def put(d, parent, path, name, retries=6):
    import time
    for attempt in range(retries):
        try:
            media = MediaFileUpload(str(path), resumable=True, chunksize=32 * 1024 * 1024)
            req = d.files().create(body={"name": name, "parents": [parent]}, media_body=media, fields="id", supportsAllDrives=True)
            resp = None
            while resp is None:
                _, resp = req.next_chunk(num_retries=5)
            return
        except Exception as e:
            if attempt == retries - 1:
                raise
            wait = min(2 ** attempt * 5, 60)
            print(f"  upload retry {attempt + 1}/{retries} for {name} in {wait}s ({type(e).__name__})", flush=True)
            time.sleep(wait)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--folder-id", required=True)
    ap.add_argument("--staging", default="C:/obh/work/outputs/BHD-6.7_upload_by_portal_name")
    ap.add_argument("--prefix", default="BHD-6.7_")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    d = u.connect()
    drive_states = {norm(s["name"]): s for s in kids(d, a.folder_id) if s["mimeType"] == u.FOLDER}
    print(len(drive_states), "state folders in Drive:", ", ".join(sorted(s["name"] for s in drive_states.values()))[:300])
    rows, todo = [], []
    for sdir in sorted(p for p in Path(a.staging).iterdir() if p.is_dir()):
        ds = drive_states.get(norm(sdir.name))
        dmap = {norm(x["name"]): x for x in kids(d, ds["id"]) if x["mimeType"] == u.FOLDER} if ds else {}
        for ddir in sorted(p for p in sdir.iterdir() if p.is_dir()):
            files = [f for f in ddir.iterdir() if f.is_file()]
            dd = dmap.get(norm(ddir.name))
            have = [int(x.get("size", -1)) for x in kids(d, dd["id"]) if x["mimeType"] != u.FOLDER] if dd else []
            need = [f for f in files if f.stat().st_size not in have]
            status = "no state folder" if not ds else "no district folder" if not dd else "missing files" if need else "ok"
            rows.append({"state": sdir.name, "district": ddir.name, "status": status, "staged": len(files), "in_drive": len(have), "missing": len(need)})
            if need:
                todo.append((sdir.name, ddir.name, need))
    with open("drive_district_audit.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    bad = [r for r in rows if r["status"] != "ok"]
    from collections import Counter
    print(len(rows), "staged districts;", dict(Counter(r["status"] for r in rows)))
    print("\nStates with problems:", dict(Counter(r["state"] for r in bad).most_common(12)))
    for r in bad[:25]:
        print(f"  {r['state']} / {r['district']}: {r['status']} ({r['missing']} of {r['staged']} files missing)")
    print(f"\n{sum(len(n) for _, _, n in todo)} files ({sum(f.stat().st_size for _, _, n in todo for f in n) / 1e9:,.1f} GB) to upload.")
    if not a.apply:
        print("Audit only. Add --apply to upload.")
        return
    for k, (st, di, need) in enumerate(todo, 1):
        sid = folder(d, a.folder_id, st)
        did = folder(d, sid, di)
        for f in need:
            put(d, did, f, f.name if f.name.startswith(a.prefix) else a.prefix + f.name)
        if k % 20 == 0:
            print(f"{k}/{len(todo)} districts restored", flush=True)
    print("done")


if __name__ == "__main__":
    main()
