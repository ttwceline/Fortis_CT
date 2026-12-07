"""
Generates before-vs-after benchmark comparison charts for report.pdf.
Reads evaluation/results/baseline_summary.csv and enhanced_summary.csv.
"""
import csv
import json
import os
from collections import defaultdict
import matplotlib.pyplot as plt
import numpy as np


def _load_full_row(csv_path: str) -> dict:
    with open(csv_path, "r", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        if r.get("rag_level") == "full":
            return r
    return rows[-1]


def _category_accuracy(details_path: str) -> dict:
    with open(details_path, "r", encoding="utf-8") as f:
        records = json.load(f)
    full_records = [r for r in records if r.get("rag_level") == "full"] or records
    grouped = defaultdict(list)
    for r in full_records:
        grouped[r["category"]].append(1.0 if r["passed"] else 0.0)
    return {cat: sum(vals) / len(vals) for cat, vals in grouped.items()}


def main():
    res_dir = os.path.join("evaluation", "results")
    base = _load_full_row(os.path.join(res_dir, "baseline_summary.csv"))
    enh = _load_full_row(os.path.join(res_dir, "enhanced_summary.csv"))

    # Chart 1: Overall Metrics Comparison (Accuracy, False-Refusal Rate, Citation Grounding)
    metrics = ["Overall Accuracy", "False-Refusal Rate\n(Lower is Better)", "Citation Grounding"]
    base_vals = [
        float(base["accuracy"]) * 100,
        float(base["false_refusal_rate"]) * 100,
        float(base["grounding_rate"]) * 100,
    ]
    enh_vals = [
        float(enh["accuracy"]) * 100,
        float(enh["false_refusal_rate"]) * 100,
        float(enh["grounding_rate"]) * 100,
    ]

    x = np.arange(len(metrics))
    width = 0.35

    fig, ax = plt.subplots(figsize=(8, 4.8), dpi=300)
    rects1 = ax.bar(x - width / 2, base_vals, width, label="Baseline (Full RAG)", color="#64748b")
    rects2 = ax.bar(x + width / 2, enh_vals, width, label="Enhanced (+KEV/ATT&CK & Entity Guardrail)", color="#0f766e")

    ax.set_ylabel("Percentage (%)")
    ax.set_title("Fortis Evaluation: Baseline vs. Enhanced Pipeline (RAG_LEVEL = full)")
    ax.set_xticks(x)
    ax.set_xticklabels(metrics)
    ax.set_ylim(0, 112)
    ax.grid(axis="y", linestyle="--", alpha=0.4)
    ax.legend(frameon=True)

    for rect in rects1:
        h = rect.get_height()
        ax.annotate(f"{h:.1f}%", xy=(rect.get_x() + rect.get_width() / 2, h),
                    xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=9)
    for rect in rects2:
        h = rect.get_height()
        ax.annotate(f"{h:.1f}%", xy=(rect.get_x() + rect.get_width() / 2, h),
                    xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=9, fontweight="bold")

    fig.tight_layout()
    chart1_path = os.path.join(res_dir, "overall_comparison.png")
    fig.savefig(chart1_path)
    plt.close(fig)

    # Chart 2: Category-Level Pass Rate Breakdown
    base_cats = _category_accuracy(os.path.join(res_dir, "baseline_details.json"))
    enh_cats = _category_accuracy(os.path.join(res_dir, "enhanced_details.json"))
    categories = ["framework_mapping", "cti_ioc_triage", "doc_config_review", "out_of_scope"]
    cat_labels = ["Framework\nMapping (GRC)", "CTI & IOC\nTriage", "Config / Code\nReview", "Out-of-Scope\nRefusal"]

    x2 = np.arange(len(categories))
    fig2, ax2 = plt.subplots(figsize=(8.5, 4.8), dpi=300)
    r1 = ax2.bar(x2 - width / 2, [base_cats.get(c, 0) * 100 for c in categories], width, label="Baseline", color="#94a3b8")
    r2 = ax2.bar(x2 + width / 2, [enh_cats.get(c, 0) * 100 for c in categories], width, label="Enhanced", color="#1d4ed8")

    ax2.set_ylabel("Pass Rate (%)")
    ax2.set_title("Pass Rate Breakdown by Cybersecurity Task Category")
    ax2.set_xticks(x2)
    ax2.set_xticklabels(cat_labels)
    ax2.set_ylim(0, 112)
    ax2.grid(axis="y", linestyle="--", alpha=0.4)
    ax2.legend(frameon=True)

    for rect in r1:
        h = rect.get_height()
        ax2.annotate(f"{h:.0f}%", xy=(rect.get_x() + rect.get_width() / 2, h),
                     xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=9)
    for rect in r2:
        h = rect.get_height()
        ax2.annotate(f"{h:.0f}%", xy=(rect.get_x() + rect.get_width() / 2, h),
                     xytext=(0, 3), textcoords="offset points", ha="center", va="bottom", fontsize=9, fontweight="bold")

    fig2.tight_layout()
    chart2_path = os.path.join(res_dir, "category_breakdown.png")
    fig2.savefig(chart2_path)
    plt.close(fig2)

    print(f"Generated charts:\n - {chart1_path}\n - {chart2_path}")


if __name__ == "__main__":
    main()