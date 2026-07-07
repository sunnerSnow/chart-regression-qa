"""
comparator.py — Pixel-level image comparison engine.

Uses OpenCV + Pillow to:
  1. Load local + prod screenshots
  2. Pad to matching dimensions
  3. Compute per-pixel diff
  4. Generate a difference heatmap image
  5. Return similarity %, diff pixel count, and diff image buffer
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import cv2
import numpy as np

import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from config import config
from logger import get_logger

log = get_logger("image_compare")


@dataclass
class CompareResult:
    """Result of comparing two screenshots."""
    stock_code: str
    indicator: str
    similarity: float           # 0-100 %
    diff_pixels: int            # number of different pixels
    total_pixels: int           # total pixels in the comparison area
    status: str                 # PARITY | MINOR | REGRESSION
    diff_image_path: Optional[Path] = None
    local_path: Optional[Path] = None
    prod_path: Optional[Path] = None
    error: Optional[str] = None


class ImageComparator:
    """Compare local vs prod screenshots using OpenCV."""

    def __init__(self):
        self.cfg = config.similarity

    def compare(
        self,
        local_path: Path,
        prod_path: Path,
        stock_code: str,
        indicator: str,
        diff_output_dir: Path | None = None,
        mask_regions: list[dict] | None = None,
    ) -> CompareResult:
        """
        Compare two images and produce a diff heatmap.
        The diff heatmap is saved to diff_output_dir/{stock_code}__diff.png.

        mask_regions: optional list of rectangles to blank out on BOTH images
        before diffing, so a known-different area (e.g. a date axis whose range
        differs between the two environments) does not pollute the result.
        Each region is a dict with keys x, y, w, h given as fractions of the
        image size (0.0-1.0), e.g. {"x": 0.0, "y": 0.9, "w": 1.0, "h": 0.1}
        masks the bottom 10% (a typical X-axis band). Pixel values (>1) are
        also accepted and used as-is.
        """
        result = CompareResult(
            stock_code=stock_code,
            indicator=indicator,
            similarity=0.0,
            diff_pixels=0,
            total_pixels=0,
            status="ERROR",
            local_path=local_path,
            prod_path=prod_path,
        )

        try:
            # Load images
            img_local = cv2.imread(str(local_path), cv2.IMREAD_COLOR)
            img_prod = cv2.imread(str(prod_path), cv2.IMREAD_COLOR)

            if img_local is None:
                result.error = f"Cannot read local image: {local_path}"
                log.error(result.error)
                return result
            if img_prod is None:
                result.error = f"Cannot read prod image: {prod_path}"
                log.error(result.error)
                return result

            # Pad to same dimensions
            h1, w1 = img_local.shape[:2]
            h2, w2 = img_prod.shape[:2]
            max_h, max_w = max(h1, h2), max(w1, w2)

            if (h1, w1) != (max_h, max_w):
                padded = np.zeros((max_h, max_w, 3), dtype=np.uint8)
                padded[:h1, :w1] = img_local
                img_local = padded

            if (h2, w2) != (max_h, max_w):
                padded = np.zeros((max_h, max_w, 3), dtype=np.uint8)
                padded[:h2, :w2] = img_prod
                img_prod = padded

            # Blank out known-different regions (e.g. mismatched date axes) on
            # both images so they contribute zero diff.
            if mask_regions:
                for reg in mask_regions:
                    try:
                        rx, ry, rw, rh = reg["x"], reg["y"], reg["w"], reg["h"]
                        # Fractions (<=1) are scaled to pixels; larger values are pixels.
                        x0 = int(rx * max_w) if rx <= 1 else int(rx)
                        y0 = int(ry * max_h) if ry <= 1 else int(ry)
                        x1 = x0 + (int(rw * max_w) if rw <= 1 else int(rw))
                        y1 = y0 + (int(rh * max_h) if rh <= 1 else int(rh))
                        x0, y0 = max(0, x0), max(0, y0)
                        x1, y1 = min(max_w, x1), min(max_h, y1)
                        if x1 > x0 and y1 > y0:
                            img_local[y0:y1, x0:x1] = 0
                            img_prod[y0:y1, x0:x1] = 0
                            log.info("Masked region for %s/%s: x[%d:%d] y[%d:%d]",
                                     indicator, stock_code, x0, x1, y0, y1)
                    except (KeyError, TypeError) as e:
                        log.warning("Skipping invalid mask region %s: %s", reg, e)

            # Compute diff
            diff = cv2.absdiff(img_local, img_prod)
            gray_diff = cv2.cvtColor(diff, cv2.COLOR_BGR2GRAY)

            threshold_val = int(self.cfg.pixel_threshold * 255)
            _, mask = cv2.threshold(gray_diff, threshold_val, 255, cv2.THRESH_BINARY)

            diff_pixels = int(cv2.countNonZero(mask))
            total_pixels = max_h * max_w
            similarity = round(max(0.0, 100.0 - (diff_pixels / total_pixels) * 100.0), 2)

            # Classify status
            if similarity >= self.cfg.parity:
                status = "PARITY"
            elif similarity >= self.cfg.minor:
                status = "MINOR"
            else:
                status = "REGRESSION"

            result.similarity = similarity
            result.diff_pixels = diff_pixels
            result.total_pixels = total_pixels
            result.status = status

            # Generate diff heatmap
            if diff_output_dir:
                diff_output_dir = Path(diff_output_dir)
                diff_output_dir.mkdir(parents=True, exist_ok=True)

                heatmap = cv2.applyColorMap(
                    np.clip(gray_diff * 3, 0, 255).astype(np.uint8),
                    cv2.COLORMAP_JET,
                )
                overlay = cv2.addWeighted(img_local, 0.5, heatmap, 0.5, 0)
                overlay[mask > 0] = [0, 0, 255]  # Red for diff pixels

                diff_path = diff_output_dir / f"{stock_code}__diff.png"
                cv2.imwrite(str(diff_path), overlay)
                result.diff_image_path = diff_path

            log.info("%s/%s: %.2f%% similarity (%d diff px) -> %s",
                     indicator, stock_code, similarity, diff_pixels, status)

        except Exception as exc:
            result.error = str(exc)
            log.error("Compare error for %s/%s: %s", indicator, stock_code, exc)

        return result
