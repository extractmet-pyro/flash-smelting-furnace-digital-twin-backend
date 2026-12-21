"""CSV / Excel import with explicit units, column mapping and validation.

CSV format: first row = column names, optional second row = units (detected
when every non-empty cell is a known unit string). A `timestamp` column (ISO
8601, UTC) is required for process/lab data. Values are validated against the
tag dictionary (unit and plausible range). Raw rows are preserved; nothing is
silently converted or normalised.
"""
from __future__ import annotations

import csv
import io
from typing import Dict, List, Optional

from app.services.tags import tag_dictionary

KNOWN_UNITS = {"t/h", "Nm3/h", "mol%", "kg/h", "vol%", "degC", "m", "K", "kPa(g)", "wt%", "-", "", "UTC", "g/t", "um"}
TEMPLATES = {
    "process_data.csv": "timestamp,FSF.FEED.CONC_DRY_TPH,FSF.O2.FLOW_NM3H,FSF.AIR.FLOW_NM3H,FSF.FLUX.TPH,"
                        "FSF.OFFGAS.SO2_DRY_PCT,FSF.UPTAKE.T_EXIT_C\nUTC,t/h,Nm3/h,Nm3/h,t/h,vol%,degC\n"
                        "2026-01-01T00:00:00Z,100.0,14200,17500,12.5,41.5,1200\n",
    "lab_assays.csv": "sample_id,sample_time,release_time,material,LAB.MATTE.CU_PCT,LAB.SLAG.CU_PCT,LAB.SLAG.FE3O4_PCT,"
                      "LAB.SLAG.SIO2_PCT\n-,UTC,UTC,-,wt%,wt%,wt%,wt%\nS00001,2026-01-01T00:00:00Z,"
                      "2026-01-01T00:45:00Z,matte,61.5,,,\n",
    "material_lots.csv": "id,kind,lot,moisture_wt_pct,D10,D50,D90,Cu,Fe,S,SiO2,Al2O3,CaO,MgO,Zn,Pb,As,Ag_gpt,Au_gpt\n"
                         "-,-,-,wt%,um,um,um,wt%,wt%,wt%,wt%,wt%,wt%,wt%,wt%,wt%,wt%,g/t,g/t\n"
                         "CONC-X,concentrate,LOT-001,0.3,6,32,105,28.0,29.0,32.0,7.5,2.0,1.0,0.5,0.3,0.1,0.05,50,2\n",
}


def parse(text: str, mapping: Optional[Dict[str, str]] = None, kind: str = "process") -> dict:
    rdr = list(csv.reader(io.StringIO(text)))
    msgs: List[dict] = []
    if not rdr:
        return dict(ok=False, messages=[dict(level="error", row=0, msg="empty file")], rows=[])
    header = [h.strip() for h in rdr[0]]
    mapping = mapping or {}
    cols = [mapping.get(h, h) for h in header]
    units = None
    body = rdr[1:]
    if body and all((c.strip() in KNOWN_UNITS) for c in body[0]):
        units = [c.strip() for c in body[0]]
        body = body[1:]
    tags = {t["tag"]: t for t in tag_dictionary()}
    if kind == "process" and "timestamp" not in cols:
        msgs.append(dict(level="error", row=1, msg="required column 'timestamp' missing"))
    for i, c in enumerate(cols):
        if c in tags and units is not None and units[i] != tags[c]["unit"]:
            msgs.append(dict(level="error", row=2, column=c,
                             msg=f"unit '{units[i]}' does not match tag unit '{tags[c]['unit']}' (no silent conversion)"))
        if kind in ("process", "lab") and c not in tags and c not in ("timestamp", "sample_id", "sample_time",
                                                                      "release_time", "material"):
            msgs.append(dict(level="warning", row=1, column=c, msg="unmapped column (ignored)"))
    rows = []
    for r_i, row in enumerate(body, start=3 if units else 2):
        rec = {}
        for c, v in zip(cols, row):
            v = v.strip()
            if c in tags:
                if v == "":
                    rec[c] = None
                    continue
                try:
                    x = float(v)
                except ValueError:
                    msgs.append(dict(level="error", row=r_i, column=c, msg=f"non-numeric value '{v}'"))
                    continue
                t = tags[c]
                if not (t["valid_lo"] <= x <= t["valid_hi"]):
                    msgs.append(dict(level="warning", row=r_i, column=c, msg=f"{x} outside plausible range "
                                     f"[{t['valid_lo']}, {t['valid_hi']}] - flagged 'uncertain'"))
                rec[c] = x
            else:
                rec[c] = v
        if kind == "process" and rec.get("timestamp") and not str(rec["timestamp"]).endswith("Z"):
            msgs.append(dict(level="warning", row=r_i, column="timestamp", msg="timestamp without explicit UTC 'Z'"))
        rows.append(rec)
    ok = not any(m["level"] == "error" for m in msgs)
    return dict(ok=ok, columns=cols, units=units, n_rows=len(rows), rows=rows[:500], messages=msgs[:500],
                truncated=len(rows) > 500)


def xlsx_template() -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "process_data"
    for line in TEMPLATES["process_data.csv"].strip().split("\n"):
        ws.append(line.split(","))
    m = wb.create_sheet("metadata")
    m.append(["key", "value"])
    for k, v in [("site", "Industry-X (anonymised)"), ("time_basis", "UTC"), ("units_row", "row 2"),
                 ("data_kind", "SYNTHETIC TEMPLATE")]:
        m.append([k, v])
    t = wb.create_sheet("tag_dictionary")
    t.append(["tag", "description", "unit", "kind"])
    for d in tag_dictionary():
        t.append([d["tag"], d["description"], d["unit"], d["kind"]])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def parse_xlsx(data: bytes, sheet: str = "process_data") -> dict:
    from openpyxl import load_workbook
    wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    if sheet not in wb.sheetnames:
        return dict(ok=False, messages=[dict(level="error", row=0, msg=f"sheet '{sheet}' not found")], rows=[])
    out = io.StringIO()
    w = csv.writer(out)
    for row in wb[sheet].iter_rows(values_only=True):
        w.writerow(["" if v is None else v for v in row])
    return parse(out.getvalue())
