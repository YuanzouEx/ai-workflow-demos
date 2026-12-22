"""Tkinter/ttk desktop GUI for the meeting-minutes workflow.

Only the standard library plus python-docx (used by the shared renderer) are
required. The window is a thin shell over the same MinutesService as the CLI.
"""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable, Mapping

from .clipboard import read_clipboard_text
from .config import (
    PROVIDER_ANTHROPIC,
    PROVIDER_DEMO,
    PROVIDER_OPENAI,
    GuiSettings,
    RuntimeConfig,
    load_gui_settings,
    load_runtime_config,
    normalize_provider,
    save_gui_settings,
    validate_runtime_config,
)
from .demo_data import (
    DEMO_ATTENDEES,
    DEMO_LOCATION,
    DEMO_MEETING_DATE,
    DEMO_SAMPLE_PATH,
    load_demo_sample_text,
)
from .errors import AIFailure, ConfigError, InputError, MinutesError
from .outputs import (
    OutputPaths,
    derive_sidecar_paths,
    ensure_docx_path,
    find_writable_output_path,
    write_outputs,
)
from .providers import DemoProvider, ModelProvider, build_provider
from .render_docx import render_failure_docx
from .secrets import SecretStore, SecretStoreError, create_secret_store
from .service import GenerationOutcome, GenerationRequest, MinutesService
from .text_utils import (
    normalize_transcript,
    parse_meeting_date,
    split_attendees,
)

BG = "#F1F5F9"
CARD = "#FFFFFF"
BORDER = "#D6DEE8"
TEXT = "#1B2430"
MUTED = "#5E6B7A"
PRIMARY = "#1F3864"
ACCENT = "#2F5FA8"
ACCENT_ACTIVE = "#274D8A"
SUCCESS = "#13705A"
WARN_TEXT = "#8A4B08"
WARN_BG = "#FFF4DB"
WARN_BORDER = "#E8C47A"
DEMO_TEXT = "#7A4100"
DEMO_BG = "#FFF0D1"
DEMO_BORDER = "#E0B25C"
ERROR = "#B42318"

APP_TITLE = "会议纪要整理工具"
LANG_CHOICES = ["中文（zh）", "日本語（ja）"]
LANG_BY_DISPLAY = {"中文（zh）": "zh", "日本語（ja）": "ja"}
DISPLAY_BY_LANG = {v: k for k, v in LANG_BY_DISPLAY.items()}
PROVIDER_LABELS = {
    PROVIDER_ANTHROPIC: "Anthropic",
    PROVIDER_OPENAI: "OpenAI 兼容",
}
PROVIDER_CHOICES = [
    (PROVIDER_ANTHROPIC, "Anthropic"),
    (PROVIDER_OPENAI, "OpenAI 兼容端点"),
    (PROVIDER_DEMO, "演示模式（仅内置样例，非真实 AI）"),
]


def _enable_windows_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes

            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def _open_path(path: Path) -> None:
    if os.name == "nt":
        os.startfile(str(path))  # type: ignore[attr-defined]
        return
    if sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def _default_output_path(near: Path | None = None) -> Path:
    now = datetime.now().strftime("%Y%m%d_%H%M")
    if near is not None:
        return near.with_name(f"{near.stem}_纪要.docx")
    documents = Path.home() / "Documents"
    try:
        if not documents.exists():
            documents = Path.home()
    except OSError:
        documents = Path.home()
    return documents / f"会议纪要_{now}.docx"


class MinutesApp:
    """Owns widgets and a background generation worker."""

    def __init__(
        self,
        root: tk.Tk,
        *,
        env: Mapping[str, str] | None = None,
        settings_path: Path | None = None,
        provider_factory: Callable[[RuntimeConfig], ModelProvider] | None = None,
        secret_store: SecretStore | None = None,
    ) -> None:
        self.root = root
        self.env = dict(os.environ if env is None else env)
        self.settings_path = Path(settings_path) if settings_path is not None else None
        self._provider_factory = provider_factory or build_provider
        self._secret_store: SecretStore = secret_store or create_secret_store()

        loaded = load_gui_settings(self.env, self.settings_path)
        if loaded.provider == PROVIDER_DEMO:
            # Demo is an explicit per-session action in the GUI, never auto-start.
            loaded = GuiSettings(
                provider=PROVIDER_ANTHROPIC, model=loaded.model, base_url=loaded.base_url
            )
        self.settings = loaded
        self._session_key: str | None = None
        self._session_key_provider: str | None = None
        self._secret_store_error: str | None = None
        self._secret_key_persisted: bool = False
        if self.settings.provider != PROVIDER_DEMO:
            try:
                stored_key = self._secret_store.get(self.settings.provider)
            except SecretStoreError as exc:
                stored_key = None
                self._secret_store_error = str(exc)
            if stored_key:
                self._session_key = stored_key
                self._session_key_provider = self.settings.provider
                self._secret_key_persisted = True

        self._generating = False
        self._demo_active = False
        self._pre_demo_draft: dict | None = None
        self._last_result: Path | None = None
        self._output_notice: str | None = None
        self._loaded_path: Path | None = None
        self._result_queue: queue.Queue = queue.Queue()

        self._pick_fonts()
        self._configure_styles()
        self._build_widgets()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.output_var.set(str(_default_output_path()))
        self._refresh_char_counter()
        self._refresh_status()
        self._bind_shortcuts()

    # ------------------------------------------------------------------ fonts/styles
    def _pick_fonts(self) -> None:
        try:
            available = set(tkfont.families(self.root))
        except tk.TclError:
            available = set()
        candidates = ["Microsoft YaHei UI", "Microsoft YaHei", "Segoe UI", "Arial"]
        self.ui_font = next((f for f in candidates if f in available), "TkDefaultFont")
        if "Consolas" in available:
            self.mono_font = "Consolas"
        else:
            self.mono_font = self.ui_font

    def _font(self, size: int, weight: str = "normal") -> tuple:
        return (self.ui_font, size, weight) if weight != "normal" else (self.ui_font, size)

    def _configure_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Accent.TButton",
            background=ACCENT,
            foreground="#FFFFFF",
            font=self._font(11, "bold"),
            padding=(22, 10),
            borderwidth=0,
            focusthickness=0,
        )
        style.map(
            "Accent.TButton",
            background=[("disabled", "#9AABBF"), ("active", ACCENT_ACTIVE), ("!disabled", ACCENT)],
            foreground=[("disabled", "#F5F7FA"), ("!disabled", "#FFFFFF")],
        )
        style.configure(
            "Secondary.TButton",
            background="#E9EFF7",
            foreground=PRIMARY,
            font=self._font(9),
            padding=(10, 5),
            borderwidth=0,
            focusthickness=0,
        )
        style.map(
            "Secondary.TButton",
            background=[("disabled", "#EEF1F5"), ("active", "#D7E3F2"), ("!disabled", "#E9EFF7")],
            foreground=[("disabled", "#9AA6B5"), ("!disabled", PRIMARY)],
        )
        style.configure(
            "Link.TButton",
            background=CARD,
            foreground=ACCENT,
            font=self._font(9, "bold"),
            padding=(8, 4),
            borderwidth=0,
            focusthickness=0,
        )
        style.map("Link.TButton", background=[("active", "#EDF3FB")])
        style.configure(
            "App.TEntry",
            fieldbackground="#F8FAFC",
            foreground=TEXT,
            bordercolor=BORDER,
            lightcolor=BORDER,
            darkcolor=BORDER,
            insertcolor=PRIMARY,
            padding=(7, 5),
            font=self._font(10),
        )
        style.map("App.TEntry", fieldbackground=[("disabled", "#EEF2F6")])
        style.configure(
            "App.TCombobox",
            fieldbackground="#F8FAFC",
            background="#F8FAFC",
            foreground=TEXT,
            arrowcolor=PRIMARY,
            bordercolor=BORDER,
            padding=(6, 4),
            font=self._font(10),
        )
        style.configure(
            "Card.TCheckbutton",
            background=CARD,
            foreground=TEXT,
            font=self._font(9),
            padding=(0, 2),
        )
        style.map(
            "Card.TCheckbutton",
            background=[("active", CARD)],
            foreground=[("disabled", "#8B98A8")],
        )
        style.configure(
            "App.Horizontal.TProgressbar",
            troughcolor="#E2E8F0",
            background=ACCENT,
            bordercolor="#E2E8F0",
            lightcolor=ACCENT,
            darkcolor=ACCENT,
        )

    # ------------------------------------------------------------------ widgets
    def _build_widgets(self) -> None:
        self.root.title(APP_TITLE)
        self.root.configure(bg=BG)
        try:
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        except tk.TclError:
            sw, sh = 1366, 768
        w = min(1180, max(1000, sw - 120))
        h = min(880, max(740, sh - 120))
        x = max(0, (sw - w) // 2)
        y = max(0, (sh - h) // 3)
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.root.minsize(1000, 720)

        self.outer = tk.Frame(self.root, bg=BG)
        self.outer.pack(fill="both", expand=True, padx=24, pady=(16, 10))
        self.outer.grid_columnconfigure(0, weight=1)
        self.outer.grid_rowconfigure(3, weight=1)

        self._build_header()
        self.notice_frame = tk.Frame(
            self.outer, bg=WARN_BG, highlightbackground=WARN_BORDER, highlightthickness=1
        )
        self.notice_frame.grid(row=1, column=0, sticky="ew", pady=(10, 0))
        self.notice_frame.grid_remove()
        self._build_body()
        self._build_action_bar()
        self._build_footer()

    def _build_header(self) -> None:
        header = tk.Frame(self.outer, bg=BG)
        header.grid(row=0, column=0, sticky="ew")
        left = tk.Frame(header, bg=BG)
        left.pack(side="left", anchor="w")
        tk.Label(left, text=APP_TITLE, bg=BG, fg=PRIMARY, font=self._font(20, "bold")).pack(
            anchor="w"
        )
        tk.Label(
            left,
            text="把会议文字稿整理成有原文依据的纪要、决议与待办",
            bg=BG,
            fg=MUTED,
            font=self._font(10),
        ).pack(anchor="w", pady=(2, 0))

        right = tk.Frame(header, bg=BG)
        right.pack(side="right", anchor="e")
        self.provider_status_label = tk.Label(
            right,
            text="未配置模型 API",
            bg=WARN_BG,
            fg=WARN_TEXT,
            font=self._font(9),
            padx=10,
            pady=5,
        )
        self.provider_status_label.pack(side="left", padx=(0, 8))
        self.settings_button = ttk.Button(
            right, text="API 设置", style="Secondary.TButton", command=self.open_settings
        )
        self.settings_button.pack(side="left")

    def _entry(self, parent, variable: tk.StringVar) -> ttk.Entry:
        return ttk.Entry(parent, textvariable=variable, style="App.TEntry")

    def _field(
        self, parent, label: str, variable: tk.StringVar, hint: str = ""
    ) -> ttk.Entry:
        row = tk.Frame(parent, bg=CARD)
        row.pack(fill="x")
        tk.Label(row, text=label, bg=CARD, fg=TEXT, font=self._font(9)).pack(side="left")
        if hint:
            tk.Label(row, text=hint, bg=CARD, fg=MUTED, font=self._font(8)).pack(side="right")
        entry = self._entry(parent, variable)
        entry.pack(fill="x", pady=(3, 7))
        return entry

    def _build_body(self) -> None:
        body = tk.Frame(self.outer, bg=BG)
        body.grid(row=3, column=0, sticky="nsew", pady=(10, 8))
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=54, uniform="panes")
        body.grid_columnconfigure(1, weight=46, uniform="panes")
        self.body = body

        # ------------------------------ left card: source transcript
        left_card = tk.Frame(body, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        left_card.grid(row=0, column=0, sticky="nsew", padx=(0, 7))
        left_inner = tk.Frame(left_card, bg=CARD)
        left_inner.pack(fill="both", expand=True, padx=16, pady=13)
        title_row = tk.Frame(left_inner, bg=CARD)
        title_row.pack(fill="x")
        tk.Label(
            title_row, text="会议文字稿", bg=CARD, fg=PRIMARY, font=self._font(12, "bold")
        ).pack(side="left")
        self.char_label = tk.Label(
            title_row, text="0 字符", bg=CARD, fg=MUTED, font=self._font(8)
        )
        self.char_label.pack(side="right")
        tk.Label(
            left_inner,
            text="粘贴或打开 UTF-8 TXT；可直接编辑。超过 4,000 字符自动分段处理。",
            bg=CARD,
            fg=MUTED,
            font=self._font(9),
        ).pack(anchor="w", pady=(3, 8))

        toolbar = tk.Frame(left_inner, bg=CARD)
        toolbar.pack(fill="x", pady=(0, 8))
        self.open_button = ttk.Button(
            toolbar, text="打开 TXT…", style="Secondary.TButton", command=self.open_txt_file
        )
        self.open_button.pack(side="left")
        self.paste_button = ttk.Button(
            toolbar, text="从剪贴板粘贴", style="Secondary.TButton", command=self.paste_clipboard
        )
        self.paste_button.pack(side="left", padx=(6, 0))
        self.clear_button = ttk.Button(
            toolbar, text="清空", style="Secondary.TButton", command=self.clear_text
        )
        self.clear_button.pack(side="left", padx=(6, 0))

        text_border = tk.Frame(left_inner, bg=BORDER, padx=1, pady=1)
        text_border.pack(fill="both", expand=True)
        self.text_frame = tk.Frame(text_border, bg="#FFFFFF")
        self.text_frame.pack(fill="both", expand=True)
        self.text_scroll = ttk.Scrollbar(self.text_frame, orient="vertical")
        self.text_scroll.pack(side="right", fill="y")
        self.text = tk.Text(
            self.text_frame,
            wrap="word",
            undo=True,
            bg="#FFFFFF",
            fg=TEXT,
            insertbackground=PRIMARY,
            selectbackground="#BBD7F7",
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=11,
            pady=9,
            spacing1=1,
            spacing3=2,
            font=self._font(11),
            yscrollcommand=self.text_scroll.set,
        )
        self.text.pack(side="left", fill="both", expand=True)
        self.text_scroll.configure(command=self.text.yview)
        self.text.bind("<<Modified>>", self._on_text_modified)
        self.text.edit_modified(False)

        # ------------------------------ right card: meeting information
        right_card = tk.Frame(body, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        right_card.grid(row=0, column=1, sticky="nsew", padx=(7, 0))
        right_inner = tk.Frame(right_card, bg=CARD)
        right_inner.pack(fill="both", expand=True, padx=16, pady=13)
        tk.Label(
            right_inner, text="会议信息", bg=CARD, fg=PRIMARY, font=self._font(12, "bold")
        ).pack(anchor="w")
        tk.Label(
            right_inner,
            text="留空将由规则处理；不确定的事实宁可“待定 / 未明确”。",
            bg=CARD,
            fg=MUTED,
            font=self._font(9),
        ).pack(anchor="w", pady=(3, 6))

        self.title_var = tk.StringVar()
        self.date_var = tk.StringVar()
        self.location_var = tk.StringVar()
        self.attendees_var = tk.StringVar()
        self.lang_display_var = tk.StringVar(value=LANG_CHOICES[0])
        self.output_var = tk.StringVar()
        self.summary_var = tk.BooleanVar(value=False)
        self.json_var = tk.BooleanVar(value=False)
        self.evidence_var = tk.BooleanVar(value=False)
        self.demo_var = tk.BooleanVar(value=False)

        self.title_entry = self._field(
            right_inner, "会议标题", self.title_var, "留空：取首行或“会议纪要”"
        )

        row2 = tk.Frame(right_inner, bg=CARD)
        row2.pack(fill="x")
        col_date = tk.Frame(row2, bg=CARD)
        col_date.pack(side="left", fill="x", expand=True, padx=(0, 5))
        col_loc = tk.Frame(row2, bg=CARD)
        col_loc.pack(side="left", fill="x", expand=True, padx=(5, 0))
        self.date_entry = self._field(
            col_date, "会议日期", self.date_var, "留空识别 · YYYY-MM-DD"
        )
        self.location_entry = self._field(col_loc, "地点", self.location_var, "留空识别")

        self.attendees_entry = self._field(
            right_inner, "与会人员", self.attendees_var, "逗号分隔；留空从文字稿识别"
        )

        bottom_row = tk.Frame(right_inner, bg=CARD)
        bottom_row.pack(fill="x")
        lang_col = tk.Frame(bottom_row, bg=CARD)
        lang_col.pack(side="left")
        tk.Label(lang_col, text="输出语言", bg=CARD, fg=TEXT, font=self._font(9)).pack(
            anchor="w"
        )
        self.lang_combo = ttk.Combobox(
            lang_col,
            textvariable=self.lang_display_var,
            values=LANG_CHOICES,
            state="readonly",
            width=13,
            style="App.TCombobox",
            font=self._font(10),
        )
        self.lang_combo.pack(anchor="w", pady=(3, 7))
        out_col = tk.Frame(bottom_row, bg=CARD)
        out_col.pack(side="left", fill="x", expand=True, padx=(14, 0))
        label_row = tk.Frame(out_col, bg=CARD)
        label_row.pack(fill="x")
        tk.Label(
            label_row, text="输出 Word 路径", bg=CARD, fg=TEXT, font=self._font(9)
        ).pack(side="left")
        tk.Label(
            label_row, text=".docx", bg=CARD, fg=MUTED, font=self._font(8)
        ).pack(side="right")
        out_row = tk.Frame(out_col, bg=CARD)
        out_row.pack(fill="x", pady=(3, 7))
        self.output_entry = self._entry(out_row, self.output_var)
        self.output_entry.pack(side="left", fill="x", expand=True)
        self.browse_button = ttk.Button(
            out_row, text="浏览…", style="Secondary.TButton", command=self.browse_output
        )
        self.browse_button.pack(side="left", padx=(6, 0))

        separator = tk.Frame(right_inner, bg=BORDER, height=1)
        separator.pack(fill="x", pady=(3, 7))
        tk.Label(
            right_inner, text="更多选项", bg=CARD, fg=TEXT, font=self._font(9, "bold")
        ).pack(anchor="w", pady=(0, 2))
        options = tk.Frame(right_inner, bg=CARD)
        options.pack(fill="x")
        options.grid_columnconfigure(0, weight=1)
        options.grid_columnconfigure(1, weight=1)
        self.summary_check = ttk.Checkbutton(
            options,
            text="同时生成纯文本版（.txt）",
            variable=self.summary_var,
            style="Card.TCheckbutton",
        )
        self.summary_check.grid(row=0, column=0, sticky="w", pady=1)
        self.json_check = ttk.Checkbutton(
            options,
            text="保存结构化 JSON（.json）",
            variable=self.json_var,
            style="Card.TCheckbutton",
        )
        self.json_check.grid(row=0, column=1, sticky="w", pady=1)
        self.evidence_check = ttk.Checkbutton(
            options,
            text="在 Word 末尾附原文依据",
            variable=self.evidence_var,
            style="Card.TCheckbutton",
        )
        self.evidence_check.grid(row=1, column=0, sticky="w", pady=1)
        self.demo_check = ttk.Checkbutton(
            options,
            text="演示模式（仅内置样例，非真实 AI）",
            variable=self.demo_var,
            command=self._on_demo_toggled,
            style="Card.TCheckbutton",
        )
        self.demo_check.grid(row=1, column=1, sticky="w", pady=1)

    def _build_action_bar(self) -> None:
        bar = tk.Frame(self.outer, bg=BG)
        bar.grid(row=4, column=0, sticky="ew", pady=(0, 2))
        bar.grid_columnconfigure(0, weight=1)
        self.action_bar = bar
        self.action_left = tk.Frame(bar, bg=BG)
        self.action_left.grid(row=0, column=0, sticky="ew")
        self.action_left.grid_columnconfigure(0, weight=1)
        self.status_label = tk.Label(
            self.action_left,
            text="就绪：输入文字稿后点击“生成纪要”。",
            bg=BG,
            fg=MUTED,
            font=self._font(9),
            anchor="w",
            justify="left",
            wraplength=560,
        )
        self.status_label.grid(row=0, column=0, sticky="w")
        self.progress = ttk.Progressbar(
            self.action_left,
            mode="indeterminate",
            length=260,
            style="App.Horizontal.TProgressbar",
        )
        self.progress.grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.progress.grid_remove()

        self.action_right = tk.Frame(bar, bg=BG)
        self.action_right.grid(row=0, column=1, sticky="e", padx=(16, 0))
        self.open_word_button = ttk.Button(
            self.action_right, text="打开 Word", style="Secondary.TButton", command=self.open_last_word
        )
        self.open_folder_button = ttk.Button(
            self.action_right, text="打开文件夹", style="Secondary.TButton", command=self.open_last_folder
        )
        self.generate_button = ttk.Button(
            self.action_right, text="生成纪要", style="Accent.TButton", command=self._on_generate
        )
        self.generate_button.pack(side="right")
        self.action_bar.bind("<Configure>", self._update_status_wrap)
        self.action_right.bind("<Configure>", self._update_status_wrap)

    def _update_status_wrap(self, _event=None) -> None:
        """Keep the status readable without letting it push action buttons off-screen."""

        try:
            available = (
                self.action_bar.winfo_width()
                - self.action_right.winfo_reqwidth()
                - 28
            )
            if self.action_bar.winfo_width() > 50:
                self.status_label.configure(wraplength=max(240, available))
        except tk.TclError:
            pass

    def _build_footer(self) -> None:
        tk.Label(
            self.outer,
            text="AI 辅助初稿 · 请人工核对“待定 / 未明确 / 推定”项后再使用",
            bg=BG,
            fg=MUTED,
            font=self._font(8),
        ).grid(row=5, column=0, pady=(2, 0))

    def _bind_shortcuts(self) -> None:
        self.text.bind("<Control-Return>", lambda _event: (self._on_generate(), "break")[1])
        self.root.bind("<Escape>", lambda _event: None)

    # ------------------------------------------------------------------ status
    def _session_key_for(self, provider: str) -> str | None:
        if self._session_key and self._session_key_provider == provider:
            return self._session_key
        return None

    def _effective_config(self) -> RuntimeConfig:
        return load_runtime_config(
            self.env,
            provider=self.settings.provider,
            model=self.settings.model or None,
            base_url=self.settings.base_url or None,
            api_key=self._session_key_for(self.settings.provider),
        )

    def _state(self) -> tuple[str, str, RuntimeConfig | None]:
        if self._demo_active:
            return "demo", "演示模式｜非真实 AI", None
        try:
            config = self._effective_config()
            validate_runtime_config(config)
            return "ready", f"已配置：{PROVIDER_LABELS.get(config.provider, config.provider)} · {config.model}", config
        except ConfigError as exc:
            return "unconfigured", "未配置模型 API", None

    def _refresh_status(self) -> None:
        state, text, _config = self._state()
        if state == "ready":
            self.provider_status_label.configure(
                text=text, bg="#E3F4EC", fg=SUCCESS
            )
            self.notice_frame.grid_remove()
            return
        if state == "demo":
            self.provider_status_label.configure(
                text=text, bg=DEMO_BG, fg=DEMO_TEXT
            )
            self._show_notice(
                DEMO_BG,
                DEMO_BORDER,
                DEMO_TEXT,
                f"演示模式：已载入内置样例，将使用预置响应；不是真实 AI 整理。",
                [("退出演示", self.exit_demo_mode)],
            )
            return
        # unconfigured
        try:
            self._effective_config()
            reason = "请先完成 API 配置，或使用内置样例体验演示。"
        except ConfigError as exc:
            reason = str(exc)
        self.provider_status_label.configure(text="未配置模型 API", bg=WARN_BG, fg=WARN_TEXT)
        self._show_notice(
            WARN_BG,
            WARN_BORDER,
            WARN_TEXT,
            f"未配置模型 API：{reason}",
            [("配置 API", self.open_settings), ("用内置样例演示", self.enter_demo_mode)],
        )

    def _show_notice(
        self,
        bg: str,
        border: str,
        fg: str,
        text: str,
        actions: list[tuple[str, Callable[[], None]]],
    ) -> None:
        self.notice_frame.configure(bg=bg, highlightbackground=border)
        for child in self.notice_frame.winfo_children():
            child.destroy()
        inner = tk.Frame(self.notice_frame, bg=bg)
        inner.pack(fill="x", padx=12, pady=7)
        tk.Label(
            inner,
            text=text,
            bg=bg,
            fg=fg,
            font=self._font(9),
            anchor="w",
            justify="left",
            wraplength=780,
        ).pack(side="left", fill="x", expand=True)
        for label, command in reversed(actions):
            btn = ttk.Button(inner, text=label, style="Secondary.TButton", command=command)
            btn.pack(side="right", padx=(6, 0))
        self.notice_frame.grid()

    # ------------------------------------------------------------------ basic actions
    def _on_text_modified(self, _event=None) -> None:
        if self.text.edit_modified():
            self._refresh_char_counter()
            self.text.edit_modified(False)

    def _refresh_char_counter(self) -> None:
        raw = self.text.get("1.0", "end-1c")
        text = normalize_transcript(raw)
        self.char_label.configure(text=f"{len(text)} 字符")

    def _set_inline_status(self, text: str, color: str = ERROR) -> None:
        self.status_label.configure(text=text, fg=color)

    def open_txt_file(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root,
            title="选择会议文字稿（UTF-8 .txt）",
            filetypes=[("UTF-8 文本", "*.txt"), ("所有文件", "*.*")],
        )
        if not path:
            return
        try:
            data = Path(path).read_bytes()
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            messagebox.showerror("无法读取文件", "该文件不是有效的 UTF-8 文本，请另存为 UTF-8 后重试。", parent=self.root)
            return
        except OSError as exc:
            messagebox.showerror("无法读取文件", f"读取失败：{exc}", parent=self.root)
            return
        self.text.delete("1.0", "end")
        self.text.insert("1.0", normalize_transcript(text))
        self.text.edit_modified(False)
        self._loaded_path = Path(path)
        self.output_var.set(str(_default_output_path(self._loaded_path)))
        self._last_result = None
        self._refresh_char_counter()
        self._set_inline_status(f"已载入：{Path(path).name}（{len(normalize_transcript(text))} 字符）", MUTED)

    def paste_clipboard(self) -> None:
        try:
            text = read_clipboard_text()
        except MinutesError as exc:
            messagebox.showwarning("无法读取剪贴板", str(exc), parent=self.root)
            return
        if not text or not text.strip():
            messagebox.showwarning("剪贴板为空", "剪贴板中没有可用的文本，请先复制会议文字稿。", parent=self.root)
            return
        self.text.insert("insert", normalize_transcript(text))
        self.text.edit_modified(False)
        self._refresh_char_counter()
        if self._loaded_path is None:
            self.output_var.set(str(_default_output_path()))
        self.text.focus_set()
        self._set_inline_status("已从剪贴板粘贴文字稿。", MUTED)

    def clear_text(self) -> None:
        self.text.delete("1.0", "end")
        self.text.edit_modified(False)
        self._loaded_path = None
        self.output_var.set(str(_default_output_path()))
        self._refresh_char_counter()
        self._set_inline_status("已清空，可重新输入或粘贴文字稿。", MUTED)
        self.text.focus_set()

    def browse_output(self) -> None:
        current = self.output_var.get().strip()
        initial = str(Path(current).expanduser()) if current else str(Path.home())
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="保存会议纪要为 Word",
            defaultextension=".docx",
            initialfile=Path(initial).name if current else "会议纪要.docx",
            initialdir=str(Path(initial).parent) if current else str(Path.home()),
            filetypes=[("Word 文档", "*.docx")],
        )
        if path:
            if not path.lower().endswith(".docx"):
                path += ".docx"
            self.output_var.set(path)

    # ------------------------------------------------------------------ demo mode
    def _on_demo_toggled(self) -> None:
        if self._generating:
            self.demo_var.set(self._demo_active)
            return
        if self.demo_var.get():
            self.enter_demo_mode()
        else:
            self.exit_demo_mode()

    def _lock_for_demo(self, locked: bool) -> None:
        state = "disabled" if locked else "normal"
        self.text.configure(state=state)
        for widget in (self.title_entry, self.date_entry, self.location_entry, self.attendees_entry):
            widget.configure(state=state)
        self.lang_combo.configure(state="disabled" if locked else "readonly")
        for button in (self.open_button, self.paste_button, self.clear_button):
            button.configure(state=state)

    def enter_demo_mode(self) -> None:
        """Explicitly load the bundled sample + preset metadata; never automatic."""

        if self._generating or self._demo_active:
            return
        self._pre_demo_draft = {
            "text": self.text.get("1.0", "end-1c"),
            "title": self.title_var.get(),
            "date": self.date_var.get(),
            "location": self.location_var.get(),
            "attendees": self.attendees_var.get(),
            "lang": self.lang_display_var.get(),
        }
        self._demo_active = True
        self.demo_var.set(True)
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", load_demo_sample_text())
        self.text.edit_modified(False)
        self.title_var.set("")
        self.date_var.set(DEMO_MEETING_DATE.isoformat())
        self.location_var.set(DEMO_LOCATION)
        self.attendees_var.set("")
        self.lang_display_var.set(LANG_CHOICES[0])
        self._lock_for_demo(True)
        self._refresh_char_counter()
        self._refresh_status()
        self._set_inline_status("演示模式：已载入内置样例（预置响应，非真实 AI）。选择输出位置后点击“生成纪要”。", DEMO_TEXT)

    def exit_demo_mode(self) -> None:
        if self._generating or not self._demo_active:
            return
        self._demo_active = False
        self.demo_var.set(False)
        self._lock_for_demo(False)
        draft = self._pre_demo_draft or {}
        self._pre_demo_draft = None
        self.text.delete("1.0", "end")
        self.text.insert("1.0", draft.get("text", ""))
        self.text.edit_modified(False)
        self.title_var.set(draft.get("title", ""))
        self.date_var.set(draft.get("date", ""))
        self.location_var.set(draft.get("location", ""))
        self.attendees_var.set(draft.get("attendees", ""))
        self.lang_display_var.set(draft.get("lang", LANG_CHOICES[0]))
        self._refresh_char_counter()
        self._refresh_status()
        self._set_inline_status("已退出演示模式。", MUTED)

    # ------------------------------------------------------------------ settings API
    def open_settings(self) -> None:
        if self._generating:
            return
        _SettingsDialog(self)

    def apply_settings_from_dialog(
        self,
        provider: str,
        model: str,
        base_url: str,
        new_session_key: str,
        remember_key: bool = True,
    ) -> None:
        provider = normalize_provider(provider)
        if provider == PROVIDER_DEMO:
            self.enter_demo_mode()
            return
        if self._demo_active:
            self.exit_demo_mode()
        self.settings = GuiSettings(provider=provider, model=model.strip(), base_url=base_url.strip())
        self._secret_key_persisted = False
        if new_session_key.strip():
            self._session_key = new_session_key.strip()
            self._session_key_provider = provider
        elif self._session_key_provider != provider and remember_key:
            # Switching provider with a blank key field: reuse that provider's
            # previously remembered key, if any.
            try:
                stored = self._secret_store.get(provider)
            except SecretStoreError as exc:
                stored = None
                self._secret_store_error = str(exc)
            if stored:
                self._session_key = stored
                self._session_key_provider = provider
                self._secret_key_persisted = True
        try:
            save_gui_settings(self.settings, self.settings_path)
        except OSError as exc:
            messagebox.showwarning(
                "设置未能保存",
                f"非敏感设置未能写入磁盘：{exc}\n本次会话内仍然生效。",
                parent=self.root,
            )

        key_for_provider = (
            self._session_key if self._session_key_provider == provider else None
        )
        if remember_key and key_for_provider:
            try:
                self._secret_store.set(provider, key_for_provider)
                self._secret_key_persisted = True
                self._secret_store_error = None
            except SecretStoreError as exc:
                self._secret_store_error = str(exc)
                messagebox.showwarning(
                    "无法记住 API Key",
                    f"{exc}\n本次会话仍可使用该 Key，但下次启动需要重新输入。",
                    parent=self.root,
                )
        elif not remember_key:
            try:
                self._secret_store.delete(provider)
                self._secret_key_persisted = False
                self._secret_store_error = None
            except SecretStoreError as exc:
                self._secret_store_error = str(exc)
                messagebox.showwarning(
                    "无法删除已保存的 API Key",
                    f"{exc}\n可在 Windows 凭据管理器中手动删除 "
                    f"MeetingMinutes:api-key:{provider}。",
                    parent=self.root,
                )

        self._refresh_status()
        config = None
        try:
            config = self._effective_config()
            validate_runtime_config(config)
        except ConfigError as exc:
            self._set_inline_status(f"未配置模型 API：{exc}", WARN_TEXT)
        else:
            if remember_key and self._secret_key_persisted:
                key_note = "API Key 已保存到 Windows 凭据管理器，下次启动无需重输。"
            else:
                key_note = "API Key 仅保存在本次会话内存中，关闭窗口后失效。"
            self._set_inline_status(
                f"API 已就绪：{PROVIDER_LABELS.get(config.provider, config.provider)} · {config.model}。"
                + key_note,
                SUCCESS,
            )

    # ------------------------------------------------------------------ generation
    def _set_generating(self, active: bool) -> None:
        self._generating = active
        self.generate_button.configure(state="disabled" if active else "normal")
        self.settings_button.configure(state="disabled" if active else "normal")
        self.demo_check.configure(state="disabled" if active else "normal")
        if active:
            self.progress.grid()
            self.progress.start(12)
            self.open_word_button.pack_forget()
            self.open_folder_button.pack_forget()
        else:
            self.progress.stop()
            self.progress.grid_remove()

    def _show_result_buttons(self) -> None:
        if not self.open_word_button.winfo_ismapped():
            # Re-pack before the always-rightmost generate button.
            self.open_word_button.pack(side="left", padx=(0, 6))
            self.open_folder_button.pack(side="left", padx=(0, 8))
            self.generate_button.pack_forget()
            self.generate_button.pack(side="right")

    def _on_generate(self) -> None:
        if self._generating:
            return
        text = normalize_transcript(self.text.get("1.0", "end-1c"))
        if not text:
            self._set_inline_status("请先输入或粘贴会议文字稿。", ERROR)
            if not self._demo_active:
                self.text.focus_set()
            return
        try:
            meeting_date = parse_meeting_date(self.date_var.get().strip() or None)
        except InputError as exc:
            self._set_inline_status(str(exc), ERROR)
            self.date_entry.focus_set()
            return
        attendees_raw = self.attendees_var.get().strip()
        attendees = split_attendees(attendees_raw) if attendees_raw else None
        if self._demo_active and attendees is not None and set(attendees) != set(DEMO_ATTENDEES):
            self._set_inline_status("演示模式的预置响应只对应内置样例的与会人名单。", ERROR)
            return
        output_raw = self.output_var.get().strip()
        if not output_raw:
            self._set_inline_status("请填写输出 Word 路径。", ERROR)
            self.output_entry.focus_set()
            return
        try:
            output_path = ensure_docx_path(Path(output_raw).expanduser())
        except InputError as exc:
            self._set_inline_status(str(exc), ERROR)
            self.output_entry.focus_set()
            return
        if not output_path.is_absolute():
            output_path = (Path.cwd() / output_path).resolve()
        want_summary = bool(self.summary_var.get())
        want_json = bool(self.json_var.get())
        try:
            derived_txt, derived_json = derive_sidecar_paths(output_path)
        except InputError as exc:
            self._set_inline_status(str(exc), ERROR)
            return
        summary_path = derived_txt if want_summary else None
        json_path = derived_json if want_json else None

        output_notice = ""
        try:
            safe_output = find_writable_output_path(
                output_path, summary_path=summary_path, json_path=json_path
            )
        except InputError as exc:
            self._set_inline_status(str(exc), ERROR)
            self.output_entry.focus_set()
            return
        if safe_output != output_path:
            original_name = output_path.name
            output_path = safe_output
            self.output_var.set(str(output_path))
            derived_txt, derived_json = derive_sidecar_paths(output_path)
            summary_path = derived_txt if want_summary else None
            json_path = derived_json if want_json else None
            output_notice = (
                f"原输出文件“{original_name}”正被占用或不可写，"
                f"已自动改用“{output_path.name}”。"
            )

        request = GenerationRequest(
            text=text,
            title=self.title_var.get().strip() or None,
            meeting_date=meeting_date,
            attendees=attendees,
            language=LANG_BY_DISPLAY.get(self.lang_display_var.get(), "zh"),
            location=self.location_var.get().strip() or None,
        )

        if self._demo_active:
            config = load_runtime_config(self.env, provider=PROVIDER_DEMO)
            provider: ModelProvider = DemoProvider()
        else:
            try:
                config = self._effective_config()
                provider = self._provider_factory(config)
            except ConfigError as exc:
                self._set_inline_status(f"未配置模型 API：{exc}", WARN_TEXT)
                self._refresh_status()
                return

        service = MinutesService(provider, limits=config.limits)
        include_evidence = bool(self.evidence_var.get())
        self._output_notice = output_notice or None
        self._set_generating(True)
        starting_status = "正在调用模型整理文字稿…请稍候（多段长稿会更久）。"
        if output_notice:
            starting_status = f"{output_notice}{starting_status}"
        self._set_inline_status(starting_status, WARN_TEXT if output_notice else PRIMARY)
        self._result_queue = queue.Queue()
        result_queue = self._result_queue

        def worker() -> None:
            try:
                outcome = service.generate(request)
                paths = write_outputs(
                    outcome,
                    output_path,
                    summary_path=summary_path,
                    json_path=json_path,
                    include_evidence=include_evidence,
                )
            except AIFailure as exc:
                try:
                    metadata = exc.metadata or service.resolve_metadata(
                        text, request, demo=self._demo_active
                    )
                    fallback = render_failure_docx(
                        output_path,
                        metadata=metadata,
                        original_text=text,
                        reason=str(exc.reason),
                    )
                except PermissionError as fallback_exc:  # pragma: no cover - rare I/O path
                    result_queue.put(
                        (
                            "error",
                            "AI 整理失败，且降级 Word 无法写入（可能被 Word 等程序占用或没有写入权限）："
                            f"{fallback_exc.filename or output_path}",
                        )
                    )
                    return
                except Exception as fallback_exc:  # pragma: no cover - rare I/O path
                    result_queue.put(("error", f"AI 整理失败，且写入降级文档失败：{fallback_exc}"))
                    return
                result_queue.put(("ai_failed", str(exc.reason), fallback))
            except PermissionError as exc:
                result_queue.put(
                    (
                        "error",
                        f"无法写入输出文件：{exc.filename or output_path}\n"
                        "文件可能正被 Word 等程序占用或没有写入权限，请关闭占用程序或更换输出路径后重试。",
                    )
                )
            except MinutesError as exc:
                result_queue.put(("error", str(exc)))
            except OSError as exc:
                result_queue.put(("error", f"写入或读取文件失败：{exc}"))
            except Exception as exc:  # keep the GUI alive and report something actionable
                result_queue.put(("error", f"未预期错误：{type(exc).__name__}: {exc}"))
            else:
                result_queue.put(("ok", outcome, paths))

        threading.Thread(target=worker, name="minutes-generation", daemon=True).start()
        self.root.after(80, self._poll_generation)

    def _poll_generation(self) -> None:
        try:
            result = self._result_queue.get_nowait()
        except queue.Empty:
            if self._generating:
                self.root.after(80, self._poll_generation)
            return
        kind = result[0]
        if kind == "ok":
            self._finish_success(result[1], result[2])
        elif kind == "ai_failed":
            self._finish_ai_failed(result[1], result[2])
        else:
            self._finish_error(result[1])

    def _finish_success(self, outcome: GenerationOutcome, paths: OutputPaths) -> None:
        self._set_generating(False)
        self._last_result = paths.docx
        self._show_result_buttons()
        output_notice = self._output_notice or ""
        self._output_notice = None
        counts = outcome.counts()
        extras: list[str] = []
        if paths.summary is not None:
            extras.append(paths.summary.name)
        if paths.json is not None:
            extras.append(paths.json.name)
        prefix = "演示模式（预置响应，非真实 AI）完成" if outcome.demo else "已完成"
        message = (
            f"{prefix}：{paths.docx.name}｜核心讨论 {counts['discussion']} · 决议 {counts['decisions']} · "
            f"待办 {counts['todos']}｜待定负责人 {counts['owner_pending']} 项 · "
            f"截止日期未明确 {counts['due_unclear']} 项（推定 {counts['due_inferred']} 项）"
        )
        if extras:
            message += "｜同时生成：" + "、".join(extras)
        if output_notice:
            message = output_notice + " " + message
        self._set_inline_status(message, SUCCESS)
        self.root.update_idletasks()

    def _finish_ai_failed(self, reason: str, fallback: Path) -> None:
        self._set_generating(False)
        self._last_result = fallback
        self._show_result_buttons()
        output_notice = self._output_notice or ""
        self._output_notice = None
        self._set_inline_status(
            f"{output_notice} AI 整理失败，已生成含完整原文的降级 Word，请人工处理：{fallback.name}".strip(),
            ERROR,
        )
        messagebox.showwarning(
            "AI 整理失败",
            f"{reason}\n\n已生成包含完整原文的降级 Word，请人工处理：\n{fallback}",
            parent=self.root,
        )

    def _finish_error(self, message: str) -> None:
        self._set_generating(False)
        self._output_notice = None
        self._set_inline_status(f"生成失败：{message}", ERROR)
        messagebox.showerror("无法生成纪要", message, parent=self.root)

    def open_last_word(self) -> None:
        if self._last_result and self._last_result.exists():
            try:
                _open_path(self._last_result)
            except OSError as exc:
                messagebox.showwarning("无法打开文件", str(exc), parent=self.root)

    def open_last_folder(self) -> None:
        if self._last_result and self._last_result.exists():
            try:
                if os.name == "nt":
                    subprocess.Popen(["explorer", "/select,", str(self._last_result)])
                else:
                    _open_path(self._last_result.parent)
            except OSError as exc:
                messagebox.showwarning("无法打开文件夹", str(exc), parent=self.root)

    def _on_close(self) -> None:
        if self._generating:
            if not messagebox.askyesno(
                "仍在生成",
                "纪要仍在生成中，现在关闭窗口将中断本次任务。确定要关闭吗？",
                parent=self.root,
            ):
                return
        self.root.destroy()


class _SettingsDialog(tk.Toplevel):
    def __init__(self, app: MinutesApp) -> None:
        super().__init__(app.root)
        self.app = app
        self.title("API 设置")
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(app.root)
        try:
            self.grab_set()
        except tk.TclError:
            pass
        current = next(
            (label for key, label in PROVIDER_CHOICES if key == app.settings.provider),
            "Anthropic",
        )
        self.provider_var = tk.StringVar(value=current)
        self.model_var = tk.StringVar(value=app.settings.model)
        self.base_url_var = tk.StringVar(value=app.settings.base_url)
        self.key_var = tk.StringVar()
        self.remember_var = tk.BooleanVar(value=True)

        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True, padx=20, pady=18)
        tk.Label(
            outer, text="模型 API 设置", bg=BG, fg=PRIMARY, font=app._font(15, "bold")
        ).pack(anchor="w")
        tk.Label(
            outer,
            text="非敏感设置保存到 %APPDATA%\\MeetingMinutes\\settings.json。\n"
            "API Key 默认保存到 Windows 凭据管理器（仅当前 Windows 用户可读），\n"
            "不写入 settings.json、日志、文档或任何普通文本文件。",
            bg=BG,
            fg=MUTED,
            font=app._font(9),
            justify="left",
        ).pack(anchor="w", pady=(4, 12))

        form = tk.Frame(outer, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        form.pack(fill="x")
        inner = tk.Frame(form, bg=CARD)
        inner.pack(fill="x", padx=14, pady=12)

        tk.Label(inner, text="提供方", bg=CARD, fg=TEXT, font=app._font(9)).pack(anchor="w")
        self.provider_combo = ttk.Combobox(
            inner,
            textvariable=self.provider_var,
            values=[label for _, label in PROVIDER_CHOICES],
            state="readonly",
            style="App.TCombobox",
            font=app._font(10),
        )
        self.provider_combo.pack(fill="x", pady=(3, 8))

        self.model_entry = app._field(
            inner, "模型 ID（必填）", self.model_var, "以账号可用模型为准"
        )
        self.base_url_entry = app._field(
            inner,
            "Base URL",
            self.base_url_var,
            "Anthropic 可留空；兼容端点仅域名自动补 /v1",
        )
        tk.Label(
            inner, text="API Key（密码掩码）", bg=CARD, fg=TEXT, font=app._font(9)
        ).pack(anchor="w")
        key_row = tk.Frame(inner, bg=CARD)
        key_row.pack(fill="x", pady=(3, 2))
        self.key_entry = ttk.Entry(
            key_row, textvariable=self.key_var, show="*", style="App.TEntry"
        )
        self.key_entry.pack(fill="x")
        tk.Label(
            inner,
            text="留空则使用已记住的、环境变量或本次会话已有的同提供方密钥。",
            bg=CARD,
            fg=MUTED,
            font=app._font(8),
        ).pack(anchor="w")
        self.remember_key_check = ttk.Checkbutton(
            inner,
            text="记住 API Key（Windows 凭据管理器；下次启动无需重输）",
            variable=self.remember_var,
            style="Card.TCheckbutton",
        )
        self.remember_key_check.pack(anchor="w", pady=(6, 0))
        tk.Label(
            inner,
            text="取消勾选并保存会删除已记住的 Key；本次会话仍可使用刚输入的 Key。",
            bg=CARD,
            fg=MUTED,
            font=app._font(8),
        ).pack(anchor="w")

        btns = tk.Frame(outer, bg=BG)
        btns.pack(fill="x", pady=(14, 0))
        ttk.Button(btns, text="取消", style="Secondary.TButton", command=self.destroy).pack(
            side="right"
        )
        self.save_button = ttk.Button(
            btns, text="保存并应用", style="Accent.TButton", command=self._save
        )
        self.save_button.pack(side="right", padx=(0, 8))
        self.bind("<Return>", lambda _e: self._save())
        self.bind("<Escape>", lambda _e: self.destroy())
        self.after(10, self._center)

    def _center(self) -> None:
        self.update_idletasks()
        parent = self.app.root
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - self.winfo_width()) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - self.winfo_height()) // 4)
        self.geometry(f"+{x}+{y}")
        self.key_entry.focus_set()

    def _save(self) -> None:
        label = self.provider_var.get()
        provider = next((key for key, text in PROVIDER_CHOICES if text == label), None)
        if provider is None:
            messagebox.showwarning("提供方无效", "请选择一个模型提供方。", parent=self)
            return
        if provider == PROVIDER_DEMO:
            self.destroy()
            self.app.enter_demo_mode()
            return
        model = self.model_var.get().strip()
        base = self.base_url_var.get().strip()
        if not model:
            messagebox.showwarning("缺少模型 ID", "请填写模型 ID。", parent=self)
            self.model_entry.focus_set()
            return
        if provider == PROVIDER_OPENAI:
            if not base:
                messagebox.showwarning(
                    "缺少 Base URL", "OpenAI 兼容端点必须填写 Base URL。", parent=self
                )
                self.base_url_entry.focus_set()
                return
            if not base.startswith(("http://", "https://")):
                messagebox.showwarning(
                    "Base URL 无效", "Base URL 必须以 http:// 或 https:// 开头。", parent=self
                )
                self.base_url_entry.focus_set()
                return
        if provider == PROVIDER_ANTHROPIC and base and not base.startswith(
            ("http://", "https://")
        ):
            messagebox.showwarning(
                "Base URL 无效", "Base URL 必须以 http:// 或 https:// 开头。", parent=self
            )
            self.base_url_entry.focus_set()
            return
        new_key = self.key_var.get().strip()
        self.app.apply_settings_from_dialog(
            provider, model, base, new_key, remember_key=bool(self.remember_var.get())
        )
        self.destroy()


def main() -> int:
    _enable_windows_dpi_awareness()
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        print(f"无法启动图形界面：{exc}", file=sys.stderr)
        return 1
    MinutesApp(root)
    root.mainloop()
    return 0
