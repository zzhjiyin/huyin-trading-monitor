# -*- coding: utf-8 -*-
"""
AG2606 dashboard GUI.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

BASE_DIR = os.path.dirname(__file__)
STATE_PATH = os.path.join(BASE_DIR, "ag_realtime_state.json")
MACRO_STATE_PATH = os.path.join(BASE_DIR, "macro_news_state.json")
LOG_PATH = os.path.join(BASE_DIR, "ag_realtime_signaler.log")
LOG_DIR = os.path.join(BASE_DIR, "logs")

BG = "#f5f5f7"
CARD_BG = "#ffffff"
TEXT = "#111111"
MUTED = "#6e6e73"
BORDER = "#d2d2d7"
GREEN = "#16a34a"
RED = "#dc2626"
BLUE = "#2563eb"
AMBER = "#d97706"
SLATE = "#475569"

def u(text: str) -> str:
    try:
        return text.encode("ascii").decode("unicode_escape")
    except UnicodeEncodeError:
        return text

def load_state() -> dict:
    if not os.path.exists(STATE_PATH):
        return {}
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def load_macro_state() -> dict:
    if not os.path.exists(MACRO_STATE_PATH):
        return {}
    try:
        with open(MACRO_STATE_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def tail_log(path: str, max_lines: int = 120) -> list[str]:
    if not os.path.exists(path):
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        return [line.rstrip("\n") for line in lines[-max_lines:]]
    except Exception:
        return []


def current_log_path() -> str:
    today = dt.date.today().strftime("%Y-%m-%d")
    daily_path = os.path.join(LOG_DIR, f"ag_realtime_signaler_{today}.log")
    if os.path.exists(daily_path):
        return daily_path
    return LOG_PATH

def latest_session_lines(lines: list[str], marker: str) -> list[str]:
    if not lines:
        return []
    start_index = 0
    for idx in range(len(lines) - 1, -1, -1):
        if marker in lines[idx] and "===" in lines[idx]:
            start_index = idx
            break
    return lines[start_index:]

class InfoCard(tk.Frame):
    def __init__(self, master, title: str, value: str = "-", accent: str = BLUE):
        super().__init__(master, bg=CARD_BG, highlightbackground=BORDER, highlightthickness=1, bd=0)
        self.configure(padx=18, pady=16)
        self.title_label = tk.Label(self, text=title, bg=CARD_BG, fg=MUTED)
        self.title_label.pack(anchor="w")
        self.value_label = tk.Label(self, text=value, bg=CARD_BG, fg=accent)
        self.value_label.pack(anchor="w", pady=(8, 0))

    def update_value(self, value: str, accent: str | None = None):
        self.value_label.config(text=value)
        if accent:
            self.value_label.config(fg=accent)

class AGMonitorGUI:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("AG2606 Dashboard")
        self.root.geometry("900x1180")
        self.root.minsize(760, 920)
        self.root.configure(bg=BG)
        self.header_font = tkfont.Font(family="Microsoft YaHei UI", size=24, weight="bold")
        self.sub_font = tkfont.Font(family="Microsoft YaHei UI", size=10)
        self.card_title_font = tkfont.Font(family="Microsoft YaHei UI", size=10)
        self.card_value_font = tkfont.Font(family="Microsoft YaHei UI", size=20, weight="bold")
        self.panel_title_font = tkfont.Font(family="Microsoft YaHei UI", size=14, weight="bold")
        self.body_font = tkfont.Font(family="Microsoft YaHei UI", size=10)
        self.body_bold_font = tkfont.Font(family="Microsoft YaHei UI", size=11, weight="bold")
        self.badge_font = tkfont.Font(family="Microsoft YaHei UI", size=10, weight="bold")
        self.badge_value_font = tkfont.Font(family="Microsoft YaHei UI", size=12, weight="bold")
        self.log_font = tkfont.Font(family="Consolas", size=10)
        self._last_scale_bucket = None

        self._build_style()
        self._build_widgets()
        self.refresh_once()
        self.root.bind("<Configure>", self._on_resize)
        self.root.after(5000, self.auto_refresh)

    def _build_style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=TEXT, font=self.body_font)
        style.configure("Header.TLabel", background=BG, foreground=TEXT, font=self.header_font)
        style.configure("Sub.TLabel", background=BG, foreground=MUTED, font=self.sub_font)

    def _build_widgets(self):
        container = ttk.Frame(self.root, padding=20)
        container.pack(fill="both", expand=True)

        header = ttk.Frame(container)
        header.pack(fill="x", pady=(0, 16))
        ttk.Label(header, text="AG2606 Signal Dashboard", style="Header.TLabel").pack(anchor="w")
        self.header_sub = ttk.Label(header, text=u("\u5b9e\u65f6\u4ed3\u4f4d\u3001\u5206\u949f\u4fe1\u53f7\u3001\u5b8f\u89c2\u65b0\u95fb\u5206\u548c\u65e5\u5fd7"), style="Sub.TLabel")
        self.header_sub.pack(anchor="w", pady=(4, 0))

        cards = tk.Frame(container, bg=BG)
        cards.pack(fill="x", pady=(0, 16))
        for col in range(2):
            cards.grid_columnconfigure(col, weight=1)

        self.card_price = InfoCard(cards, u("\u6700\u65b0\u4ef7"), "-", BLUE)
        self.card_price.grid(row=0, column=0, sticky="nsew", padx=(0, 10), pady=(0, 10))
        self.card_pos = InfoCard(cards, u("\u6301\u4ed3"), u("0 \u624b"), TEXT)
        self.card_pos.grid(row=0, column=1, sticky="nsew", padx=(10, 0), pady=(0, 10))
        self.card_macro_bias = InfoCard(cards, u("\u5b8f\u89c2\u504f\u5411"), u("\u4e2d\u6027"), AMBER)
        self.card_macro_bias.grid(row=1, column=0, sticky="nsew", padx=(0, 10))
        self.card_macro_score = InfoCard(cards, u("\u5b8f\u89c2\u5206\u6570"), "0.0", BLUE)
        self.card_macro_score.grid(row=1, column=1, sticky="nsew", padx=(10, 0))
        for card in (self.card_price, self.card_pos, self.card_macro_bias, self.card_macro_score):
            card.title_label.configure(font=self.card_title_font)
            card.value_label.configure(font=self.card_value_font)

        content = tk.Frame(container, bg=BG)
        content.pack(fill="both", expand=True)
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(0, weight=0)
        content.grid_rowconfigure(1, weight=3)
        content.grid_rowconfigure(2, weight=2)

        self.detail_card = self._make_panel(content, u("\u4ea4\u6613\u72b6\u6001"))
        self.detail_card.grid(row=0, column=0, sticky="nsew", pady=(0, 10))
        self.detail_body = tk.Frame(self.detail_card, bg=CARD_BG)
        self.detail_body.pack(fill="both", expand=True, padx=18, pady=(0, 18))
        self.detail_body.grid_columnconfigure(0, weight=1)
        self.detail_body.grid_columnconfigure(1, weight=1)
        for row_idx in range(4):
            self.detail_body.grid_rowconfigure(row_idx, weight=1)

        self.detail_labels = {}
        detail_keys = [
            (u("\u5408\u7ea6"), "contract_label"),
            (u("\u6700\u65b0 K \u7ebf"), "last_bar_time"),
            (u("\u72b6\u6001\u66f4\u65b0\u65f6\u95f4"), "last_update"),
            (u("\u5165\u573a\u4ef7"), "entry_price"),
            (u("\u6301\u4ed3\u6781\u503c"), "position_extreme"),
            (u("\u51b7\u5374 bars"), "cooldown_remaining"),
            (u("\u5b8f\u89c2\u5237\u65b0\u65f6\u95f4"), "macro_last_refresh"),
            (u("\u5b8f\u89c2\u9519\u8bef"), "macro_error"),
        ]
        for idx, (label_text, key) in enumerate(detail_keys):
            row = tk.Frame(self.detail_body, bg=CARD_BG)
            row.grid(
                row=idx // 2,
                column=idx % 2,
                sticky="nsew",
                padx=(0 if idx % 2 == 0 else 12, 12 if idx % 2 == 0 else 0),
                pady=4,
            )
            label = tk.Label(row, text=label_text, bg=CARD_BG, fg=MUTED, font=self.body_font)
            label.pack(anchor="w")
            value = tk.Label(row, text="-", bg=CARD_BG, fg=TEXT, font=self.body_bold_font)
            value.pack(anchor="w", pady=(3, 0))
            self.detail_labels[key] = value

        self.macro_card = self._make_panel(content, u("\u5b8f\u89c2\u65b0\u95fb"))
        self.macro_card.grid(row=1, column=0, sticky="nsew", pady=(0, 10))
        self.macro_factor_row = tk.Frame(self.macro_card, bg=CARD_BG)
        self.macro_factor_row.pack(fill="x", padx=18, pady=(0, 10))
        self.macro_factor_row.grid_columnconfigure(0, weight=1)
        self.macro_factor_row.grid_columnconfigure(1, weight=1)

        self.slv_card = tk.Frame(self.macro_factor_row, bg="#f8fafc", highlightbackground=BORDER, highlightthickness=1, bd=0)
        self.slv_card.grid(row=0, column=0, sticky="ew", padx=(0, 8))
        self.slv_title = tk.Label(self.slv_card, text="SLV 持仓因子", bg="#f8fafc", fg=MUTED, font=self.badge_font)
        self.slv_title.pack(anchor="w", padx=14, pady=(12, 4))
        self.slv_value = tk.Label(self.slv_card, text="● 中性 0.000", bg="#f8fafc", fg=SLATE, font=self.badge_value_font)
        self.slv_value.pack(anchor="w", padx=14, pady=(0, 4))
        self.slv_tonnes = tk.Label(self.slv_card, text="-", bg="#f8fafc", fg=TEXT, font=self.body_bold_font)
        self.slv_tonnes.pack(anchor="w", padx=14, pady=(0, 2))
        self.slv_hint = tk.Label(self.slv_card, text="最近没有明确持仓变化线索", bg="#f8fafc", fg=MUTED, font=self.body_font)
        self.slv_hint.pack(anchor="w", padx=14, pady=(0, 12))

        self.news_score_card = tk.Frame(self.macro_factor_row, bg="#f8fafc", highlightbackground=BORDER, highlightthickness=1, bd=0)
        self.news_score_card.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        self.news_score_title = tk.Label(self.news_score_card, text="新闻主分", bg="#f8fafc", fg=MUTED, font=self.badge_font)
        self.news_score_title.pack(anchor="w", padx=14, pady=(12, 4))
        self.news_score_value = tk.Label(self.news_score_card, text="0.000", bg="#f8fafc", fg=BLUE, font=self.badge_value_font)
        self.news_score_value.pack(anchor="w", padx=14, pady=(0, 4))
        self.news_score_hint = tk.Label(self.news_score_card, text="不含 SLV 持仓补充分", bg="#f8fafc", fg=MUTED, font=self.body_font)
        self.news_score_hint.pack(anchor="w", padx=14, pady=(0, 12))

        self.macro_text_frame = tk.Frame(self.macro_card, bg=CARD_BG)
        self.macro_text_frame.pack(fill="both", expand=True, padx=18, pady=(0, 18))
        self.macro_scroll = ttk.Scrollbar(self.macro_text_frame, orient="vertical")
        self.macro_scroll.pack(side="right", fill="y")
        self.macro_text = tk.Text(
            self.macro_text_frame,
            wrap="word",
            bg=CARD_BG,
            fg=TEXT,
            relief="flat",
            font=self.body_font,
            insertbackground=TEXT,
            yscrollcommand=self.macro_scroll.set,
        )
        self.macro_text.pack(side="left", fill="both", expand=True)
        self.macro_scroll.config(command=self.macro_text.yview)
        self.macro_text.configure(state="disabled")
        self.macro_text.bind("<MouseWheel>", lambda event: self._on_mousewheel(event, self.macro_text))

        self.log_card = self._make_panel(content, u("\u8fd0\u884c\u65e5\u5fd7"))
        self.log_card.grid(row=2, column=0, sticky="nsew")
        self.log_text = tk.Text(self.log_card, wrap="none", bg=CARD_BG, fg=TEXT, relief="flat", font=self.log_font, insertbackground=TEXT)
        self.log_text.pack(fill="both", expand=True, padx=18, pady=(0, 18))
        self.log_text.configure(state="disabled")

    def _make_panel(self, master, title: str) -> tk.Frame:
        panel = tk.Frame(master, bg=CARD_BG, highlightbackground=BORDER, highlightthickness=1, bd=0)
        header = tk.Frame(panel, bg=CARD_BG)
        header.pack(fill="x", padx=18, pady=(16, 12))
        tk.Label(header, text=title, bg=CARD_BG, fg=TEXT, font=self.panel_title_font).pack(anchor="w")
        return panel

    def _bias_color(self, bias: str) -> str:
        if u("\u504f\u591a") in bias:
            return GREEN
        if u("\u504f\u7a7a") in bias:
            return RED
        return AMBER

    def _set_text(self, widget: tk.Text, value: str):
        widget.configure(state="normal")
        widget.delete("1.0", tk.END)
        widget.insert(tk.END, value)
        widget.configure(state="disabled")

    def _on_mousewheel(self, event, widget):
        widget.yview_scroll(int(-event.delta / 120), "units")

    def _on_resize(self, event):
        if event.widget is not self.root:
            return
        width = max(event.width, 900)
        bucket = width // 80
        if bucket == self._last_scale_bucket:
            return
        self._last_scale_bucket = bucket

        header_size = 20 if width < 1050 else 24 if width < 1350 else 28
        card_value_size = 15 if width < 1050 else 20 if width < 1350 else 24
        panel_title_size = 12 if width < 1050 else 14 if width < 1350 else 16
        body_size = 8 if width < 1050 else 10 if width < 1350 else 11
        body_bold_size = body_size + 1
        log_size = 8 if width < 1050 else 10 if width < 1350 else 11

        self.header_font.configure(size=header_size)
        self.sub_font.configure(size=max(body_size, 9))
        self.card_title_font.configure(size=body_size)
        self.card_value_font.configure(size=card_value_size)
        self.panel_title_font.configure(size=panel_title_size)
        self.body_font.configure(size=body_size)
        self.body_bold_font.configure(size=body_bold_size)
        self.badge_font.configure(size=body_size)
        self.badge_value_font.configure(size=body_bold_size + 1)
        self.log_font.configure(size=log_size)
        pad_x = 10 if width < 1050 else 14 if width < 1350 else 18
        pad_y = 6 if width < 1050 else 8
        self.macro_text.configure(padx=pad_x, pady=pad_y)
        self.log_text.configure(padx=pad_x, pady=pad_y)

    def _slv_visual(self, bias: str, score: float) -> tuple[str, str]:
        if "偏多" in bias or score >= 1.5:
            return "▲ 增持", GREEN
        if "偏空" in bias or score <= -1.5:
            return "▼ 减持", RED
        return "● 中性", SLATE

    def refresh_once(self):
        state = load_state()
        macro_state = load_macro_state()
        now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        contract = state.get("contract_label", "AG2606")
        label_last_refresh = u("\\u6700\\u540e\\u5237\\u65b0")
        label_dashboard = u("\\u7b80\\u7ea6\\u76d1\\u63a7\\u9762\\u677f")
        self.header_sub.config(
            text=f"{contract} | {label_last_refresh} {now} | {label_dashboard}"
        )

        last_close = state.get("last_close")
        pos = state.get("position", state.get("pos", 0))
        macro = macro_state or {}
        macro_bias = str(macro.get("bias", u("\\u4e2d\\u6027")))
        macro_score = float(macro.get("score", 0.0) or 0.0)
        macro_news_score = float(macro.get("news_score", macro_score) or 0.0)
        slv_score = float(macro.get("slv_inventory_score", 0.0) or 0.0)
        slv_bias = str(macro.get("slv_inventory_bias", u("\\u4e2d\\u6027")))
        slv_summary = str(macro.get("slv_inventory_summary", "最近没有明确的SLV持仓变化线索。"))
        slv_current = macro.get("slv_inventory_current")
        slv_previous = macro.get("slv_inventory_previous")
        slv_change = macro.get("slv_inventory_change")
        slv_change_pct = macro.get("slv_inventory_change_pct")
        slv_date = macro.get("slv_inventory_date") or "-"
        unit_hand = u("\\u624b")
        label_news_count = u("\\u65b0\\u95fb\\u6570")
        label_bullish = u("\\u5229\\u591a\\u7126\\u70b9")
        label_bearish = u("\\u5229\\u7a7a\\u7126\\u70b9")
        label_none = u("\\u6682\\u65e0")
        label_no_logs = u("\\u6682\\u65e0\\u65e5\\u5fd7\\u8f93\\u51fa\\u3002")

        market_status = state.get("market_status", "idle")
        if market_status == "no_intraday_data":
            self.card_price.update_value("休市中", AMBER)
        else:
            self.card_price.update_value("-" if last_close is None else f"{float(last_close):.0f}", BLUE)
        self.card_pos.update_value(f"{pos} {unit_hand}", TEXT)
        self.card_macro_bias.update_value(macro_bias, self._bias_color(macro_bias))
        self.card_macro_score.update_value(f"{macro_score:.3f}", BLUE)

        slv_icon, slv_color = self._slv_visual(slv_bias, slv_score)
        self.slv_value.config(text=f"{slv_icon} {slv_score:+.3f}", fg=slv_color)
        if slv_current is not None and slv_previous is not None and slv_change is not None:
            self.slv_tonnes.config(text=f"{slv_date} | {float(slv_current):,.2f} 吨")
            self.slv_hint.config(
                text=f"前值 {float(slv_previous):,.2f} 吨 | 变动 {float(slv_change):+,.2f} 吨 ({float(slv_change_pct or 0.0):+.3f}%)"
            )
        else:
            self.slv_tonnes.config(text="-")
            self.slv_hint.config(text=slv_summary[:96])
        self.news_score_value.config(text=f"{macro_news_score:.3f}", fg=BLUE)

        fields = {
            "contract_label": contract,
            "last_bar_time": state.get("last_bar_time") or "-",
            "last_update": state.get("last_update") or "-",
            "entry_price": state.get("entry_price") if state.get("entry_price") is not None else "-",
            "position_extreme": state.get("highest_since_entry")
            if state.get("position", state.get("pos", 0)) > 0
            else state.get("lowest_since_entry")
            if state.get("position", state.get("pos", 0)) < 0
            else "-",
            "cooldown_remaining": state.get("cooldown_remaining", 0),
            "macro_last_refresh": macro.get("last_refresh") or "-",
            "macro_error": macro.get("error") or u("\\u65e0"),
        }
        for key, label in self.detail_labels.items():
            label.config(text=str(fields.get(key, "-")))

        macro_summary = macro.get("summary") or u("\\u5c1a\\u672a\\u751f\\u6210\\u5b8f\\u89c2\\u65b0\\u95fb\\u6458\\u8981\\u3002")
        bullish = macro.get("top_bullish_titles", []) or []
        bearish = macro.get("top_bearish_titles", []) or []
        slv_titles = macro.get("slv_inventory_titles", []) or []
        macro_lines = [macro_summary, "", f"{label_news_count}: {macro.get('news_count', 0)}"]
        if slv_current is not None and slv_previous is not None and slv_change is not None:
            macro_lines.extend(
                [
                    "",
                    "SLV 每日持仓:",
                    f"- 日期: {slv_date}",
                    f"- 当前: {float(slv_current):,.2f} 吨",
                    f"- 前一日: {float(slv_previous):,.2f} 吨",
                    f"- 变动: {float(slv_change):+,.2f} 吨 ({float(slv_change_pct or 0.0):+.3f}%)",
                ]
            )
        if slv_titles:
            macro_lines.extend(["", "SLV 持仓线索:"])
            macro_lines.extend([f"- {item}" for item in slv_titles])
        macro_lines.extend(["", f"{label_bullish}:"])
        macro_lines.extend([f"- {item}" for item in bullish] or [f"- {label_none}"])
        macro_lines.extend(["", f"{label_bearish}:"])
        macro_lines.extend([f"- {item}" for item in bearish] or [f"- {label_none}"])
        self._set_text(self.macro_text, "\n".join(macro_lines))

        logs = latest_session_lines(tail_log(current_log_path(), max_lines=240), contract)
        self._set_text(
            self.log_text,
            "\n".join(logs) if logs else label_no_logs,
        )

    def auto_refresh(self):
        try:
            self.refresh_once()
        finally:
            self.root.after(5000, self.auto_refresh)

def main() -> None:
    root = tk.Tk()
    AGMonitorGUI(root)
    root.mainloop()

if __name__ == "__main__":
    main()
