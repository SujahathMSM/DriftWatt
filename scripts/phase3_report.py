"""Render shareable score tables and a TreeSHAP chart from completed run artifacts."""

import json
from pathlib import Path

ROOT = Path("data/processed/phase3")
DOCS = Path("docs")
LABELS = {
    "pytorch": "PyTorch",
    "xgboost": "XGBoost",
    "ridge": "Ridge",
    "weekly": "Weekly",
    "ndf": "NDF",
}


def table(group):
    text = [
        "| Forecast | Periods | MAE (MW) | RMSE (MW) | MAPE | Bias (MW) |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for key, label in LABELS.items():
        r = group.get(key)
        if r and r["n"]:
            text.append(
                f"| {label} | {r['n']:,} | {r['mae']:,.2f} | {r['rmse']:,.2f} "
                f"| {r['mape_pct']:.2f}% | {r['bias']:+,.2f} |"
            )
    return "\n".join(text)


def breakdown(data, kind):
    text = [
        "| London " + kind + " | Periods | " + " | ".join(LABELS.values()) + " |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for key in sorted(data):
        if key.startswith(kind + "/"):
            group = data[key]["matched"]
            row = key.split("/")[1]
            if kind == "hour":
                row += ":00"
            vals = [f"{group[model]['mae']:,.0f}" if group[model]["n"] else "—" for model in LABELS]
            text.append(f"| {row} | {group['ndf']['n']} | " + " | ".join(vals) + " |")
    return "\n".join(text)


def chart(importance):
    top = sorted(importance.items(), key=lambda pair: -pair[1])[:8]
    names = {
        "lag_7d_mw": "Demand 7 days earlier",
        "lag_2d_mw": "Demand 2 days earlier",
        "hour_cos": "Hour cosine",
        "hour_sin": "Hour sine",
        "year_cos": "Year cosine",
        "year_sin": "Year sine",
        "holiday_ew": "England &amp; Wales holiday",
        "holiday_scotland": "Scotland holiday",
        "sat": "Saturday",
        "sun": "Sunday",
        "mon": "Monday",
        "tue": "Tuesday",
        "wed": "Wednesday",
        "thu": "Thursday",
        "fri": "Friday",
        "bst": "British Summer Time",
    }
    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 860 468" role="img">',
        "<title>Eight largest mean absolute XGBoost SHAP values in megawatts</title>",
        '<rect width="860" height="468" fill="#f6f8fa" rx="14"/>',
        '<g font-family="Segoe UI,Arial,sans-serif" fill="#162d43">',
        '<text x="28" y="41" font-size="24" font-weight="700">What moved XGBoost forecasts?</text>',
        '<text x="28" y="68" font-size="15">Mean absolute TreeSHAP contribution in MW · '
        "September to November 2026</text>",
    ]
    for i, (name, value) in enumerate(top):
        y = 94 + 41 * i
        width = 490 * value / top[0][1]
        color = "#00756e" if name.startswith("lag_") else "#446897"
        svg.extend(
            [
                f'<text x="28" y="{y + 16}" font-size="16">{names.get(name, name)}</text>',
                f'<rect x="233" y="{y}" width="490" height="21" rx="3" fill="#e2e9ef"/>',
                f'<rect x="233" y="{y}" width="{width:.2f}" height="21" rx="3" fill="{color}"/>',
                f'<text x="830" y="{y + 16}" text-anchor="end" font-size="16" '
                f'font-weight="600">{value:,.1f}</text>',
            ]
        )
    svg.extend(
        [
            '<a href="https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-bmrs-data/">',
            '<text x="28" y="447" font-size="13">Contains BMRS data © Elexon Limited '
            "copyright and database right 2025–2026.</text></a></g></svg>",
        ]
    )
    (DOCS / "tree-shap.svg").write_text("\n".join(svg), encoding="utf8")


def main():
    text = [
        "# Phase 3 evaluation",
        "Scores use average national demand in MW. Positive bias means overprediction. "
        "Matched scores use only intervals with an eligible NDF publication. "
        "Seasonal and hourly breakdowns show matched MAE in MW, rounded to whole MW.",
    ]
    for stage, title in (("validation", "Rolling validation"), ("test", "Final test")):
        data = json.loads((ROOT / stage / "metrics.json").read_bytes())
        totals = data["overall"]
        n = totals["all"]["weekly"]["n"]
        m = totals["matched"]["ndf"]["n"]
        text.extend(
            [
                "## " + title,
                f"NDF covers {m:,} of {n:,} periods ({100 * m / n:.2f}%).",
                "### Matched intervals",
                table(totals["matched"]),
            ]
        )
        if n != m:
            text.extend(["### All intervals", table(totals["all"])])
        text.extend(
            [
                "### MAE by season",
                breakdown(data, "season"),
                "### MAE by month",
                breakdown(data, "month"),
                "### MAE by hour",
                breakdown(data, "hour"),
            ]
        )
    explanation = json.loads((ROOT / "test/shap.json").read_bytes())
    chart(explanation["mean_abs_shap_mw"])
    text.extend(
        [
            "## XGBoost contributions",
            "![Eight largest mean absolute SHAP values](tree-shap.svg)",
            "For each interval, the base value plus signed feature contributions recovers "
            "the XGBoost forecast. The largest absolute reconstruction difference was "
            f"{explanation['max_additivity_error_mw']:.4f} MW. These are model attributions, "
            "not causal effects. The chart describes XGBoost only.",
            "Contains BMRS data © Elexon Limited copyright and database right 2025–2026. "
            "[BMRS licence](https://www.elexon.co.uk/bsc/data/balancing-mechanism-reporting-agent/copyright-licence-bmrs-data/)",
        ]
    )
    (DOCS / "phase-3-results.md").write_text("\n\n".join(text) + "\n", encoding="utf8")


if __name__ == "__main__":
    main()
