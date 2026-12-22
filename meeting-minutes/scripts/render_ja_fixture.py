"""Render a clearly-labeled Japanese *fixture* example (not a real model call).

This is a maintainer/demo artifact: it runs the real validation + rendering
pipeline over a hand-written response fixture so the Japanese layout can be
reviewed without an API key. Output carries the demo banner in Japanese.
"""

from __future__ import annotations

import sys
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from meeting_minutes.outputs import write_outputs  # noqa: E402
from meeting_minutes.service import GenerationRequest, MinutesService  # noqa: E402


class _FixtureProvider:
    kind = "fixture"

    def __init__(self, payload: str) -> None:
        self.payload = payload

    def complete(self, *, system: str, user: str) -> str:
        return self.payload


def main() -> int:
    sample = (ROOT / "examples" / "sample_zh_ja.txt").read_text(encoding="utf-8")
    fixture = (ROOT / "tests" / "fixtures" / "zh_ja_response.json").read_text(
        encoding="utf-8"
    )
    service = MinutesService(_FixtureProvider(fixture))
    outcome = service.generate(
        GenerationRequest(
            text=sample,
            meeting_date=date(2026, 12, 18),
            language="ja",
            generated_at=datetime(2026, 12, 22, 17, 30, tzinfo=timezone(timedelta(hours=8))),
        )
    )
    outcome = replace(outcome, demo=True)
    out_dir = ROOT / "examples" / "demo_output"
    paths = write_outputs(
        outcome,
        out_dir / "ja_fixture_minutes.docx",
        summary_path=out_dir / "ja_fixture_minutes.txt",
        json_path=out_dir / "ja_fixture_minutes.json",
        include_evidence=True,
    )
    print(f"wrote {paths.docx}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
