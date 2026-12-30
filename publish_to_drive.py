#!/usr/bin/env python
"""Publish city results (ward summaries, per-building files, boundaries, reference sets, optional rasters)
to a Google Drive folder, or to any local/synced folder, driven by cities.yaml.
Adding a future city = adding one entry to cities.yaml; no code changes.

Examples (run from the code folder, in the `obh` environment):
    python publish_to_drive.py --dry-run                                   # list what would be sent, with sizes
    python publish_to_drive.py --folder-id 1C22XhPmJPmN1c1vH3nBjoRZqZNi0bgoA --cities all
    python publish_to_drive.py --folder-id <id> --cities ahmedabad --no-buildings
    python publish_to_drive.py --local-dir "G:/My Drive/BuildingHeights"   # Drive-for-desktop sync folder, no sign-in
Safe to re-run: files already on Drive with the same checksum are skipped.
"""
import argparse, csv, hashlib, json, re, shutil, socket, ssl, sys, tempfile, time, zipfile
from datetime import datetime, timezone
from pathlib import Path
import yaml

CREDIT = "Building data: Google Open Buildings (CC BY 4.0 / ODbL)"
NOTE = "These are OBSERVED building heights and estimated floors, not approved or permissible limits."
# never upload anything that looks like a secret or local configuration
BLOCKED = re.compile(r"(credential|token|secret|client_|\.pem$|\.key$|config\.ya?ml$|manifest\.sqlite$)", re.I)
SCOPES = ["https://www.googleapis.com/auth/drive"]   # full Drive scope: needed to write into an existing folder


def human(n):
    for u in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or u == "TB":
            return f"{n:,.0f} {u}" if u == "B" else f"{n:,.1f} {u}"
        n /= 1024


_MD5 = {}


def md5_of(path, block=8 * 1024 * 1024):
    key = (str(path), Path(path).stat().st_size, Path(path).stat().st_mtime_ns)
    if key not in _MD5:
        h = hashlib.md5()
        with open(path, "rb") as f:
            while chunk := f.read(block):
                h.update(chunk)
        _MD5[key] = h.hexdigest()
    return _MD5[key]


FOOTPRINT_LEVEL = 4   # the Open Buildings CSVs are named by level-4 S2 cell tokens (e.g. 3bd_buildings.csv)


def footprint_tokens(spec, paths):
    """Which footprint CSVs (S2 tokens) cover this city: from the registry, else computed from bbox / boundary files."""
    if spec.get("footprint_tokens"):
        return [str(t).lower() for t in spec["footprint_tokens"]]
    bbox = spec.get("bbox")
    if not bbox:
        import geopandas as gpd
        bs = []
        for lay in spec.get("ward_layers", []):
            f = _abs(paths["boundaries_dir"], lay.get("boundary_file", ""))
            if lay.get("boundary_file") and f.exists():
                bs.append(gpd.read_file(f).to_crs(4326).total_bounds)
        if not bs:
            return []
        bbox = [min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)]
    try:
        import numpy as np
        import s2sphere as s2
    except ImportError:
        raise SystemExit("Finding footprint files needs s2sphere:  pip install s2sphere  (or list footprint_tokens in cities.yaml)")
    x0, y0, x1, y1 = bbox
    toks = set()
    for x in np.linspace(x0, x1, 40):
        for y in np.linspace(y0, y1, 40):
            toks.add(s2.CellId.from_lat_lng(s2.LatLng.from_degrees(float(y), float(x))).parent(FOOTPRINT_LEVEL).to_token())
    return sorted(toks)


def footprint_file(raw_dir, token):
    for name in (f"{token}_buildings.csv", f"{token}_buildings.csv.gz"):
        if (Path(raw_dir) / name).exists():
            return Path(raw_dir) / name
    return None


# --------------------------------------------------------------------------- planning
def _abs(base, p):
    p = Path(p)
    return p if p.is_absolute() else Path(base) / p


def plan_city(name, spec, paths, opts):
    """Return (items, missing). Item = dict(local, remote, kind[, zip_glob])."""
    out, boundaries, ref = Path(paths["outputs_dir"]), Path(paths["boundaries_dir"]), Path(paths.get("reference_dir", "."))
    items, missing = [], []

    def add(local, remote, kind):
        local = Path(local)
        if BLOCKED.search(local.name):
            raise SystemExit(f"Refusing to upload '{local.name}': looks like a secret or local config.")
        if local.exists():
            items.append(dict(local=local, remote=f"{name}/{remote}/{local.name}", kind=kind))
        else:
            missing.append(str(local))

    for layer in spec.get("ward_layers", []):
        n = layer["name"]
        for ext in ("csv", "gpkg", "parquet"):
            add(out / f"{n}.{ext}", "summary", "ward summary")
        add(out / f"{n}_map.png", "summary", "map")
        if not opts.no_buildings:
            add(out / f"buildings_{n}.parquet", "buildings", "per-building")
        if layer.get("boundary_file"):
            add(_abs(boundaries, layer["boundary_file"]), "boundaries", "boundary")
    for f in spec.get("extra_files", []):
        add(_abs(out, f), "summary", "extra")
    for f in spec.get("reference_files", []):
        add(_abs(ref, f), "reference", "reference")
    if opts.footprints:
        for tok in footprint_tokens(spec, paths):
            f = footprint_file(paths.get("raw_csv_dir", ""), tok)
            if f:
                items.append(dict(local=f, remote=f"_shared/footprints/{f.name}", kind="footprint csv"))
            else:
                missing.append(f"footprint file for token {tok} in {paths.get('raw_csv_dir')}")
    if opts.rasters and spec.get("tiles"):
        items.append(dict(local=None, remote=f"{name}/rasters/{name}_rasters.zip", kind="rasters",
                          zip_glob=(Path(paths["rasters_dir"]), spec["tiles"])))
    return items, missing


def plan_shared(paths):
    out = Path(paths["outputs_dir"])
    items = []
    for pat in ("qa_report.md", "qa_summary.json", "h3_r7.*", "h3_r8.*"):
        for p in sorted(out.glob(pat)):
            items.append(dict(local=p, remote=f"_shared/{p.name}", kind="shared"))
    return items


# --------------------------------------------------------------------------- backends
class LocalBackend:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def upload(self, local, remote):
        dest = self.root / remote
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists() and dest.stat().st_size == Path(local).stat().st_size and md5_of(dest) == md5_of(local):
            return "skipped"
        existed = dest.exists()
        shutil.copy2(local, dest)
        return "updated" if existed else "uploaded"


class DriveBackend:
    def __init__(self, service, root_id):
        self.s, self.root_id, self.dirs = service, root_id, {"": root_id}

    @staticmethod
    def _q(name):
        return name.replace("\\", "\\\\").replace("'", "\\'")

    def _list(self, q, fields):
        res, tok = [], None
        while True:
            r = self.s.files().list(q=q, fields=f"nextPageToken, files({fields})", pageSize=200, pageToken=tok,
                                    supportsAllDrives=True, includeItemsFromAllDrives=True).execute()
            res += r.get("files", [])
            tok = r.get("nextPageToken")
            if not tok:
                return res

    def ensure_dir(self, rel):
        if rel in self.dirs:
            return self.dirs[rel]
        parent_rel, _, leaf = rel.rpartition("/")
        parent = self.ensure_dir(parent_rel)
        hit = self._list(f"name='{self._q(leaf)}' and '{parent}' in parents and trashed=false "
                         f"and mimeType='application/vnd.google-apps.folder'", "id")
        if hit:
            fid = hit[0]["id"]
        else:
            fid = self.s.files().create(body={"name": leaf, "parents": [parent],
                                              "mimeType": "application/vnd.google-apps.folder"},
                                        fields="id", supportsAllDrives=True).execute()["id"]
        self.dirs[rel] = fid
        return fid

    def upload(self, local, remote):
        from googleapiclient.errors import HttpError
        from googleapiclient.http import MediaFileUpload
        rel, _, name = remote.rpartition("/")
        parent = self.ensure_dir(rel)
        hit = self._list(f"name='{self._q(name)}' and '{parent}' in parents and trashed=false", "id, md5Checksum, size")
        local = Path(local)
        if hit and hit[0].get("md5Checksum") == md5_of(local):
            return "skipped"
        media = MediaFileUpload(str(local), resumable=True, chunksize=32 * 1024 * 1024)
        if hit:
            req = self.s.files().update(fileId=hit[0]["id"], media_body=media, fields="id", supportsAllDrives=True)
        else:
            req = self.s.files().create(body={"name": name, "parents": [parent]}, media_body=media,
                                        fields="id", supportsAllDrives=True)
        run_resumable(req, local.stat().st_size, remote)
        return "updated" if hit else "uploaded"


def _resync(req, total):
    """Ask Drive how many bytes of this upload it already has, and continue from there.
    Returns True if the upload turns out to be complete already."""
    if not getattr(req, "resumable_uri", None):
        return False
    resp, _ = req.http.request(req.resumable_uri, method="PUT",
                               headers={"Content-Length": "0", "Content-Range": f"bytes */{total}"})
    if resp.status in (200, 201):
        return True
    if resp.status == 308:
        rng = resp.get("range")
        req.resumable_progress = int(rng.split("-")[1]) + 1 if rng else 0
    return False


def run_resumable(req, total, label, max_tries=12):
    """Send a resumable upload chunk by chunk; survive dropped connections and temporary Google errors."""
    from googleapiclient.errors import HttpError
    import httplib2
    transient = (OSError, ssl.SSLError, socket.timeout, httplib2.HttpLib2Error)   # ConnectionResetError is an OSError
    tries, last_pct = 0, -10
    while True:
        try:
            status, resp = req.next_chunk(num_retries=5)
            if resp is not None:
                return
            pct = int(status.progress() * 100) if status else 0
            if pct >= last_pct + 10:
                print(f"      {label}: {pct}%", flush=True)
                last_pct = pct
            tries = 0
        except HttpError as e:
            if e.resp.status in (429, 500, 502, 503, 504) and tries < max_tries:
                tries += 1
                time.sleep(min(2 ** tries, 60))
                continue
            raise
        except transient as e:
            tries += 1
            if tries > max_tries:
                raise
            wait = min(2 ** tries, 60)
            print(f"      connection problem ({type(e).__name__}); resuming in {wait}s (try {tries}/{max_tries})", flush=True)
            time.sleep(wait)
            try:
                if _resync(req, total):
                    return
            except transient:
                pass          # still offline: loop and try again


def drive_service(client_secret, token_cache):
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as e:
        raise SystemExit(f"Missing package ({e.name}). Run:  pip install google-auth-oauthlib google-api-python-client")
    token_cache = Path(token_cache).expanduser()
    creds = Credentials.from_authorized_user_file(str(token_cache), SCOPES) if token_cache.exists() else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not Path(client_secret).exists():
                raise SystemExit(f"{client_secret} not found. See the setup notes (OAuth desktop client JSON).")
            creds = InstalledAppFlow.from_client_secrets_file(str(client_secret), SCOPES).run_local_server(port=0)
        token_cache.parent.mkdir(parents=True, exist_ok=True)
        token_cache.write_text(creds.to_json(), encoding="utf-8")
    return build("drive", "v3", credentials=creds, cache_discovery=False)


# --------------------------------------------------------------------------- main
def build_readme(registry, cities, rows):
    L = ["# Building Heights: published results", "", f"Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC", "",
         NOTE, "", f"**Credit on any map or report:** {CREDIT}", ""]
    for c in cities:
        s = registry["cities"][c]
        L += [f"## {c}", ""]
        if s.get("notes"):
            L += [s["notes"], ""]
        for lay in s.get("ward_layers", []):
            L.append(f"- `{lay['name']}`: {lay.get('credit', 'ward boundary credit not recorded')}")
        L.append("")
    L += ["## Folder layout", "", "`<city>/summary` ward results, maps · `<city>/buildings` per-building files · "
          "`<city>/boundaries` ward boundary files · `<city>/reference` reference/calibration sets · "
          "`<city>/rasters` height rasters (if included) · `_shared` QA report and H3 grids (cover all processed cities)", "",
          "Each city folder has a `MANIFEST.csv` with the size and checksum of what the last run uploaded for it. "
          "This README lists every city in cities.yaml, including ones not published yet."]
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--registry", default="cities.yaml")
    ap.add_argument("--cities", nargs="+", default=["all"], help="city names from cities.yaml, or 'all'")
    ap.add_argument("--folder-id", help="Google Drive folder id (the last part of the folder link)")
    ap.add_argument("--local-dir", help="copy into this folder instead (e.g. a Drive-for-desktop synced folder)")
    ap.add_argument("--no-buildings", action="store_true", help="skip the large per-building parquet files")
    ap.add_argument("--rasters", action="store_true", help="also upload a zip of each city's height rasters")
    ap.add_argument("--footprints", action="store_true",
                    help="also upload the (multi-GB) Open Buildings CSVs each city uses, once, to _shared/footprints")
    ap.add_argument("--show-footprints", action="store_true", help="print which footprint CSV each city uses, then exit")
    ap.add_argument("--shared", action="store_true", help="also upload qa_report.md, qa_summary.json and the H3 grids")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--client-secret", default="client_secret.json")
    ap.add_argument("--token-cache", default="~/.obh/drive_token.json")
    opts = ap.parse_args()

    registry = yaml.safe_load(Path(opts.registry).read_text(encoding="utf-8"))
    cities = list(registry["cities"]) if opts.cities == ["all"] else opts.cities
    unknown = [c for c in cities if c not in registry["cities"]]
    if unknown:
        raise SystemExit(f"Not in {opts.registry}: {unknown}. Known: {list(registry['cities'])}")

    if opts.show_footprints:
        print(f"{'city':<12} {'token':<6} {'file':<24} size")
        seen_tok, tot = set(), 0
        for c in cities:
            for tok in footprint_tokens(registry["cities"][c], registry["paths"]):
                f = footprint_file(registry["paths"].get("raw_csv_dir", ""), tok)
                sz = f.stat().st_size if f else 0
                print(f"{c:<12} {tok:<6} {(f.name if f else 'NOT FOUND'):<24} {human(sz) if f else ''}")
                if tok not in seen_tok:
                    seen_tok.add(tok); tot += sz
        print(f"\nDistinct files: {len(seen_tok)}, total {human(tot)} (each uploaded once, shared by the cities that use it)")
        return

    plan, total = [], 0
    for c in cities:
        items, missing = plan_city(c, registry["cities"][c], registry["paths"], opts)
        print(f"\n== {c}: {len(items)} files")
        for it in items:
            size = it["local"].stat().st_size if it["local"] else 0
            print(f"   {it['kind']:<13} {it['remote']:<70} {human(size) if it['local'] else '(zip built at upload)'}")
        for m in missing:
            print(f"   MISSING (skipped): {m}")
        plan += items
    seen_remote, dedup = set(), []
    for it in plan:                       # a footprint CSV used by several cities is uploaded once
        if it["remote"] in seen_remote:
            continue
        seen_remote.add(it["remote"]); dedup.append(it)
    plan = dedup
    total = sum(it["local"].stat().st_size for it in plan if it["local"])
    if opts.shared:
        sh = plan_shared(registry["paths"])
        print(f"\n== _shared: {len(sh)} files")
        for it in sh:
            total += it["local"].stat().st_size
            print(f"   {it['kind']:<13} {it['remote']:<70} {human(it['local'].stat().st_size)}")
        plan += sh
    print(f"\nTotal to consider: {len(plan)} files, about {human(total)} (rasters zips not counted)")
    if opts.dry_run:
        return
    if not (opts.folder_id or opts.local_dir):
        raise SystemExit("Give --folder-id (Google Drive) or --local-dir, or use --dry-run.")

    be = LocalBackend(opts.local_dir) if opts.local_dir else DriveBackend(
        drive_service(opts.client_secret, opts.token_cache), opts.folder_id)
    tmp = Path(tempfile.mkdtemp(prefix="obh_publish_"))
    rows, counts = [], {"uploaded": 0, "updated": 0, "skipped": 0}
    try:
        for it in plan:
            local = it["local"]
            if it.get("zip_glob"):
                rdir, tiles = it["zip_glob"]
                local = tmp / Path(it["remote"]).name
                with zipfile.ZipFile(local, "w", zipfile.ZIP_DEFLATED) as z:
                    for t in tiles:
                        for tif in sorted(rdir.glob(f"{t}_*.tif")):
                            z.write(tif, tif.name)
            status = be.upload(local, it["remote"])
            counts[status] += 1
            print(f"{status:<9} {it['remote']}")
            rows.append([it["remote"], it["kind"], local.stat().st_size, md5_of(local), status])
        # per-city info files, MANIFEST.csv and README.md
        for c in cities:
            s = registry["cities"][c]
            info = tmp / f"{c}_city_info.json"
            info.write_text(json.dumps(dict(city=c, tiles=s.get("tiles", []), notes=s.get("notes", ""),
                                            ward_layers=s.get("ward_layers", []), credit=CREDIT, note=NOTE), indent=2), encoding="utf-8")
            counts[be.upload(info, f"{c}/city_info.json")] += 1
            ft = tmp / f"{c}_footprints.txt"
            lines = [f"Footprint files used by {c} (Google Open Buildings v3 CSVs, named by S2 cell token):"]
            for tok in footprint_tokens(s, registry["paths"]):
                f = footprint_file(registry["paths"].get("raw_csv_dir", ""), tok)
                lines.append(f"  {tok}: {f.name if f else tok + '_buildings.csv'}  "
                             f"{human(f.stat().st_size) if f else '(file not found locally)'}"
                             f"  -> _shared/footprints/{f.name if f else tok + '_buildings.csv'}")
            lines += ["", CREDIT]
            ft.write_text("\n".join(lines) + "\n", encoding="utf-8")
            counts[be.upload(ft, f"{c}/footprints.txt")] += 1
        for group in cities + (["_shared"] if opts.shared else []):
            sub = [r for r in rows if r[0].startswith(group + "/")]
            if not sub:
                continue
            mf = tmp / f"{group}_MANIFEST.csv"
            with open(mf, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f); w.writerow(["path", "kind", "bytes", "md5", "last_run_status"]); w.writerows(sub)
            be.upload(mf, f"{group}/MANIFEST.csv")
        rd = tmp / "README.md"
        rd.write_text(build_readme(registry, list(registry["cities"]), rows), encoding="utf-8")
        be.upload(rd, "README.md")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\nDone: {counts}")


if __name__ == "__main__":
    main()