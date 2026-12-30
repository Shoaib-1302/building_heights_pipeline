"""Match the portal's district list to the district folders.
  python match_portal.py            writes portal_matching.csv
Review the FUZZY rows by eye. Nothing is forced.
"""
import difflib
import re
from pathlib import Path

import pandas as pd

ROOT = Path("C:/obh/work/outputs/BHD-6.7_District-wise-building")
STATUS = {"Yet to start", "In process", "Completed"}
ACTIONS = {"Start", "Mark completed", "Upload files", "No file yet", "Reopen", "Add files"}
ALIAS = {  # portal name -> file name (clear renames only)
    "AURANGABAD|MAHARASHTRA": "CHHATRAPATI SAMBHAJINAGAR", "OSMANABAD|MAHARASHTRA": "DHARASHIV",
    "MUMBAI CITY|MAHARASHTRA": "MUMBAI", "HOSHANGABAD|MADHYA PRADESH": "NARMADAPURAM",
    "NELLORE|ANDHRA PRADESH": "SRI POTTI SRIRAMULU NELLORE",
    "KAMRUP METROPOLITAN|ASSAM": "KAMRUP METRO",
    "EAST CHAMPARAN|BIHAR": "PURBI CHAMPARAN", "WEST CHAMPARAN|BIHAR": "PASHCHIMI CHAMPARAN",
    "BALRAMPUR-RAMANUJGANJ|CHHATTISGARH": "BALRAMPUR", "DANTEWADA|CHHATTISGARH": "DAKSHIN BASTAR DANTEWARA",
    "KANKER|CHHATTISGARH": "UTTAR BASTAR KANKER", "KUTCH|GUJARAT": "KACHCHH",
    "MYSORE|KARNATAKA": "MYSURU", "BIJAPUR|KARNATAKA": "VIJAYAPURA",
    "KENDUJHAR|ODISHA": "KEONJHAR (KENDUJHAR)", "KUMURAM BHEEM ASIFABAD|TELANGANA": "KOMARRAM BHEEM",
    "LAKHIMPUR KHERI|UTTAR PRADESH": "KHERI", "HOOGHLY|WEST BENGAL": "HUGLI",
    "NORTH 24 PARGANAS|WEST BENGAL": "NORTH TWENTY-FOUR PARGANAS",
    "EAST DELHI|DELHI": "EAST", "NORTH DELHI|DELHI": "NORTH", "SOUTH DELHI|DELHI": "SOUTH", "WEST DELHI|DELHI": "WEST", "KAMRUP|ASSAM": "KAMRUP RURAL",
    "KABIRDHAM|CHHATTISGARH": "KAWARDHA (KABIRDHAM)", "BENGALURU SOUTH|KARNATAKA": "RAMANAGARA",
}


def norm(s):
    return re.sub(r"[^A-Z0-9]", "", str(s).upper().replace("&", "AND"))


def parse(path):
    lines = [l.strip() for l in Path(path).read_text(encoding="utf-8", errors="ignore").splitlines() if l.strip()]
    state, out = None, []
    for i, l in enumerate(lines):
        if l.startswith("\u25be") or l in ACTIONS or l in STATUS or l.startswith("BHD-"):
            continue
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if re.fullmatch(r"\d+ of \d+ completed", nxt):
            state = l
        elif state and (nxt in STATUS or i == len(lines) - 1) and not re.fullmatch(r"\d+ of \d+ completed", l):
            out.append((state, l, nxt or "?"))
    return out


def main():
    portal = [tuple(l.strip().split("|", 1)) + ("?",) for l in Path("C:/obh/portal_districts.txt").read_text(encoding="utf-8").splitlines() if "|" in l]
    s = pd.read_csv(ROOT / "all_districts_summary.csv")
    s["sn"] = s["state"].map(norm)
    s["dn"] = s["district"].map(norm)
    claimed, rows = set(), []
    for st, d, status in portal:
        sub = s[s["sn"] == norm(st)]
        sub = sub[~sub.index.isin(claimed)]
        hit, how = None, "NONE"
        m = sub[sub["dn"] == norm(d)]
        if len(m):
            hit, how = m.index[0], "exact"
        elif f"{d.upper()}|{st.upper()}" in ALIAS:
            m = sub[sub["dn"] == norm(ALIAS[f"{d.upper()}|{st.upper()}"])]
            if len(m):
                hit, how = m.index[0], "alias"
        if hit is None:
            c = difflib.get_close_matches(norm(d), list(sub["dn"]), n=1, cutoff=0.72)
            if c:
                hit, how = sub[sub["dn"] == c[0]].index[0], "FUZZY"
        if hit is not None:
            claimed.add(hit)
        r = s.loc[hit] if hit is not None else None
        rows.append({"portal_state": st, "portal_district": d, "portal_status": status, "match": how,
                     "file_district": r["district"] if r is not None else "", "folder": r["folder"] if r is not None else "",
                     "buildings": int(r["buildings"]) if r is not None else ""})
    out = pd.DataFrame(rows)
    out.to_csv("portal_matching.csv", index=False)
    print(len(out), "portal districts;", out["match"].value_counts().to_dict())
    print("\nFUZZY (check by eye):")
    print(out[out["match"] == "FUZZY"][["portal_state", "portal_district", "file_district"]].to_string(index=False))
    print("\nPORTAL districts with no folder:")
    print(out[out["match"] == "NONE"][["portal_state", "portal_district"]].to_string(index=False))
    left = s[~s.index.isin(claimed)]
    print("\nFOLDERS with no portal entry:")
    print(left[["state", "district", "folder", "buildings"]].to_string(index=False))
    left.to_csv("folders_without_portal_entry.csv", index=False)


if __name__ == "__main__":
    main()
