"""
detector.py — Auto-scan screenshot directories to discover indicators and stock pairs.

Expected layout:
    screenshots/
    +-- MonthlyRevenueVSStockPrice/
    |   +-- 2330__local.png
    |   +-- 2330__prod.png
    +-- ReutersSmartEstimate_EPS/
        +-- AAPL__local.png
        +-- AAPL__prod.png

Naming convention:  {stock_code}__{env}.png   where env in {local, prod}
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from config import config
from logger import get_logger

log = get_logger("indicator_detector")

_PAIR_PATTERN = re.compile(r"^(.+?)_+(local|prod|pro)\.png$", re.IGNORECASE)


@dataclass
class StockPair:
    """One matched pair of local + prod screenshots for a single stock."""
    stock_code: str
    local_path: Path
    prod_path: Path


@dataclass
class IndicatorScanResult:
    """All discovered stock pairs for a single indicator."""
    indicator: str
    pairs: list[StockPair] = field(default_factory=list)
    orphans: list[Path] = field(default_factory=list)


class IndicatorDetector:
    """Scan the screenshots directory and discover all indicator / stock pairs."""

    def __init__(self, screenshots_dir: str | Path | None = None):
        self.screenshots_dir = Path(screenshots_dir or config.paths.screenshots_dir)

    def scan_all(self) -> list[IndicatorScanResult]:
        """Scan all indicator subdirectories."""
        if not self.screenshots_dir.exists():
            log.warning("Screenshots directory does not exist: %s", self.screenshots_dir)
            return []

        results = []
        for child in sorted(self.screenshots_dir.iterdir()):
            if child.is_dir() and not child.name.startswith("."):
                result = self.scan_indicator(child.name)
                if result.pairs or result.orphans:
                    results.append(result)

        log.info("Scanned %d indicators, found %d total pairs",
                 len(results), sum(len(r.pairs) for r in results))
        return results

    def load_targets(self, indicator: str) -> list[str] | None:
        """Load target stocks from targets.json in the indicator directory if it exists."""
        json_path = self.screenshots_dir / indicator / "targets.json"
        if json_path.exists():
            try:
                import json
                data = json.loads(json_path.read_text(encoding="utf-8"))
                return data.get("stocks")
            except Exception as e:
                log.error("Failed to load targets.json for %s: %s", indicator, e)
        return None

    def scan_indicator(self, indicator: str) -> IndicatorScanResult:
        """Scan a single indicator subdirectory for stock pairs."""
        indicator_dir = self.screenshots_dir / indicator
        result = IndicatorScanResult(indicator=indicator)

        if not indicator_dir.exists() or not indicator_dir.is_dir():
            log.warning("Indicator directory not found: %s", indicator_dir)
            return result

        # Load targets list from JSON if available
        targets = self.load_targets(indicator)

        stock_files: dict[str, dict[str, Path]] = {}

        for png_file in sorted(indicator_dir.glob("*.png")):
            m = _PAIR_PATTERN.match(png_file.name)
            if not m:
                continue

            stock_code = m.group(1)
            env = m.group(2).lower()
            if env == "pro":
                env = "prod"

            # If targets are specified, only include stocks that are in the targets list
            if targets is not None and stock_code not in targets:
                continue

            if stock_code not in stock_files:
                stock_files[stock_code] = {}
            stock_files[stock_code][env] = png_file

        for stock_code in sorted(stock_files.keys()):
            files = stock_files[stock_code]
            if "local" in files and "prod" in files:
                result.pairs.append(StockPair(
                    stock_code=stock_code,
                    local_path=files["local"],
                    prod_path=files["prod"],
                ))
            else:
                for p in files.values():
                    result.orphans.append(p)

        log.info("Indicator '%s': %d pairs, %d orphans",
                 indicator, len(result.pairs), len(result.orphans))
        return result

