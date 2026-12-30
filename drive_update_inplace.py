"""Update existing district CSVs in Google Drive in place across all states.

Matches local staged CSVs in:
  C:/obh/work/outputs/BHD-6.7_upload_by_portal_name/<State>/<District>/*.csv
against existing files inside the Shared Drive folder:
  1sPrs4m-p-NdNKOYxYPgZGGEjLIdzHFSq

Usage:
  python drive_update_inplace.py --folder-id 1sPrs4m-p-NdNKOYxYPgZGGEjLIdzHFSq                 # audit only
  python drive_update_inplace.py --folder-id 1sPrs4m-p-NdNKOYxYPgZGGEjLIdzHFSq --apply         # replace changed + create missing
  python drive_update_inplace.py --folder-id 1sPrs4m-p-NdNKOYxYPgZGGEjLIdzHFSq --force --apply # replace ALL existing CSVs from scratch
  python drive_update_inplace.py --folder-id 1sPrs4m-p-NdNKOYxYPgZGGEjLIdzHFSq --only Goa --apply
"""
import argparse
import sys
import time
from pathlib import Path

from googleapiclient.errors import HttpError, ResumableUploadError
from googleapiclient.http import MediaFileUpload
import upload_to_tiers as u

STAGE = Path(r"C:\obh\work\outputs\BHD-6.7_upload_by_portal_name")
PREFIX = "BHD-6.7_"


def list_children(d, parent_id):
    items, token = [], None
    while True:
        r = d.files().list(
            q=f"'{parent_id}' in parents and trashed=false",
            fields="nextPageToken, files(id,name,mimeType,size)",
            pageSize=500,
            pageToken=token,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        ).execute()
        items.extend(r.get("files", []))
        token = r.get("nextPageToken")
        if not token:
            break
    return items


def check_quota(d):
    q = d.about().get(fields="storageQuota").execute().get("storageQuota", {})
    if "limit" in q and "usage" in q:
        limit_gb = int(q["limit"]) / 1e9
        usage_gb = int(q["usage"]) / 1e9
        print(f"Account Drive quota: {usage_gb:.2f} / {limit_gb:.2f} GB used")
    elif "usage" in q:
        print(f"Account Drive usage: {int(q['usage']) / 1e9:.2f} GB (unlimited/shared)")


def _is_quota_error(err):
    msg = str(err)
    return "storageQuotaExceeded" in msg or "quota has been exceeded" in msg


def update_file(d, file_id, local_path, retries=5):
    for attempt in range(retries):
        try:
            media = MediaFileUpload(str(local_path), resumable=True, chunksize=32 * 1024 * 1024)
            req = d.files().update(fileId=file_id, media_body=media, fields="id", supportsAllDrives=True)
            resp = None
            while resp is None:
                _, resp = req.next_chunk(num_retries=5)
            return
        except (HttpError, ResumableUploadError) as e:
            if _is_quota_error(e):
                raise RuntimeError(
                    f"QUOTA EXCEEDED on {local_path.name} — stopping immediately instead of retrying. "
                    "Empty Shared Drive Trash / remove old backup folders or raise quota, then re-run."
                ) from e
            if attempt == retries - 1:
                raise
            wait = min(2 ** attempt * 5, 60)
            print(f"    retry {attempt + 1}/{retries} for {local_path.name} in {wait}s ({type(e).__name__})", flush=True)
            time.sleep(wait)
        except Exception as e:
            if attempt == retries - 1:
                raise
            wait = min(2 ** attempt * 5, 60)
            print(f"    retry {attempt + 1}/{retries} for {local_path.name} in {wait}s ({type(e).__name__})", flush=True)
            time.sleep(wait)


def upload_new_file(d, parent_id, local_path, name, retries=5):
    for attempt in range(retries):
        try:
            media = MediaFileUpload(str(local_path), resumable=True, chunksize=32 * 1024 * 1024)
            req = d.files().create(
                body={"name": name, "parents": [parent_id]},
                media_body=media,
                fields="id",
                supportsAllDrives=True,
            )
            resp = None
            while resp is None:
                _, resp = req.next_chunk(num_retries=5)
            return
        except (HttpError, ResumableUploadError) as e:
            if _is_quota_error(e):
                raise RuntimeError(
                    f"QUOTA EXCEEDED on {name} — stopping immediately instead of retrying. "
                    "Empty Shared Drive Trash / remove old backup folders or raise quota, then re-run."
                ) from e
            if attempt == retries - 1:
                raise
            wait = min(2 ** attempt * 5, 60)
            print(f"    retry {attempt + 1}/{retries} for {name} in {wait}s ({type(e).__name__})", flush=True)
            time.sleep(wait)
        except Exception as e:
            if attempt == retries - 1:
                raise
            wait = min(2 ** attempt * 5, 60)
            print(f"    retry {attempt + 1}/{retries} for {name} in {wait}s ({type(e).__name__})", flush=True)
            time.sleep(wait)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--folder-id", required=True)
    ap.add_argument("--only", help="Optional single state folder name, e.g. Goa")
    ap.add_argument("--force", action="store_true", help="Replace ALL existing CSVs even if file size matches")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    d = u.connect()
    check_quota(d)

    drive_states = {f["name"]: f["id"] for f in list_children(d, a.folder_id) if f["mimeType"] == u.FOLDER}
    local_states = sorted(p for p in STAGE.iterdir() if p.is_dir())
    if a.only:
        local_states = [p for p in local_states if p.name == a.only]

    to_update = []
    to_create = []
    already_same = 0
    missing_folders = []

    for sp in local_states:
        sid = drive_states.get(sp.name)
        if not sid:
            missing_folders.append(sp.name)
            continue
        drive_dists = {f["name"]: f["id"] for f in list_children(d, sid) if f["mimeType"] == u.FOLDER}
        for dp in sorted(p for p in sp.iterdir() if p.is_dir()):
            did = drive_dists.get(dp.name)
            if not did:
                missing_folders.append(f"{sp.name} / {dp.name}")
                continue
            drive_files = {
                f["name"]: (f["id"], int(f.get("size", -1)))
                for f in list_children(d, did)
                if f["mimeType"] != u.FOLDER
            }
            for lp in sorted(dp.glob("*.csv")):
                target_name = lp.name if lp.name.startswith(PREFIX) else PREFIX + lp.name
                local_size = lp.stat().st_size
                if target_name in drive_files:
                    fid, remote_size = drive_files[target_name]
                    if not a.force and remote_size == local_size:
                        already_same += 1
                    else:
                        to_update.append((fid, lp, f"{sp.name}/{dp.name}/{target_name}"))
                else:
                    to_create.append((did, lp, target_name, f"{sp.name}/{dp.name}/{target_name}"))

    print(f"Already up to date (exact size match): {already_same}")
    print(f"Existing files to UPDATE in place    : {len(to_update)}")
    print(f"Missing files to CREATE              : {len(to_create)}")
    if missing_folders:
        print(f"Skipped missing state/district folders ({len(missing_folders)}): {missing_folders[:10]}")

    if not a.apply:
        print("\nAudit only. Add --apply (or --force --apply) to update files in place.")
        return

    try:
        for i, (fid, lp, label) in enumerate(to_update, 1):
            update_file(d, fid, lp)
            if i % 20 == 0 or i == len(to_update):
                print(f"Updated {i}/{len(to_update)}: {label}", flush=True)

        for i, (did, lp, target_name, label) in enumerate(to_create, 1):
            upload_new_file(d, did, lp, target_name)
            if i % 20 == 0 or i == len(to_create):
                print(f"Created {i}/{len(to_create)}: {label}", flush=True)
    except RuntimeError as e:
        print(f"\nSTOPPED: {e}", file=sys.stderr)
        sys.exit(1)

    print("Done.")


if __name__ == "__main__":
    main()
