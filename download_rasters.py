"""Download finished height rasters from Drive into the raster folder, then run rasters-scan.

Run from the pipeline folder (uses upload_to_tiers.py and its Google sign-in):
  python download_rasters.py --dry-run          # what would be downloaded, and the space needed
  python download_rasters.py --workers 3        # download
Then:  python -m obh -c config_run.yaml rasters-scan
Safe to stop and rerun: finished files are skipped; unfinished ones restart.
"""
import argparse
import shutil
import threading
import time
from pathlib import Path

FOLDER_NAME = "obh_height_rasters"


def plan(remote, local_dir):
    """Split Drive files into (to download, already here with the same size). Only .tif/.tiff."""
    todo, skipped = [], []
    for f in remote:
        if not f["name"].lower().endswith((".tif", ".tiff")):
            continue
        dest = Path(local_dir) / f["name"]
        if dest.exists() and dest.stat().st_size == int(f.get("size", -1)):
            skipped.append(f)
        else:
            todo.append(f)
    return todo, skipped


def run_downloads(todo, services, local_dir, download_fn, log=print):
    """Spread files over one thread per service. Returns (ok_count, failed_names)."""
    lock, idx, failed, ok = threading.Lock(), [0], [], [0]

    def work(service):
        while True:
            with lock:
                if idx[0] >= len(todo):
                    return
                f = todo[idx[0]]
                idx[0] += 1
            dest = Path(local_dir) / f["name"]
            good = False
            for attempt in range(1, 4):
                try:
                    download_fn(service, f["id"], dest)
                    good = True
                    break
                except Exception as exc:
                    log(f"  {f['name']}: attempt {attempt} failed ({exc})")
                    time.sleep(10 * attempt)
            with lock:
                if good:
                    ok[0] += 1
                    if ok[0] % 25 == 0:
                        log(f"  {ok[0]}/{len(todo)} downloaded")
                else:
                    failed.append(f["name"])

    threads = [threading.Thread(target=work, args=(s,)) for s in services]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return ok[0], failed


def drive_download(service, file_id, dest):
    import io
    from googleapiclient.http import MediaIoBaseDownload
    part = Path(str(dest) + ".part")
    with open(part, "wb") as fh:
        dl = MediaIoBaseDownload(fh, service.files().get_media(fileId=file_id), chunksize=64 * 1024 * 1024)
        done = False
        while not done:
            _, done = dl.next_chunk(num_retries=5)
    part.replace(dest)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--raster-dir", default="C:/obh/work/rasters")
    p.add_argument("--folder-name", default=FOLDER_NAME)
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--keep-free-gb", type=float, default=40.0, help="refuse to fill the disk below this")
    p.add_argument("--limit", type=int, help="download only the first N files")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()

    import upload_to_tiers as u
    Path(a.raster_dir).mkdir(parents=True, exist_ok=True)
    drive = u.connect()
    q = (f"name = '{a.folder_name}' and mimeType = 'application/vnd.google-apps.folder' and trashed = false")
    folders = drive.files().list(q=q, fields="files(id,name)").execute()["files"]
    if not folders:
        raise SystemExit(f"No Drive folder named {a.folder_name}")
    if len(folders) > 1:
        print(f"{len(folders)} folders are named {a.folder_name}; using the first")
    remote = u.children(drive, folders[0]["id"])
    todo, skipped = plan(remote, a.raster_dir)
    if a.limit:
        todo = todo[:a.limit]
    need = sum(int(f.get("size", 0)) for f in todo)
    free = shutil.disk_usage(a.raster_dir).free
    print(f"Drive has {len(skipped) + len(todo)} rasters; {len(skipped)} already here; "
          f"{len(todo)} to download = {need / 1e9:,.1f} GB; disk free {free / 1e9:,.0f} GB")
    if a.dry_run or not todo:
        return
    if free - need < a.keep_free_gb * 1e9:
        raise SystemExit(f"Not enough space: would leave {(free - need) / 1e9:,.0f} GB, "
                         f"need at least {a.keep_free_gb:g} GB free. Free space or use --limit.")
    services = [drive] + [u.connect() for _ in range(a.workers - 1)]
    ok, failed = run_downloads(todo, services, a.raster_dir, drive_download)
    print(f"\nDownloaded {ok} files.")
    if failed:
        print("Failed (rerun to retry):", ", ".join(failed[:20]), "..." if len(failed) > 20 else "")
    print("Next: python -m obh -c config_run.yaml rasters-scan")


if __name__ == "__main__":
    main()
