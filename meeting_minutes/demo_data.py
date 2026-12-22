"""Bundled sample transcript, preset demo metadata and recorded response."""

from __future__ import annotations

from datetime import date
from functools import lru_cache
from pathlib import Path

from .text_utils import normalize_transcript

DEMO_SAMPLE_NAME = "sample_meeting.txt"
DEMO_MEETING_DATE = date(2026, 12, 15)
DEMO_LOCATION = "三楼第一会议室"
DEMO_ATTENDEES = ["陈晨", "林晓", "周宁", "许安"]

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEMO_SAMPLE_PATH = _PROJECT_ROOT / "examples" / DEMO_SAMPLE_NAME
DEMO_RESPONSE_PATH = Path(__file__).resolve().parent / "data" / "demo_response.json"


@lru_cache(maxsize=1)
def load_demo_sample_text() -> str:
    return normalize_transcript(DEMO_SAMPLE_PATH.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def load_demo_response_text() -> str:
    return DEMO_RESPONSE_PATH.read_text(encoding="utf-8")


def is_demo_sample(text: str) -> bool:
    return normalize_transcript(text) == load_demo_sample_text()
