#!/usr/bin/env python3
"""CLI entry point for the evidence-first meeting minutes generator."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from typing import Callable, Mapping

from meeting_minutes import __version__
from meeting_minutes.clipboard import read_clipboard_text
from meeting_minutes.config import load_runtime_config
from meeting_minutes.errors import (
    AIFailure,
    ClipboardError,
    ConfigError,
    InputError,
    MinutesError,
)
from meeting_minutes.outputs import (
    ensure_docx_path,
    ensure_output_targets_writable,
    write_outputs,
)
from meeting_minutes.providers import build_provider
from meeting_minutes.render_docx import render_failure_docx
from meeting_minutes.service import GenerationRequest, MinutesService
from meeting_minutes.text_utils import (
    normalize_transcript,
    parse_meeting_date,
    split_attendees,
)


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str):  # pragma: no cover - exercised through run()
        raise InputError(message)


def build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(
        prog="minutes.py",
        description=(
            "会议纪要自动整理工具：输入会议文字稿，抽取带原文依据的结构化纪要、决议与待办，"
            "导出 Word（可选纯文本/JSON）。"
        ),
        epilog=(
            "隐私：真实模式会把文字稿全文发送给你配置的第三方模型提供方；v1 不自动脱敏，"
            "也不写文字稿日志。仅在你明确指定的输出文件（Word / 可选 TXT、JSON）中落盘。"
            "演示模式不联网。\n\n"
            "示例：\n"
            "  python minutes.py --input meeting_notes.txt --output minutes.docx\n"
            "  python minutes.py --demo --input examples/sample_meeting.txt "
            "--output examples/demo_output/minutes_demo.docx --evidence"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--input", metavar="PATH", help="UTF-8 文字稿 .txt 路径")
    parser.add_argument(
        "--clipboard", action="store_true", help="从 Windows 剪贴板读取文字稿（与 --input 二选一）"
    )
    parser.add_argument("--output", "-o", required=True, metavar="DOCX", help="输出 Word 路径（.docx）")
    parser.add_argument("--title", help="会议标题；省略时用保守的首行规则或“会议纪要”")
    parser.add_argument(
        "--date",
        help="会议日期 YYYY-MM-DD，用于换算相对截止日期；省略时从“会议日期/会议时间：”等明确标注行识别",
    )
    parser.add_argument("--attendees", help="与会人，逗号或顿号分隔；省略则从文字稿明确标签识别")
    parser.add_argument("--lang", choices=["zh", "ja"], default="zh", help="纪要输出语言，默认 zh")
    parser.add_argument(
        "--location",
        help="会议地点；省略时从“地点/会议地点：”等明确标注行识别，仍没有则显示“未提供”",
    )
    parser.add_argument("--summary", metavar="PATH", help="同时输出确定性纯文本版到该路径")
    parser.add_argument("--json", dest="json_path", metavar="PATH", help="同时输出结构化 JSON 到该路径")
    parser.add_argument("--evidence", action="store_true", help="在 Word 末尾附加《原文依据对照》")
    parser.add_argument(
        "--demo",
        action="store_true",
        help="演示模式：仅内置样例 + 预置响应（非真实 AI，不调用网络）",
    )
    parser.add_argument(
        "--provider",
        choices=["anthropic", "openai-compatible"],
        help="真实模式提供方；默认读取 MEETING_MINUTES_PROVIDER 或 anthropic",
    )
    parser.add_argument("--model", help="模型 ID；默认读取 MEETING_MINUTES_MODEL")
    parser.add_argument("--base-url", help="API Base URL；默认读取 MEETING_MINUTES_BASE_URL")
    parser.add_argument(
        "--api-key",
        help="API Key（不建议：会留在 shell 历史/进程列表；优先用环境变量或 GUI 会话输入）",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def _read_text_input(path: str) -> str:
    try:
        raw = Path(path).read_bytes()
    except FileNotFoundError as exc:
        raise InputError(f"找不到输入文件：{path}") from exc
    except OSError as exc:
        raise InputError(f"无法读取输入文件：{path}（{exc}）") from exc
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InputError(f"输入文件不是有效的 UTF-8 文本：{path}") from exc


def run(
    argv: list[str] | None = None,
    *,
    env: Mapping[str, str] | None = None,
    stdout=None,
    stderr=None,
    clipboard_reader: Callable[[], str] | None = None,
) -> int:
    """Run the CLI and return an exit code (0 ok, 1 input/config, 2 AI fallback)."""

    out = sys.stdout if stdout is None else stdout
    err = sys.stderr if stderr is None else stderr
    env = os.environ if env is None else env
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except InputError as exc:
        print(f"参数错误：{exc}", file=err)
        return 1

    try:
        if bool(args.input) == bool(args.clipboard):
            raise InputError("必须且只能指定 --input 或 --clipboard 之一。")
        if args.demo and any(
            v is not None for v in (args.provider, args.model, args.base_url, args.api_key)
        ):
            raise InputError("--demo 使用内置预置响应，不能同时指定 --provider/--model/--base-url/--api-key。")

        output_path = ensure_docx_path(args.output)
        ensure_output_targets_writable(
            output_path, summary_path=args.summary, json_path=args.json_path
        )
        if args.input:
            raw_text = _read_text_input(args.input)
        else:
            reader = clipboard_reader or read_clipboard_text
            raw_text = reader()
        text = normalize_transcript(raw_text)
        if not text:
            raise InputError("输入为空：请提供会议文字稿。")

        meeting_date = parse_meeting_date(args.date)
        attendees = split_attendees(args.attendees)
        location = (args.location or "").strip() or None
        request = GenerationRequest(
            text=text,
            title=args.title,
            meeting_date=meeting_date,
            attendees=attendees,
            language=args.lang,
            location=location,
        )

        if args.demo:
            config = load_runtime_config(env, provider="demo")
        else:
            config = load_runtime_config(
                env,
                provider=args.provider,
                model=args.model,
                base_url=args.base_url,
                api_key=args.api_key,
            )
        provider = build_provider(config)
        service = MinutesService(provider, limits=config.limits)

        try:
            outcome = service.generate(request)
        except AIFailure as exc:
            print(f"AI 整理失败：{exc.reason}", file=err)
            metadata = exc.metadata
            if metadata is None:
                metadata = service.resolve_metadata(text, request, demo=args.demo)
            try:
                fallback = render_failure_docx(
                    output_path,
                    metadata=metadata,
                    original_text=text,
                    reason=str(exc.reason),
                )
            except OSError as write_exc:
                print(f"写入降级文档失败：{write_exc}", file=err)
                return 1
            print(f"已生成降级文档（含完整原文，请人工处理）：{fallback}", file=out)
            return 2

        paths = write_outputs(
            outcome,
            output_path,
            summary_path=args.summary,
            json_path=args.json_path,
            include_evidence=args.evidence,
        )
    except (MinutesError, OSError) as exc:
        print(f"错误：{exc}", file=err)
        return 1

    if outcome.demo:
        print("演示模式｜使用预置示例响应，非真实 AI 整理", file=out)
    print(f"已生成 Word：{paths.docx}", file=out)
    if paths.summary is not None:
        print(f"已生成纯文本：{paths.summary}", file=out)
    if paths.json is not None:
        print(f"已生成 JSON：{paths.json}", file=out)
    counts = outcome.counts()
    print(
        f"核心讨论 {counts['discussion']} 条｜决议 {counts['decisions']} 条｜待办 {counts['todos']} 条｜"
        f"待定负责人 {counts['owner_pending']} 项｜截止日期未明确 {counts['due_unclear']} 项"
        f"（其中推定 {counts['due_inferred']} 项）",
        file=out,
    )
    return 0


def main() -> int:
    return run()


if __name__ == "__main__":
    raise SystemExit(main())
