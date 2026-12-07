"""Fix municipality codes in UNGRD reports.

The 2025 UNGRD file ships a DIVIPOLA column where most codes do not belong to
the municipality named in the same row (for example Jamundi, Valle, coded
20065, which is a Cesar code). Joining on that column would send a landslide to
the wrong place. So the code is checked against the name, and when they
disagree the code is resolved from (department, municipality) names, using the
years where codes and names agree as the crosswalk.
"""

from __future__ import annotations

import logging
import unicodedata
from difflib import SequenceMatcher

import duckdb
import pandas as pd

log = logging.getLogger(__name__)

ALIASES = {
    "BOGOTA DC": "BOGOTA",
    "SAN JOSE DE CUCUTA": "CUCUTA",
    "CARTAGENA DE INDIAS": "CARTAGENA",
}


def norm(text) -> str:
    if text is None or (isinstance(text, float) and pd.isna(text)):
        return ""
    s = unicodedata.normalize("NFD", str(text).upper())
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = s.replace(".", "").replace(",", "").replace("-", " ")
    s = " ".join(s.split())
    return ALIASES.get(s, s)


ARTICLES = ("EL ", "LA ", "LOS ", "LAS ")


def _strip_article(s: str) -> str:
    for a in ARTICLES:
        if s.startswith(a):
            return s[len(a):]
    return s


def _same_place(a: str, b: str) -> bool:
    """Names match exactly, by prefix, without a leading article, or with one typo."""
    a, b = _strip_article(norm(a)), _strip_article(norm(b))
    if not a or not b:
        return False
    if a == b or a.startswith(b) or b.startswith(a):
        return True
    return SequenceMatcher(None, a, b).ratio() >= 0.88


def reconcile(emergency: pd.DataFrame, municipality: pd.DataFrame) -> pd.DataFrame:
    """Return emergency rows with a trusted `divipola` and a `code_status` column.

    code_status: ok (code and name agree), resolved (code replaced from the
    names), unresolved (no confident match, row kept with divipola = None).
    """
    names = municipality.set_index("divipola")["name"]
    e = emergency.copy()
    e["code_name"] = e["divipola"].map(names)
    e["code_ok"] = [_same_place(m, n) for m, n in zip(e["municipio"], e["code_name"], strict=True)]

    good = e[e["code_ok"]]
    dept_code = (
        good.assign(dept=good["departamento"].map(norm), code=good["divipola"].str[:2])
        .groupby("dept")["code"].agg(lambda s: s.mode().iat[0])
    )
    muni = municipality.assign(key=municipality["name"].map(norm))
    lookup: dict[tuple[str, str], str] = {}
    for r in muni.itertuples():
        lookup.setdefault((r.dept_code, r.key), r.divipola)
    # Names as UNGRD writes them, learned from rows whose codes agree.
    for r in good.itertuples():
        lookup.setdefault((r.divipola[:2], norm(r.municipio)), r.divipola)

    status, codes = [], []
    for r in e.itertuples():
        if r.code_ok:
            status.append("ok")
            codes.append(r.divipola)
            continue
        dc = dept_code.get(norm(r.departamento))
        code = lookup.get((dc, norm(r.municipio))) if dc else None
        if code is None and dc:
            # Prefix match inside the department ("SAN ANDRES DE TUMACO" vs "TUMACO").
            cands = [v for (d, k), v in lookup.items() if d == dc and _same_place(k, r.municipio)]
            code = cands[0] if len(set(cands)) == 1 else None
        status.append("resolved" if code else "unresolved")
        codes.append(code)
    e["divipola"] = codes
    e["code_status"] = status
    return e.drop(columns=["code_name", "code_ok"])


def build_emergency_clean(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    em = con.sql(
        "select source_dataset, day, departamento, municipio, divipola, event, deaths, "
        "injured, missing, people_affected, homes_destroyed, homes_damaged from raw.emergency"
    ).df()
    mu = con.sql("select divipola, dept_code, name from raw.municipality").df()
    clean = reconcile(em, mu)
    clean["day"] = pd.to_datetime(clean["day"]).dt.date
    con.sql("create schema if not exists core")
    con.register("ec_df", clean)
    con.sql("create or replace table core.emergency_clean as select * from ec_df")
    con.unregister("ec_df")
    report = clean.groupby(["source_dataset", "code_status"]).size().unstack(fill_value=0)
    log.info("UNGRD code reconciliation:\n%s", report)
    return report
