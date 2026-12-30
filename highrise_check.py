"""How reliable is the 'high-rise' call? Precision and recall against OpenStreetMap floor tags.

  python highrise_check.py
Uses calibrate_matches.csv. For each threshold it asks: of buildings the layer calls tall, how many
really are (precision); of buildings that really are tall, how many does the layer catch (recall).
"""
import argparse

import pandas as pd


def confusion(pred, truth):
    tp = int((pred & truth).sum())
    fp = int((pred & ~truth).sum())
    fn = int((~pred & truth).sum())
    tn = int((~pred & ~truth).sum())
    prec = tp / (tp + fp) if tp + fp else float("nan")
    rec = tp / (tp + fn) if tp + fn else float("nan")
    return {"n": len(pred), "truly_tall": tp + fn, "called_tall": tp + fp, "caught": tp,
            "precision": round(prec, 3), "recall": round(rec, 3),
            "share_called_tall": round((tp + fp) / len(pred), 3), "share_truly_tall": round((tp + fn) / len(pred), 3)}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--matches", default="calibrate_matches.csv")
    p.add_argument("--max-dist", type=float, default=15.0)
    p.add_argument("--floor-height", type=float, default=3.5, help="metres per floor used to turn tags into a height")
    a = p.parse_args()
    m = pd.read_csv(a.matches)
    m = m[m["matched"] & m["height_m"].notna() & (m["dist_m"] <= a.max_dist)]
    print(f"{len(m):,} matched points with a height\n")
    rows = []
    # the pipeline's high-rise class: estimated height >= 15 m; tags give floors, so use floors x floor height
    rows.append({"call": "height >= 15 m", **confusion(m["height_m"] >= 15, m["floors_known"] * a.floor_height >= 15)})
    for k in (6, 11, 21):
        rows.append({"call": f"floors >= {k}", **confusion(m["floors_est"].round() >= k, m["floors_known"] >= k)})
    print(pd.DataFrame(rows).to_string(index=False))
    print("\nprecision = of buildings called tall, share really tall; recall = of really tall buildings, share caught.")
    print("This sample is OpenStreetMap-tagged buildings, so shares are not citywide shares.")


if __name__ == "__main__":
    main()
