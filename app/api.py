"""
api.py — FastAPI REST API for Chart Regression QA Platform.

Endpoints:
    POST /api/compare          Trigger a comparison for an indicator
    GET  /api/report/{id}      Get a single comparison result
    GET  /api/reports          List recent comparison results
    GET  /api/indicators       List available indicators (from screenshots/)
"""

from __future__ import annotations

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from config import config
from logger import get_logger
from modules.indicator_detector import IndicatorDetector
from modules.image_compare import ImageComparator
from modules.report_generator import ReportGenerator
from database import RegressionDB

log = get_logger("api")

app = FastAPI(
    title="Chart Regression QA Platform",
    description="Financial chart screenshot regression testing API",
    version="1.0.0",
)

# Mount static dirs for serving images
for dirname in ("screenshots", "diffs", "reports"):
    dirpath = Path(dirname)
    if dirpath.exists():
        app.mount(f"/static/{dirname}", StaticFiles(directory=str(dirpath)), name=dirname)


# ── Request / Response models ─────────────────────────────────────────────────

class CompareRequest(BaseModel):
    indicator: Optional[str] = None  # None = all indicators
    stocks: Optional[list[str]] = None  # None = all stocks in the indicator


class CompareResultItem(BaseModel):
    stock_code: str
    indicator: str
    similarity: float
    diff_pixels: int
    status: str
    severity: str
    error: Optional[str] = None


class CompareResponse(BaseModel):
    indicator: str
    total: int
    results: list[CompareResultItem]
    reports: dict[str, str]  # format -> path


# ── Endpoints ─────────────────────────────────────────────────────────────────

@app.post("/api/compare", response_model=list[CompareResponse])
def run_compare(req: CompareRequest):
    """Trigger image comparison for one or all indicators."""
    detector = IndicatorDetector()
    comparator = ImageComparator()

    if req.indicator:
        scan_results = [detector.scan_indicator(req.indicator)]
    else:
        scan_results = detector.scan_all()

    if not scan_results:
        raise HTTPException(404, "No indicators found in screenshots directory")

    responses = []

    with RegressionDB() as db:
        for scan in scan_results:
            if not scan.pairs:
                continue

            pairs = scan.pairs
            if req.stocks:
                pairs = [p for p in pairs if p.stock_code in req.stocks]

            # Always output reports and diff images to reports/<indicator>/
            report_output_dir = Path(config.paths.reports_dir) / scan.indicator
            report_output_dir.mkdir(parents=True, exist_ok=True)
            
            diff_dir = report_output_dir
            reporter = ReportGenerator(output_dir=report_output_dir)

            compare_results = []

            for pair in pairs:
                result = comparator.compare(
                    local_path=pair.local_path,
                    prod_path=pair.prod_path,
                    stock_code=pair.stock_code,
                    indicator=scan.indicator,
                    diff_output_dir=diff_dir,
                )
                compare_results.append(result)

                severity = ReportGenerator.infer_severity(result)
                db.save_result(
                    indicator=scan.indicator,
                    stock_code=result.stock_code,
                    similarity=result.similarity,
                    status=result.status,
                    diff_pixels=result.diff_pixels,
                    total_pixels=result.total_pixels,
                    severity=severity,
                    error=result.error,
                )

            report_paths = reporter.generate(scan.indicator, compare_results)

            items = [
                CompareResultItem(
                    stock_code=r.stock_code,
                    indicator=r.indicator,
                    similarity=r.similarity,
                    diff_pixels=r.diff_pixels,
                    status=r.status,
                    severity=ReportGenerator.infer_severity(r),
                    error=r.error,
                )
                for r in compare_results
            ]

            responses.append(CompareResponse(
                indicator=scan.indicator,
                total=len(items),
                results=items,
                reports={k: str(v) for k, v in report_paths.items()},
            ))

    return responses


@app.get("/api/report/{report_id}")
def get_report(report_id: int):
    """Get a single comparison record by ID."""
    with RegressionDB() as db:
        record = db.get_report(report_id)
    if not record:
        raise HTTPException(404, f"Report #{report_id} not found")
    return record


@app.get("/api/reports")
def list_reports(
    indicator: Optional[str] = Query(None),
    limit: int = Query(100, ge=1, le=1000),
):
    """List recent comparison records."""
    with RegressionDB() as db:
        records = db.list_reports(indicator=indicator, limit=limit)
    return records


@app.get("/api/indicators")
def list_indicators():
    """List indicators found in the screenshots directory."""
    detector = IndicatorDetector()
    scan_results = detector.scan_all()
    return [
        {
            "indicator": s.indicator,
            "pairs": len(s.pairs),
            "orphans": len(s.orphans),
        }
        for s in scan_results
    ]


@app.get("/api/reports/html/{indicator}")
def serve_html_report(indicator: str):
    """Serve the HTML report for an indicator."""
    # Reject path traversal attempts
    if ".." in indicator or "/" in indicator or "\\" in indicator:
        raise HTTPException(400, "Invalid indicator name")

    # 1. Try the new standard path reports/<indicator>/report.html
    path = Path(config.paths.reports_dir) / indicator / "report.html"
    if not path.exists():
        # 2. Try the self-contained screenshots path
        path = Path(config.paths.screenshots_dir) / indicator / "report.html"
    if not path.exists():
        # 3. Fallback to standard flat file path
        path = Path(config.paths.reports_dir) / f"{indicator}.html"
        
    if not path.exists():
        raise HTTPException(404, f"HTML report for '{indicator}' not found")
    return HTMLResponse(path.read_text(encoding="utf-8"))
