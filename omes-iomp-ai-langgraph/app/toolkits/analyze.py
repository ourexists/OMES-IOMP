"""Pandas summaries. The caller passes rows it already fetched."""

import pandas as pd


def analyze_data(rows: list[dict], group_by: str | None = None, limit: int | None = 24) -> dict:
    # shortcut: the tool keeps 24 groups so a 500-row select stays short; the alarm page passes 50.
    frame = pd.DataFrame(rows)
    if frame.empty:
        return {"rows": 0, "columns": [], "groups": []}
    summary = {"rows": int(len(frame)), "columns": [str(name) for name in frame.columns], "groups": []}
    if group_by and group_by in frame.columns:
        counts = frame.groupby(group_by, dropna=False).size().sort_values(ascending=False)
        if limit is not None:
            counts = counts.head(limit)
        summary["groups"] = [{"name": str(name), "count": int(count)} for name, count in counts.items()]
    return summary


def detect_anomaly(values: list[float]) -> list[int]:
    series = pd.Series(list(values), dtype="float64")
    if len(series) < 4 or series.isna().all():
        return []
    q1 = float(series.quantile(0.25))
    q3 = float(series.quantile(0.75))
    span = q3 - q1
    if span == 0:
        return []
    low, high = q1 - 1.5 * span, q3 + 1.5 * span
    return [int(index) for index in series.index[(series < low) | (series > high)]]
