"""
generator.py — Generate Markdown, HTML, and JSON regression reports.
"""

from __future__ import annotations

import html as html_mod
import json
from datetime import datetime
from pathlib import Path
from typing import Optional

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from config import config
from logger import get_logger
from modules.image_compare.comparator import CompareResult

log = get_logger("report_generator")

# Status icons
_ICONS = {
    "PARITY": "[PASS]",
    "MINOR": "[MINOR]",
    "REGRESSION": "[FAIL]",
    "ERROR": "[ERROR]",
    "MISSING_LOCAL": "[MISS-L]",
    "MISSING_PROD": "[MISS-P]",
    "MISSING_BOTH": "[MISS]",
}


class ReportGenerator:
    """Generate MD / HTML / JSON reports from comparison results."""

    def __init__(self, output_dir: str | Path | None = None):
        self.output_dir = Path(output_dir or config.paths.reports_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def _is_self_contained(self, indicator: str) -> bool:
        return (self.output_dir.resolve() == (Path(config.paths.screenshots_dir) / indicator).resolve())

    def _get_report_path(self, indicator: str, ext: str) -> Path:
        if self.output_dir.name == indicator:
            return self.output_dir / f"report.{ext}"
        filename = f"report.{ext}" if self._is_self_contained(indicator) else f"{indicator}.{ext}"
        return self.output_dir / filename

    def generate(
        self,
        indicator: str,
        results: list[CompareResult],
    ) -> dict[str, Path]:
        """Generate all report formats. Returns {format: path}."""
        paths = {}
        paths["json"] = self._write_json(indicator, results)
        paths["md"] = self._write_markdown(indicator, results)
        paths["html"] = self._write_html(indicator, results)
        log.info("Reports generated for '%s': %s",
                 indicator, {k: str(v) for k, v in paths.items()})
        return paths

    # ── JSON ──────────────────────────────────────────────────────────────

    def _write_json(self, indicator: str, results: list[CompareResult]) -> Path:
        data = []
        for r in results:
            entry = {
                "stock_code": r.stock_code,
                "indicator": r.indicator,
                "similarity": r.similarity,
                "diff_pixels": r.diff_pixels,
                "total_pixels": r.total_pixels,
                "status": r.status,
                "error": r.error,
            }
            data.append(entry)

        path = self._get_report_path(indicator, "json")
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        return path

    # ── Markdown ──────────────────────────────────────────────────────────

    def _write_markdown(self, indicator: str, results: list[CompareResult]) -> Path:
        today = datetime.now().strftime("%Y-%m-%d %H:%M")
        valid = [r for r in results if r.status in ("PARITY", "MINOR", "REGRESSION")]
        avg_sim = (sum(r.similarity for r in valid) / len(valid)) if valid else 0

        lines = [
            f"# Chart Regression Report: {indicator}\n",
            f"- **Date**: {today}",
            f"- **Indicator**: `{indicator}`",
            f"- **Total Stocks**: {len(results)}",
            f"- **Average Similarity**: {avg_sim:.2f}%",
            "",
            "---",
            "",
            "## Comparison Results\n",
            "| Stock | Similarity | Diff Pixels | Status |",
            "|-------|-----------|-------------|--------|",
        ]

        for r in results:
            icon = _ICONS.get(r.status, "")
            sim_str = f"{r.similarity}%" if r.status not in ("ERROR", "MISSING_LOCAL", "MISSING_PROD", "MISSING_BOTH") else "N/A"
            lines.append(f"| {r.stock_code} | {sim_str} | {r.diff_pixels:,} | {icon} {r.status} |")

        # Statistics
        parity = sum(1 for r in results if r.status == "PARITY")
        minor = sum(1 for r in results if r.status == "MINOR")
        regression = sum(1 for r in results if r.status == "REGRESSION")
        errors = sum(1 for r in results if r.status in ("ERROR", "MISSING_LOCAL", "MISSING_PROD", "MISSING_BOTH"))

        lines.extend([
            "",
            "---",
            "",
            "## Statistics\n",
            "| Category | Count |",
            "|----------|-------|",
            f"| PARITY (>= {config.similarity.parity}%) | {parity} |",
            f"| MINOR ({config.similarity.minor}% ~ {config.similarity.parity}%) | {minor} |",
            f"| REGRESSION (< {config.similarity.minor}%) | {regression} |",
            f"| ERRORS / MISSING | {errors} |",
            f"| **Total** | **{len(results)}** |",
        ])

        # Detailed findings for non-PARITY results
        non_parity = [r for r in results if r.status not in ("PARITY",)]
        if non_parity:
            lines.extend(["", "---", "", "## Detailed Findings\n"])
            for r in non_parity:
                severity = self.infer_severity(r)
                lines.extend([
                    f"### Stock: {r.stock_code}\n",
                    f"- **Status**: {r.status}",
                    f"- **Severity**: {severity}",
                    f"- **Similarity**: {r.similarity}%",
                    f"- **Diff Pixels**: {r.diff_pixels:,}",
                ])
                if r.error:
                    lines.append(f"- **Error**: {r.error}")
                lines.append("")

        path = self._get_report_path(indicator, "md")
        path.write_text("\n".join(lines), encoding="utf-8")
        return path

    # ── HTML ──────────────────────────────────────────────────────────────

    def _write_html(self, indicator: str, results: list[CompareResult]) -> Path:
        today = datetime.now().strftime("%Y-%m-%d %H:%M")
        valid = [r for r in results if r.status in ("PARITY", "MINOR", "REGRESSION")]
        avg_sim = (sum(r.similarity for r in valid) / len(valid)) if valid else 0

        parity = sum(1 for r in results if r.status == "PARITY")
        minor = sum(1 for r in results if r.status == "MINOR")
        regression = sum(1 for r in results if r.status == "REGRESSION")

        # Build table rows
        esc = html_mod.escape
        rows_html = ""
        for r in results:
            status_class = r.status.lower()
            sim_str = f"{r.similarity}%" if r.status in ("PARITY", "MINOR", "REGRESSION") else "N/A"
            rows_html += f"""
            <tr class="status-{status_class}">
                <td>{esc(r.stock_code)}</td>
                <td>{sim_str}</td>
                <td>{r.diff_pixels:,}</td>
                <td><span class="badge badge-{status_class}">{r.status}</span></td>
            </tr>"""

        # Build detail cards for non-PARITY
        details_html = ""
        for r in results:
            if r.status == "PARITY":
                continue
            severity = self.infer_severity(r)
            sev_class = severity.lower().replace(" ", "")

            # Image paths — use relative paths if self-contained or under reports/<indicator>/ (works for direct file open & FastAPI)
            if self._is_self_contained(indicator):
                # Dynamically find actual filenames (support single/double underscore and pro/prod suffix)
                local_rel = self._find_actual_file(self.output_dir, r.stock_code, "local") or f"{r.stock_code}__local.png"
                prod_rel = self._find_actual_file(self.output_dir, r.stock_code, "prod") or f"{r.stock_code}__prod.png"
                diff_rel = f"{r.stock_code}__diff.png"
            elif self.output_dir.name == indicator:
                # Outputting to reports/<indicator>/
                local_f = self._find_actual_file(Path(config.paths.screenshots_dir) / indicator, r.stock_code, "local") or f"{r.stock_code}__local.png"
                prod_f = self._find_actual_file(Path(config.paths.screenshots_dir) / indicator, r.stock_code, "prod") or f"{r.stock_code}__prod.png"
                local_rel = f"../../screenshots/{indicator}/{local_f}"
                prod_rel = f"../../screenshots/{indicator}/{prod_f}"
                diff_rel = f"./{r.stock_code}__diff.png"
            else:
                local_rel = self._find_actual_file(Path(config.paths.screenshots_dir) / indicator, r.stock_code, "local")
                prod_rel = self._find_actual_file(Path(config.paths.screenshots_dir) / indicator, r.stock_code, "prod")
                if local_rel:
                    local_rel = f"/static/screenshots/{indicator}/{local_rel}"
                else:
                    local_rel = f"/static/screenshots/{indicator}/{r.stock_code}__local.png"
                if prod_rel:
                    prod_rel = f"/static/screenshots/{indicator}/{prod_rel}"
                else:
                    prod_rel = f"/static/screenshots/{indicator}/{r.stock_code}__prod.png"
                diff_rel = f"/static/diffs/{indicator}/{r.stock_code}__diff.png"

            details_html += f"""
            <div class="detail-card severity-{sev_class}">
                <h3>{esc(r.stock_code)} <span class="badge badge-{r.status.lower()}">{r.status}</span>
                    <span class="severity-tag">{severity}</span></h3>
                <div class="metrics">
                    <span>Similarity: <strong>{r.similarity}%</strong></span>
                    <span>Diff Pixels: <strong>{r.diff_pixels:,}</strong></span>
                </div>
                <div class="image-grid">
                    <div class="img-box">
                        <h4>Local</h4>
                        <img src="{local_rel}" alt="Local" onerror="this.style.display='none'">
                    </div>
                    <div class="img-box">
                        <h4>Production</h4>
                        <img src="{prod_rel}" alt="Prod" onerror="this.style.display='none'">
                    </div>
                    <div class="img-box">
                        <h4>Diff Heatmap</h4>
                        <img src="{diff_rel}" alt="Diff" onerror="this.style.display='none'">
                    </div>
                </div>
                {"<p class='error-msg'>Error: " + esc(r.error) + "</p>" if r.error else ""}
            </div>"""


        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Chart Regression Report: {esc(indicator)}</title>
<style>
:root {{
    --bg: #0f1117; --surface: #1a1d27; --surface2: #242834;
    --text: #e4e6eb; --text2: #8b8fa3;
    --green: #22c55e; --yellow: #eab308; --red: #ef4444; --blue: #3b82f6;
    --border: #2d3140;
}}
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ font-family: 'Inter', 'Segoe UI', sans-serif; background: var(--bg); color: var(--text); padding: 24px; }}
.container {{ max-width: 1400px; margin: 0 auto; }}
h1 {{ font-size: 1.8rem; margin-bottom: 8px; }}
.subtitle {{ color: var(--text2); margin-bottom: 24px; }}
.stats-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 16px; margin-bottom: 32px; }}
.stat-card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 20px; text-align: center; }}
.stat-card .value {{ font-size: 2rem; font-weight: 700; }}
.stat-card .label {{ color: var(--text2); font-size: 0.85rem; margin-top: 4px; }}
.stat-card.pass .value {{ color: var(--green); }}
.stat-card.minor .value {{ color: var(--yellow); }}
.stat-card.fail .value {{ color: var(--red); }}

table {{ width: 100%; border-collapse: collapse; background: var(--surface); border-radius: 12px; overflow: hidden; margin-bottom: 32px; }}
th {{ background: var(--surface2); color: var(--text2); padding: 12px 16px; text-align: left; font-size: 0.85rem; text-transform: uppercase; letter-spacing: 0.5px; }}
td {{ padding: 12px 16px; border-top: 1px solid var(--border); }}
tr:hover {{ background: var(--surface2); }}

.badge {{ padding: 4px 10px; border-radius: 6px; font-size: 0.75rem; font-weight: 600; text-transform: uppercase; }}
.badge-parity {{ background: rgba(34,197,94,0.15); color: var(--green); }}
.badge-minor {{ background: rgba(234,179,8,0.15); color: var(--yellow); }}
.badge-regression {{ background: rgba(239,68,68,0.15); color: var(--red); }}
.badge-error, .badge-missing_local, .badge-missing_prod, .badge-missing_both {{
    background: rgba(239,68,68,0.1); color: #f87171;
}}

.detail-card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 24px; margin-bottom: 20px; }}
.detail-card h3 {{ margin-bottom: 12px; display: flex; align-items: center; gap: 10px; }}
.severity-tag {{ font-size: 0.7rem; padding: 3px 8px; border-radius: 4px; background: rgba(239,68,68,0.2); color: #f87171; }}
.metrics {{ display: flex; gap: 24px; margin-bottom: 16px; color: var(--text2); }}
.metrics strong {{ color: var(--text); }}
.image-grid {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }}
.img-box {{ background: var(--surface2); border-radius: 8px; padding: 8px; text-align: center; }}
.img-box h4 {{ font-size: 0.8rem; color: var(--text2); margin-bottom: 8px; }}
.img-box img {{ max-width: 100%; border-radius: 4px; }}
.error-msg {{ color: var(--red); margin-top: 12px; font-size: 0.85rem; }}
</style>
</head>
<body>
<div class="container">
    <h1>Chart Regression Report</h1>
    <p class="subtitle">Indicator: <strong>{esc(indicator)}</strong> | Date: {today} | Stocks: {len(results)}</p>

    <div class="stats-grid">
        <div class="stat-card pass"><div class="value">{parity}</div><div class="label">PARITY</div></div>
        <div class="stat-card minor"><div class="value">{minor}</div><div class="label">MINOR</div></div>
        <div class="stat-card fail"><div class="value">{regression}</div><div class="label">REGRESSION</div></div>
        <div class="stat-card"><div class="value">{avg_sim:.1f}%</div><div class="label">Avg Similarity</div></div>
    </div>

    <h2 style="margin-bottom:12px">Comparison Results</h2>
    <table>
        <thead><tr><th>Stock</th><th>Similarity</th><th>Diff Pixels</th><th>Status</th></tr></thead>
        <tbody>{rows_html}
        </tbody>
    </table>

    {"<h2 style='margin-bottom:12px'>Detailed Findings</h2>" + details_html if details_html else ""}
</div>
</body>
</html>"""

        path = self._get_report_path(indicator, "html")
        path.write_text(html, encoding="utf-8")
        return path

    # ── Helpers ────────────────────────────────────────────────────────────

    @staticmethod
    def _find_actual_file(directory: Path, stock_code: str, env: str) -> str | None:
        """Find the actual filename for a stock/env combo, supporting naming variations.
        
        Checks for: {stock}__local.png, {stock}_local.png, {stock}__prod.png,
                     {stock}_prod.png, {stock}__pro.png, {stock}_pro.png
        Returns just the filename (not full path), or None if not found.
        """
        # For 'prod' env, also check 'pro' suffix
        suffixes = [env]
        if env == "prod":
            suffixes.append("pro")
        
        for suffix in suffixes:
            for sep in ["__", "_"]:
                candidate = directory / f"{stock_code}{sep}{suffix}.png"
                if candidate.exists():
                    return candidate.name
        return None

    @staticmethod
    def infer_severity(r: CompareResult) -> str:
        """Infer severity from similarity score (rule-based, no AI)."""
        if r.status in ("ERROR", "MISSING_BOTH"):
            return "P1"
        if r.status in ("MISSING_LOCAL", "MISSING_PROD"):
            return "P1"
        if r.similarity < 80:
            return "P1"
        if r.similarity < 95:
            return "P2"
        if r.similarity < 99:
            return "P3"
        return "P4"
