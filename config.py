"""
config.py — Central configuration for Chart Regression QA Platform.
All settings can be overridden via environment variables or .env file.
"""

import os
from dataclasses import dataclass, field
from typing import Optional
from dotenv import load_dotenv

load_dotenv()


@dataclass
class PathConfig:
    """File system paths."""
    screenshots_dir: str = os.getenv("SCREENSHOTS_DIR", "screenshots")
    diffs_dir: str = os.getenv("DIFFS_DIR", "diffs")
    reports_dir: str = os.getenv("REPORTS_DIR", "reports")
    db_path: str = os.getenv("DB_PATH", os.path.join("database", "regression.db"))


@dataclass
class SimilarityConfig:
    """Thresholds for similarity classification."""
    # >= this -> PARITY
    parity: float = float(os.getenv("SIM_PARITY", "99.9"))
    # >= this -> MINOR (below parity)
    minor: float = float(os.getenv("SIM_MINOR", "95.0"))
    # below minor -> REGRESSION

    # pixelmatch threshold (0.0-1.0, lower = stricter)
    pixel_threshold: float = float(os.getenv("PIXEL_THRESHOLD", "0.1"))


@dataclass
class CaptureConfig:
    """
    Screenshot capture endpoints. All values come from the environment so the
    tool stays site-agnostic — set these in your local .env (see .env.example).
    """
    # Base URL of the environment under test ("local" / new build)
    local_base_url: str = os.getenv("LOCAL_BASE_URL", "http://localhost:3000/")
    # Base URL of the reference environment ("prod" / baseline). No built-in
    # default — point this at your own site via .env.
    prod_base_url: str = os.getenv("PROD_BASE_URL", "")

    # Login/landing pages (fall back to the base URLs when unset)
    local_login_url: str = (
        os.getenv("LOCAL_LOGIN_URL", "")
        or os.getenv("LOCAL_BASE_URL", "http://localhost:3000/")
    )
    prod_login_url: str = os.getenv("PROD_LOGIN_URL", "") or os.getenv("PROD_BASE_URL", "")

    # Substrings used to recognise the Local / Prod tabs when attaching over CDP
    local_url_hint: str = os.getenv("LOCAL_URL_HINT", "localhost:3000")
    prod_url_hint: str = os.getenv("PROD_URL_HINT", "")


@dataclass
class VisionConfig:
    """AI Vision analysis settings (Phase 2)."""
    provider: str = os.getenv("VISION_PROVIDER", "openai")
    openai_api_key: Optional[str] = field(
        default_factory=lambda: os.getenv("OPENAI_API_KEY")
    )
    openai_model: str = os.getenv("OPENAI_VISION_MODEL", "gpt-4o")
    enabled: bool = os.getenv("VISION_ENABLED", "").lower() in ("1", "true", "yes")


@dataclass
class AppConfig:
    paths: PathConfig = field(default_factory=PathConfig)
    similarity: SimilarityConfig = field(default_factory=SimilarityConfig)
    capture: CaptureConfig = field(default_factory=CaptureConfig)
    vision: VisionConfig = field(default_factory=VisionConfig)
    log_level: str = os.getenv("LOG_LEVEL", "INFO")
    log_file: str = os.getenv("LOG_FILE", "chart_regression.log")


# Singleton
config = AppConfig()
