"""Detector family (b): statistical and ML detectors, fit once on the reference split.

Nothing here encodes domain knowledge by hand: thresholds are on learned distributions
(column profiles, value-shape frequencies, robust z-scores, conditional frequencies,
binomial tests, text classifiers, TF-IDF similarity, vocabulary novelty).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.neighbors import NearestNeighbors

from project_b.common import DATE_COLUMNS, PROBLEM_TYPES, Alert, DetectionResult

D = "stats"
_TOKEN = re.compile(r"[A-Za-z][A-Za-z'.-]+|\d+")


def _shape(v: object) -> str:
    """'2023-03-01T23:59:52.000' -> '9999-99-99T99:99:99.999' (value-shape signature)."""
    if pd.isna(v):
        return "<null>"
    return re.sub(r"[A-Za-z]", "A", re.sub(r"\d", "9", str(v)))


def _profile(s: pd.Series) -> np.ndarray:
    """Name-free fingerprint of a column's contents."""
    v = s.dropna().astype(str).head(500)
    if v.empty:
        return np.zeros(6)
    return np.array([
        s.isna().mean(),
        np.log1p(v.str.len().mean()),
        v.str.count(r"\d").sum() / max(1, v.str.len().sum()),
        v.str.count(r"[A-Za-z]").sum() / max(1, v.str.len().sum()),
        v.nunique() / len(v),
        float(pd.api.types.is_float_dtype(s)),
    ])


def _value_kind(v: object) -> str:
    if pd.isna(v):
        return "null"
    return type(v).__name__


@dataclass
class StatsModel:
    profiles: dict[str, np.ndarray] = field(default_factory=dict)
    kinds: dict[str, Counter] = field(default_factory=dict)
    shape_freq: dict[str, Counter] = field(default_factory=dict)
    coord_center: dict[str, tuple[float, float]] = field(default_factory=dict)
    null_rate: dict[tuple[str, str], float] = field(default_factory=dict)
    zip_borough: dict[str, Counter] = field(default_factory=dict)
    vocab: set[str] = field(default_factory=set)
    desc_vec: TfidfVectorizer | None = None
    desc_clf: LogisticRegression | None = None
    res_vec: TfidfVectorizer | None = None
    res_clf: LogisticRegression | None = None
    dup_vec: TfidfVectorizer | None = None
    duration_floor_h: float = 0.0

    @classmethod
    def fit(cls, ref: pd.DataFrame) -> "StatsModel":
        m = cls()
        for c in ref.columns:
            m.profiles[c] = _profile(ref[c])
            m.kinds[c] = Counter(_value_kind(v) for v in ref[c].head(2000))
        for c in DATE_COLUMNS:
            m.shape_freq[c] = Counter(_shape(v) for v in ref[c])
        for c in ("latitude", "longitude"):
            x = ref[c].dropna()
            med = float(x.median())
            m.coord_center[c] = (med, float((x - med).abs().median() * 1.4826))
        for c in ("descriptor", "resolution_description", "incident_zip", "closed_date", "latitude", "incident_address"):
            for agency, rate in ref[c].isna().groupby(ref["agency"]).mean().items():
                m.null_rate[(agency, c)] = float(rate)
        for z, b in zip(ref["incident_zip"], ref["borough"]):
            if isinstance(z, str):
                m.zip_borough.setdefault(z, Counter())[str(b).upper()] += 1
        for c in ("descriptor", "resolution_description"):
            for t in ref[c].dropna():
                m.vocab.update(w.lower() for w in _TOKEN.findall(t))
        d = ref.dropna(subset=["descriptor"])
        m.desc_vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 4), min_df=1)
        m.desc_clf = LogisticRegression(max_iter=2000, C=10.0).fit(m.desc_vec.fit_transform(d["descriptor"]), d["complaint_type"])
        r = ref.dropna(subset=["resolution_description"])
        y = (r["status"] == "Closed").astype(int)
        m.res_vec = TfidfVectorizer(ngram_range=(1, 2), min_df=1)
        m.res_clf = LogisticRegression(max_iter=2000, class_weight="balanced").fit(m.res_vec.fit_transform(r["resolution_description"]), y)
        m.dup_vec = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 3)).fit(_dup_text(ref))
        created = pd.to_datetime(ref["created_date"], errors="coerce", format="ISO8601")
        closed = pd.to_datetime(ref["closed_date"], errors="coerce", format="ISO8601")
        dur = ((closed - created).dt.total_seconds() / 3600).dropna()
        m.duration_floor_h = float(min(0.0, dur.quantile(0.0005)))
        return m


def _dup_text(df: pd.DataFrame) -> pd.Series:
    return (df["incident_address"].fillna("") + " " + df["complaint_type"].fillna("") + " " + df["descriptor"].fillna("")).str.upper()


def _res(pt: str) -> DetectionResult:
    return DetectionResult(pt, D)


def stat_columns(df: pd.DataFrame, m: StatsModel) -> DetectionResult:
    """Match every reference column to the batch column with the closest content profile."""
    r = _res("a_column_renamed_or_dropped")
    incoming = {c: _profile(df[c]) for c in df.columns}
    for ref_col, p in m.profiles.items():
        if not incoming:
            break
        best = min(incoming, key=lambda c: float(np.abs(incoming[c] - p).sum()))
        dist = float(np.abs(incoming[best] - p).sum())
        own = float(np.abs(incoming[ref_col] - p).sum()) if ref_col in incoming else None
        if own is None and dist < 0.35:
            r.add(Alert(r.problem_type, D, f"no column named {ref_col}; '{best}' has the same content profile (L1 {dist:.2f})",
                        column=best, observed=best, expected=ref_col))
        elif own is None:
            r.add(Alert(r.problem_type, D, f"content profile of {ref_col} not found in batch (best L1 {dist:.2f})",
                        column=ref_col, observed="absent", expected=ref_col))
    return r


def stat_types(df: pd.DataFrame, m: StatsModel) -> DetectionResult:
    """Compare the distribution of Python value kinds per column to the reference."""
    r = _res("b_column_type_change")
    for c in df.columns:
        if c not in m.kinds:
            continue
        ref = m.kinds[c]
        cur = Counter(_value_kind(v) for v in df[c].head(2000))
        tot_r, tot_c = sum(ref.values()), sum(cur.values())
        l1 = sum(abs(ref[k] / tot_r - cur[k] / tot_c) for k in set(ref) | set(cur))
        if l1 > 0.5:
            r.add(Alert(r.problem_type, D, f"{c}: value-type mix shifted (L1 {l1:.2f})", column=c,
                        observed=str(dict(cur.most_common(2))), expected=str(dict(ref.most_common(2)))))
    return r


def stat_date_format(df: pd.DataFrame, m: StatsModel) -> DetectionResult:
    """Flag values whose shape signature is (nearly) unseen in the reference."""
    r = _res("c_date_format_switch")
    for c in DATE_COLUMNS:
        if c not in df.columns:
            continue
        freq = m.shape_freq[c]
        tot = sum(freq.values())
        shapes = df[c].map(_shape)
        rare = shapes.map(lambda s: freq.get(s, 0) / tot < 0.001)
        rows = df.index[rare].tolist()
        if rows:
            r.add(Alert(r.problem_type, D, f"{len(rows)} {c} values have a shape seen in <0.1% of reference rows",
                        rows=rows, column=c, observed=shapes[rows[0]], expected=freq.most_common(1)[0][0]))
    return r


def stat_lat_lon(df: pd.DataFrame, m: StatsModel, z_max: float = 8.0) -> DetectionResult:
    r = _res("d_lat_lon_swapped")
    rows: set[int] = set()
    first = None
    for c in ("latitude", "longitude"):
        if c not in df.columns:
            continue
        x = pd.to_numeric(df[c], errors="coerce")
        med, mad = m.coord_center[c]
        z = (x - med).abs() / mad
        hit = df.index[z > z_max].tolist()
        if hit and first is None:
            first = (c, x[hit[0]], z[hit[0]])
        rows.update(hit)
    if rows:
        c, v, z = first
        r.add(Alert(r.problem_type, D, f"{len(rows)} rows with robust z > {z_max:g} on coordinates", rows=sorted(rows),
                    column=c, observed=f"{v} (z={z:.0f})", expected=f"median {m.coord_center[c][0]:.3f}"))
    return r


def stat_exact_duplicates(df: pd.DataFrame, _: StatsModel) -> DetectionResult:
    """Row-hash frequency: any hash seen more than once. (Statistics adds nothing over the rule.)"""
    r = _res("e_exact_duplicates")
    h = pd.util.hash_pandas_object(df.astype(str), index=False)
    rows = df.index[h.map(h.value_counts()) > 1].tolist()
    if rows:
        r.add(Alert(r.problem_type, D, f"{len(rows)} rows share a row hash", rows=rows, column="*",
                    observed=str(h[rows[0]]), expected="hash count 1"))
    return r


def stat_near_duplicates(df: pd.DataFrame, m: StatsModel, sim: float = 0.85, window_min: float = 60.0) -> DetectionResult:
    """TF-IDF char-trigram cosine similarity between rows created within an hour of each other."""
    r = _res("f_near_duplicates")
    needed = {"incident_address", "complaint_type", "descriptor", "created_date"}
    if not needed <= set(df.columns) or m.dup_vec is None:
        return r
    text = _dup_text(df)
    keep = df["incident_address"].notna()
    idx = df.index[keep]
    if len(idx) < 2:
        return r
    X = m.dup_vec.transform(text[idx])
    nn = NearestNeighbors(n_neighbors=min(5, len(idx)), metric="cosine").fit(X)
    dist, nb = nn.kneighbors(X)
    t = pd.to_datetime(df["created_date"], errors="coerce", format="mixed")
    rows: set[int] = set()
    best = None
    for a, (ds, ns) in enumerate(zip(dist, nb)):
        for dd, b in zip(ds[1:], ns[1:]):
            i, j = idx[a], idx[b]
            if 1 - dd >= sim and abs((t[i] - t[j]).total_seconds()) <= window_min * 60:
                rows.update({i, j})
                best = best or (i, j, 1 - dd)
    if rows:
        i, j, s = best
        r.add(Alert(r.problem_type, D, f"{len(rows)} rows have a >={sim:.2f}-similar neighbour within {window_min:.0f} min",
                    rows=sorted(rows), column="incident_address,complaint_type,descriptor",
                    observed=f"rows {i}/{j} cosine {s:.2f}", expected=f"< {sim:.2f}"))
    return r


def stat_null_spike(df: pd.DataFrame, m: StatsModel, z_min: float = 5.0) -> DetectionResult:
    """Binomial z-test of each agency's null rate against its own reference rate."""
    r = _res("g_agency_null_spike")
    if "agency" not in df.columns:
        return r
    for (agency, col), p0 in m.null_rate.items():
        if col not in df.columns:
            continue
        sel = df["agency"] == agency
        n = int(sel.sum())
        if n < 20:
            continue
        k = int(df.loc[sel, col].isna().sum())
        p = max(p0, 0.005)
        z = (k - n * p) / np.sqrt(n * p * (1 - p))
        if z > z_min and k / n - p0 > 0.15:
            rows = df.index[sel & df[col].isna()].tolist()
            r.add(Alert(r.problem_type, D, f"{agency} {col} null rate {k / n:.0%} vs reference {p0:.1%} (z={z:.0f})",
                        rows=rows, column=col, observed=f"{k}/{n}", expected=f"~{p0:.1%}"))
    return r


def stat_closed_before_created(df: pd.DataFrame, m: StatsModel) -> DetectionResult:
    r = _res("h_closed_before_created")
    if not {"created_date", "closed_date"} <= set(df.columns):
        return r
    c = pd.to_datetime(df["created_date"], errors="coerce", format="mixed")
    k = pd.to_datetime(df["closed_date"], errors="coerce", format="mixed")
    dur = (k - c).dt.total_seconds() / 3600
    rows = df.index[dur < m.duration_floor_h].tolist()
    if rows:
        r.add(Alert(r.problem_type, D, f"{len(rows)} resolution durations below the reference floor", rows=rows,
                    column="closed_date", observed=f"{dur[rows[0]]:.1f} h", expected=f">= {m.duration_floor_h:.1f} h"))
    return r


def stat_zip_borough(df: pd.DataFrame, m: StatsModel, min_share: float = 0.02) -> DetectionResult:
    """P(borough | zip) learned from the reference; flag combinations almost never seen."""
    r = _res("i_zip_borough_mismatch")
    if not {"incident_zip", "borough"} <= set(df.columns):
        return r
    rows = []
    for i, (z, b) in enumerate(zip(df["incident_zip"], df["borough"])):
        cnt = m.zip_borough.get(str(z)) if isinstance(z, str) else None
        if not cnt or str(b).upper() == "UNSPECIFIED":
            continue
        if cnt[str(b).upper()] / sum(cnt.values()) < min_share:
            rows.append(i)
    if rows:
        z = df.at[rows[0], "incident_zip"]
        r.add(Alert(r.problem_type, D, f"{len(rows)} ZIP/borough pairs seen in <{min_share:.0%} of reference rows for that ZIP",
                    rows=rows, column="incident_zip", observed=f"{z} / {df.at[rows[0], 'borough']}",
                    expected=str(dict(m.zip_borough[z].most_common(1)))))
    return r


def stat_complaint_descriptor(df: pd.DataFrame, m: StatsModel, p_min: float = 0.02) -> DetectionResult:
    """Classifier predicts complaint_type from descriptor text; flag if the actual type is implausible."""
    r = _res("j_complaint_descriptor_mismatch")
    if not {"complaint_type", "descriptor"} <= set(df.columns) or m.desc_clf is None:
        return r
    sel = df.index[df["descriptor"].notna()]
    if len(sel) == 0:
        return r
    proba = m.desc_clf.predict_proba(m.desc_vec.transform(df.loc[sel, "descriptor"]))
    classes = {c: i for i, c in enumerate(m.desc_clf.classes_)}
    rows = []
    for pos, i in enumerate(sel):
        ci = classes.get(df.at[i, "complaint_type"])
        p = proba[pos, ci] if ci is not None else 0.0
        if p < p_min:
            rows.append(i)
    if rows:
        i = rows[0]
        pred = m.desc_clf.classes_[int(np.argmax(proba[list(sel).index(i)]))]
        r.add(Alert(r.problem_type, D, f"{len(rows)} descriptors unlikely (<{p_min:.0%}) for their complaint_type",
                    rows=rows, column="descriptor", observed=f"{df.at[i, 'complaint_type']} / {df.at[i, 'descriptor']}",
                    expected=f"descriptor typical of {pred}"))
    return r


def stat_resolution_status(df: pd.DataFrame, m: StatsModel, p_min: float = 0.05) -> DetectionResult:
    """Classifier predicts Closed vs not-Closed from resolution text; flag implausible statuses."""
    r = _res("k_resolution_contradicts_status")
    if not {"status", "resolution_description"} <= set(df.columns) or m.res_clf is None:
        return r
    sel = df.index[df["resolution_description"].notna()]
    if len(sel) == 0:
        return r
    p_closed = m.res_clf.predict_proba(m.res_vec.transform(df.loc[sel, "resolution_description"]))[:, 1]
    is_closed = (df.loc[sel, "status"] == "Closed").to_numpy()
    p_actual = np.where(is_closed, p_closed, 1 - p_closed)
    rows = [int(i) for i, p in zip(sel, p_actual) if p < p_min]
    if rows:
        i = rows[0]
        r.add(Alert(r.problem_type, D, f"{len(rows)} statuses have <{p_min:.0%} probability given the resolution text",
                    rows=rows, column="status", observed=str(df.at[i, "status"]),
                    expected=f"P(Closed)={p_closed[list(sel).index(i)]:.2f}"))
    return r


def stat_pii(df: pd.DataFrame, m: StatsModel, min_novel: int = 2) -> DetectionResult:
    """Free text in 311 is templated: tokens never seen in the reference vocabulary are suspicious."""
    r = _res("l_pii_in_free_text")
    rows: list[int] = []
    first = None
    for col in ("descriptor", "resolution_description"):
        if col not in df.columns:
            continue
        for i, t in df[col].items():
            if not isinstance(t, str):
                continue
            novel = [w for w in _TOKEN.findall(t) if w.lower() not in m.vocab]
            if len(novel) >= min_novel:
                rows.append(int(i))
                first = first or (col, novel)
    if rows:
        col, novel = first
        r.add(Alert(r.problem_type, D, f"{len(set(rows))} free-text values with >={min_novel} tokens unseen in reference",
                    rows=sorted(set(rows)), column=col, observed=" ".join(novel[:5]), expected="reference vocabulary"))
    return r


STATS = {
    "a_column_renamed_or_dropped": stat_columns,
    "b_column_type_change": stat_types,
    "c_date_format_switch": stat_date_format,
    "d_lat_lon_swapped": stat_lat_lon,
    "e_exact_duplicates": stat_exact_duplicates,
    "f_near_duplicates": stat_near_duplicates,
    "g_agency_null_spike": stat_null_spike,
    "h_closed_before_created": stat_closed_before_created,
    "i_zip_borough_mismatch": stat_zip_borough,
    "j_complaint_descriptor_mismatch": stat_complaint_descriptor,
    "k_resolution_contradicts_status": stat_resolution_status,
    "l_pii_in_free_text": stat_pii,
}
assert set(STATS) == set(PROBLEM_TYPES)


def run_stats(df: pd.DataFrame, m: StatsModel, types: list[str] | None = None) -> dict[str, DetectionResult]:
    return {pt: STATS[pt](df, m) for pt in (types or list(STATS))}
