"""Add observed / estimated / none shares and observed-only statistics to every district summary, and a note to the README.
  python add_observed_split.py
Edits the summary and README files in place (the staging folder shares them through hard links).
"""
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path("C:/obh/work/outputs/BHD-6.7_District-wise-building")
OBS = {"polygon", "centroid"}
NOTE = ("\nHeight shares: 'observed' heights come straight from Google's height layer. Buildings that had no pixel value "
        "get an estimate from the pixels their outline touches (height_source = polygon_touched); these are estimates, "
        "not observations. The summary columns pct_observed, pct_touched_estimate and pct_no_height add up to 100.\n")


def main():
    done = 0
    import sys
    PATTERN = sys.argv[1] if len(sys.argv) > 1 else "*/*/*_summary.csv"
    for sm in sorted(ROOT.glob(PATTERN)):
        d = sm.parent
        files = sorted(d.glob("*_building_heights*.csv"))
        if not files:
            continue
        n = obs = tch = ge15 = 0
        hs = []
        for f in files:
            for ch in pd.read_csv(f, usecols=["height_m", "height_source"], chunksize=500_000):
                n += len(ch)
                has = ch["height_m"].notna()
                o = has & ch["height_source"].isin(OBS)
                t = has & (ch["height_source"] == "polygon_touched")
                obs += int(o.sum())
                tch += int(t.sum())
                h = ch.loc[o, "height_m"].to_numpy(np.float32)
                ge15 += int((h >= 15).sum())
                hs.append(h)
        h = np.concatenate(hs) if hs else np.array([], dtype=np.float32)
        t = pd.read_csv(sm)
        t["n_observed"] = obs
        t["pct_observed"] = round(100 * obs / n, 1) if n else None
        t["n_touched_estimate"] = tch
        t["pct_touched_estimate"] = round(100 * tch / n, 1) if n else None
        t["pct_no_height"] = round(100 * (n - obs - tch) / n, 1) if n else None
        t["median_height_observed_m"] = round(float(np.median(h)), 2) if len(h) else None
        t["mean_height_observed_m"] = round(float(h.mean()), 2) if len(h) else None
        t["pct_15m_or_taller_of_observed"] = round(100 * ge15 / len(h), 2) if len(h) else None
        t.to_csv(sm, index=False)
        rd = d / "README.txt"
        if rd.exists() and "polygon_touched" not in rd.read_text(encoding="utf-8"):
            with open(rd, "a", encoding="utf-8") as fh:
                fh.write(NOTE)
        done += 1
        if done % 100 == 0:
            print(done, "districts done", flush=True)
    print("updated", done, "districts")


if __name__ == "__main__":
    main()
