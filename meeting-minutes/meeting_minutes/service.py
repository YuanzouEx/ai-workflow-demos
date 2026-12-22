"""Orchestration: metadata, map-reduce extraction, validation and outcome."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime

from .chunking import Chunk, plan_chunks
from .config import Limits
from .demo_data import (
    DEMO_ATTENDEES,
    DEMO_LOCATION,
    DEMO_MEETING_DATE,
    is_demo_sample,
)
from .errors import AIFailure, ConfigError, ExtractionError, InputError, ProviderError
from .i18n import SUPPORTED_LANGUAGES, tr
from .models import MinutesData
from .prompts import (
    build_chunk_system_prompt,
    build_chunk_user_prompt,
    build_reduce_system_prompt,
    build_reduce_user_prompt,
)
from .providers import ModelProvider
from .text_utils import (
    derive_title,
    extract_attendees,
    extract_location,
    extract_meeting_date,
    normalize_transcript,
    split_lines,
)
from .validation import collect_evidence_keys, validate_extraction


@dataclass
class GenerationRequest:
    text: str
    title: str | None = None
    meeting_date: date | None = None
    attendees: list[str] | None = None
    language: str = "zh"
    location: str | None = None
    generated_at: datetime | None = None


@dataclass
class MeetingMetadata:
    title: str
    meeting_date: date | None
    location: str | None
    attendees: list[str]
    attendee_source: str  # provided | transcript | none
    meeting_date_source: str  # provided | transcript | preset | none
    location_source: str  # provided | transcript | preset | none
    language: str
    generated_at: datetime

    def attendees_display(self) -> str:
        if not self.attendees:
            return tr(self.language, "missing_value")
        names = "、".join(self.attendees)
        if self.attendee_source == "transcript":
            return names + tr(self.language, "attendee_transcript_suffix")
        return names

    def location_display(self) -> str:
        if not self.location:
            return tr(self.language, "missing_value")
        if self.location_source == "transcript":
            return self.location + tr(self.language, "transcript_source_suffix")
        return self.location

    def meeting_date_display(self) -> str:
        if not self.meeting_date:
            return tr(self.language, "missing_value")
        text = self.meeting_date.isoformat()
        if self.meeting_date_source == "transcript":
            text += tr(self.language, "transcript_source_suffix")
        return text

    def generated_at_display(self) -> str:
        return self.generated_at.strftime("%Y-%m-%d %H:%M")

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "meeting_date": self.meeting_date.isoformat() if self.meeting_date else None,
            "location": self.location,
            "attendees": list(self.attendees),
            "attendee_source": self.attendee_source,
            "meeting_date_source": self.meeting_date_source,
            "location_source": self.location_source,
            "language": self.language,
            "generated_at": self.generated_at.isoformat(timespec="seconds"),
        }


@dataclass
class GenerationOutcome:
    data: MinutesData
    meta: MeetingMetadata
    lines: list[str]
    demo: bool
    chunk_count: int
    planned_model_calls: int

    def counts(self) -> dict[str, int]:
        return self.data.counts()

    def to_json_dict(self) -> dict:
        payload = {
            "schema_version": "1.0",
            "generated_at": self.meta.generated_at.isoformat(timespec="seconds"),
            "demo": self.demo,
            "language": self.meta.language,
            "meeting": {
                "title": self.meta.title,
                "meeting_date": (
                    self.meta.meeting_date.isoformat() if self.meta.meeting_date else None
                ),
                "location": self.meta.location,
                "attendees": list(self.meta.attendees),
                "attendee_source": self.meta.attendee_source,
                "meeting_date_source": self.meta.meeting_date_source,
                "location_source": self.meta.location_source,
            },
            "chunk_count": self.chunk_count,
            "planned_model_calls": self.planned_model_calls,
        }
        payload.update(self.data.to_dict(self.meta.language, self.lines))
        return payload


def _now() -> datetime:
    return datetime.now().astimezone().replace(microsecond=0)


class MinutesService:
    def __init__(self, provider: ModelProvider | None, *, limits: Limits | None = None):
        self.provider = provider
        self.limits = limits or Limits()

    def resolve_metadata(
        self, text: str, request: GenerationRequest, *, demo: bool = False
    ) -> MeetingMetadata:
        """Resolve title/date/attendees deterministically before any model call."""

        if request.language not in SUPPORTED_LANGUAGES:
            raise InputError("输出语言只支持 zh 或 ja。")
        now = request.generated_at or _now()
        if now.tzinfo is None:
            now = now.astimezone()
        now = now.replace(microsecond=0)

        meeting_date = request.meeting_date
        meeting_date_source = "provided" if meeting_date is not None else "none"
        location = (request.location or "").strip() or None
        location_source = "provided" if location is not None else "none"
        provided = [str(n).strip() for n in (request.attendees or []) if str(n).strip()]
        if demo:
            if meeting_date is None:
                meeting_date = DEMO_MEETING_DATE
                meeting_date_source = "preset"
            if location is None:
                location = DEMO_LOCATION
                location_source = "preset"
            if meeting_date != DEMO_MEETING_DATE:
                raise InputError(
                    "演示模式使用预置样例与预置日期 2026-12-15；如需其他日期请改用真实模型模式。"
                )
            if location != DEMO_LOCATION:
                raise InputError(
                    "演示模式使用预置样例地点“三楼第一会议室”；如需修改请改用真实模型模式。"
                )
            if provided and set(provided) != set(DEMO_ATTENDEES):
                raise InputError(
                    "演示模式的预置响应只对应内置样例的与会人名单；如需其他名单请改用真实模型模式。"
                )
        else:
            # Explicit CLI/GUI values always win. Otherwise read ONLY clearly
            # labelled metadata lines from the transcript; never guess from prose.
            if meeting_date is None:
                detected_date = extract_meeting_date(text)
                if detected_date is not None:
                    meeting_date = detected_date
                    meeting_date_source = "transcript"
            if location is None:
                detected_location = extract_location(text)
                if detected_location is not None:
                    location = detected_location
                    location_source = "transcript"

        title = derive_title(text, request.title, request.language)
        if provided:
            attendees = list(dict.fromkeys(provided))
            source = "provided"
        else:
            attendees = extract_attendees(text)
            source = "transcript" if attendees else "none"
        return MeetingMetadata(
            title=title,
            meeting_date=meeting_date,
            location=location,
            attendees=attendees,
            attendee_source=source,
            meeting_date_source=meeting_date_source,
            location_source=location_source,
            language=request.language,
            generated_at=now,
        )

    def generate(self, request: GenerationRequest) -> GenerationOutcome:
        if self.provider is None:
            raise ConfigError("未配置模型提供方。")
        if request.language not in SUPPORTED_LANGUAGES:
            raise InputError("输出语言只支持 zh 或 ja。")
        text = normalize_transcript(request.text)
        if not text:
            raise InputError("输入为空：请提供会议文字稿。")
        demo = getattr(self.provider, "kind", "") == "demo"
        if len(text) > self.limits.max_input_chars:
            raise InputError(
                f"输入共 {len(text)} 字符，超过默认上限 {self.limits.max_input_chars} 字符。"
                "请缩短输入，或通过环境变量 MEETING_MINUTES_MAX_INPUT_CHARS 调整上限。"
            )

        if demo:
            if not is_demo_sample(text):
                raise InputError(
                    "演示模式只支持内置样例文字稿 examples/sample_meeting.txt（逐字一致）。"
                    "其他输入请配置真实模型 API 后重试。"
                )
            if request.language != "zh":
                raise InputError(
                    "内置演示样例只提供中文预置响应；日文输出请使用真实模型模式。"
                )

        meta = self.resolve_metadata(text, request, demo=demo)
        lines = split_lines(text)
        allowed_names = list(meta.attendees)

        if demo:
            try:
                chunks = plan_chunks(text, self.limits.chunk_threshold)
                chunk = chunks[0] if chunks else Chunk(0, ())
                system = build_chunk_system_prompt(meta.language)
                user = build_chunk_user_prompt(
                    chunk,
                    total_chunks=1,
                    lines_count=len(lines),
                    meeting_date=meta.meeting_date,
                    allowed_names=allowed_names,
                    language=meta.language,
                )
                raw = self.provider.complete(system=system, user=user)
                data = validate_extraction(
                    raw,
                    lines=lines,
                    allowed_names=allowed_names,
                    meeting_date=meta.meeting_date,
                    language=meta.language,
                )
            except ProviderError as exc:
                raise AIFailure(f"演示响应读取失败：{exc}", metadata=meta) from exc
            except ExtractionError as exc:
                raise AIFailure(f"演示响应校验失败：{exc}", metadata=meta) from exc
            return GenerationOutcome(
                data=data,
                meta=meta,
                lines=lines,
                demo=True,
                chunk_count=1,
                planned_model_calls=1,
            )

        chunks = plan_chunks(text, self.limits.chunk_threshold)
        if not chunks:
            raise InputError("输入为空：请提供会议文字稿。")
        planned_calls = len(chunks) + (1 if len(chunks) > 1 else 0)
        if planned_calls > self.limits.max_model_calls:
            raise InputError(
                f"预计需要 {planned_calls} 次模型调用，超过默认上限 {self.limits.max_model_calls} 次。"
                "请缩短输入，或通过环境变量 MEETING_MINUTES_MAX_MODEL_CALLS 调整上限。"
            )

        system_chunk = build_chunk_system_prompt(meta.language)
        if len(chunks) == 1:
            user = build_chunk_user_prompt(
                chunks[0],
                total_chunks=1,
                lines_count=len(lines),
                meeting_date=meta.meeting_date,
                allowed_names=allowed_names,
                language=meta.language,
            )
            raw = self._complete(system_chunk, user, stage="模型抽取", meta=meta)
            data = self._validate(
                raw,
                lines=lines,
                allowed_names=allowed_names,
                meeting_date=meta.meeting_date,
                language=meta.language,
                stage="模型抽取",
                meta=meta,
            )
            return GenerationOutcome(
                data=data,
                meta=meta,
                lines=lines,
                demo=False,
                chunk_count=1,
                planned_model_calls=1,
            )

        partials: list[MinutesData] = []
        for chunk in chunks:
            stage = f"分段 {chunk.index + 1}/{len(chunks)}"
            user = build_chunk_user_prompt(
                chunk,
                total_chunks=len(chunks),
                lines_count=len(lines),
                meeting_date=meta.meeting_date,
                allowed_names=allowed_names,
                language=meta.language,
            )
            raw = self._complete(system_chunk, user, stage=stage, meta=meta)
            partials.append(
                self._validate(
                    raw,
                    lines=lines,
                    allowed_names=allowed_names,
                    meeting_date=meta.meeting_date,
                    language=meta.language,
                    stage=stage,
                    meta=meta,
                )
            )
        allowed_evidence: set[tuple[int, str]] = set()
        for partial in partials:
            allowed_evidence |= collect_evidence_keys(partial)
        reduce_user = build_reduce_user_prompt(
            partials,
            meeting_date=meta.meeting_date,
            allowed_names=allowed_names,
            language=meta.language,
        )
        raw = self._complete(
            build_reduce_system_prompt(meta.language),
            reduce_user,
            stage="全局归并",
            meta=meta,
        )
        data = self._validate(
            raw,
            lines=lines,
            allowed_names=allowed_names,
            meeting_date=meta.meeting_date,
            language=meta.language,
            stage="全局归并",
            meta=meta,
            allowed_evidence=allowed_evidence,
        )
        return GenerationOutcome(
            data=data,
            meta=meta,
            lines=lines,
            demo=False,
            chunk_count=len(chunks),
            planned_model_calls=planned_calls,
        )

    def _complete(self, system: str, user: str, *, stage: str, meta: MeetingMetadata) -> str:
        try:
            return self.provider.complete(system=system, user=user)
        except ProviderError as exc:
            raise AIFailure(f"{stage}：{exc}", metadata=meta) from exc

    def _validate(
        self,
        raw: str,
        *,
        lines: list[str],
        allowed_names: list[str],
        meeting_date: date | None,
        language: str,
        stage: str,
        meta: MeetingMetadata,
        allowed_evidence: set[tuple[int, str]] | None = None,
    ) -> MinutesData:
        try:
            return validate_extraction(
                raw,
                lines=lines,
                allowed_names=allowed_names,
                meeting_date=meeting_date,
                language=language,
                allowed_evidence=allowed_evidence,
            )
        except ExtractionError as exc:
            raise AIFailure(f"{stage}：模型输出未通过校验：{exc}", metadata=meta) from exc
