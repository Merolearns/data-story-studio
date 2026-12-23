import pytest

import engine

CSV = (
    "date,region,units,revenue,note\n"
    "2026-01-01,North,10,200,first sale here\n"
    "2026-01-02,South,20,400,second sale here\n"
    "2026-01-03,North,30,,third sale here\n"
    "2026-01-04,East,40,800,fourth sale here\n"
)


def profile():
    _, _, prof = engine.profile_csv(CSV)
    return prof


def col(prof, name):
    return next(c for c in prof["columns"] if c["name"] == name)


def test_parse_basic():
    headers, rows = engine.parse_csv(CSV)
    assert headers == ["date", "region", "units", "revenue", "note"]
    assert len(rows) == 4 and rows[0]["region"] == "North"


def test_parse_bom_safe():
    headers, rows = engine.parse_csv("\ufeff" + CSV)
    assert headers[0] == "date" and len(rows) == 4


def test_parse_rejects_ragged():
    with pytest.raises(ValueError, match="Row 2"):
        engine.parse_csv("a,b\n1,2,3\n")


def test_parse_rejects_empty_and_header_only():
    with pytest.raises(ValueError):
        engine.parse_csv("   ")
    with pytest.raises(ValueError, match="no data rows"):
        engine.parse_csv("a,b\n")


def test_parse_rejects_duplicate_headers():
    with pytest.raises(ValueError, match="duplicate"):
        engine.parse_csv("a,a\n1,2\n")


def test_parse_row_limit():
    big = "a\n" + "\n".join(str(i) for i in range(engine.MAX_ROWS + 1))
    with pytest.raises(ValueError, match="Too many rows"):
        engine.parse_csv(big)


def test_type_inference():
    prof = profile()
    assert col(prof, "date")["type"] == "date"
    assert col(prof, "region")["type"] == "category"
    assert col(prof, "units")["type"] == "numeric"
    assert col(prof, "revenue")["type"] == "numeric"


def test_profile_numeric_stats():
    c = col(profile(), "units")
    assert c["count"] == 4 and c["distinct"] == 4
    assert c["min"] == 10 and c["max"] == 40
    assert c["mean"] == 25 and c["median"] == 25
    assert c["null_pct"] == 0.0


def test_profile_nulls_and_date_range():
    prof = profile()
    rev = col(prof, "revenue")
    assert rev["count"] == 3 and rev["null_pct"] == 25.0
    d = col(prof, "date")
    assert d["min"] == "2026-01-01" and d["max"] == "2026-01-04"


def test_profile_top_values():
    region = col(profile(), "region")
    assert region["top_values"][0] == {"value": "North", "count": 2}


def test_recommendations_cover_rules():
    recs = engine.recommend_charts(profile())
    kinds = {(r["chart_type"], r["x"], r["y"]) for r in recs}
    assert ("line", "date", "units") in kinds
    assert ("bar", "region", "units") in kinds
    assert ("scatter", "units", "revenue") in kinds
    assert ("histogram", "units", "") in kinds
    assert all(r["reason"] for r in recs)


def test_recommendation_category_only_counts():
    _, _, prof = engine.profile_csv("color\nred\nblue\nred\n")
    recs = engine.recommend_charts(prof)
    assert len(recs) == 1 and recs[0]["agg"] == "count"


def test_chart_data_bar_top8_sum():
    rows = [{"g": f"g{i}", "v": str(i)} for i in range(12)]
    data = engine.build_chart_data(
        rows, {"chart_type": "bar", "x": "g", "y": "v", "agg": "sum"})
    assert len(data["labels"]) == 8
    assert data["values"][0] == 11  # largest first


def test_chart_data_mean_and_count():
    rows = [{"g": "a", "v": "10"}, {"g": "a", "v": "20"}, {"g": "b", "v": "5"}]
    mean = engine.build_chart_data(
        rows, {"chart_type": "bar", "x": "g", "y": "v", "agg": "mean"})
    assert dict(zip(mean["labels"], mean["values"])) == {"a": 15.0, "b": 5.0}
    count = engine.build_chart_data(
        rows, {"chart_type": "bar", "x": "g", "y": "", "agg": "count"})
    assert dict(zip(count["labels"], count["values"])) == {"a": 2.0, "b": 1.0}


def test_chart_data_line_sorted_by_date():
    rows = [{"d": "2026-02-01", "v": "2"}, {"d": "2026-01-01", "v": "1"}]
    data = engine.build_chart_data(
        rows, {"chart_type": "line", "x": "d", "y": "v", "agg": "sum"})
    assert data["labels"] == ["2026-01-01", "2026-02-01"]
    assert data["values"] == [1.0, 2.0]


def test_chart_data_scatter_skips_blanks():
    rows = [{"a": "1", "b": "2"}, {"a": "", "b": "3"}, {"a": "4", "b": "5"}]
    data = engine.build_chart_data(
        rows, {"chart_type": "scatter", "x": "a", "y": "b", "agg": "sum"})
    assert data["points"] == [{"x": 1.0, "y": 2.0}, {"x": 4.0, "y": 5.0}]


def test_chart_data_histogram_bins():
    rows = [{"v": str(i)} for i in range(100)]
    data = engine.build_chart_data(
        rows, {"chart_type": "histogram", "x": "v", "y": "", "agg": "count"})
    assert len(data["bins"]) == 10
    assert sum(data["values"]) == 100


@pytest.mark.parametrize("ctype", ["bar", "line", "scatter", "histogram"])
def test_render_svg_all_types(ctype):
    _, rows = engine.parse_csv(CSV)
    spec = {"chart_type": ctype, "x": "region" if ctype == "bar" else "units",
            "y": "revenue", "agg": "sum", "title": "T"}
    if ctype == "histogram":
        spec = {"chart_type": ctype, "x": "units", "y": "", "agg": "count", "title": "T"}
    svg = engine.render_svg(engine.build_chart_data(rows, spec))
    assert svg.startswith("<svg") and svg.endswith("</svg>")


def test_render_svg_escapes_text():
    chart = {"chart_type": "bar", "title": "<script>alert(1)</script>",
             "x_label": "a<b", "y_label": "v", "labels": ["<b>x</b>"],
             "values": [3]}
    svg = engine.render_svg(chart)
    assert "<script>" not in svg and "&lt;script&gt;" in svg
    assert "<b>x</b>" not in svg
