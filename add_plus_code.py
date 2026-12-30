"""Add full_plus_code to every district building CSV (joined from stage3_buildings on tile_id + bid).
  python add_plus_code.py --only Goa     # test on one state folder
  python add_plus_code.py                # everything
Files that already have full_plus_code are skipped.
"""
import argparse
from pathlib import Path
import pandas as pd

ROOT = Path("C:/obh/work/outputs/BHD-6.7_District-wise-building")
S3 = Path("C:/obh/work/stage3_buildings")
NOTE = (
    "\nfull_plus_code: the 13-character Open Location Code (plus code) of the building centroid, "
    "from Google Open Buildings. It is a location label, not a unique ID: use bid to identify a building.\n"
)


class TileCache:
    def __init__(self, limit=64):
        self.d, self.limit = {}, limit

    def get(self, tid):
        if tid not in self.d:
            if len(self.d) >= self.limit:
                self.d.pop(next(iter(self.d)))
            t = pd.read_parquet(S3 / f"{tid}.parquet", columns=["bid", "plus_code"])
            self.d[tid] = t.drop_duplicates("bid").set_index("bid")["plus_code"]
        return self.d[tid]


def process(f, cache):
    if "full_plus_code" in pd.read_csv(f, nrows=0).columns:
        return 0, 0, True
    tmp = f.with_suffix(".csv.part")
    n = miss = 0
    first = True
    for ch in pd.read_csv(f, chunksize=300_000, dtype={"bid": "int64"}):
        codes = pd.Series(index=ch.index, dtype=object)
        for tid, idx in ch.groupby("tile_id").groups.items():
            codes.loc[idx] = ch.loc[idx, "bid"].map(cache.get(tid)).values
        ch.insert(ch.columns.get_loc("bid") + 1, "full_plus_code", codes)
        miss += int(codes.isna().sum())
        n += len(ch)
        ch.to_csv(tmp, mode="w" if first else "a", header=first, index=False)
        first = False
    tmp.replace(f)
    rd = f.parent / "README.txt"
    if rd.exists() and "full_plus_code" not in rd.read_text(encoding="utf-8"):
        with open(rd, "a", encoding="utf-8") as fh:
            fh.write(NOTE)
    return n, miss, False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", help="state folder name, e.g. Goa")
    a = ap.parse_args()
    files = sorted(ROOT.glob(f"{a.only}/*/*_building_heights*.csv" if a.only else "*/*/*_building_heights*.csv"))
    cache, rows, missing, skipped, failed = TileCache(), 0, 0, 0, []
    for k, f in enumerate(files, 1):
        try:
            n, m, skip = process(f, cache)
            rows += n
            missing += m
            skipped += int(skip)
        except Exception as e:
            failed.append((str(f), repr(e)[:200]))
        if k % 25 == 0:
            print(f"{k}/{len(files)} files, {rows:,} rows, {missing:,} without a code", flush=True)
    print(f"\n{len(files)} files ({skipped} already done); {rows:,} rows updated; {missing:,} rows with no code found")
    for x in failed:
        print("FAILED", x)


if __name__ == "__main__":
    main()
