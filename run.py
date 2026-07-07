"""
run.py — CLI entry point for Chart Regression QA Platform.

Usage:
    python run.py --indicator MonthlyRevenueVSStockPrice
    python run.py --indicator ReutersSmartEstimate_EPS --stocks 2330,2317
    python run.py --all
    python run.py --serve   (start FastAPI server)
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from config import config
from logger import get_logger
from modules.indicator_detector import IndicatorDetector
from modules.image_compare import ImageComparator
from modules.report_generator import ReportGenerator
from database import RegressionDB

log = get_logger("run")


def run_comparison(
    indicator: str,
    stock_filter: list[str] | None = None,
) -> int:
    """
    Run comparison for a single indicator.
    Returns count of regressions found.
    """
    detector = IndicatorDetector()
    comparator = ImageComparator()

    # Optional per-indicator mask regions (e.g. a date axis whose range differs
    # between environments) — read from screenshots/<indicator>/targets.json.
    mask_regions = None
    targets_json = Path(config.paths.screenshots_dir) / indicator / "targets.json"
    if targets_json.exists():
        try:
            import json
            mask_regions = json.loads(targets_json.read_text(encoding="utf-8")).get("mask_regions")
            if mask_regions:
                log.info("Loaded %d mask region(s) for '%s' from targets.json", len(mask_regions), indicator)
        except Exception as e:
            log.warning("Could not read mask_regions from %s: %s", targets_json, e)

    # Always output reports and diff images to reports/<indicator>/
    report_output_dir = Path(config.paths.reports_dir) / indicator
    report_output_dir.mkdir(parents=True, exist_ok=True)
    
    diff_dir = report_output_dir
    reporter = ReportGenerator(output_dir=report_output_dir)

    scan = detector.scan_indicator(indicator)

    if not scan.pairs:
        log.warning("No screenshot pairs found for indicator '%s'", indicator)
        log.info("Expected layout: screenshots/%s/{stock}__local.png + {stock}__prod.png", indicator)
        return 0

    pairs = scan.pairs
    if stock_filter:
        pairs = [p for p in pairs if p.stock_code in stock_filter]
        log.info("Filtered to %d stocks: %s", len(pairs), [p.stock_code for p in pairs])

    if not pairs:
        log.warning("No matching stock pairs after filter")
        return 0

    log.info("=" * 60)
    log.info("Indicator: %s", indicator)
    log.info("Stocks: %d pairs", len(pairs))
    log.info("=" * 60)

    results = []
    regressions = 0

    with RegressionDB() as db:
        for i, pair in enumerate(pairs, 1):
            log.info("[%d/%d] Comparing %s ...", i, len(pairs), pair.stock_code)

            result = comparator.compare(
                local_path=pair.local_path,
                prod_path=pair.prod_path,
                stock_code=pair.stock_code,
                indicator=indicator,
                diff_output_dir=diff_dir,
                mask_regions=mask_regions,
            )
            results.append(result)

            severity = ReportGenerator.infer_severity(result)

            # Save to DB
            db.save_result(
                indicator=indicator,
                stock_code=result.stock_code,
                similarity=result.similarity,
                status=result.status,
                diff_pixels=result.diff_pixels,
                total_pixels=result.total_pixels,
                severity=severity,
                error=result.error,
            )

            if result.status == "REGRESSION":
                regressions += 1

    # Generate reports
    report_paths = reporter.generate(indicator, results)

    # Print summary
    log.info("")
    log.info("=" * 60)
    log.info("SUMMARY: %s", indicator)
    log.info("=" * 60)

    parity = sum(1 for r in results if r.status == "PARITY")
    minor = sum(1 for r in results if r.status == "MINOR")
    reg = sum(1 for r in results if r.status == "REGRESSION")
    errors = sum(1 for r in results if r.status not in ("PARITY", "MINOR", "REGRESSION"))
    valid = [r for r in results if r.status in ("PARITY", "MINOR", "REGRESSION")]
    avg = (sum(r.similarity for r in valid) / len(valid)) if valid else 0

    log.info("  PARITY:     %d", parity)
    log.info("  MINOR:      %d", minor)
    log.info("  REGRESSION: %d", reg)
    log.info("  ERRORS:     %d", errors)
    log.info("  Avg Sim:    %.2f%%", avg)
    log.info("")
    log.info("Reports:")
    for fmt, path in report_paths.items():
        log.info("  %s: %s", fmt.upper(), path)
    log.info("=" * 60)

    return regressions


def main():
    parser = argparse.ArgumentParser(
        description="Financial Chart Regression QA Platform",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python run.py --indicator MonthlyRevenueVSStockPrice
  python run.py --indicator ReutersSmartEstimate_EPS --stocks 2330,2317
  python run.py --indicator MonthlyRevenueVSStockPrice --capture
  python run.py --all
  python run.py --serve
        """,
    )
    parser.add_argument("--indicator", "-i", help="Indicator name to compare")
    parser.add_argument("--stocks", "-s", help="Comma-separated stock codes to filter")
    parser.add_argument("--capture", "-c", action="store_true", help="Capture screenshots before comparison")
    parser.add_argument("--all", "-a", action="store_true", help="Compare all indicators")
    parser.add_argument("--serve", action="store_true", help="Start FastAPI server")
    parser.add_argument("--port", type=int, default=8000, help="Server port (default: 8000)")
    parser.add_argument("--local-only", action="store_true", help="Only capture local screenshots")
    parser.add_argument("--prod-only", action="store_true", help="Only capture production screenshots")
    parser.add_argument("--env", choices=["local", "prod", "both"], default="both", help="Environment to capture: local, prod, or both (default: both)")
    parser.add_argument("--cdp", action="store_true", help="Connect to an already running Chrome via CDP on port 9222")

    args = parser.parse_args()

    if args.serve:
        import uvicorn
        log.info("Starting FastAPI server on port %d ...", args.port)
        uvicorn.run("app.api:app", host="0.0.0.0", port=args.port, reload=True)
        return

    # Check capture flow
    if args.capture:
        if not args.indicator:
            log.error("Please specify --indicator when using --capture")
            sys.exit(1)
            
        detector = IndicatorDetector()
        stocks = []
        
        # Load targets from JSON first
        targets = detector.load_targets(args.indicator)
        if targets:
            stocks = targets
            
        # Override with command line filter if provided
        if args.stocks:
            stocks = [s.strip() for s in args.stocks.split(",") if s.strip()]
            
        if not stocks:
            log.error("No stocks to capture. Please specify --stocks or create targets.json in screenshots/%s/", args.indicator)
            sys.exit(1)
            
        # Execute capture
        from modules.screenshot_capture import ScreenshotCapture
        capturer = ScreenshotCapture()
        
        # Read wait settings from targets.json if available
        wait_selector = ".card"
        wait_delay_ms = 3000
        
        targets_json_path = Path(config.paths.screenshots_dir) / args.indicator / "targets.json"
        if targets_json_path.exists():
            try:
                import json
                data = json.loads(targets_json_path.read_text(encoding="utf-8"))
                wait_selector = data.get("wait_selector", wait_selector)
                wait_delay_ms = data.get("wait_delay_ms", wait_delay_ms)
            except Exception:
                pass
                
        output_dir = Path(config.paths.screenshots_dir) / args.indicator
        log.info("Starting screenshot capture process ...")
        
        # Determine capture environment
        capture_env = args.env
        if args.local_only:
            capture_env = "local"
        elif args.prod_only:
            capture_env = "prod"
            
        success = capturer.capture(
            indicator=args.indicator,
            stocks=stocks,
            output_dir=output_dir,
            wait_selector=wait_selector,
            wait_delay_ms=wait_delay_ms,
            capture_env=capture_env,
            use_cdp=args.cdp,
        )
        if not success:
            log.error("Screenshot capture failed.")
            sys.exit(1)
        if capture_env != "both":
            log.info("%s-only screenshot capture finished. Skipping comparison.", capture_env.capitalize())
            log.info("Please make sure you capture screenshots for the other environment (or add them manually) to the output directory: %s", output_dir)
            log.info("Then run: python run.py --indicator %s to run comparison and generate the report.", args.indicator)
            sys.exit(0)

    stock_filter = None
    if args.stocks:
        stock_filter = [s.strip() for s in args.stocks.split(",") if s.strip()]

    if args.all:
        detector = IndicatorDetector()
        scans = detector.scan_all()
        if not scans:
            log.error("No indicators found in '%s'", config.paths.screenshots_dir)
            sys.exit(1)

        total_regressions = 0
        for scan in scans:
            total_regressions += run_comparison(scan.indicator, stock_filter)

        log.info("")
        log.info("ALL DONE — %d indicator(s), %d total regressions",
                 len(scans), total_regressions)
        sys.exit(1 if total_regressions > 0 else 0)

    elif args.indicator:
        regressions = run_comparison(args.indicator, stock_filter)
        sys.exit(1 if regressions > 0 else 0)

    else:
        parser.print_help()
        sys.exit(0)


if __name__ == "__main__":
    main()
