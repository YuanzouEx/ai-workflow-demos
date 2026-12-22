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


def _can_write_existing(path: Path) -> bool:
    """True only if an already-existing file can currently be opened for writing.

    Word/WPS keep an open .docx locked against write access. Opening a tiny
    read/write handle without writing is a harmless way to detect that lock
    before spending a model call, and again before overwriting a sidecar.
    """

    try:
        if path.is_dir():
            return False
        with path.open("r+b"):
            return True
    except OSError:
        return False


def ensure_output_targets_writable(
    output_path: str | Path,
    *,
    summary_path: str | Path | None = None,
    json_path: str | Path | None = None,
) -> None:
    """Fail fast with an actionable message if a target file is locked/read-only."""

    targets = [Path(output_path)]
    if summary_path is not None:
        targets.append(Path(summary_path))
    if json_path is not None:
        targets.append(Path(json_path))
    for target in targets:
        if target.exists() and not _can_write_existing(target):
            raise InputError(
                f"输出文件正在被其他程序占用或不可写：{target}\n"
                "请关闭占用该文件的程序（例如 Word），或更换输出路径后重试。"
            )


def find_writable_output_path(
    output_path: str | Path,
    *,
    summary_path: str | Path | None = None,
    json_path: str | Path | None = None,
    max_alternatives: int = 998,
) -> Path:
    """Return output_path if all targets are writable, else a free ``_2`` variant.

    This is the GUI's non-destructive path for the common "Word still has the
    previous minutes open" case. It never overwrites a locked file: it picks
    the first numbered sibling whose Word/TXT/JSON targets do not exist yet.
    """

    docx_path = ensure_docx_path(output_path)
    summary = Path(summary_path) if summary_path is not None else None
    json_out = Path(json_path) if json_path is not None else None

    def _ready(path: Path) -> bool:
        return (not path.exists()) or _can_write_existing(path)

    if _ready(docx_path) and (summary is None or _ready(summary)) and (
        json_out is None or _ready(json_out)
    ):
        return docx_path

    summary_suffix = summary.suffix if summary is not None and summary.suffix else ".txt"
    json_suffix = json_out.suffix if json_out is not None and json_out.suffix else ".json"
    for number in range(2, 2 + max(0, max_alternatives)):
        candidate = docx_path.with_name(f"{docx_path.stem}_{number}{docx_path.suffix}")
        candidates = [candidate]
        if summary is not None:
            candidates.append(candidate.with_suffix(summary_suffix))
        if json_out is not None:
            candidates.append(candidate.with_suffix(json_suffix))
        if all(not path.exists() for path in candidates):
            return candidate
    raise InputError(
        "原输出文件被占用或不可写，并且找不到可用的替代文件名；"
        "请关闭占用程序或手工修改输出路径。"
    )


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

    try:
        render_minutes_docx(outcome, docx_path, include_evidence=include_evidence)
        if summary is not None:
            summary.parent.mkdir(parents=True, exist_ok=True)
            summary.write_text(render_plain_text(outcome), encoding="utf-8")
        if json_out is not None:
            json_out.parent.mkdir(parents=True, exist_ok=True)
            json_out.write_text(render_json_text(outcome), encoding="utf-8")
    except PermissionError as exc:
        blocked = exc.filename or docx_path
        raise InputError(
            f"写入输出文件失败：{blocked} 正在被其他程序占用或没有写入权限。\n"
            "请关闭占用该文件的程序（例如 Word），或更换输出路径后重试。"
        ) from exc
    except OSError as exc:
        raise InputError(f"写入输出文件失败：{exc}") from exc
    return OutputPaths(docx=docx_path, summary=summary, json=json_out)


def derive_sidecar_paths(output_path: str | Path) -> tuple[Path, Path]:
    """GUI checkboxes derive .txt / .json next to the chosen .docx."""

    docx_path = ensure_docx_path(output_path)
    return docx_path.with_suffix(".txt"), docx_path.with_suffix(".json")
