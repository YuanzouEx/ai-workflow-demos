"""Launch the real Tk window for README screenshots (development helper).

Usage:
    python scripts/screenshot_session.py --state main
    python scripts/screenshot_session.py --state demo_result

The process stays alive until its window is closed. It uses a throwaway
APPDATA directory so it never reads or writes the developer's real settings.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile
import tkinter as tk
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from meeting_minutes.gui import MinutesApp, _enable_windows_dpi_awareness  # noqa: E402
from meeting_minutes.secrets import MemorySecretStore  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--state", choices=["main", "demo_result"], default="main")
    args = parser.parse_args()
    _enable_windows_dpi_awareness()
    root = tk.Tk()
    tmp = tempfile.TemporaryDirectory(prefix="meeting_minutes_shot_")
    env = dict(os.environ)
    env["APPDATA"] = tmp.name
    env.pop("MEETING_MINUTES_PROVIDER", None)
    env.pop("MEETING_MINUTES_MODEL", None)
    env.pop("MEETING_MINUTES_BASE_URL", None)
    for key in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "MEETING_MINUTES_API_KEY"):
        env.pop(key, None)
    app = MinutesApp(
        root,
        env=env,
        settings_path=Path(tmp.name) / "MeetingMinutes" / "settings.json",
        secret_store=MemorySecretStore(),
    )
    if args.state == "demo_result":
        app.enter_demo_mode()
        out_dir = ROOT / "examples" / "demo_output"
        app.output_var.set(str(out_dir / "gui_demo_result.docx"))
        app.summary_var.set(True)
        app.json_var.set(True)
        app.evidence_var.set(True)

        def trigger() -> None:
            app.generate_button.invoke()

        root.after(350, trigger)

    def cleanup() -> None:
        try:
            root.destroy()
        finally:
            tmp.cleanup()

    root.protocol("WM_DELETE_WINDOW", cleanup)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
