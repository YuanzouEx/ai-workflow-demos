"""Write the agreed set of output artifacts for one successful generation."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .errors import InputError
from .render_docx import render_minutes_docx
from .render_text import render_json_text, render_plain_text
from .service import GenerationOutcome


@dataclass
class OutputPaths:
    docx: Path
    summary: Path | None = None
    json: Path | None = None


def ensure_docx_path(path: str | Path) -> Path:
    resolved = Path(path)
    if resolved.suffix.lower() != ".docx":
        raise InputError(f"输出文件必须使用 .docx 扩展名：{resolved}")
    return resolved


def write_outputs(
    outcome: GenerationOutcome,
    output_path: str | Path,
    *,
    summary_path: str | Path | None = None,
    json_path: str | Path | None = None,
    include_evidence: bool = False,
) -> OutputPaths:
    docx_path = ensure_docx_path(output_path)
    summary = Path(summary_path) if summary_path else None
    json_out = Path(json_path) if json_path else None
    candidates = [p for p in (docx_path, summary, json_out) if p is not None]
    normalized = [str(p.resolve()).lower() for p in candidates]
    if len(set(normalized)) != len(normalized):
        raise InputError("输出 Word、纯文本和 JSON 的路径不能相同。")
    if summary is not None and summary.suffix.lower() == ".docx":
        raise InputError("纯文本输出不应使用 .docx 扩展名。")
    if json_out is not None and json_out == docx_path:
        raise InputError("JSON 输出路径不能与 Word 输出相同。")

    render_minutes_docx(outcome, docx_path, include_evidence=include_evidence)
    if summary is not None:
        summary.parent.mkdir(parents=True, exist_ok=True)
        summary.write_text(render_plain_text(outcome), encoding="utf-8")
    if json_out is not None:
        json_out.parent.mkdir(parents=True, exist_ok=True)
        json_out.write_text(render_json_text(outcome), encoding="utf-8")
    return OutputPaths(docx=docx_path, summary=summary, json=json_out)


def derive_sidecar_paths(output_path: str | Path) -> tuple[Path, Path]:
    """GUI checkboxes derive .txt / .json next to the chosen .docx."""

    docx_path = ensure_docx_path(output_path)
    return docx_path.with_suffix(".txt"), docx_path.with_suffix(".json")
