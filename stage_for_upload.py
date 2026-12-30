"""Staging folders named like the portal: <out>/<Portal State>/<Portal District>/files (hard links, no copy).
  python stage_for_upload.py            # preview, writes upload_plan.csv
  python stage_for_upload.py --apply
Skips portal districts with no polygon and folders with 0 buildings.
"""
import argparse
import os
import shutil
from pathlib import Path

import pandas as pd


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", default="C:/obh/work/outputs/BHD-6.7_District-wise-building")
    p.add_argument("--out", default="C:/obh/work/outputs/BHD-6.7_upload_by_portal_name")
    p.add_argument("--matching", default="portal_matching.csv")
    p.add_argument("--apply", action="store_true")
    a = p.parse_args()
    m = pd.read_csv(a.matching)
    m = m[m["folder"].notna() & (pd.to_numeric(m["buildings"], errors="coerce").fillna(0) > 0)]
    rows, skipped = [], 0
    for _, r in m.iterrows():
        src = Path(a.root) / r["folder"]
        if not src.exists():
            print("missing", src)
            continue
        files = [f for f in src.iterdir() if f.is_file()]
        rows.append({"state": r["portal_state"], "district": r["portal_district"], "match": r["match"],
                     "files": len(files), "mb": round(sum(f.stat().st_size for f in files) / 1e6, 1),
                     "largest_mb": round(max(f.stat().st_size for f in files) / 1e6, 1), "source": str(src)})
        if a.apply:
            d = Path(a.out) / r["portal_state"] / r["portal_district"].replace("/", "-")
            d.mkdir(parents=True, exist_ok=True)
            for f in files:
                t = d / f.name
                if t.exists():
                    continue
                try:
                    os.link(f, t)
                except OSError:
                    shutil.copy2(f, t)
    plan = pd.DataFrame(rows)
    plan.to_csv("upload_plan.csv", index=False)
    print(f"{len(plan)} districts, {plan['files'].sum()} files, {plan['mb'].sum() / 1000:,.1f} GB; largest file {plan['largest_mb'].max()} MB")
    print("districts with the most files:")
    print(plan.sort_values("files", ascending=False).head(8)[["state", "district", "files", "mb"]].to_string(index=False))
    print("\nApplied." if a.apply else "\nPreview only. Add --apply.")


if __name__ == "__main__":
    main()
