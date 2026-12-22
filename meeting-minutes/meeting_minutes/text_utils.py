"""Pure text helpers: normalisation, attendees, title heuristics and dates."""

from __future__ import annotations

import re
from datetime import date

from .errors import InputError
from .i18n import tr

_BULLET_RE = re.compile(
    r"^\s*(?:[-*•·●○▪◦]|\d+[.、)）]|[（(]\d+[)）]|[一二三四五六七八九十]+[、.])"
)
_METADATA_LABELS = (
    "会议时间",
    "会议日期",
    "会议地点",
    "会议主题",
    "时间",
    "日期",
    "地点",
    "主题",
    "与会人员",
    "与会人",
    "参会人员",
    "参会人",
    "出席人员",
    "出席者",
    "列席人员",
    "参加人员",
    "主持人",
    "记录人",
    "整理人",
)
_META_LINE_RE = re.compile(
    r"^\s*(?:" + "|".join(map(re.escape, _METADATA_LABELS)) + r")\s*[：:]"
)
_ROSTER_LINE_RE = re.compile(
    r"^\s*(?:与会人员|与会人|参会人员|参会人|出席人员|出席人|出席者|列席人员|参加人员)\s*[：:]\s*(.*?)\s*$"
)
_SPEAKER_RE = re.compile(
    r"^\s*(?:[（(]?\d+[）).、]?\s*)?"
    r"([\u4e00-\u9fffA-Za-z][\u4e00-\u9fffA-Za-z0-9·\-_ ]{0,15}?)\s*[：:]\s*(\S.*)$"
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LIST_SPLIT_RE = re.compile(r"[，,、;；\n]+")
_META_DATE_LINE_RE = re.compile(
    r"^\s*(?:会议日期|会议时间|會議日期|會議時間|日期|时间|時間|日付|日時|開催日|開催日時)"
    r"\s*[：:]\s*(.+?)\s*$"
)
_META_LOCATION_LINE_RE = re.compile(
    r"^\s*(?:会议地点|會議地點|会议地址|會議地址|地点|地點|地址|会場|開催場所|場所)"
    r"\s*[：:]\s*(.+?)\s*$"
)
_DATE_TOKEN_PATTERNS = (
    re.compile(r"(?<!\d)(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日"),
    re.compile(r"(?<!\d)(\d{4})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})(?!\d)"),
)


def normalize_transcript(text: str) -> str:
    """Normalise newlines/BOM and trim outer whitespace/blank lines."""

    if text is None:
        return ""
    text = str(text).replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    return text.strip()


def split_lines(text: str) -> list[str]:
    """Return 1-based-addressable lines (index line-1)."""

    if not text:
        return []
    return text.split("\n")


def compact_ws(text: str) -> str:
    return "".join(str(text).split())


def split_attendees(value: str | None) -> list[str] | None:
    """Parse a comma/、 separated attendee string. None means 'not provided'."""

    if value is None:
        return None
    names: list[str] = []
    seen: set[str] = set()
    for token in _LIST_SPLIT_RE.split(value):
        name = token.strip()
        if name and name not in seen:
            seen.add(name)
            names.append(name)
    return names or None


def _clean_name_token(token: str) -> str:
    token = re.sub(r"[（(].*?[)）]", "", token).strip()
    token = re.sub(r"(?:等\s*\d*\s*人?)$", "", token).strip()
    token = token.strip(" 。．.")
    return token


def extract_attendees(text: str) -> list[str]:
    """Extract attendees only from explicit roster lines or speaker labels.

    Speaker labels win only as names; no names are inferred from prose.
    """

    names: list[str] = []
    seen: set[str] = set()

    def add(name: str) -> None:
        name = name.strip()
        if not name or len(name) > 20 or name in seen:
            return
        if name in _METADATA_LABELS:
            return
        seen.add(name)
        names.append(name)

    for raw_line in text.split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        roster = _ROSTER_LINE_RE.match(line)
        if roster:
            rest = roster.group(1)
            rest = re.sub(r"[（(].*?[)）]", "", rest)
            for token in _LIST_SPLIT_RE.split(rest):
                add(_clean_name_token(token))
            continue
        speaker = _SPEAKER_RE.match(line)
        if speaker:
            prefix = speaker.group(1).strip()
            if prefix and prefix not in _METADATA_LABELS and not _META_LINE_RE.match(line):
                # A label followed by a whole sentence is a likely speaker name.
                add(prefix)
    return names


def _date_from_token(token: str) -> date | None:
    for pattern in _DATE_TOKEN_PATTERNS:
        match = pattern.search(token)
        if not match:
            continue
        year, month, day = (int(part) for part in match.groups())
        if not (1900 <= year <= 2100):
            continue
        try:
            return date(year, month, day)
        except ValueError:
            return None
    return None


def extract_meeting_date(text: str) -> date | None:
    """Extract an explicit meeting date from metadata lines only.

    Recognises common Chinese/Japanese header forms such as
    ``会议日期：2026-12-15`` or ``会议时间：2026年12月22日 14:00—15:20``.
    It never scans dialogue sentences for dates. Multiple conflicting metadata
    dates are rejected so the caller can ask for an explicit --date.
    """

    candidates: list[date] = []
    for raw_line in text.split("\n"):
        match = _META_DATE_LINE_RE.match(raw_line)
        if not match:
            continue
        parsed = _date_from_token(match.group(1))
        if parsed is not None and parsed not in candidates:
            candidates.append(parsed)
    if not candidates:
        return None
    if len(candidates) > 1:
        values = "、".join(d.isoformat() for d in candidates)
        raise InputError(
            f"文字稿中出现了多个不一致的会议日期（{values}）；请用 --date 或 GUI 的会议日期字段明确指定。"
        )
    return candidates[0]


def extract_location(text: str) -> str | None:
    """Extract an explicit location from metadata lines only.

    Recognises ``地点：…``, ``会议地点：…``, ``会場：…`` and similar labels.
    It never guesses from dialogue. Multiple conflicting metadata locations are
    rejected so the caller can pass --location explicitly.
    """

    candidates: list[str] = []
    for raw_line in text.split("\n"):
        match = _META_LOCATION_LINE_RE.match(raw_line)
        if not match:
            continue
        value = match.group(1).strip().strip("。；;")
        if value and value not in candidates:
            candidates.append(value)
    if not candidates:
        return None
    if len(candidates) > 1:
        values = " / ".join(f"“{v}”" for v in candidates)
        raise InputError(
            f"文字稿中出现了多个不一致的会议地点（{values}）；请用 --location 或 GUI 的地点字段明确指定。"
        )
    return candidates[0]


def derive_title(text: str, explicit: str | None, language: str = "zh") -> str:
    """Use --title when given, else a conservative first-line heuristic."""

    if explicit is not None and str(explicit).strip():
        return re.sub(r"\s+", " ", str(explicit)).strip()
    first = next((ln.strip() for ln in text.split("\n") if ln.strip()), "")
    if not first:
        return tr(language, "fallback_title")
    if len(first) < 2 or len(first) > 40:
        return tr(language, "fallback_title")
    if _BULLET_RE.match(first) or _META_LINE_RE.match(first):
        return tr(language, "fallback_title")
    if _SPEAKER_RE.match(first):
        return tr(language, "fallback_title")
    if re.search(r"[。！？!?；;]$", first):
        return tr(language, "fallback_title")
    return first


def parse_meeting_date(value: str | None) -> date | None:
    """Parse an explicit YYYY-MM-DD date; None stays None."""

    if value is None or not str(value).strip():
        return None
    raw = str(value).strip()
    if not _ISO_DATE_RE.match(raw):
        raise InputError("会议日期格式应为 YYYY-MM-DD，例如 2026-12-15。")
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise InputError(f"会议日期无效：{raw}（请使用真实存在的日期）。") from exc


def format_meeting_date(value: date | None, language: str = "zh") -> str:
    return value.isoformat() if value else tr(language, "missing_value")


def is_probable_speaker_line(line: str) -> bool:
    match = _SPEAKER_RE.match(line.strip())
    if not match:
        return False
    prefix = match.group(1).strip()
    return bool(prefix) and prefix not in _METADATA_LABELS


def split_speaker_prefix(line: str) -> str | None:
    match = _SPEAKER_RE.match(line.strip())
    if not match:
        return None
    prefix = match.group(1).strip()
    if not prefix or prefix in _METADATA_LABELS or _META_LINE_RE.match(line):
        return None
    return prefix
