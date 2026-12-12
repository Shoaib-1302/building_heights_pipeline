"""Move published city folders into Tier folders and put footprint CSVs in them.

Dry run by default; nothing changes without --apply.
"""
import argparse
import re
import time
from pathlib import Path

import yaml
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

FOLDER = "application/vnd.google-apps.folder"
SHORTCUT = "application/vnd.google-apps.shortcut"
SCOPES = ["https://www.googleapis.com/auth/drive"]


def connect():
    token = Path.home() / ".obh" / "tier_token.json"
    creds = Credentials.from_authorized_user_file(str(token), SCOPES) if token.exists() else None
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except Exception:
            creds = None
    if not creds or not creds.valid:
        flow = InstalledAppFlow.from_client_secrets_file("client_secret.json", SCOPES)
        creds = flow.run_local_server(port=0)
    token.parent.mkdir(exist_ok=True)
    token.write_text(creds.to_json())
    return build("drive", "v3", credentials=creds)


def children(drive, parent):
    items, page = [], None
    while True:
        r = drive.files().list(
            q=f"'{parent}' in parents and trashed = false",
            fields="nextPageToken, files(id,name,mimeType,size,md5Checksum,shortcutDetails)",
            pageSize=1000, pageToken=page).execute(num_retries=5)
        items += r["files"]
        page = r.get("nextPageToken")
        if not page:
            return items


def norm(name):
    return re.sub(r"[^a-z]", "", re.sub(r"\(.*?\)", "", name.lower()))


def norm_full(name):
    return re.sub(r"[^a-z]", "", name.lower())


def find_folder(drive, parent, name):
    return next((f for f in children(drive, parent)
                 if f["name"] == name and f["mimeType"] == FOLDER), None)


def make_folder(drive, parent, name):
    found = find_folder(drive, parent, name)
    if found:
        return found["id"]
    body = {"name": name, "mimeType": FOLDER, "parents": [parent]}
    return drive.files().create(body=body, fields="id").execute()["id"]


def move(drive, item, old, new):
    drive.files().update(fileId=item["id"], addParents=new, removeParents=old,
                         fields="id").execute(num_retries=5)


def trash(drive, item):
    drive.files().update(fileId=item["id"], body={"trashed": True}).execute(num_retries=5)


def merge(drive, src, dst, label, apply):
    """Move everything in src into dst. A newer file replaces the old one (old goes to Bin)."""
    existing = {f["name"]: f for f in children(drive, dst)} if dst else {}
    for item in children(drive, src):
        path = f"{label}/{item['name']}"
        old = existing.get(item["name"])
        if old and item["mimeType"] == FOLDER and old["mimeType"] == FOLDER:
            merge(drive, item["id"], old["id"], path, apply)
            if apply and not children(drive, item["id"]):
                trash(drive, item)
            continue
        print(f"  {'replace' if old else 'move'}: {path}")
        if apply:
            move(drive, item, src, dst)
            if old:
                trash(drive, old)


def upload(drive, local, parent):
    media = MediaFileUpload(str(local), mimetype="text/csv", resumable=True,
                            chunksize=64 * 1024 * 1024)
    request = drive.files().create(body={"name": local.name, "parents": [parent]},
                                   media_body=media, fields="id")
    done, fails, shown = None, 0, -1
    while done is None:
        try:
            status, done = request.next_chunk(num_retries=5)
            fails = 0
            if status and int(status.progress() * 10) > shown:
                shown = int(status.progress() * 10)
                print(f"    {shown * 10}%")
        except (OSError, HttpError) as e:
            if isinstance(e, HttpError) and e.resp.status < 500 and e.resp.status != 429:
                raise
            fails += 1
            if fails > 12:
                raise
            print(f"    connection problem, retry {fails}: {e}")
            time.sleep(min(60, 5 * fails))
    return done["id"]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--folder-id", required=True, help="AGT Building Heights Data folder id")
    p.add_argument("--csv-dir", required=True, help="local folder holding *_buildings.csv")
    p.add_argument("--cities", nargs="+", default=["all"])
    p.add_argument("--cities-file", default="cities.yaml")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--skip-csv", action="store_true", help="move published files only; no footprint CSVs")
    a = p.parse_args()

    registry = yaml.safe_load(Path(a.cities_file).read_text(encoding="utf-8"))["cities"]
    names = list(registry) if a.cities == ["all"] else a.cities
    drive = connect()
    root = a.folder_id
    top = children(drive, root)

    tier_cities = {}
    tier_full = {}
    for tier in top:
        if tier["mimeType"] == FOLDER and tier["name"].startswith("Tier "):
            for f in children(drive, tier["id"]):
                if f["mimeType"] == FOLDER:
                    entry = (f["id"], f"{tier['name']}/{f['name']}")
                    tier_cities.setdefault(norm(f["name"]), []).append(entry)
                    tier_full.setdefault(norm_full(f["name"]), []).append(entry)

    shared = find_folder(drive, root, "_shared")
    store = find_folder(drive, shared["id"], "footprints") if shared else None
    store_id = store["id"] if store else None
    uploaded = {f["name"]: f for f in children(drive, store_id)} if store_id else {}
    in_store = set(uploaded)
    for matches in tier_cities.values():
        for folder_id, _ in matches:
            for f in children(drive, folder_id):
                if f["name"].endswith("_buildings.csv") and f["mimeType"] != SHORTCUT:
                    uploaded.setdefault(f["name"], f)
    problems = []

    for city in names:
        if city not in registry:
            problems.append(f"{city}: not in {a.cities_file}")
            continue
        matches = tier_full.get(norm_full(city)) or tier_cities.get(norm(city), [])
        if len(matches) != 1:
            problems.append(f"{city}: found {len(matches)} tier folders, expected 1")
            continue
        dest, label = matches[0]
        print(f"\n== {city} -> {label}")

        for f in top:
            if f["mimeType"] == FOLDER and f["name"] == city:
                merge(drive, f["id"], dest, label, a.apply)
                if a.apply and not children(drive, f["id"]):
                    trash(drive, f)

        tokens = [] if a.skip_csv else (registry[city].get("footprint_tokens") or [])
        if not tokens and not a.skip_csv:
            problems.append(f"{city}: no footprint_tokens in {a.cities_file}")
        for token in tokens:
            name = f"{token}_buildings.csv"
            local = Path(a.csv_dir) / name
            here = children(drive, dest)
            real = [f for f in here if f["name"] == name and f["mimeType"] != SHORTCUT]
            links = [f for f in here if f["name"] == name and f["mimeType"] == SHORTCUT]
            size = local.stat().st_size if local.is_file() else None
            found = real[0] if real else uploaded.get(name)
            if found and size is not None and found.get("size") is not None \
                    and int(found["size"]) != size:
                problems.append(f"{city}: {name} on Drive has a different size, check it")
                continue
            if not found and size is None:
                problems.append(f"{city}: {name} not on Drive and not in --csv-dir")
                continue
            if real:
                action = "already there"
            elif not found:
                action = "upload"
            elif name in in_store:
                action = "move from _shared/footprints"
            else:
                action = "copy within Drive"
            print(f"  {action}: {label}/{name}")
            in_store.discard(name)
            if not a.apply:
                uploaded.setdefault(name, found or {"size": size})
                continue
            if action == "upload":
                found = {"id": upload(drive, local, dest), "size": size}
            elif action == "move from _shared/footprints":
                move(drive, found, store_id, dest)
            elif action == "copy within Drive":
                new = drive.files().copy(fileId=found["id"], fields="id",
                                         body={"name": name, "parents": [dest]}
                                         ).execute(num_retries=5)
                found = {"id": new["id"], "size": found.get("size")}
            uploaded[name] = found
            for link in links:
                trash(drive, link)

    if problems:
        print("\nNeeds attention:\n  " + "\n  ".join(problems))
    print("\nDone." if a.apply else "\nDry run only. Add --apply to make these changes.")


if __name__ == "__main__":
    main()