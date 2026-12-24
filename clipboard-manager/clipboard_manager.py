#!/usr/bin/env python3
"""Менеджер буфера обміну з пресетами — аналог Win+V.

Три колонки: категорії · записи вибраної категорії · форматування (заглушка).

* Автоматично запам'ятовує скопійований текст в «Історію буфера» (окремий файл).
* Свої копіпасти складаються в категорії; усе це лежить у файлі-ПРЕСЕТІ, з яким
  програма працює напряму (відкрити / зберегти як / імпортувати інший пресет).
* Клік по запису — текст одразу копіюється в буфер обміну; запис можна перетягнути в категорію.
* Ctrl+X (налаштовується) відкриває/ховає вікно; програма живе в треї.

Запуск:  python clipboard_manager.py
"""

from __future__ import annotations

import colorsys
import copy
import math
import os
import re
import time

_T0 = time.perf_counter()          # початок імпорту модуля — точка відліку для --timing
_TIMING = os.environ.get("CLIPBOARD_MEMORY_TIMING") == "1"   # або прапорець --timing
_MARKS: list[tuple[str, float, float]] = []


def _mark(name: str) -> None:
    """Мітка стадії запуску (для --timing). Коли вимір вимкнено — це одна перевірка прапора."""
    if _TIMING:
        _MARKS.append((name, (time.perf_counter() - _T0) * 1000, time.time()))


import argparse
import contextlib
import functools
import queue
import sys
import threading
import traceback
import uuid
import tkinter as tk
import tkinter.font as tkfont
from functools import lru_cache
from types import SimpleNamespace

import customtkinter as ctk

from formats import (APPENDERS, MAX_FILL_QUEUE, ctor_compose, clean_fill_item, split_fill_item, AUTO_HISTORY_FORMATS, FORMATTERS, MERGE_ACTIONS, append_result, apply_format,
                     SHAPES, USER_TAG, apply_merge, clean_count, shape_for_color, take, apply_user_link, clean_ctor, clean_v2, compose_phrases, ctor_count, ctor_label, ctor_display,
                     fill_email, infer_tag, render_tag, resolve_tags, tag_ref, fill_placeholders, format_actions,
                     has_user_placeholder, join_values, last_email, last_user_id, numbers_from_history, recent_numbers,
                     SINGLE_RESULT_FORMATS, recent_four_digit_entries,
                     MAX_RECENT_NUMBERS,
                     user_ids_from_history,
                     user_link, user_links, v2_compose, clean_style, remap_style, style_html, cf_html,
                     style_runs_from_chars, ctor_to_clip, ctor_from_clip, ctor_merge, count_label, fill_from_history,
                     CTOR_CLIP_MARK, FILL_SOURCES, clean_fill_plan, fill_by_plan, fill_plan_label, restem_children)
from formats import (VARIANT_VIEWS, ctor_node_to_variant, ctor_to_v2, default_view, v2_to_ctor, variant_node_to_ctor,
                     variant_title)
from store import (FILL_FLAGS, HISTORY, PALETTE, PRESET_SUFFIX, History, Preset, PresetError, Settings,
                   default_data_dir, history_path, open_startup_preset, PHRASES_ID, PHRASES_NAME)
from winsys import (Curtain, cloak, show_quietly, foreground_is_ours, MAX_HOTKEYS, MouseHook, VK_NAMES, autostart_get, autostart_set, ensure_foreground, make_no_activate,
                    make_spec, valid_trigger,
                    work_area_at, HOTKEY_PRESETS, HotkeyListener, LocalKeys, acquire_single_instance, APP_VERSION, clipboard_sequence, hotkey_label,
                    set_clipboard_rich,
                    icon_ico_path, icon_png_base64, notify, start_tray)

class _LazyModule:
    """Модуль, який імпортується при першому зверненні (діалоги потрібні рідко, а не для першого малювання).
    Атрибути можна підміняти (у тестах) — вони перекривають справжні."""

    def __init__(self, name: str):
        self._name, self._mod = name, None

    def __getattr__(self, attr: str):
        if self._mod is None:
            import importlib
            self._mod = importlib.import_module(self._name)
        return getattr(self._mod, attr)


SCROLL_FACTOR = 2               # прокрутка колесом миші в усіх списках — у 2 рази швидша, ніж типова в ctk


class ScrollFrame(ctk.CTkScrollableFrame):
    """CTkScrollableFrame з удвічі швидшою прокруткою колесом: ctk гортає на N «одиниць», одиниця — yscrollincrement
    полотна (Windows 1 px, macOS 8, Linux 30), тож більша одиниця = швидше (зокрема в діалогах і «Посиланнях»)."""

    def _set_scroll_increments(self):
        super()._set_scroll_increments()
        try:
            c = self._parent_canvas
            c.configure(xscrollincrement=int(float(c.cget("xscrollincrement")) or 1) * SCROLL_FACTOR,
                        yscrollincrement=int(float(c.cget("yscrollincrement")) or 1) * SCROLL_FACTOR)
        except (tk.TclError, ValueError):
            pass


colorchooser = _LazyModule("tkinter.colorchooser")
filedialog = _LazyModule("tkinter.filedialog")
messagebox = _LazyModule("tkinter.messagebox")

_IMPORTS_DONE_MS = (time.perf_counter() - _T0) * 1000      # плейн-змінні: --timing розбирається пізніше,
_IMPORTS_DONE_EPOCH = time.time()                          # але імпорти теж треба показати в журналі

APP_NAME = "Буфер обміну"
POLL_MS = 400                  # опитування буфера обміну
EVENT_POLL_MS = 20             # опитування звичайної черги подій (без WakeQueue): затримка показу ≤ 20 мс
EVENT_FALLBACK_MS = 200        # з WakeQueue опитування лише підстраховує (основне — миттєве пробудження)
FIRST_CHUNK = 8                # скільки НОВИХ карток малюємо синхронно (вистачає на перший екран) …
NEXT_CHUNK = 8                 # … решту — порціями між подіями, щоб вікно з'являлось одразу
SCROLLBAR_W = 13               # скільки логічних пікселів ширини забирає смуга прокрутки списку
REC_TILE_MIN = 230             # мінімальна ширина плитки копіпаста (px)
CAT_TILE_MIN_LEFT = 380        # від такої ширини лівої колонки папки-плитки йдуть по 3 в ряд, вужче — по 2
LEFT_MIN = 230                 # межі, в яких користувач може пересувати границю між папками і копіпастами
LEFT_MAX_USER = 760
MID_MIN = 440                  # мінімальна ширина середньої колонки (копіпасти) при пересуванні границі
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
CARD_MIN_H = 68                # мінімальна висота картки-рядка: велика ціль для миші
CARD_EST_H = 96                # орієнтовна висота картки (для передбачення смуги прокрутки до розкладки)
SEARCH_DEBOUNCE_MS = 60        # пошук реагує на набір після короткої паузи, а не на кожну літеру
TOGGLE_DEBOUNCE = 0.15         # с: подвійне натискання гарячої клавіші не «дзеленчить» вікном
FONT = "Segoe UI"
MONO = "Consolas"
PAGE = 60                      # скільки карток малювати за раз (віджети ctk важкі)
LEFT_W, RIGHT_W = 300, 344     # мінімальна ширина бічних колонок (у «логічних» пікселях ctk)
LEFT_MAX, RIGHT_MAX = 400, 480  # верхня межа: на великому екрані колонки ростуть, але не безмежно
LEFT_FRAC, RIGHT_FRAC = 0.18, 0.22   # частка ширини вікна
ROW_H = 54                     # висота рядка категорії (великі, повністю залиті кольором, як картки)
LOG_LIMIT = 200_000            # app.log / error.log: при перевищенні старий файл відкладається в *.1
CHECK_SIZE = 48                # галочка вибору запису в історії (у 2 рази більша за звичайну)
# біт Alt у event.state: на Windows — 0x20000 (0x8 там означає увімкнений NumLock!), на Linux/X11 — 0x8
ALT_MASK = 0x20000 if os.name == "nt" else 0x8
TILE_GROW = 1.15             # плитка папки під «курсором» (остання відкрита) — на 15 % більша, поверх сусідів
PICK_TILE_MIN = 230          # мінімальна ширина плитки папки на сторінці вибору папки (режим «спочатку папка»)
CELL_LINE = ("#e1e5eb", "#2c3038")   # ледь помітні рамки порожніх клітинок сітки записів (режим «спочатку папка»)
CELL_EXTRA_ROWS = 2          # порожніх рядів клітинок під останньою плиткою — щоб було куди перетягнути
PICK_TILE_MAX = 300
PICK_FONT_SIZES = (13, 14, 15, 16.5, 18, 20, 22, 24)          # … і максимальна: блок плиток стоїть по центру, а не розтягується на весь екран
PICK_RESIZE_MS = 40           # сторінка вибору папки: розкладка плиток під час зміни розміру вікна — не частіше
CAT_SCROLL_FACTOR = 2          # у скільки разів швидша прокрутка колесом у списку папок
ZONE_W = 150                   # права «службова» зона картки (галочка, «⋯», «✕»): клік там нічого не копіює
CARD_RESERVE_FOLDER = 195       # те саме для записів папок (службова зона без галочки)
CARD_RESERVE = 260             # справа від тексту картки: кнопки Copy / Copy and Close, галочка, «⋯», «✕»
WIDE_HEADER = 700              # від такої ширини центральної панелі кнопка «Об'єднати» стоїть у шапці, а не під нею
CARD_MAX = 980                 # картки в центрі не розтягуються ширше за це (на весь екран лишаються поля)

# Палітра: (світла тема, темна тема)
BG = ("#eceff4", "#16171a")
PANEL = ("#f8f9fb", "#1f2125")
PANEL_BORDER = ("#dde1e8", "#2c2f35")
CARD = ("#ffffff", "#2a2d33")
CARD_HOVER = ("#f0f6fd", "#32363e")
CARD_BORDER = ("#e1e4ea", "#3a3e46")
ROW_HOVER = ("#e8ecf2", "#2a2d34")
ROW_SEL = ("#d9e9fb", "#243b57")
DROP = ("#b9d9f8", "#2f5d8f")
NAV_MARK = ("#0a7cff", "#47b0ff")         # рамка папки під клавіатурним «курсором» / цілі перетягування (замість заливки)
NAV_MARK_W = 5
TEXT = ("#15171b", "#f3f4f6")
MUTED = ("#6a717c", "#9aa1ab")
META = ("#4d5561", "#bcc3cd")            # дата/довжина під записом: помітно темніша/світліша за MUTED
NEUTRAL = ("#c5cbd5", "#4c515b")         # смужка запису без кольору (історія)
FAINT = ("#a4abb6", "#5d636d")
ACCENT = "#0f6cbd"
ACCENT_HOVER = "#115ea3"
ACCENT_SOFT = ("#e3effc", "#1d3552")
DANGER = ("#c42b1c", "#ff7a6e")
DANGER_SOFT = ("#fde7e4", "#4a2623")
BTN2 = ("#e3e6ec", "#33363d")
BTN2_HOVER = ("#d4d9e1", "#3e424a")
INPUT = ("#ffffff", "#2a2d33")
SCROLL = ("#e4e8ee", "#2f3238")
SCROLL_HOVER = ("#c5ccd6", "#4a4f58")
MENU_BG = ("#ffffff", "#25272c")
MENU_BORDER = ("#cfd5de", "#454a53")
MENU_HOVER = ("#e6f0fc", "#2f4560")
MENU_SEP = ("#e3e6eb", "#3a3e45")
COPIED = ("#2e9e57", "#2f9e5a")
BADGE = ("#7a3fd1", "#8e5ae0")            # плашка «⧉ КОНСТРУКТОР» на картці
CTOR_DEFAULT = "#8764b8"                   # колір конструкту без власного кольору
CTOR_LEAF = "#22a559"                      # у вікні вибору: кінцевий конструкт без кольору          # плашка «✓ Скопійовано» на картці
PAIR = ("#fff3c4", "#4b4220")             # жовтуватий фон пари об'єднуваних швидких фраз (Active subscriptions + Internal charges)
ARMED = ("#d97706", "#f59e0b")           # режим Append: «заряджена» кнопка й банер
ARMED_SOFT = ("#fdf0dc", "#473412")

THEMES = [("system", "Як у системі"), ("light", "Світла"), ("dark", "Темна")]

# Кольори для вибору: палітра пресета + кілька додаткових (4 × 3 = 12 плашок)
SWATCHES = PALETTE + ["#e81123", "#ffb900", "#00b294", "#69797e"]

FORMAT_INFO = {   # опис відомих типів форматів: (підпис у списку, підказка над полем)
    "link_user": ("ID користувачів → {LINK:USER:ID:E}",
                  "Вставте ID: 123, User#456 789 …"),
    "cards_added": ("→ Cards …/Card … were added during suspicious login.",
                    "Вставте номери карток: 1245, 1231 236532 …"),
    "suspicious_cards": ("→ Suspicious cards … were added.",
                         "Вставте номери карток: 1245, 1254 2365 …"),
    "link_user_text": ("User #123 / 123 у тексті → {LINK:USER:123:E}", ""),
}


def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def blend(fg: str, bg: str, t: float) -> str:
    """Змішує колір fg у bg з вагою t (0…1) → '#rrggbb'."""
    a, b = _rgb(fg), _rgb(bg)
    return "#%02x%02x%02x" % tuple(round(b[i] + (a[i] - b[i]) * t) for i in range(3))


@lru_cache(maxsize=256)
def tint(color: str, t_light: float = 0.11, t_dark: float = 0.19) -> tuple[str, str]:
    """Колір картки (світла, темна тема) = базовий фон картки з домішкою кольору запису/папки."""
    return blend(color, CARD[0], t_light), blend(color, CARD[1], t_dark)


# Насиченість кольорів карток і папок: s = 0…1 (окремо для записів і для папок, ⚙ → «Кольори й рамки…»).
# sat_params(s) → частка кольору у фоні (світла, темна тема) для фону, фону при наведенні, вибраної папки і вага
# кольору в блідій рамці. Іменовані рівні — точки на цій шкалі.
def sat_params(s: float) -> tuple:
    s = max(0.0, min(1.0, float(s)))
    fl, fd = 0.11 + 0.81 * s, 0.19 + 0.69 * s
    return ((round(fl, 3), round(fd, 3)), (round(min(1.0, fl + 0.09), 3), round(min(1.0, fd + 0.08), 3)),
            (round(min(1.0, fl + 0.17), 3), round(min(1.0, fd + 0.15), 3)), round(min(1.0, 0.40 + 0.6 * s), 3))


LEVEL_SAT = [0.0, 0.18, 0.40, 0.68, 1.0]
COLOR_LEVELS = [sat_params(v) for v in LEVEL_SAT]
COLOR_LEVEL_NAMES = ["Слабка", "Середня", "Сильна", "Дуже сильна", "Максимальна"]
COLOR_LEVEL_SHORT = ["Слабка", "Середня", "Сильна", "Дуже", "Макс."]
_SAT = [0.40, 0.40, None, None, None]   # насиченість: записи, папки, фрази, формати, плитки конструктора (None — як у записів)
SAT_KEYS = ("cards", "folders", "phrases", "formats", "ctor")
SAT_NAMES = ("Записи", "Папки", "Швидкі фрази", "Форматування", "Плитки вибору конструкта")
_COLOR_LEVEL = [2]                # найближчий іменований рівень (позначка в меню; -1 — власне значення)
# Рамки карток і папок: товщина 1…6 px і яскравість 0…1 (0 — блідий відтінок кольору, 1 — соковитий колір)
BORDER_WIDTHS = [1, 2, 3, 4]
BORDER_GLOWS = [0.0, 1.0, 1.0, 1.0]
BORDER_LEVEL_NAMES = ["Тонка", "Помітна", "Жирна", "Дуже жирна"]
_BORDER = [2, 1.0]                # [товщина, яскравість]
_BORDER_LEVEL = [1]


def _sync_named_levels() -> None:
    _COLOR_LEVEL[0] = next((n for n, v in enumerate(LEVEL_SAT)
                            if abs(v - _SAT[0]) < 0.005 and abs(v - _SAT[1]) < 0.005), -1)
    _BORDER_LEVEL[0] = next((n for n, (w, g) in enumerate(zip(BORDER_WIDTHS, BORDER_GLOWS))
                             if w == _BORDER[0] and abs(g - _BORDER[1]) < 0.005), -1)


def set_color_level(level: int) -> None:
    """Іменований рівень насиченості — для записів і папок разом (фрази, формати, конструктор — «як у записів»)."""
    n = max(0, min(len(LEVEL_SAT) - 1, int(level)))
    set_saturation_all(LEVEL_SAT[n])


def set_saturation_all(v: float) -> None:
    """Одна насиченість (0…1) для всього: записи й папки, а фрази, формати й конструктор — «як у записів»."""
    v = max(0.0, min(1.0, float(v)))
    _SAT[0] = _SAT[1] = v
    _SAT[2] = _SAT[3] = _SAT[4] = None
    _sync_named_levels()


def set_saturation(cards: float | None = None, folders: float | None = None, **more) -> None:
    """Точна насиченість (0…1): записи, папки; ще phrases= / formats= / ctor= (від'ємне — «як у записів»)."""
    if cards is not None:
        _SAT[0] = max(0.0, min(1.0, float(cards)))
    if folders is not None:
        _SAT[1] = max(0.0, min(1.0, float(folders)))
    for n, key in enumerate(SAT_KEYS[2:], 2):
        if key in more and more[key] is not None:
            v = float(more[key])
            _SAT[n] = None if v < 0 else max(0.0, min(1.0, v))
    _sync_named_levels()


def sat_of(which: int = 0) -> float:
    """Чинна насиченість групи (0 записи, 1 папки, 2 фрази, 3 формати, 4 плитки конструктора)."""
    v = _SAT[which]
    return _SAT[0] if v is None else v


def set_border_level(level: int) -> None:
    n = max(0, min(len(BORDER_WIDTHS) - 1, int(level)))
    _BORDER[0], _BORDER[1] = BORDER_WIDTHS[n], BORDER_GLOWS[n]
    _sync_named_levels()


def set_border(width: int | None = None, glow: float | None = None) -> None:
    """Точні рамки: товщина 1…6 px, яскравість 0…1."""
    if width is not None:
        _BORDER[0] = max(1, min(6, int(width)))
    if glow is not None:
        _BORDER[1] = max(0.0, min(1.0, float(glow)))
    _sync_named_levels()


def border_width(selected: bool = False) -> int:
    """Товщина рамки картки/папки (вибрана — на 1 товща, щонайменше 2)."""
    w = _BORDER[0]
    return max(2, w + 1) if selected else w


def _level(which: int = 0, own: int | None = None):
    """Параметри насиченості: which=0 — записи, 1 — папки, 2 — фрази, 3 — формати, 4 — конструктор;
    own — власна насиченість папки / запису (0…100 %), важливіша за загальну."""
    return sat_params(own / 100 if own is not None else sat_of(which))


def _luminance(h: str) -> float:
    def ch(v: int) -> float:
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(h)
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@lru_cache(maxsize=1024)
def ink(fill, kind: str = "text") -> tuple[str, str]:
    """Колір тексту на фоні fill: звичайний (TEXT / META / MUTED), а на насиченому фоні, де він погано видно, —
    білий або майже чорний (що контрастніше). kind: text | meta | muted."""
    base = {"text": TEXT, "meta": META, "muted": MUTED}[kind]
    if not isinstance(fill, tuple):
        return base
    need = 4.5 if kind == "text" else 3.0
    out = []
    for i in (0, 1):
        f, b = fill[i], base[i]
        if contrast(b, f) >= need:
            out.append(b)
            continue
        alt = max(("#ffffff", "#000000"), key=lambda c: contrast(c, f))   # одне з двох завжди ≥ 4.58
        out.append(alt if kind == "text" else blend(alt, f, 0.82))
    return tuple(out)


def border_color(color: str | None, custom: str | None = None, which: int = 0, own: int | None = None) -> tuple[str, str]:
    """Рамка картки/папки: власний колір рамки, або від кольору запису/папки. Яскравість рамки (0…1) змішує
    блідий відтінок кольору (як було) з соковитим кольором; на дуже насиченому фоні соковитий — темніший."""
    glow = _BORDER[1]
    src = custom or color
    if not src:
        strong = ("#7d8695", "#8a93a1")
        return blend(strong[0], CARD_BORDER[0], glow), blend(strong[1], CARD_BORDER[1], glow)
    if custom:
        full = (custom.lower(), custom.lower())
    elif (own / 100 if own is not None else sat_of(which)) >= 0.6:
        full = (blend("#000000", src, 0.30), blend("#ffffff", src, 0.35))
    else:
        full = (src.lower(), src.lower())
    w = _level(which, own)[3]
    pale = (blend(src, CARD_BORDER[0], w), blend(src, CARD_BORDER[1], min(1.0, w + 0.15)))
    if glow >= 0.999:
        return full
    if glow <= 0.001:
        return pale
    return blend(full[0], pale[0], glow), blend(full[1], pale[1], glow)


def row_colors(color: str | None, border: str | None = None, sat: int | None = None) -> tuple[tuple, tuple, tuple, tuple]:
    """(фон, фон при наведенні, фон вибраного, рамка) для рядка категорії в бічній колонці.
    З кольором — та сама рецептура, що й у карток записів, але зі своєю насиченістю папок (⚙ → «Кольори й
    рамки…»); вибраний рядок — із сильнішим відтінком. Без кольору (історія) — нейтральний."""
    if not color:
        return ("transparent", ROW_HOVER, ROW_SEL, PANEL_BORDER)
    lv = _level(1, sat)
    return tint(color, *lv[0]), tint(color, *lv[1]), tint(color, *lv[2]), border_color(color, border, 1, sat)


def card_colors(color: str | None, border: str | None = None, sat: int | None = None,
                which: int = 0) -> tuple[tuple, tuple, tuple]:
    """(фон, фон при наведенні, рамка) для картки з кольором; без кольору — нейтральні.
    sat — власна насиченість запису (0…100 %); which — група (0 записи, 2 фрази, 3 формати, 4 конструктор)."""
    if not color:
        return CARD, CARD_HOVER, border_color(None, border)
    lv = _level(which, sat)
    return tint(color, *lv[0]), tint(color, *lv[1]), border_color(color, border, which, sat)


def preview(text: str, max_lines: int = 4, max_chars: int = 260) -> str:
    lines = text.strip().splitlines()
    shown = "\n".join(lines[:max_lines])
    cut = len(lines) > max_lines
    if len(shown) > max_chars:
        shown, cut = shown[:max_chars], True
    return shown + (" …" if cut else "")


def clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def preset_stem(path: str) -> str:
    base = os.path.basename(path)
    return base[: -len(PRESET_SUFFIX)] if base.endswith(PRESET_SUFFIX) else os.path.splitext(base)[0]


def normalize_preset_path(path: str) -> str:
    """Гарантує розширення .preset.json (звичайне .json замінюється, без розширення — доповнюється)."""
    if path.endswith(PRESET_SUFFIX):
        return path
    if path.lower().endswith(".json"):
        path = path[:-5]
    return path + PRESET_SUFFIX


# --------------------------------------------------------------------------- #
#  Меню «⋯» / права кнопка / ⚙: модель (без віджетів) + власний popup у дизайні застосунку
# --------------------------------------------------------------------------- #

class MenuItem:
    __slots__ = ("kind", "label", "command", "sub", "var", "value", "danger", "dot", "icon", "checked", "fill")

    def __init__(self, kind: str, label: str = "", command=None, sub=None, var=None, value=None,
                 danger: bool = False, dot: str | None = None, icon: str = "", checked: bool = False, fill=None):
        self.kind, self.label, self.command, self.sub = kind, label, command, sub
        self.var, self.value, self.danger, self.dot, self.icon, self.checked = var, value, danger, dot, icon, checked
        self.fill = fill          # власний фон рядка (виділений пункт, напр. «Пресет» у ⚙)

    def is_checked(self) -> bool:
        if self.kind == "check" and self.var is not None:
            return bool(self.var.get())
        if self.kind == "radio" and self.var is not None:
            return self.var.get() == self.value
        return bool(self.checked)


class MenuModel:
    """Опис меню: пункти, підменю, позначки. Малює його PopupMenu; тести читають і запускають пункти напряму."""

    def __init__(self):
        self.items: list[MenuItem] = []

    def add_command(self, label, command=None, danger=False, dot=None, icon="", checked=False) -> "MenuModel":
        self.items.append(MenuItem("command", label, command, danger=danger, dot=dot, icon=icon, checked=checked))
        return self

    def add_cascade(self, label, menu: "MenuModel", icon="", fill=None) -> "MenuModel":
        self.items.append(MenuItem("cascade", label, sub=menu, icon=icon, fill=fill))
        return self

    def add_check(self, label, variable, command=None) -> "MenuModel":
        self.items.append(MenuItem("check", label, command, var=variable))
        return self

    def add_radio(self, label, variable, value, command=None) -> "MenuModel":
        self.items.append(MenuItem("radio", label, command, var=variable, value=value))
        return self

    def add_separator(self) -> "MenuModel":
        self.items.append(MenuItem("sep"))
        return self

    def entries(self) -> list[MenuItem]:
        return [i for i in self.items if i.kind != "sep"]

    def labels(self) -> list[str]:
        return [i.label.strip() for i in self.entries()]

    def item(self, label: str) -> MenuItem:
        for i in self.entries():
            if i.label.strip() == label:
                return i
        raise KeyError(f"немає пункту {label!r} у {self.labels()}")

    def sub(self, label: str) -> "MenuModel":
        return self.item(label).sub

    def invoke(self, label: str) -> None:
        self.run(self.item(label))

    @staticmethod
    def run(item: MenuItem) -> None:
        if item.kind == "check" and item.var is not None:
            item.var.set(not item.var.get())
        elif item.kind == "radio" and item.var is not None:
            item.var.set(item.value)
        if item.command:
            item.command()


class PopupMenu:
    """Велике закруглене меню у стилі застосунку замість крихітного системного tk.Menu:
    рядки ≥ 40 px, шрифт 14, світла/темна тема, підменю збоку, клавіатура (↑ ↓ Enter → ← Esc),
    закриття при кліку поза ним. Позиціонується в межах екрана."""

    ROW_H = 42
    MIN_W = 260
    MAGIC = "#010203"           # на Windows цей колір вікна робиться прозорим — тоді кути справді закруглені

    def __init__(self, app: "App", model: MenuModel, parent: "PopupMenu | None" = None):
        self.app, self.model, self.parent = app, model, parent
        self.top: tk.Toplevel | None = None
        self.rows: list[tuple[MenuItem, tk.Frame, list]] = []      # (пункт, рядок, віджети рядка)
        self.sel = -1
        self.child: PopupMenu | None = None
        self.closed = False
        self._sub_job: str | None = None
        self._poll_row = -1

    # -- побудова й показ -------------------------------------------------------
    def show(self, x: int, y: int, side_left: int | None = None) -> None:
        app = self.app
        app.curtain_off()
        if self.parent is None:
            app.close_popups()
            app._popup_track_start()
        app._popups.append(self)
        s, col = app.scaling(), app.col
        nt = os.name == "nt"
        top = self.top = tk.Toplevel(app.root)
        top.withdraw()
        top.overrideredirect(True)
        try:
            top.attributes("-topmost", True)
            if nt:
                top.attributes("-transparentcolor", self.MAGIC)
        except tk.TclError:
            pass
        top.configure(bg=self.MAGIC if nt else col(MENU_BORDER))
        frame = ctk.CTkFrame(top, corner_radius=14, fg_color=MENU_BG, border_width=1, border_color=MENU_BORDER,
                             bg_color=self.MAGIC if nt else MENU_BORDER)
        frame.pack(fill="both", expand=True)
        inner = tk.Frame(frame, bg=col(MENU_BG))
        inner.pack(fill="both", expand=True, padx=8, pady=9)
        tk.Frame(inner, width=int(self.MIN_W * s), height=0, bg=col(MENU_BG)).pack()      # мінімальна ширина
        f = app.pf.menu
        ipad = max(2, int((self.ROW_H * s - f.metrics("linespace")) / 2))                 # висота рядка ≥ ROW_H
        for item in self.model.items:
            if item.kind == "sep":
                tk.Frame(inner, height=1, bg=col(MENU_SEP)).pack(fill="x", padx=10, pady=5)
                continue
            idx = len(self.rows)
            danger = item.danger
            rbg = col(item.fill or MENU_BG)
            row = tk.Frame(inner, bg=rbg, cursor="hand2")
            row.pack(fill="x", pady=(1, 4) if item.fill else 1)
            parts = [row]
            checked = item.is_checked()
            lead = tk.Label(row, text="✓" if checked else item.icon, font=f, width=2, anchor="center",
                            bg=rbg, fg=col(ACCENT if checked or item.fill else (DANGER if danger else MUTED)),
                            cursor="hand2")
            lead.pack(side="left", padx=(6, 2), ipady=ipad)
            parts.append(lead)
            if item.dot:
                dot = tk.Label(row, text="●", font=f, bg=rbg, fg=item.dot, cursor="hand2")
                dot.pack(side="left", padx=(0, 6))
                parts.append(dot)
            lbl = tk.Label(row, text=item.label, font=app.pf.bold if item.fill else f, anchor="w", bg=rbg,
                           fg=col(DANGER if danger else TEXT), cursor="hand2")
            lbl.pack(side="left", fill="x", expand=True, padx=(2, 10), ipady=ipad)
            parts.append(lbl)
            if item.kind == "cascade":
                chev = tk.Label(row, text="›", font=app.pf.icon, bg=rbg, fg=col(MUTED), cursor="hand2")
                chev.pack(side="right", padx=(0, 10))
                parts.append(chev)
            for w in parts:
                w.bind("<Enter>", lambda e, i=idx: self._hover(i))
            self.rows.append((item, row, parts))
        top.bind("<ButtonPress-1>", self._press)
        top.bind("<ButtonPress-3>", self._press)
        top.bind("<KeyPress>", lambda e: self._on_key(e.keysym))
        top.bind("<FocusOut>", lambda e: app.root.after(120, app._check_popup_focus))
        top.update_idletasks()
        w, h = top.winfo_reqwidth(), top.winfo_reqheight()
        area = work_area_at(x, y)               # монітор, на якому клікнули (а не завжди перший екран)
        if area:
            ax0, ay0, ax1, ay1 = area
            taskbar = 0
        else:
            ax0, ay0, ax1, ay1 = 0, 0, app.root.winfo_screenwidth(), app.root.winfo_screenheight()
            taskbar = int(48 * s)
        margin = int(8 * s)
        if side_left is not None and x + w > ax1 - margin:       # підменю не вміщається праворуч — відкриваємо ліворуч
            x = side_left - w + int(10 * s)
        x = max(ax0 + margin, min(x, ax1 - w - margin))
        y = max(ay0 + margin, min(y, ay1 - h - taskbar - margin))
        top.geometry(f"{w}x{h}+{x}+{y}")
        top.deiconify()
        top.lift()
        self._regrab()
        try:
            top.focus_force()
        except tk.TclError:
            pass

    def _regrab(self) -> None:
        try:
            self.top.grab_set()          # клік поза меню не «проходить» крізь нього, а закриває його
        except tk.TclError:
            pass

    # -- геометрія й виділення ------------------------------------------------------
    def contains(self, x: int, y: int) -> bool:
        t = self.top
        return bool(t) and t.winfo_rootx() <= x < t.winfo_rootx() + t.winfo_width() \
            and t.winfo_rooty() <= y < t.winfo_rooty() + t.winfo_height()

    def row_at(self, x: int, y: int) -> int:
        for i, (_, row, _) in enumerate(self.rows):
            if row.winfo_rootx() <= x < row.winfo_rootx() + row.winfo_width() \
                    and row.winfo_rooty() <= y < row.winfo_rooty() + row.winfo_height():
                return i
        return -1

    def _paint(self, i: int, on: bool) -> None:
        item, row, parts = self.rows[i]
        bg = self.app.col((DANGER_SOFT if item.danger else MENU_HOVER) if on else (item.fill or MENU_BG))
        for w in parts:
            w.configure(bg=bg)

    def _select(self, i: int) -> None:
        if i == self.sel:
            return
        if 0 <= self.sel < len(self.rows):
            self._paint(self.sel, False)
        self.sel = i
        if 0 <= i < len(self.rows):
            self._paint(i, True)

    def _hover(self, i: int) -> None:
        self._poll_row = i
        self._select(i)
        self._cancel_sub_job()
        item = self.rows[i][0]
        if item.kind == "cascade":
            self._sub_job = self.app.root.after(220, lambda: self._open_sub(i))
        elif self.child is not None:
            self._sub_job = self.app.root.after(220, self._close_child)

    def _cancel_sub_job(self) -> None:
        if self._sub_job is not None:
            try:
                self.app.root.after_cancel(self._sub_job)
            except tk.TclError:
                pass
            self._sub_job = None

    # -- підменю ----------------------------------------------------------------------
    def _open_sub(self, i: int, select_first: bool = False) -> None:
        self._cancel_sub_job()
        if self.closed or not (0 <= i < len(self.rows)):
            return
        item, row, _ = self.rows[i]
        if item.kind != "cascade" or item.sub is None:
            return
        if self.child is not None:
            if self.child.model is item.sub:
                return
            self._close_child()
        s = self.app.scaling()
        child = self.child = PopupMenu(self.app, item.sub, parent=self)
        child.show(self.top.winfo_rootx() + self.top.winfo_width() - int(12 * s), row.winfo_rooty() - int(10 * s),
                   side_left=self.top.winfo_rootx() + int(12 * s))
        if select_first and child.rows:
            child._select(0)

    def _close_child(self) -> None:
        self._sub_job = None
        if self.child is not None:
            self.child.close()

    # -- дії -------------------------------------------------------------------------------
    def _activate(self, i: int) -> None:
        if not (0 <= i < len(self.rows)):
            return
        item = self.rows[i][0]
        if item.kind == "cascade":
            self._open_sub(i, select_first=True)
            return
        app = self.app
        app.close_popups()
        app.root.after(1, lambda: MenuModel.run(item))     # спершу меню зникає, потім виконується команда

    def _press(self, e) -> str:
        app = self.app
        for p in reversed(app._popups):
            if p.contains(e.x_root, e.y_root):
                if getattr(e, "num", 1) == 1:
                    p._activate(p.row_at(e.x_root, e.y_root))
                return "break"
        app.close_popups()
        return "break"

    def _on_key(self, key: str) -> None:
        n = len(self.rows)
        if not n:
            return
        if key in ("Down", "Up"):
            step = 1 if key == "Down" else -1
            i = (self.sel + step) % n if self.sel >= 0 else (0 if step == 1 else n - 1)
            self._select(i)
        elif key == "Home":
            self._select(0)
        elif key == "End":
            self._select(n - 1)
        elif key in ("Return", "KP_Enter", "space"):
            self._activate(self.sel)
        elif key == "Right":
            if 0 <= self.sel < n and self.rows[self.sel][0].kind == "cascade":
                self._open_sub(self.sel, select_first=True)
        elif key == "Left":
            if self.parent is not None:
                self.close()
        elif key == "Escape":
            if self.parent is not None:
                self.close()
            else:
                self.app.close_popups()

    def close(self) -> None:
        if self.closed:
            return
        self.closed = True
        self._cancel_sub_job()
        if self.child is not None:
            self.child.close()
            self.child = None
        top, self.top = self.top, None
        if top is not None:
            try:
                top.grab_release()
            except tk.TclError:
                pass
            try:
                top.destroy()
            except tk.TclError:
                pass
        if self in self.app._popups:
            self.app._popups.remove(self)
        if self.parent is not None:
            self.parent.child = None
            if not self.parent.closed:
                self.parent._regrab()
                try:
                    self.parent.top.focus_force()
                except tk.TclError:
                    pass


# --------------------------------------------------------------------------- #
#  Діалоги
# --------------------------------------------------------------------------- #

class _OrderToggle:
    """Замінник галочки швидкої фрази: номер у порядку вибору. toggle() — як у CTkCheckBox (змінна + команда)."""

    def __init__(self, var: tk.BooleanVar, command):
        self.var, self.command = var, command

    def toggle(self) -> None:
        self.var.set(not self.var.get())
        self.command()

    def select(self) -> None:
        if not self.var.get():
            self.toggle()

    def deselect(self) -> None:
        if self.var.get():
            self.toggle()

    def get(self) -> int:
        return int(self.var.get())


def smooth(fn):
    """Метод App або вікна вибору, що перебудовує видиме: усі зміни — під «завісою», на екрані — одним кадром."""
    @functools.wraps(fn)
    def run(self, *a, **k):
        app = self if isinstance(self, App) else self.app
        with app.still(None if app is self else self):
            return fn(self, *a, **k)
    return run


class _Dialog(ctk.CTkToplevel):
    """Модальне вікно по центру батьківського."""

    def __init__(self, app: "App", title: str, width: int, height: int):
        super().__init__(app.root, fg_color=BG)
        self.app = app
        self.result = None
        self.title(title)
        self.resizable(False, False)
        self.transient(app.root)
        app.root.update_idletasks()
        s = app.scaling()
        x = app.root.winfo_rootx() + max(0, int((app.root.winfo_width() / s - width) / 2 * s))
        y = app.root.winfo_rooty() + max(0, int((app.root.winfo_height() / s - height) / 3 * s))
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.bind("<Escape>", lambda e: self.cancel())
        self.protocol("WM_DELETE_WINDOW", self.cancel)
        self.after(300, self.app.apply_icon_to, self)   # CTk перезаписує іконку ~200 мс після створення
        if app.SMOOTH:                          # невидиме, доки не намальоване повністю
            self._appear_tries = 0
            try:
                self.attributes("-alpha", 0.0)
            except tk.TclError:
                pass
            self.after(12, self._appear)

    def _appear(self) -> None:
        self._appear_tries += 1
        try:
            if not self.winfo_viewable() and self._appear_tries < 40:
                self.after(12, self._appear)
                return
            self.app.settle_window()
            self.attributes("-alpha", 1.0)
        except tk.TclError:
            pass

    def run(self):
        self.app.curtain_off()
        self.app._modal += 1
        prev = getattr(self.app, "_picker", None)
        if hasattr(self, "alt_space"):
            self.app._picker = self            # вікно вибору: йому Alt+Space (Windows — через LocalKeys)
        try:
            try:
                self.wait_visibility()
                self.grab_set()
            except tk.TclError:
                pass
            self.wait_window()
        finally:
            self.app._modal -= 1
            self.app._picker = prev
        return self.result

    def cancel(self) -> None:
        self.result = None
        self.destroy()

    def _cancel_jobs(self) -> None:
        """Таймери (after) цього вікна та його віджетів (у т. ч. внутрішні таймери customtkinter) скасовуємо при
        закритті. Інакше таймер спрацьовував уже після закриття, коли Tk віддав ім'я його обробника новому
        віджету (той самий id у пам'яті), — і «натискав» випадковий пункт у списку щойно відкритого вікна."""
        names: set = set()
        stack = [self]
        while stack:
            w = stack.pop()
            names.update(getattr(w, "_tclCommands", None) or ())
            try:
                stack.extend(w.winfo_children())
            except tk.TclError:
                pass
        if not names:
            return
        try:
            jobs = self.tk.splitlist(self.tk.call("after", "info"))
        except tk.TclError:
            return
        for job in jobs:
            try:
                script = self.tk.splitlist(self.tk.call("after", "info", job))[0]
                if str(script).split(" ", 1)[0] in names:
                    self.tk.call("after", "cancel", job)
            except (tk.TclError, IndexError):
                pass

    def destroy(self) -> None:
        self._cancel_jobs()
        try:                  # фокус — назад головному вікну ДО знищення: Tk падав (segfault) на focus_force після
            f = self.focus_get()          # закриття діалогу, що тримав фокус (вікна вибору тепер беруть фокус для клавіш)
            if f is not None and str(f).startswith(str(self)):
                self.app.root.focus_set()
        except (tk.TclError, KeyError):
            pass
        try:                  # ctk тримає посилання на знищені вікна в ScalingTracker — інакше кожен діалог «тече»
            from customtkinter.windows.widgets.scaling import ScalingTracker
            ScalingTracker.window_dpi_scaling_dict.pop(self, None)
        except Exception:
            pass
        super().destroy()


class HotkeysDialog(_Dialog):
    """⚙ → «Гаряча клавіша» → «Записати свої…»: до 3 способів виклику, які діють одночасно. «Записати» — і
    натиснути клавішу, комбінацію або бічну кнопку миші. Результат: список специфікацій або None."""

    HINT = ("Натисніть «Записати», а потім — клавішу (F1…F24, Pause, Insert), комбінацію з Ctrl / Alt / Win або "
            "кнопку миші (Mouse4, Mouse5, можна з Ctrl / Alt / Shift).")
    KEY_MODS = {"control_l": "ctrl", "control_r": "ctrl", "alt_l": "alt", "alt_r": "alt", "shift_l": "shift",
                "shift_r": "shift", "win_l": "win", "win_r": "win", "super_l": "win", "super_r": "win",
                "meta_l": "alt", "meta_r": "alt", "iso_level3_shift": "alt"}
    MODS = {"ctrl": 0x2, "alt": 0x1, "shift": 0x4, "win": 0x8}

    def __init__(self, app: "App", specs: list[str]):
        super().__init__(app, "Клавіші й кнопки миші для виклику", 640, 470)
        self.specs = (list(specs) + [""] * MAX_HOTKEYS)[:MAX_HOTKEYS]
        self.rec: int | None = None               # який рядок записується
        self._win = False
        self._hook: MouseHook | None = None
        self._mouse_q: queue.Queue = queue.Queue()
        card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        ctk.CTkLabel(card, text="Усі три способи діють одночасно: будь-який відкриває і ховає програму.", anchor="w",
                     text_color=TEXT, font=app.f.dlg).pack(fill="x", padx=20, pady=(16, 8))
        self.rows: list[tuple] = []
        for i in range(MAX_HOTKEYS):
            row = ctk.CTkFrame(card, corner_radius=12, fg_color=CARD, border_width=1, border_color=CARD_BORDER)
            row.pack(fill="x", padx=18, pady=5)
            ctk.CTkLabel(row, text=f"{i + 1}.", text_color=MUTED, font=app.f.dlg, width=26).pack(side="left", padx=(12, 0))
            lab = ctk.CTkLabel(row, text="", anchor="w", text_color=TEXT, font=app.f.dlg_bold)
            lab.pack(side="left", fill="x", expand=True, padx=8, pady=10)
            clear = ctk.CTkButton(row, text="✕", width=40, height=36, corner_radius=10, fg_color=BTN2,
                                  hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg,
                                  command=lambda i=i: self.set_spec(i, ""))
            clear.pack(side="right", padx=(0, 10))
            btn = ctk.CTkButton(row, text="Записати", width=112, height=36, corner_radius=10, fg_color=BTN2,
                                hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg,
                                command=lambda i=i: self.record(i))
            btn.pack(side="right", padx=6)
            self.rows.append((lab, btn, clear))
        self.hint = ctk.CTkLabel(card, text=self.HINT, anchor="w", justify="left", wraplength=560, text_color=MUTED,
                                 font=app.f.body)
        self.hint.pack(fill="x", padx=20, pady=(10, 4))
        foot = ctk.CTkFrame(card, fg_color="transparent")
        foot.pack(side="bottom", fill="x", padx=20, pady=16)
        ctk.CTkButton(foot, text="Зберегти", width=112, height=40, corner_radius=12, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, command=self.ok, font=app.f.dlg_bold).pack(side="right")
        ctk.CTkButton(foot, text="Скасувати", width=112, height=40, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, command=self.cancel, font=app.f.dlg).pack(
            side="right", padx=10)
        self.bind("<Escape>", lambda e: self._on_esc())
        self.bind("<KeyPress>", self._key_press)
        self.bind("<KeyRelease>", self._key_release)
        self.refresh()

    def refresh(self) -> None:
        for i, (lab, btn, _clear) in enumerate(self.rows):
            on = self.rec == i
            spec = self.specs[i]
            lab.configure(text="натисніть клавішу або кнопку миші…" if on else (hotkey_label(spec) or "не призначено"),
                          text_color=ACCENT if on else (TEXT if spec else MUTED))
            btn.configure(text="Скасувати" if on else "Записати", fg_color=ACCENT_SOFT if on else BTN2)

    def record(self, i: int) -> None:
        if self.rec == i:
            self.stop_record()
            return
        self.stop_record(refresh=False)
        self.rec, self._win = i, False
        self.hint.configure(text=self.HINT, text_color=MUTED)
        self._hook = MouseHook(lambda mods, btn: self._mouse_q.put((mods, btn)))      # бічні кнопки ловить хук
        self._hook.start()
        self.focus_set()
        self.refresh()
        self._poll_mouse()

    def stop_record(self, refresh: bool = True) -> None:
        self.rec = None
        if self._hook is not None:
            self._hook.stop()
            self._hook = None
        if refresh:
            self.refresh()

    def _poll_mouse(self) -> None:
        if self.rec is None:
            return
        try:
            mods, btn = self._mouse_q.get_nowait()
        except queue.Empty:
            self.after(40, self._poll_mouse)
            return
        self.take(mods, mouse=btn)
        if self.rec is not None:
            self.after(40, self._poll_mouse)

    def _on_esc(self) -> str:
        if self.rec is not None:
            self.stop_record()
        else:
            self.cancel()
        return "break"

    @staticmethod
    def event_vk(e) -> int | None:
        """Віртуальний код клавіші: на Windows це keycode події (не залежить від розкладки), інакше — за назвою."""
        if os.name == "nt":
            return e.keycode
        k = (e.keysym or "").lower()
        if len(k) == 1 and k.isalnum() and k.isascii():
            return ord(k.upper())
        return VK_NAMES.get({"prior": "pageup", "next": "pagedown", "scroll_lock": "scrolllock",
                             "return": "enter"}.get(k, k))

    def _key_press(self, e):
        if self.rec is None:
            return None
        name = self.KEY_MODS.get((e.keysym or "").lower())
        if name:
            self._win = self._win or name == "win"
            return "break"
        mods = ((0x2 if e.state & 0x4 else 0) | (0x4 if e.state & 0x1 else 0) | (0x1 if e.state & ALT_MASK else 0)
                | (0x8 if self._win else 0))
        self.take(mods, vk=self.event_vk(e))
        return "break"

    def _key_release(self, e):
        if self.KEY_MODS.get((e.keysym or "").lower()) == "win":
            self._win = False

    def take(self, mods: int, vk: int | None = None, mouse: int | None = None) -> bool:
        """Записане натискання — у поточний рядок (або пояснення, чому таке не можна)."""
        spec = make_spec(mods, vk, mouse)
        if not spec:
            self.hint.configure(text="Таке призначити не можна: звичайні клавіші — лише разом із Ctrl, Alt або Win; "
                                     "коліщатко — разом із Ctrl, Alt або Shift. Спробуйте іншу комбінацію.",
                                text_color=DANGER)
            return False
        i = self.rec
        self.stop_record(refresh=False)
        self.set_spec(i, spec)
        return True

    def set_spec(self, i: int, spec: str) -> None:
        if spec:                                    # та сама комбінація в іншому рядку — звідти зникає
            self.specs = [("" if s == spec else s) for s in self.specs]
        self.specs[i] = spec
        self.hint.configure(text=self.HINT, text_color=MUTED)
        self.refresh()

    def ok(self) -> None:
        self.result = [s for s in self.specs if s]
        self.destroy()

    def destroy(self) -> None:
        if self._hook is not None:
            self._hook.stop()
            self._hook = None
        self.rec = None
        super().destroy()


class ClipOverlay:
    """Окреме вікно «Останні копіпасти»: 1–3 останні скопійовані чи використані тексти поверх усіх програм, поки
    активна НЕ ця програма. Без рамки Windows — його не можна згорнути; фокус воно не забирає ніколи. Жодних підписів:
    лише тексти й «Copy». Клік будь-де по копіпасті — скопіювати. Верхня смужка — перемістити, краї й кут — розмір,
    межа між елементами — їхні розміри, «Copy», перетягнута на інший елемент, — поміняти їх місцями."""

    EDGE = 8
    MIN_W, MIN_H = 150, 44
    SASH = 6
    GRAY = "#d5dae1"

    def __init__(self, app: "App"):
        self.app = app
        self.visible = False
        self.sig = None
        self.panes: list[dict] = []
        self._drag = None
        top = self.top = tk.Toplevel(app.root)
        top.withdraw()
        top.overrideredirect(True)
        top.title("Останні копіпасти")
        try:
            top.attributes("-topmost", True)
        except tk.TclError:
            pass
        self.outer = tk.Frame(top, bd=0)
        self.outer.pack(fill="both", expand=True)
        top_row = self.top_row = tk.Frame(self.outer, bd=0)
        top_row.pack(fill="x", padx=self.EDGE, pady=(self.EDGE, 0))
        self.gear = tk.Label(top_row, text="⚙", font=app.pf.bold, cursor="hand2", padx=8, pady=0)
        self.gear.pack(side="right")
        self.bar = tk.Label(top_row, text="", font=app.pf.tiny, cursor="fleur", pady=0)      # порожня смужка — перемістити
        self.bar.pack(side="left", fill="x", expand=True)
        self.gear.bind("<ButtonRelease-1>", lambda e: self.toggle_tools())
        self.tools = None                          # рядок налаштувань (колір, насиченість, кількість, напрям)
        # куток «◢» поверх вмісту — тягнути, щоб змінити розмір (місця не займає)
        self.grip = tk.Label(self.outer, text="◢", font=app.pf.tiny, cursor="bottom_right_corner", padx=1, pady=0, bd=0)
        self.grip.place(relx=1, rely=1, anchor="se")
        self.grip.bind("<ButtonPress-1>", lambda e: self._size_press(e, "se"))
        self.grip.bind("<B1-Motion>", self._size_motion)
        self.grip.bind("<ButtonRelease-1>", lambda e: (self._size_motion(e), self._save_geometry()))
        self._pane_min = 0                         # найменша висота елемента: рядок тексту видно завжди
        self._frozen = None                        # текст, щойно скопійований звідси (поки курсор над вікном)
        self._grown = None                         # розмір вікна до відкриття «⚙ Вигляд» (кнопкам треба місце)
        self.font = tkfont.Font(root=app.root, family=FONT, size=-13, weight="bold")      # шрифт копіпаст — власний
        self.body = None
        for wdg, press, move in ((self.bar, self._move_press, self._move_motion),
                                 (self.outer, self._size_press, self._size_motion)):
            wdg.bind("<ButtonPress-1>", press)
            wdg.bind("<B1-Motion>", move)
            # відпускання теж несе координати: останній рух миші міг не дійти, і вікно не доїжджало до курсора
            wdg.bind("<ButtonRelease-1>", lambda e, m=move: (m(e), self._save_geometry()))
        self.outer.bind("<Motion>", self._edge_cursor)
        for wdg in (self.bar, self.outer):
            wdg.bind("<Button-3>", lambda e: self.toggle_tools())

    # -- показ / ховання ------------------------------------------------------------------------------
    def show(self) -> None:
        if not self.visible:
            self._frozen = None
            self.refresh()                         # спершу вміст (перебудова — лише якщо змінився вигляд): від нього висота
            self.top.geometry(self._start_geometry())
            self.visible = True
            self.top.deiconify()
            self.top.update_idletasks()
            try:
                make_no_activate(int(self.top.wm_frame(), 16))
            except (tk.TclError, ValueError):
                pass
        self.top.lift()

    def hide(self) -> None:
        if self.visible:
            self.visible = False
            self.top.withdraw()

    def destroy(self) -> None:
        self.visible = False
        try:
            self.top.destroy()
        except tk.TclError:
            pass

    def _start_geometry(self) -> str:
        s = self.app.scaling()
        m = re.match(r"^(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)$", self.app.settings["overlay_geom"] or "")
        root = self.app.root
        if m:
            w, h, x, y = int(m[1]), int(m[2]), int(m[3].replace("+", "", 1)), int(m[4].replace("+", "", 1))
        else:
            w, h, x, y = int(340 * s), int((34 + 62 * self.count()) * s), None, None
        w, h = max(w, int(self.MIN_W * s)), max(h, self._need_h())
        px, py = (x + w // 2, y + 10) if x is not None else (root.winfo_pointerx(), root.winfo_pointery())
        ax0, ay0, ax1, ay1 = work_area_at(px, py) or (0, 0, root.winfo_screenwidth(), root.winfo_screenheight())
        w, h = min(w, ax1 - ax0), min(h, ay1 - ay0)
        if x is None:
            x, y = ax1 - w - int(24 * s), ay1 - h - int(24 * s)
        x, y = max(ax0, min(x, ax1 - w)), max(ay0, min(y, ay1 - h))       # монітор могли відключити
        return f"{w}x{h}+{x}+{y}"

    def _need_h(self) -> int:
        """Найменша висота вікна, за якої в кожному елементі видно хоча б рядок тексту."""
        n = 1 if self.app.settings["overlay_horizontal"] else max(1, len(self.panes))
        tools = self.tools.winfo_reqheight() + 2 if self.tools is not None else 0
        return (self.top_row.winfo_reqheight() + tools + n * self._pane_min + (n - 1) * self.SASH + 2 * self.EDGE + 4)

    def _ensure_h(self) -> None:
        """Більший шрифт чи більше елементів — вікно росте, а не ховає текст."""
        t = self.top
        t.update_idletasks()
        w, h, x, y = t.winfo_width(), t.winfo_height(), t.winfo_x(), t.winfo_y()
        need = self._need_h()
        if h >= need:
            return
        area = work_area_at(x + 5, y + 5) or (0, 0, t.winfo_screenwidth(), t.winfo_screenheight())
        ny = max(area[1], min(y, area[3] - need))
        t.geometry(f"{w}x{need}+{x}+{ny}")
        if self._grown and self._grown[1] == (w, h, x, y):
            self._grown = (self._grown[0], (w, need, x, ny))

    def _save_geometry(self, _e=None) -> None:
        if self._drag is not None:
            self._drag = None
            t = self.top
            t.update_idletasks()
            self.app.settings["overlay_geom"] = f"{t.winfo_width()}x{t.winfo_height()}+{t.winfo_x()}+{t.winfo_y()}"

    # -- переміщення й розмір вікна ---------------------------------------------------------------------
    def _move_press(self, e) -> None:
        self._drag = (e.x_root - self.top.winfo_x(), e.y_root - self.top.winfo_y())

    def _move_motion(self, e) -> None:
        if self._drag:
            self.top.geometry(f"+{e.x_root - self._drag[0]}+{e.y_root - self._drag[1]}")

    def _edges(self, x: int, y: int) -> str:
        w, h, g = self.outer.winfo_width(), self.outer.winfo_height(), 18
        near = self.EDGE + 1
        v = "n" if y < near else ("s" if y >= h - near else "")
        z = "w" if x < near else ("e" if x >= w - near else "")
        if v and not z:                       # біля кута — одразу обидві сторони
            z = "w" if x < g else ("e" if x >= w - g else "")
        elif z and not v:
            v = "n" if y < g else ("s" if y >= h - g else "")
        return v + z

    CURSORS = {"n": "sb_v_double_arrow", "s": "sb_v_double_arrow", "w": "sb_h_double_arrow", "e": "sb_h_double_arrow",
               "nw": "top_left_corner", "se": "bottom_right_corner", "ne": "top_right_corner",
               "sw": "bottom_left_corner", "": "arrow"}

    def _edge_cursor(self, e) -> None:
        cur = self.CURSORS[self._edges(e.x, e.y)]
        if str(self.outer.cget("cursor")) != cur:
            self.outer.configure(cursor=cur)

    def _size_press(self, e, edges: str | None = None) -> None:
        t = self.top
        self._drag = (edges or self._edges(e.x, e.y), e.x_root, e.y_root, t.winfo_x(), t.winfo_y(), t.winfo_width(),
                      t.winfo_height())

    def _size_motion(self, e) -> None:
        if not self._drag or not self._drag[0]:
            return
        edges, x0, y0, x, y, w, h = self._drag
        s = self.app.scaling()
        mw, mh = int(self.MIN_W * s), max(int(self.MIN_H * s), self._need_h())
        dx, dy = e.x_root - x0, e.y_root - y0
        if "e" in edges:
            w = max(mw, w + dx)
        if "w" in edges:
            nw = max(mw, w - dx)
            x, w = x + w - nw, nw
        if "s" in edges:
            h = max(mh, h + dy)
        if "n" in edges:
            nh = max(mh, h - dy)
            y, h = y + h - nh, nh
        self.top.geometry(f"{w}x{h}+{x}+{y}")

    # -- вміст ------------------------------------------------------------------------------------------
    def count(self) -> int:
        return max(1, min(3, int(self.app.settings["overlay_count"])))

    def order(self) -> list[int]:
        """Які значення на яких місцях: 0 — найновіше. Збережений порядок — лише якщо він повний."""
        n = self.count()
        got = [i for i in self.app.settings["overlay_order"] if type(i) is int]
        return got if sorted(got) == list(range(n)) else list(range(n))

    def refresh(self, force: bool = False) -> None:
        app = self.app
        n, horiz = self.count(), bool(app.settings["overlay_horizontal"])
        texts = [r["text"] for r in app.recent[:n]]
        shape = (n, horiz, tuple(self.order()), app._dark, app.settings["overlay_tint"], app.settings["overlay_sat"],
                 sat_of(1), app.scaling(), app.settings["overlay_bold"], app.settings["overlay_font"],
                 app.settings["overlay_ink"], app.settings["overlay_frame"])
        if force or self.sig is None or self.sig[0] != shape:
            self._build(n, horiz)
            if self.visible:
                self._ensure_h()
        elif self.sig[1] == texts:
            return
        elif self._frozen is not None and texts and texts[0] == self._frozen and self._pointer_inside():
            return                                 # щойно скопіювали звідси: нічого не стрибає з-під курсора
        self._frozen = None
        self.sig = (shape, texts)
        for p in self.panes:
            t = p["value"] = texts[p["n"]] if p["n"] < len(texts) else ""
            box = p["text"]
            box.configure(state="normal")
            box.delete("1.0", "end")
            box.insert("1.0", t.strip() or "—")    # порожні рядки на початку ховали б сам текст
            box.configure(state="disabled")

    def _build(self, n: int, horiz: bool) -> None:
        app, col = self.app, self.app.col
        bg, _hover, border = self.colors()
        line_col = blend(col(ink(border)), col(border), 0.22)      # тонкі межі: білу рамку видно й на білому
        plain = self.frame_color() in ("#ffffff", self.GRAY)
        btn_bg = (BTN2 if plain else border)
        self.font.configure(size=-max(8, round(self.font_px() * app.scaling())),
                            weight="bold" if app.settings["overlay_bold"] else "normal")
        text_fg = app.settings["overlay_ink"] or col(ink(bg))
        if self.body is not None:
            self.body.destroy()
        for wdg in (self.outer, self.top_row):
            wdg.configure(bg=col(border))
        self.outer.configure(highlightthickness=1, highlightbackground=line_col)
        for wdg in (self.bar, self.gear, self.grip):
            wdg.configure(bg=col(border), fg=col(ink(border)))
        if self.tools is not None:
            self._build_tools()
        self.body = tk.PanedWindow(self.outer, orient="horizontal" if horiz else "vertical", sashwidth=self.SASH, bd=0,
                                   bg=col(border), opaqueresize=True)
        self.body.pack(fill="both", expand=True, padx=self.EDGE, pady=(1, self.EDGE))
        self.body.bind("<ButtonRelease-1>", lambda e: self._save_sizes(), add="+")
        # вікно розтягують — частки ті самі; після вбудованого перерахунку PanedWindow, а не до нього
        self._sash_job = None
        self.body.bind("<Configure>", self._sashes_later, add="+")
        self.panes = []
        for k in self.order():
            fr = tk.Frame(self.body, bg=col(bg), highlightthickness=1, highlightbackground=line_col, cursor="hand2")
            btn = tk.Label(fr, text="Copy", font=app.pf.bold, width=5, bg=col(btn_bg), fg=col(ink(btn_bg)),
                           cursor="hand2", padx=4, pady=1)
            btn.pack(side="bottom" if horiz else "right", anchor="se" if horiz else "ne", padx=4, pady=3)
            box = tk.Text(fr, wrap="word", bd=0, highlightthickness=0, font=self.font, bg=col(bg), fg=text_fg,
                          width=1, height=1, padx=8, pady=3, cursor="hand2", state="disabled", takefocus=0)
            box.pack(fill="both", expand=True)
            # без класу Text: його клік на Windows забирає фокус (вікно програми ставало «активним», і це ховалось).
            # Виділення — своє: клік копіює все, протягування — лише виділений шматок; коліщатко — прокрутка
            box.bindtags((str(box), str(self.top), "all"))
            box.tag_configure("pick", background=ACCENT, foreground="#ffffff")
            box.bind("<ButtonPress-1>", lambda e, b=box: self._pick_press(b, e))
            box.bind("<B1-Motion>", lambda e, b=box: self._pick_motion(b, e))
            box.bind("<ButtonRelease-1>", lambda e, b=box, k=k: self._pick_release(b, k, e))
            box.bind("<MouseWheel>", lambda e, b=box: b.yview_scroll(-1 if e.delta > 0 else 1, "units"))
            line, press = self.font.metrics("linespace") + 8, btn.winfo_reqheight() + 8
            self._pane_min = line + press if horiz else max(line, press)
            self.body.add(fr, minsize=int(60 * app.scaling()) if horiz else self._pane_min, stretch="always")
            for wdg in (fr, btn):                  # уся комірка — кнопка; перетягнути на іншу — поміняти місцями
                wdg.bind("<ButtonPress-1>", lambda e, k=k: self._swap_press(k))
                wdg.bind("<B1-Motion>", self._swap_motion)
                wdg.bind("<ButtonRelease-1>", self._swap_release)
            for wdg in (fr, btn, box):
                wdg.bind("<Button-3>", lambda e: self.toggle_tools())
            self.panes.append({"n": k, "frame": fr, "btn": btn, "text": box, "line": line_col, "value": "",
                               "btn_look": (col(btn_bg), col(ink(btn_bg))), "job": None})
        self.grip.lift()

    def _sashes_later(self, _e=None) -> None:
        if self._sash_job is None:
            self._sash_job = self.top.after_idle(self._sashes_now)

    def _sashes_now(self) -> None:
        self._sash_job = None
        try:
            self._place_sashes()
        except tk.TclError:
            pass

    def _place_sashes(self) -> None:
        """Відновлює збережені розміри елементів (частки довжини); без них — порівну."""
        n = len(self.panes)
        if n < 2 or self.body is None:
            return
        fr = [v for v in self.app.settings["overlay_sizes"] if isinstance(v, (int, float)) and 0 < v < 1]
        if len(fr) != n or not 0.98 < sum(fr) < 1.02:
            fr = [1 / n] * n
        horiz = str(self.body.cget("orient")) == "horizontal"
        total = (self.body.winfo_width() if horiz else self.body.winfo_height()) - self.SASH * (n - 1)
        if total < 20:
            return
        # саме розміри елементів, а не sash_place: межі до першої розкладки PanedWindow «не слухаються»
        for p, share in zip(self.panes, fr):
            self.body.paneconfigure(p["frame"], **{"width" if horiz else "height": max(1, int(total * share))})

    def _save_sizes(self) -> None:
        horiz = str(self.body.cget("orient")) == "horizontal"
        sizes = [p["frame"].winfo_width() if horiz else p["frame"].winfo_height() for p in self.panes]
        if len(sizes) > 1 and sum(sizes) > 0:
            self.app.settings["overlay_sizes"] = [round(v / sum(sizes), 4) for v in sizes]

    # -- кнопка й поля комірки: клік — копіювати, перетягнути на іншу — поміняти місцями ------------------------------------------------------------------
    def _pane_at(self, x: int, y: int) -> dict | None:
        for p in self.panes:
            f = p["frame"]
            if f.winfo_rootx() <= x < f.winfo_rootx() + f.winfo_width() \
                    and f.winfo_rooty() <= y < f.winfo_rooty() + f.winfo_height():
                return p
        return None

    def _swap_press(self, k: int) -> None:
        self._swap = k

    def _swap_motion(self, e) -> None:
        over = self._pane_at(e.x_root, e.y_root)
        for p in self.panes:
            on = p is over and p["n"] != getattr(self, "_swap", None)
            p["frame"].configure(highlightbackground=self.app.col(ACCENT) if on else p["line"])

    def _swap_release(self, e) -> None:
        k, self._swap = getattr(self, "_swap", None), None
        over = self._pane_at(e.x_root, e.y_root)
        for p in self.panes:
            p["frame"].configure(highlightbackground=p["line"])
        if k is None or over is None:
            return
        if over["n"] != k:
            self.swap(k, over["n"])
        else:
            self.copy(k)

    def swap(self, a: int, b: int) -> None:
        order = self.order()
        i, j = order.index(a), order.index(b)
        order[i], order[j] = order[j], order[i]
        self.app.settings["overlay_order"] = order
        self.refresh()

    # -- копіювання звідси ----------------------------------------------------------------------------------
    def copy(self, k: int, part: str = "") -> None:
        # саме те, що видно в цій комірці (після копіювання порядок «останніх» змінюється)
        text = part or next((p["value"] for p in self.panes if p["n"] == k), "")
        if not text.strip():
            return
        self._frozen = text
        self.app.copy_to_clipboard(text)
        self.flash(k)

    def _pointer_inside(self) -> bool:
        t = self.top
        try:
            x, y = t.winfo_pointerxy()
            return (t.winfo_rootx() <= x < t.winfo_rootx() + t.winfo_width()
                    and t.winfo_rooty() <= y < t.winfo_rooty() + t.winfo_height())
        except tk.TclError:
            return False

    def flash(self, k: int) -> None:
        """Скопійовано: «Copy» цієї комірки на мить стає зеленою «✓» — без жодних написів."""
        p = next((p for p in self.panes if p["n"] == k), None)
        if p is None:
            return
        if p["job"] is not None:
            self.top.after_cancel(p["job"])
        p["btn"].configure(text="✓", bg="#107c10", fg="#ffffff")

        def back() -> None:
            p["job"] = None
            try:
                p["btn"].configure(text="Copy", bg=p["btn_look"][0], fg=p["btn_look"][1])
            except tk.TclError:                    # вікно тим часом перебудували або закрили
                pass
        p["job"] = self.top.after(1000, back)

    def _pick_press(self, box, e) -> None:
        box.tag_remove("pick", "1.0", "end")
        self._pick = (box.index(f"@{e.x},{e.y}"), e.x, e.y)

    def _pick_motion(self, box, e) -> None:
        start = getattr(self, "_pick", None)
        if start is None or abs(e.x - start[1]) + abs(e.y - start[2]) < 12 * self.app.scaling():
            return
        a, b = start[0], box.index(f"@{e.x},{e.y}")
        if box.compare(b, "<", a):
            a, b = b, a
        box.tag_remove("pick", "1.0", "end")
        box.tag_add("pick", a, b)

    def _pick_release(self, box, k: int, e) -> None:
        if getattr(self, "_pick", None) is None:
            return
        self._pick_motion(box, e)                  # останній рух міг не дійти — у копії бракувало б літери
        self._pick = None
        got = box.tag_ranges("pick")
        part = box.get(got[0], got[1]) if got else ""
        if len(part.strip()) < 2:                  # рука здригнулась — це клік, а не виділення
            part = ""
            box.tag_remove("pick", "1.0", "end")
        self.copy(k, part)

    # -- вигляд: колір, насиченість, кількість, напрям --------------------------------------------------------
    def colors(self) -> tuple:
        """(фон, фон при наведенні, рамка) вікна; без кольору — білий фон."""
        tint_, sat = self.app.settings["overlay_tint"], self.app.settings["overlay_sat"]
        frame = self.frame_color()
        if tint_ in ("", "#ffffff"):
            bg, hover, border = CARD, CARD_HOVER, frame
        else:
            bg, hover, border = card_colors(tint_, sat=sat if sat >= 0 else None, which=1)
        return bg, hover, (frame, frame) if frame else border

    def frame_color(self) -> str:
        """Колір рамки: вибраний; якщо не вибирали — сірий, а в кольоровому вікні ("") — за кольором фону."""
        st = self.app.settings
        return st["overlay_frame"] or (self.GRAY if st["overlay_tint"] in ("", "#ffffff") else "")

    def toggle_tools(self) -> None:
        t = self.top
        if self.tools is not None:
            self.tools.destroy()
            self.tools = None
            if self._grown and (t.winfo_width(), t.winfo_height(), t.winfo_x(), t.winfo_y()) == self._grown[1]:      # розмір не міняли — як було
                t.geometry(self._grown[0])
            self._grown = None
            return
        self._build_tools()
        t.update_idletasks()
        was = f"{t.winfo_width()}x{t.winfo_height()}+{t.winfo_x()}+{t.winfo_y()}"
        w = max(t.winfo_width(), self.tools.winfo_reqwidth() + 2 * self.EDGE)
        h = t.winfo_height() + self.tools.winfo_reqheight()
        x, y = t.winfo_x(), t.winfo_y()
        area = work_area_at(x + 5, y + 5) or (0, 0, t.winfo_screenwidth(), t.winfo_screenheight())
        x, y = max(area[0], min(x, area[2] - w)), max(area[1], min(y, area[3] - h))
        t.geometry(f"{w}x{h}+{x}+{y}")
        self._grown = (was, (w, h, x, y))

    def font_px(self) -> int:
        return max(9, min(32, int(self.app.settings["overlay_font"])))

    def _set(self, key: str, value) -> None:
        self.app.settings[key] = value
        self.refresh(force=True)

    def _build_tools(self) -> None:
        app, st = self.app, self.app.settings
        if self.tools is not None:
            self.tools.destroy()
        box = self.tools = tk.Frame(self.outer, bg=app.col(CARD))
        box.pack(fill="x", padx=self.EDGE, pady=(2, 0), after=self.top_row)
        rows = [tk.Frame(box, bg=app.col(CARD)) for _ in range(5)]
        for i in (0, 4, 1, 2, 3):                  # «Рамка» — одразу під «Фон»
            rows[i].pack(fill="x", padx=4, pady=3)

        def button(row, text, run, on=False, bg=None):
            b = tk.Label(row, text=text, font=app.pf.bold, cursor="hand2", padx=7, pady=2, bd=0, highlightthickness=2,
                         bg=bg or app.col(ACCENT_SOFT if on else BTN2), fg=app.col(TEXT),
                         highlightbackground=app.col(ACCENT if on else CARD_BORDER))
            b.pack(side="left", padx=2)
            b.bind("<ButtonRelease-1>", lambda e: run())
            return b

        def caption(row, text):
            tk.Label(row, text=text, font=app.pf.small, width=7, anchor="w", bg=app.col(CARD),
                     fg=app.col(TEXT)).pack(side="left")

        caption(rows[0], "Фон")
        self.swatches = [button(rows[0], "  ", lambda c=c: self._set("overlay_tint", c), (st["overlay_tint"] or "#ffffff")
                                == c, c) for c in ["#ffffff"] + PALETTE]
        caption(rows[4], "Рамка")
        self.frames = [button(rows[4], "  ", lambda c=c: self._set("overlay_frame", c), self.frame_color() == c, c)
                       for c in ["#ffffff", self.GRAY] + PALETTE]
        caption(rows[2], "Текст")
        self.inks = [button(rows[2], "А", lambda c=c: self._set("overlay_ink", c), st["overlay_ink"] == c,
                            c or None) for c in ["", "#000000", "#ffffff"] + PALETTE[:6]]
        for b, c in zip(self.inks, ["", "#000000", "#ffffff"] + PALETTE[:6]):
            b.configure(fg=app.col(TEXT) if not c else "#000000" if c == "#ffffff" else "#ffffff", text="А" if c else "Авто")
        caption(rows[3], "Шрифт")
        bold = bool(st["overlay_bold"])
        self.bold_btn = button(rows[3], "Ж  Жирний", lambda: self._set("overlay_bold", not bold), bold)
        px = self.font_px()
        button(rows[3], "A −", lambda: self._set("overlay_font", max(9, px - 2)))
        button(rows[3], "A ＋", lambda: self._set("overlay_font", min(32, px + 2)))
        sat = st["overlay_sat"] if st["overlay_sat"] >= 0 else round(sat_of(1) * 100)
        button(rows[1], "Колір −", lambda: self._set("overlay_sat", max(0, sat - 15)))
        button(rows[1], "Колір ＋", lambda: self._set("overlay_sat", min(100, sat + 15)))
        for n in (1, 2, 3):
            button(rows[1], str(n), lambda n=n: app.set_overlay_count(n), self.count() == n)
        horiz = bool(st["overlay_horizontal"])
        button(rows[1], "▤" if horiz else "▥", lambda: app.set_overlay_horizontal(not horiz))
        stay = bool(st["overlay_stay"])
        self.stay_btn = button(rows[3], "Не ховати", lambda: app.set_overlay_stay(not stay), stay)
        button(rows[1], "Вимкнути", lambda: app.root.after_idle(app.set_overlay, False))


class TextDialog(_Dialog):
    def __init__(self, app: "App", title: str, prompt: str, initial: str = ""):
        super().__init__(app, title, 460, 220)
        card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        ctk.CTkLabel(card, text=prompt, anchor="w", text_color=TEXT, font=app.f.dlg).pack(
            fill="x", padx=20, pady=(18, 8))
        self.var = tk.StringVar(value=initial)
        self.entry = ctk.CTkEntry(card, textvariable=self.var, height=44, corner_radius=12,
                                  fg_color=INPUT, border_color=PANEL_BORDER, font=app.f.dlg)
        self.entry.pack(fill="x", padx=20)
        self.entry.bind("<Return>", lambda e: self.ok())
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=18)
        ctk.CTkButton(row, text="Гаразд", width=112, height=40, corner_radius=12, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, command=self.ok, font=app.f.dlg_bold).pack(side="right")
        ctk.CTkButton(row, text="Скасувати", width=112, height=40, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, command=self.cancel,
                      font=app.f.dlg).pack(side="right", padx=10)
        self.after(120, self._focus)

    def _focus(self) -> None:
        try:
            self.entry.focus_set()
            self.entry.select_range(0, "end")
        except tk.TclError:
            pass

    def ok(self) -> None:
        self.result = self.var.get()
        self.destroy()


class SnippetDialog(_Dialog):
    """Новий / редагування запису: текст (з оформленням — жирний і колір, для всього тексту або фрагментів),
    папка, аппенди v.2 / конструктор. Результат: (текст, id папки, v2, ctor, style) або None."""

    def __init__(self, app: "App", title: str, text: str = "", category: str | None = None, v2: dict | None = None,
                 ctor: dict | None = None, style: dict | None = None, fill_plan: dict | None = None,
                 view: str | None = None, record_id: str | None = None):
        super().__init__(app, title, 680, 660)
        self.view = view if view in VARIANT_VIEWS else None     # вигляд вибору варіантів (None — типовий)
        self.record_id = record_id
        self.share_links: dict[str, set] = {}                  # спільні варіанти з вкладених редакторів
        self.fill_plan = clean_fill_plan(fill_plan)     # система ______ цього запису (None — як у загальних ⚙)
        self.plan_changed = False
        self.v2 = copy.deepcopy(v2) if v2 else None
        self.ctor = copy.deepcopy(ctor) if ctor else None
        # папки — повним шляхом («Chargebacks / Suspicious cards»), остання — «Швидкі фрази»
        self.names = {app.preset.category_path(c["id"]): c["id"] for c in app.preset.categories}
        self.names[PHRASES_NAME] = PHRASES_ID
        card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        head = ctk.CTkFrame(card, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(14, 6))
        ctk.CTkLabel(head, text="Текст", anchor="w", text_color=MUTED, font=app.f.body).pack(side="left")
        # оформлення: виділений фрагмент (речення, символи) — або, без виділення, увесь текст
        mk = lambda txt, cmd, w=44, **kw: ctk.CTkButton(head, text=txt, width=w, height=32, corner_radius=9,  # noqa: E731
                                                       fg_color=BTN2, hover_color=BTN2_HOVER, text_color=TEXT,
                                                       command=cmd, **kw)
        self.clear_btn = mk("Без оформлення", self.clear_style, 130, font=app.f.body)
        self.clear_btn.pack(side="right")
        self.color_btn = mk("A  Колір…", self.pick_color, 100, font=app.f.dlg_bold)
        self.color_btn.pack(side="right", padx=6)
        self.bold_btn = mk("B", self.toggle_bold, 44, font=app.f.dlg_bold)
        self.bold_btn.pack(side="right")
        # теги {{user}} / {{назва}} прямо в тексті запису — без конструктів (підставляються при вставці)
        self.tag_btn = mk("{ } Тег", self.tag_popup, 80, font=app.f.body)
        self.tag_btn.pack(side="right", padx=(0, 6))
        self.style_hint = ctk.CTkLabel(card, text="Виділіть фрагмент — жирний / колір лише для нього; без виділення — "
                                                  "для всього тексту. Ctrl+B — жирний.",
                                       anchor="w", text_color=MUTED, font=app.f.small)
        self.style_hint.pack(fill="x", padx=20, pady=(0, 4))
        self.text = ctk.CTkTextbox(card, height=240, wrap="word", corner_radius=12, border_width=1,
                                   border_color=PANEL_BORDER, fg_color=INPUT, text_color=TEXT,
                                   font=app.f.dlg, undo=True)
        self.text.pack(fill="both", expand=True, padx=20)
        self.text.insert("1.0", text)
        tb = self.text._textbox
        self._base_font = tkfont.Font(font=tb.cget("font"))
        self._bold_font = tkfont.Font(font=tb.cget("font"))
        self._bold_font.configure(weight="bold")
        self._base_fg = tb.cget("fg")
        tb.tag_configure("b", font=self._bold_font)
        st = clean_style(style, text) or {}
        self.whole = {k: st[k] for k in ("bold", "color") if k in st}
        for r in st.get("runs", []):
            a, b = tk_text_index(tb, text, r["s"]), tk_text_index(tb, text, r["e"])
            if r.get("b"):
                tb.tag_add("b", a, b)
            if r.get("c"):
                tb.tag_configure("c" + r["c"], foreground=r["c"])
                tb.tag_add("c" + r["c"], a, b)
        self._apply_whole()
        self.text.bind("<Control-b>", lambda e: (self.toggle_bold(), "break")[1])
        self.text.bind("<Control-B>", lambda e: (self.toggle_bold(), "break")[1])
        v2row = ctk.CTkFrame(card, fg_color="transparent")
        v2row.pack(fill="x", padx=20, pady=(12, 0))
        self.v2_var = tk.BooleanVar(value=bool(self.v2))
        ctk.CTkCheckBox(v2row, text="Копіпаста з варіантами аппенду (v.2)", variable=self.v2_var, font=app.f.dlg,
                        text_color=TEXT, checkbox_width=24, checkbox_height=24, corner_radius=7, border_width=2,
                        fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self._sync_v2).pack(side="left")
        self.v2_btn = ctk.CTkButton(v2row, text="Аппенди…", width=130, height=36, corner_radius=10, fg_color=BTN2,
                                    hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.edit_v2)
        self.v2_btn.pack(side="right")
        # аппенди ⇄ конструктор: перенести варіанти в іншу систему без втрат
        self.conv_btn = ctk.CTkButton(v2row, text="⇅", width=40, height=36, corner_radius=10, fg_color=BTN2,
                                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.convert)
        self.conv_btn.pack(side="right", padx=6)
        crow = ctk.CTkFrame(card, fg_color="transparent")
        crow.pack(fill="x", padx=20, pady=(10, 0))
        self.ctor_var = tk.BooleanVar(value=bool(self.ctor) and not self.v2)
        ctk.CTkCheckBox(crow, text="Конструктор (дерево продовжень)", variable=self.ctor_var, font=app.f.dlg,
                        text_color=TEXT, checkbox_width=24, checkbox_height=24, corner_radius=7, border_width=2,
                        fg_color=ACCENT, hover_color=ACCENT_HOVER, command=lambda: self._sync_v2("ctor")).pack(side="left")
        self.ctor_btn = ctk.CTkButton(crow, text="Конструкти…", width=130, height=36, corner_radius=10, fg_color=BTN2,
                                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.edit_ctor)
        self.ctor_btn.pack(side="right")
        self.view_btn = ctk.CTkButton(crow, text="", width=130, height=36, corner_radius=10, fg_color=BTN2,
                                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.body, command=self.toggle_view)
        self.view_btn.pack(side="right", padx=6)
        self._sync_v2()
        self.text.bind("<Control-Return>", lambda e: (self.ok(), "break")[1])
        self.text.bind("<Control-a>", lambda e: (self.text.tag_add("sel", "1.0", "end-1c"), "break")[1])
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=18)
        ctk.CTkLabel(row, text="Категорія:", text_color=TEXT, font=app.f.dlg).pack(side="left")
        cat = app.preset.category(category)
        self.cat_var = tk.StringVar(value=app.preset.category_path(cat["id"]) if cat else (next(iter(self.names), "")))
        ctk.CTkOptionMenu(row, variable=self.cat_var, values=list(self.names) or [""], width=220, height=40,
                          corner_radius=12, fg_color=BTN2, button_color=BTN2_HOVER, button_hover_color=BTN2_HOVER,
                          text_color=TEXT, dropdown_font=app.f.dlg, font=app.f.dlg).pack(side="left", padx=12)
        ctk.CTkButton(row, text="Зберегти", width=112, height=40, corner_radius=12, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, command=self.ok, font=app.f.dlg_bold).pack(side="right")
        ctk.CTkButton(row, text="Скасувати", width=112, height=40, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, command=self.cancel,
                      font=app.f.dlg).pack(side="right", padx=10)
        self.after(120, self._focus)

    # -- оформлення тексту ---------------------------------------------------------------------------------
    def insert_tag(self, ref: str) -> None:
        tb = self.text._textbox
        if tb.tag_ranges("sel"):
            tb.delete("sel.first", "sel.last")
        tb.insert("insert", ref)
        self.text.focus_set()

    def tag_popup(self) -> None:
        w = self.tag_btn
        _tag_menu(self, self.app, self.insert_tag, self.new_tag, self.blank_system).tk_popup(
            w.winfo_rootx(), w.winfo_rooty() + w.winfo_height())

    def blank_system(self) -> None:
        """Система ______ замість тегів: що підставляє кожен ______ цього запису."""
        res = FillPlanDialog(self.app, self.fill_plan, sample=self.text.get("1.0", "end-1c"), own=True).run()
        try:
            self.grab_set()
        except tk.TclError:
            pass
        if res is None:
            return
        self.fill_plan = None if res == "inherit" else res
        self.plan_changed = True
        self.style_hint.configure(text="Система ______: " + (fill_plan_label(self.fill_plan) if self.fill_plan else
                                                              "як у загальних налаштуваннях (⚙)"))

    def new_tag(self) -> None:
        tag = TagDialog(self.app, None).run()
        try:
            self.grab_set()
        except tk.TclError:
            pass
        if tag and tag.get("name"):
            self.insert_tag(tag_ref(tag["name"]))

    def _sel(self) -> tuple[str, str] | None:
        r = self.text._textbox.tag_ranges("sel")
        return (str(r[0]), str(r[1])) if r else None

    def _apply_whole(self) -> None:
        """Оформлення всього тексту — шрифт і колір самого поля (нові символи теж його отримують)."""
        tb = self.text._textbox
        tb.configure(font=self._bold_font if self.whole.get("bold") else self._base_font,
                     fg=self.whole.get("color") or self._base_fg)

    def _attrs(self) -> list[tuple[bool, str | None]]:
        """Посимвольне оформлення фрагментів у полі (без оформлення всього тексту)."""
        tb = self.text._textbox
        text = tb.get("1.0", "end-1c")
        attrs: list[tuple[bool, str | None]] = [(False, None)] * len(text)
        for tag in tb.tag_names():
            if tag != "b" and not tag.startswith("c#"):
                continue
            rng = tb.tag_ranges(tag)
            for a, b in zip(rng[0::2], rng[1::2]):
                i, j = len(tb.get("1.0", a)), len(tb.get("1.0", b))
                for k in range(i, min(j, len(text))):
                    bold, color = attrs[k]
                    attrs[k] = (True, color) if tag == "b" else (bold, tag[1:])
        return attrs

    def toggle_bold(self) -> None:
        tb, sel = self.text._textbox, self._sel()
        if not sel:
            self.whole["bold"] = not self.whole.get("bold")
            if not self.whole["bold"]:
                self.whole.pop("bold")
            self._apply_whole()
            return
        i, j = len(tb.get("1.0", sel[0])), len(tb.get("1.0", sel[1]))
        attrs = self._attrs()
        if all(attrs[k][0] for k in range(i, min(j, len(attrs)))):
            tb.tag_remove("b", *sel)
        else:
            tb.tag_add("b", *sel)

    def pick_color(self) -> None:
        tb, sel = self.text._textbox, self._sel()
        cur = None
        if sel:
            attrs = self._attrs()
            k = len(tb.get("1.0", sel[0]))
            cur = attrs[k][1] if k < len(attrs) else None
        else:
            cur = self.whole.get("color")
        res = ColorDialog(self.app, "Колір виділеного тексту" if sel else "Колір усього тексту", cur, allow_reset=True,
                          reset_label="Без кольору").run()
        try:
            self.grab_set()
        except tk.TclError:
            pass
        if not res:
            return
        color = res[1].lower() if res[0] == "set" and res[1] else None
        if sel:
            for tag in tb.tag_names():
                if tag.startswith("c#"):
                    tb.tag_remove(tag, *sel)
            if color:
                tb.tag_configure("c" + color, foreground=color)
                tb.tag_add("c" + color, *sel)
                tb.tag_raise("c" + color)
            tb.tag_add("sel", *sel)
        else:
            if color:
                self.whole["color"] = color
            else:
                self.whole.pop("color", None)
            self._apply_whole()

    def clear_style(self) -> None:
        tb, sel = self.text._textbox, self._sel()
        rng = sel or ("1.0", "end")
        for tag in tb.tag_names():
            if tag == "b" or tag.startswith("c#"):
                tb.tag_remove(tag, *rng)
        if not sel:
            self.whole = {}
            self._apply_whole()

    def style(self) -> dict | None:
        text = self.text.get("1.0", "end-1c")
        st = dict(self.whole)
        runs = style_runs_from_chars(self._attrs())
        if runs:
            st["runs"] = runs
        return clean_style(st, text)

    def _sync_v2(self, changed: str = "v2") -> None:
        """Аппенди v.2 і конструктор — взаємовиключні: увімкнення одного вимикає інше."""
        if changed == "v2" and self.v2_var.get():
            self.ctor_var.set(False)
        elif changed == "ctor" and self.ctor_var.get():
            self.v2_var.set(False)
        on = self.v2_var.get()
        n = len((self.v2 or {}).get("options", []))
        self.v2_btn.configure(state="normal" if on else "disabled",
                              text=f"Аппенди… ({n})" if on and n else "Аппенди…")
        on = self.ctor_var.get()
        n = ctor_count(self.ctor)
        self.ctor_btn.configure(state="normal" if on else "disabled",
                                text=f"Конструкти… ({n})" if on and n else "Конструкти…")
        self.view_btn.configure(text="Вибір: " + ("список" if self.cur_view() == "list" else "плитки"))
        has = (self.v2_var.get() and self.v2) or (self.ctor_var.get() and self.ctor)
        self.conv_btn.configure(state="normal" if has else "disabled")

    def cur_view(self) -> str:
        if self.view:
            return self.view
        return "list" if self.v2_var.get() and not self.ctor_var.get() else "tiles"

    def toggle_view(self) -> None:
        """Вигляд вікна вибору цього запису: плитки ⇄ список (як аппенди)."""
        self.view = "tiles" if self.cur_view() == "list" else "list"
        self._sync_v2("none")

    def convert(self) -> None:
        """«⇅»: аппенди → конструктор або конструктор → аппенди (без втрат; вигляд вибору не змінюється)."""
        text = self.text.get("1.0", "end-1c")
        self.view = self.cur_view()
        if self.v2_var.get() and self.v2:
            self.ctor, self.v2 = v2_to_ctor(text, self.v2), None
            self.ctor_var.set(True)
            self._sync_v2("ctor")
        elif self.ctor_var.get() and self.ctor:
            self.v2, self.ctor = ctor_to_v2(text, self.ctor), None
            self.v2_var.set(True)
            self._sync_v2("v2")

    def _take(self, dlg) -> None:
        """Вигляд і спільні варіанти з вкладеного редактора."""
        if getattr(dlg, "view_changed", False):
            self.view = dlg.view
        self.share_links.update(getattr(dlg, "share_links", {}) or {})

    def edit_ctor(self) -> None:
        dlg = CtorEditDialog(self.app, self.text.get("1.0", "end-1c"), self.ctor, fill_plan=self.fill_plan,
                             view=self.cur_view(), record_id=self.record_id)
        res = dlg.run()
        try:
            self.grab_set()
        except tk.TclError:
            pass
        if dlg.plan_changed:
            self.fill_plan, self.plan_changed = dlg.fill_plan, True
        if res is not None:
            self.ctor = res or None
            self._take(dlg)
        self._sync_v2("none")

    def edit_v2(self) -> None:
        dlg = V2OptionsDialog(self.app, self.v2, main=self.text.get("1.0", "end-1c"), view=self.cur_view(),
                              record_id=self.record_id)
        res = dlg.run()
        try:
            self.grab_set()                         # після вкладеного діалогу повертаємо захоплення собі
        except tk.TclError:
            pass
        if res is not None:
            self.v2 = res or None
            self._take(dlg)
        self._sync_v2()

    def _focus(self) -> None:
        try:
            self.text.focus_set()
        except tk.TclError:
            pass

    def ok(self) -> None:
        text = self.text.get("1.0", "end-1c")
        cat_id = self.names.get(self.cat_var.get())
        if not text.strip() or not cat_id:
            return
        self.result = (text, cat_id, clean_v2(self.v2) if self.v2_var.get() else None,
                       clean_ctor(self.ctor) if self.ctor_var.get() else None, self.style())
        self.destroy()


V2_KIND_LABELS = {"end": "●  Кінцевий", "group": "▶  Підгрупа", "addon": "◆  Додатковий", "folder": "■  Папка"}
V2_KIND_BY_LABEL = {v: k for k, v in V2_KIND_LABELS.items()}
V2_COLORS = {"end": "#22a559", "group": "#ff8a1f", "addon": "#e81123"}     # зелений · помаранчевий · червоний (як на малюнку)


class V2OptionsDialog(_Dialog):
    """Редактор аппендів копіпасти v.2: список варіантів одного рівня; «▶ Підгрупа» має власний вкладений список.
    Типи: ● кінцевий (клік додає текст і завершує вибір) · ▶ підгрупа (клік відкриває наступну групу; галочка
    «додавати текст» — чи додається текст самої підгрупи) · ◆ додатковий (у вікні вибору — галочка; «увімк.» — чи
    стоїть вона за замовчуванням) · ■ папка (на першому кроці: обраний у ній шлях дописується, вибір — знову).
    Як у конструктора: колір і фігура (●), «⋯» — підпис у виборі, тег, повний текст; «⇄» — спільний
    (крос-копіпастний) варіант; «⧉ / ⎘» — варіанти через буфер (сумісні з конструктором); вигляд вибору.
    Результат: нормалізований {"options": [...]} (порожній {} — без аппендів) або None. Обрані записи для спільних
    варіантів — share_links, вигляд — view (застосовує той, хто відкрив)."""

    def __init__(self, app: "App", v2: dict | None, main: str = "", view: str | None = None,
                 record_id: str | None = None):
        super().__init__(app, "Аппенди копіпасти (v.2)", 920, 660)
        self.main = (main or "").strip()
        self.view = view if view in VARIANT_VIEWS else "list"
        self.record_id = record_id
        self.share_links: dict[str, set] = {}
        self.view_changed = False
        self.root_opts: list[dict] = copy.deepcopy((v2 or {}).get("options", []))
        self.path: list[dict] = []                         # вузли-підгрупи, в які ми зайшли
        card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(14, 4))
        self.back_btn = ctk.CTkButton(top, text="◀ Назад", width=96, height=34, corner_radius=10, fg_color=BTN2,
                                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.up)
        self.crumb = ctk.CTkLabel(top, text="", anchor="w", text_color=TEXT, font=app.f.dlg_bold)
        self.view_btn = ctk.CTkButton(top, text="", width=150, height=34, corner_radius=10, fg_color=BTN2,
                                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.toggle_view)
        self.view_btn.pack(side="right")
        self.lib_btn = ctk.CTkButton(top, text="⇄ Спільний ▾", width=130, height=34, corner_radius=10, fg_color=BTN2,
                                     hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.library)
        self.lib_btn.pack(side="right", padx=8)
        self.crumb.pack(side="left", fill="x", expand=True)
        self.list = ScrollFrame(card, fg_color="transparent", corner_radius=0,
                                           scrollbar_button_color=SCROLL, scrollbar_button_hover_color=SCROLL_HOVER)
        self.list.pack(fill="both", expand=True, padx=10, pady=4)
        self.note = ctk.CTkLabel(card, text="", anchor="w", text_color=MUTED, font=app.f.body)
        self.note.pack(fill="x", padx=20)
        bottom = ctk.CTkFrame(card, fg_color="transparent")
        bottom.pack(fill="x", padx=18, pady=(6, 16))
        ctk.CTkButton(bottom, text="＋ Додати аппенд", width=170, height=40, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg_bold, command=self.add).pack(side="left")
        ctk.CTkButton(bottom, text="⧉ Копіювати варіанти", width=170, height=40, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.copy_variants
                      ).pack(side="left", padx=(10, 0))
        ctk.CTkButton(bottom, text="⎘ Вставити варіанти", width=160, height=40, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.paste_variants
                      ).pack(side="left", padx=(10, 0))
        ctk.CTkButton(bottom, text="Готово", width=112, height=40, corner_radius=12, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, font=app.f.dlg_bold, command=self.accept).pack(side="right")
        ctk.CTkButton(bottom, text="Скасувати", width=112, height=40, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.cancel).pack(side="right", padx=10)
        self.rebuild()

    # -- поточний рівень ---------------------------------------------------------------
    def current(self) -> list[dict]:
        return self.path[-1].setdefault("children", []) if self.path else self.root_opts

    def stem(self) -> str:
        """Повний текст до поточного рівня (основний текст + шматки підгруп) — для варіантів через буфер."""
        st = self.main
        for n in self.path:
            if n.get("folder"):
                st = ""
            elif n.get("full"):
                st = (n.get("text") or "").strip()
            elif n.get("join", True):
                t = (n.get("text") or "").strip()
                st = f"{st} {t}".strip() if t else st
        return st

    def _regrab(self) -> None:
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def add(self) -> None:
        self.current().append({"id": uuid.uuid4().hex, "text": "", "kind": "end"})
        self.rebuild(focus_last=True)

    def up(self) -> None:
        if self.path:
            self.path.pop()
            self.rebuild()

    def open_group(self, node: dict) -> None:
        node.setdefault("children", [])
        self.path.append(node)
        self.rebuild()

    def toggle_view(self) -> None:
        self.view = "tiles" if self.view == "list" else "list"
        self.view_changed = True
        self.view_btn.configure(text="Вигляд: " + ("список" if self.view == "list" else "плитки"))

    def copy_variants(self) -> None:
        """Варіанти поточного рівня → буфер (у форматі конструктора: вставляються і в аппенди, і в конструктор)."""
        st, depth = self.stem(), len(self.path)
        ctor = clean_ctor({"options": [c for c in (variant_node_to_ctor(n, st, depth) for n in
                                                   (clean_v2({"options": self.current()}) or {}).get("options", []))
                                       if c]})
        data = ctor_to_clip(ctor, st)
        if not data:
            self.note.configure(text="Немає варіантів для копіювання — спершу додайте аппенди", text_color=DANGER)
            return
        self.app.copy_to_clipboard(data)
        self.note.configure(text=f"✓ Скопійовано варіантів: {ctor_count(ctor)}. Вставляються в аппенди й у "
                                 "конструктор іншого запису («⎘ Вставити варіанти»)", text_color=COPIED)

    def paste_variants(self) -> None:
        try:
            raw = self.clipboard_get()
        except tk.TclError:
            raw = ""
        st, depth = self.stem(), len(self.path)
        got = ctor_from_clip(raw, st)
        if not got:
            self.note.configure(text="У буфері немає скопійованих варіантів («⧉ Копіювати варіанти»)", text_color=DANGER)
            return
        new = [v for v in (ctor_node_to_variant(n, st, depth) for n in got["options"]) if v]
        self.current().extend(new)
        self.rebuild()
        self.note.configure(text=f"✓ Вставлено варіантів: {ctor_count(got)}", text_color=COPIED)

    def library(self) -> None:
        """«⇄ Спільний ▾»: додати на цей рівень спільний варіант з бібліотеки пресета."""
        def add(e):
            node = copy.deepcopy(e["node"])
            node["shared"] = e["id"]
            if self.path:
                node.pop("folder", None)
            self.current().append(node)
            self.rebuild()
        w = self.lib_btn
        _library_menu(self, _tree_sids(self.root_opts), add).tk_popup(w.winfo_rootx(), w.winfo_rooty() + w.winfo_height())

    @smooth
    def rebuild(self, focus_last: bool = False) -> None:
        for w in self.list.winfo_children():
            w.destroy()
        if self.path:
            self.back_btn.pack(side="left", padx=(0, 10), before=self.crumb)
        else:
            self.back_btn.pack_forget()
        self.view_btn.configure(text="Вигляд: " + ("список" if self.view == "list" else "плитки"))
        names = ["Основний текст"] + [clip(n.get("text") or "…", 24) for n in self.path]
        self.crumb.configure(text="  ›  ".join(names) + ("   — вкладена група" if self.path else "   — перший рівень"))
        items = self.current()
        last = None
        for i, node in enumerate(items):
            last = self._row(items, i, node)
        if not items:
            ctk.CTkLabel(self.list, text="Поки порожньо. Натисніть «＋ Додати аппенд».", text_color=MUTED,
                         font=self.app.f.body).pack(pady=40)
        if focus_last and last is not None:
            self.after(60, last.focus_set)

    def _row(self, items: list[dict], i: int, node: dict):
        app = self.app
        kind = node.get("kind", "end")
        color = node.get("color") or V2_COLORS[kind]
        shared = bool(node.get("shared"))
        row = ctk.CTkFrame(self.list, corner_radius=12, fg_color=tint(color, 0.16, 0.26),
                           border_width=2 if shared else 1,
                           border_color=ACCENT if shared else (blend(color, CARD_BORDER[0], 0.5),
                                                               blend(color, CARD_BORDER[1], 0.55)))
        row.pack(fill="x", padx=4, pady=4)
        kinds = [k for k in V2_KIND_LABELS if k != "folder" or not self.path]
        menu = ctk.CTkOptionMenu(row, values=[V2_KIND_LABELS[k] for k in kinds], width=150, height=36, corner_radius=10,
                                 fg_color=BTN2, button_color=BTN2_HOVER, button_hover_color=BTN2_HOVER,
                                 text_color=TEXT, font=app.f.dlg, dropdown_font=app.f.dlg,
                                 command=lambda label, n=node: self._set_kind(n, V2_KIND_BY_LABEL[label]))
        menu.set(V2_KIND_LABELS["folder" if node.get("folder") else kind])
        menu.grid(row=0, column=0, padx=(10, 8), pady=10)
        var = tk.StringVar(value=node.get("text", ""))
        var.trace_add("write", lambda *a, n=node, v=var: n.__setitem__("text", v.get()))
        entry = ctk.CTkEntry(row, textvariable=var, height=36, corner_radius=10, fg_color=INPUT,
                             border_color=PANEL_BORDER, text_color=TEXT, font=app.f.dlg,
                             placeholder_text="Назва папки" if node.get("folder") else "Текст аппенду")
        entry.grid(row=0, column=1, sticky="ew", padx=4)
        row.grid_columnconfigure(1, weight=1)
        col = 2
        if kind in ("group", "addon") and not node.get("folder"):
            key, label = ("join", "додавати текст") if kind == "group" else ("on", "увімк.")
            flag = tk.BooleanVar(value=bool(node.get(key, kind == "group")))
            ctk.CTkCheckBox(row, text=label, variable=flag, font=app.f.body, text_color=TEXT, checkbox_width=22,
                            checkbox_height=22, corner_radius=6, border_width=2, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                            width=110, command=lambda n=node, k=key, f=flag: n.__setitem__(k, f.get())
                            ).grid(row=0, column=col, padx=6)
            node[key] = flag.get()
            col += 1
        if kind == "group":
            n_ch = len(node.get("children", []))
            ctk.CTkButton(row, text=(f"Папка ▸ ({n_ch})" if node.get("folder") else f"Підгрупа ▸ ({n_ch})"),
                          width=120, height=36, corner_radius=10, fg_color=ACCENT,
                          hover_color=ACCENT_HOVER, font=app.f.dlg, command=lambda n=node: self.open_group(n)
                          ).grid(row=0, column=col, padx=6)
            col += 1
        own = node.get("color")                         # колір і фігура (як у конструкта)
        ctk.CTkButton(row, text=shape_for_color(own) if own else "●", width=34, height=34, corner_radius=9,
                      text_color="#ffffff" if own else TEXT, fg_color=own or BTN2,
                      hover_color=blend(own, "#000000", 0.2) if own else BTN2_HOVER, font=app.f.icon,
                      command=lambda n=node: self.pick_color(n)).grid(row=0, column=col, padx=2)
        col += 1
        inside = any(p.get("shared") for p in self.path)
        sh = ctk.CTkButton(row, text="⇄", width=34, height=34, corner_radius=9, text_color="#ffffff" if shared else TEXT,
                           fg_color=ACCENT if shared else BTN2, hover_color=ACCENT_HOVER if shared else BTN2_HOVER,
                           font=app.f.body)
        sh.configure(command=lambda n=node, w=sh: _share_menu(self, n, inside, self.rebuild).tk_popup(
            w.winfo_rootx(), w.winfo_rooty() + w.winfo_height()))
        sh.grid(row=0, column=col, padx=2)
        col += 1
        more = ctk.CTkButton(row, text="⋯", width=34, height=34, corner_radius=9, fg_color=BTN2, hover_color=BTN2_HOVER,
                             text_color=TEXT, font=app.f.body)
        more.configure(command=lambda n=node, e=entry, w=more: self._more(n, e).tk_popup(
            w.winfo_rootx(), w.winfo_rooty() + w.winfo_height()))
        more.grid(row=0, column=col, padx=2)
        col += 1
        for text, delta in (("▲", -1), ("▼", 1)):
            ctk.CTkButton(row, text=text, width=34, height=34, corner_radius=9, fg_color=BTN2, hover_color=BTN2_HOVER,
                          text_color=TEXT, font=app.f.body, command=lambda d=delta, n=node: self._move(n, d)
                          ).grid(row=0, column=col, padx=2)
            col += 1
        ctk.CTkButton(row, text="✕", width=34, height=34, corner_radius=9, fg_color="transparent", hover_color=DANGER_SOFT,
                      text_color=DANGER, font=app.f.body, command=lambda n=node: self._delete(n)
                      ).grid(row=0, column=col, padx=(2, 10))
        if node.get("label") or node.get("full"):
            info = (("У виборі: «" + clip(node["label"], 60) + "»") if node.get("label") else "") + \
                   ("   · повний текст (замінює побудоване до нього)" if node.get("full") else "")
            ctk.CTkLabel(row, text=info.strip(" ·"), anchor="w", text_color=ink(tint(color, 0.16, 0.26), "muted"),
                         font=app.f.small).grid(row=1, column=1, columnspan=col, sticky="w", padx=4, pady=(0, 6))
        return entry

    def _more(self, node: dict, entry) -> tk.Menu:
        """«⋯» аппенду: підпис у виборі, тег, повний текст."""
        m = tk.Menu(self, tearoff=0, font=self.app.f.dlg)
        m.add_command(label="Підпис у виборі…" + (f"  («{clip(node['label'], 24)}»)" if node.get("label") else ""),
                      command=lambda: self._label(node))

        def insert(ref, e=entry):
            e.insert("insert", ref)
            e.focus_set()
        m.add_command(label="{ } Вставити тег…", command=lambda: _tag_menu(
            self, self.app, insert, lambda: self._new_tag(insert)).tk_popup(self.winfo_pointerx(), self.winfo_pointery()))
        if node.get("kind") != "addon" and not node.get("folder"):
            m.add_command(label=("✓ " if node.get("full") else "") + "Повний текст — замінює побудоване до нього",
                          command=lambda: self._toggle_full(node))
        return m

    def _new_tag(self, insert) -> None:
        tag = TagDialog(self.app, None).run()
        self._regrab()
        if tag and tag.get("name"):
            insert(tag_ref(tag["name"]))

    def _label(self, node: dict) -> None:
        res = TextDialog(self.app, "Підпис у виборі", "Як показувати у вікні вибору (порожньо — текст):",
                         node.get("label", "")).run()
        self._regrab()
        if res is None:
            return
        if res.strip():
            node["label"] = res.strip()
        else:
            node.pop("label", None)
        self.rebuild()

    def _toggle_full(self, node: dict) -> None:
        if node.get("full"):
            node.pop("full")
        else:
            node["full"] = True
        self.rebuild()

    def pick_color(self, node: dict) -> None:
        res = ColorDialog(self.app, "Колір аппенду", node.get("color"), allow_reset=True,
                          reset_label="Без кольору").run()
        self._regrab()
        if not res:
            return
        if res[0] == "set":
            node["color"] = res[1]
        else:
            node.pop("color", None)
        self.rebuild()

    def _set_kind(self, node: dict, kind: str) -> None:
        if kind == "folder":
            node.update(kind="group", folder=True, join=False)
            node.pop("full", None)
        else:
            node.pop("folder", None)
            node["kind"] = kind
        if node["kind"] == "group":
            node.setdefault("join", True)
            node.setdefault("children", [])
        self.rebuild()

    def _move(self, node: dict, delta: int) -> None:
        items = self.current()
        i = items.index(node)
        j = i + delta
        if 0 <= j < len(items):
            items[i], items[j] = items[j], items[i]
            self.rebuild()

    def _delete(self, node: dict) -> None:
        self.current().remove(node)
        self.rebuild()

    def accept(self) -> None:
        self.result = clean_v2({"options": self.root_opts}) or {}
        sids = _tree_sids(self.result.get("options"))
        self.share_links = {k: v for k, v in self.share_links.items() if k in sids}
        self.destroy()


def _tag_menu(dlg, app: "App", insert, on_new, on_blanks=None) -> tk.Menu:
    """Меню вставки тегу: {{user}} (користувачі з буфера), власні теги пресета, «Новий тег…»; унизу — система
    «______» замість тегів (за замовчуванням — теги): вставити ______ і обрати, що підставляє кожен ______."""
    m = tk.Menu(dlg, tearoff=0, font=app.f.dlg)

    def counts(name: str, default: int) -> tk.Menu:
        """Підменю: скільки номерів підтягувати саме тут ({{назва:N}}); «як у тезі» — {{назва}}."""
        sub = tk.Menu(m, tearoff=0, font=app.f.dlg)
        sub.add_command(label=("Як у тезі (" + (str(default) if default else "усі") + ")") if name != USER_TAG
                        else "Усі з останніх записів", command=lambda: insert(tag_ref(name)))
        for n in (1, 2, 3, 4, 5, 6, 8, 10):
            sub.add_command(label=f"{n} найновіш{'е' if n == 1 else 'і'}   →  {tag_ref(name, n)}",
                            command=lambda n=n: insert(tag_ref(name, n)))
        only = tk.Menu(sub, tearoff=0, font=app.f.dlg)
        for n in range(1, 11):
            only.add_command(label=f"Лише {n}-те значення   →  {tag_ref(name, -n)}",
                             command=lambda n=n: insert(tag_ref(name, -n)))
        sub.add_separator()
        sub.add_cascade(label="Лише одне — N-те значення (новіші пропускаються)", menu=only)
        return sub
    m.add_cascade(label=f"{tag_ref(USER_TAG)}   — користувачі з буфера ({{LINK:USER:…:E}}, …)",
                  menu=counts(USER_TAG, 0))
    for t in app.preset.tags:
        tpl = infer_tag(t["ex_in"], t["ex_out"])
        m.add_cascade(label=f"{tag_ref(t['name'])}   — напр. {clip(render_tag(tpl, ['111', '222']), 40)}",
                      menu=counts(t["name"], t.get("count", 0)))
    m.add_separator()
    m.add_command(label="＋ Новий тег…", command=on_new)
    if on_blanks is not None:
        m.add_separator()
        m.add_command(label="Вставити ______  (система ______ замість тегів)", command=lambda: insert("______"))
        m.add_command(label="Система ______: що підставляє кожен ______ (акаунт, картка, пошта, число, запис "
                            "буфера…)", command=on_blanks)
    return m


class TagDialog(_Dialog):
    """Власний тег {{назва}}: приклад входу (номери з буфера) і приклад виходу. З прикладу виводиться шаблон:
    номери у виході замінюються на номери з буфера, решта тексту лишається. Результат: збережений тег або None."""

    def __init__(self, app: "App", tag: dict | None = None):
        super().__init__(app, "Тег" if tag else "Новий тег", 620, 580)
        self.tag = tag
        card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        self.fields = {}
        for key, label, val, ph in (
                ("name", "Назва тегу (у тексті буде {{назва}})", (tag or {}).get("name", ""), "card"),
                ("ex_in", "Приклад входу — як номери лежать у буфері", (tag or {}).get("ex_in", ""), "1234"),
                ("ex_out", "Приклад виходу — що з них має вийти", (tag or {}).get("ex_out", ""), "{LINK:CARD:1234:E}")):
            ctk.CTkLabel(card, text=label, anchor="w", text_color=MUTED, font=app.f.body).pack(
                fill="x", padx=20, pady=(14, 4))
            e = ctk.CTkEntry(card, height=38, corner_radius=10, fg_color=INPUT, border_color=PANEL_BORDER,
                             text_color=TEXT, font=app.f.dlg, placeholder_text=ph)
            e.pack(fill="x", padx=20)
            if val:
                e.insert(0, val)
            e.bind("<KeyRelease>", lambda ev: self.refresh(), add="+")
            self.fields[key] = e
        crow = ctk.CTkFrame(card, fg_color="transparent")
        crow.pack(fill="x", padx=20, pady=(14, 0))
        ctk.CTkLabel(crow, text="Скільки номерів брати з буфера:", text_color=MUTED, font=app.f.body).pack(side="left")
        self.count_by_label = {"Усі з останніх записів": 0}
        self.count_by_label.update({str(n): n for n in (1, 2, 3, 4, 5, 6, 8, 10)})
        self.count_by_label.update({f"Лише {n}-те": -n for n in range(1, 11)})
        self.count_values = list(self.count_by_label)
        cur = (tag or {}).get("count", 0)
        label = next((k for k, v in self.count_by_label.items() if v == cur), self.count_values[0])
        self.count_var = tk.StringVar(value=label)
        ctk.CTkOptionMenu(crow, variable=self.count_var, values=self.count_values, width=210, height=34,
                          corner_radius=10, fg_color=BTN2, button_color=BTN2_HOVER, button_hover_color=BTN2_HOVER,
                          text_color=TEXT, dropdown_font=app.f.dlg, font=app.f.dlg,
                          command=lambda v: self.refresh()).pack(side="left", padx=10)
        self.preview = ctk.CTkLabel(card, text="", anchor="w", justify="left", text_color=TEXT, font=app.f.dlg,
                                    wraplength=540)
        self.preview.pack(fill="x", padx=20, pady=(14, 0))
        self.err = ctk.CTkLabel(card, text="", anchor="w", text_color=DANGER, font=app.f.body)
        self.err.pack(fill="x", padx=20, pady=(4, 0))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=16, side="bottom")
        ctk.CTkButton(row, text="Зберегти", width=112, height=40, corner_radius=12, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, command=self.ok, font=app.f.dlg_bold).pack(side="right")
        ctk.CTkButton(row, text="Скасувати", width=112, height=40, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, command=self.cancel, font=app.f.dlg).pack(side="right", padx=10)
        if tag:
            ctk.CTkButton(row, text="Видалити тег", width=130, height=40, corner_radius=12, fg_color="transparent",
                          hover_color=DANGER_SOFT, text_color=DANGER, command=self.delete, font=app.f.dlg).pack(side="left")
        self.bind("<Return>", lambda e: self.ok())
        self.refresh()
        self.after(120, lambda: self.fields["name"].focus_set())

    def values(self) -> tuple[str, str, str]:
        return tuple(self.fields[k].get() for k in ("name", "ex_in", "ex_out"))

    def count(self) -> int:
        return clean_count(self.count_by_label.get(self.count_var.get(), 0))

    def refresh(self) -> None:
        name, ex_in, ex_out = self.values()
        tpl = infer_tag(ex_in, ex_out)
        if tpl:
            nums = take(["111", "222", "333"], self.count())
            self.preview.configure(text=f"Номери в буфері «111, 222, 333» → {render_tag(tpl, nums)}\n"
                                        f"Номер «111» → {render_tag(tpl, ['111'])}")
        else:
            self.preview.configure(text="Перегляд з'явиться, коли номери з входу знайдуться у виході.")
        self.err.configure(text="")

    def ok(self) -> None:
        name, ex_in, ex_out = self.values()
        problem = self.app.preset.tag_problem(name, ex_in, ex_out, (self.tag or {}).get("id"))
        if problem:
            self.err.configure(text=problem)
            return
        self.result = self.app.preset.save_tag(name, ex_in, ex_out, (self.tag or {}).get("id"), self.count())
        self.destroy()

    def delete(self) -> None:
        self.app.preset.remove_tag(self.tag["id"])
        self.result = {"deleted": True}
        self.destroy()


# --------------------------------------------------------------------------- #
#  Спільні (крос-копіпастні) варіанти: позначити в редакторі, обрати записи, бібліотека пресета
# --------------------------------------------------------------------------- #
def _tree_sids(items) -> set:
    """id спільних варіантів у дереві (аппендів чи конструктора)."""
    out = set()
    for n in items or []:
        if n.get("shared"):
            out.add(n["shared"])
        out |= _tree_sids(n.get("children"))
    return out


class SharedLinkDialog(_Dialog):
    """З якими записами спільний варіант: галочки по записах, згруповані за папками (галочка папки — усі її
    записи). Поточний запис завжди позначений. Результат: множина id записів або None (скасовано)."""

    def __init__(self, app: "App", title: str, selected, current_id: str | None = None):
        super().__init__(app, "Спільний варіант — записи", 640, 640)
        self.current_id = current_id
        self.vars: dict[str, tk.BooleanVar] = {}
        card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        ctk.CTkLabel(card, text="«" + clip(title, 60) + "» — у цих записах (змінюєте в одному — змінюється в усіх):",
                     anchor="w", justify="left", wraplength=560, text_color=TEXT, font=app.f.dlg_bold).pack(
            fill="x", padx=20, pady=(14, 6))
        self.list = ScrollFrame(card, fg_color="transparent", corner_radius=0,
                                scrollbar_button_color=SCROLL, scrollbar_button_hover_color=SCROLL_HOVER)
        self.list.pack(fill="both", expand=True, padx=10, pady=4)
        sel = set(selected or ()) | ({current_id} if current_id else set())
        for cat in app.preset.categories + [getattr(app.preset, "phrases_cat", None) or {"snippets": []}]:
            if not cat["snippets"]:
                continue
            fvar = tk.BooleanVar(value=all(s["id"] in sel for s in cat["snippets"]))
            ctk.CTkCheckBox(self.list, text=cat["name"], variable=fvar, font=app.f.dlg_bold, text_color=TEXT,
                            checkbox_width=22, checkbox_height=22, corner_radius=6, border_width=2, fg_color=ACCENT,
                            hover_color=ACCENT_HOVER, command=lambda c=cat, v=fvar: self._folder(c, v.get())
                            ).pack(anchor="w", padx=8, pady=(10, 2))
            for sn in cat["snippets"]:
                var = tk.BooleanVar(value=sn["id"] in sel)
                self.vars[sn["id"]] = var
                ctk.CTkCheckBox(self.list, text=clip(sn["text"].replace("\n", " "), 70), variable=var,
                                font=app.f.body, text_color=TEXT, checkbox_width=20, checkbox_height=20,
                                corner_radius=6, border_width=2, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                state="disabled" if sn["id"] == current_id else "normal").pack(anchor="w", padx=(36, 8),
                                                                                              pady=1)
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=14)
        ctk.CTkButton(row, text="Зберегти", width=112, height=40, corner_radius=12, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, command=self.ok, font=app.f.dlg_bold).pack(side="right")
        ctk.CTkButton(row, text="Скасувати", width=112, height=40, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, command=self.cancel, font=app.f.dlg).pack(side="right",
                                                                                                        padx=10)

    def _folder(self, cat: dict, on: bool) -> None:
        for sn in cat["snippets"]:
            if sn["id"] != self.current_id:
                self.vars[sn["id"]].set(on)

    def chosen(self) -> set:
        return {k for k, v in self.vars.items() if v.get()} | ({self.current_id} if self.current_id else set())

    def ok(self) -> None:
        self.result = self.chosen()
        self.destroy()


def _share_menu(dlg, node: dict, inside_shared: bool, rebuild) -> tk.Menu:
    """Меню кнопки «⇄» вузла в редакторі аппендів / конструктора. Обрані записи — у dlg.share_links (застосовуються
    після «Готово»); позначка "shared" — у самому вузлі."""
    app = dlg.app
    m = tk.Menu(dlg, tearoff=0, font=app.f.dlg)
    if inside_shared:
        m.add_command(label="Входить до спільного варіанта вище — змінюйте його (зміни підуть в усі записи)",
                      state="disabled")
        return m

    def pick():
        sid = node.get("shared")
        fresh = not sid
        if fresh:
            sid = node["shared"] = uuid.uuid4().hex
        have = dlg.share_links.get(sid)
        if have is None:
            have = set(app.preset.shared_usage(sid))
        res = SharedLinkDialog(app, variant_title(node), have, getattr(dlg, "record_id", None)).run()
        try:
            dlg.grab_set()
        except tk.TclError:
            pass
        if res is None:
            if fresh:
                node.pop("shared", None)
            return
        dlg.share_links[sid] = res
        rebuild()

    def unlink():
        sid = node.pop("shared", None)
        dlg.share_links.pop(sid, None)
        rebuild()
    if node.get("shared"):
        n = len(dlg.share_links.get(node["shared"]) or app.preset.shared_usage(node["shared"]) or [1])
        m.add_command(label=f"Спільний варіант: у записах — {n}. Обрати записи…", command=pick)
        m.add_command(label="Від'єднати тут (зробити звичайним; в інших записах лишається)", command=unlink)
    else:
        m.add_command(label="Зробити спільним (крос-копіпастним) і обрати записи…", command=pick)
    return m


def _library_menu(dlg, present: set, add) -> tk.Menu:
    """Підменю «Спільний з бібліотеки»: варіанти пресета, яких ще немає в цьому дереві."""
    m = tk.Menu(dlg, tearoff=0, font=dlg.app.f.dlg)
    avail = [e for e in dlg.app.preset.shared_variants if e["id"] not in present]
    for e in avail:
        m.add_command(label="⇄  " + clip(variant_title(e["node"]), 60), command=lambda e=e: add(e))
    if not avail:
        m.add_command(label="Бібліотека порожня — позначте варіант кнопкою «⇄»" if not dlg.app.preset.shared_variants
                      else "Усі спільні варіанти вже тут", state="disabled")
    return m


class SharedLibraryDialog(_Dialog):
    """«⋯» → «Спільні варіанти» → «Бібліотека…»: усі спільні варіанти пресета — у скількох записах, «Записи…»
    (додати / прибрати з записів), «Видалити» (з усіх записів і з бібліотеки)."""

    def __init__(self, app: "App"):
        super().__init__(app, "Спільні варіанти пресета", 700, 600)
        card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        ctk.CTkLabel(card, text="Спільний варіант (аппенд чи конструкт разом із продовженнями) однаковий у всіх своїх "
                                "записах: змініть чи доповніть його в будь-якому — зміниться всюди. Позначити варіант "
                                "спільним — кнопка «⇄» у редакторі аппендів або конструктора.",
                     anchor="w", justify="left", wraplength=620, text_color=MUTED, font=app.f.body).pack(
            fill="x", padx=20, pady=(14, 6))
        self.list = ScrollFrame(card, fg_color="transparent", corner_radius=0,
                                scrollbar_button_color=SCROLL, scrollbar_button_hover_color=SCROLL_HOVER)
        self.list.pack(fill="both", expand=True, padx=10, pady=4)
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=20, pady=14)
        ctk.CTkButton(row, text="Готово", width=112, height=40, corner_radius=12, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, command=self.ok, font=app.f.dlg_bold).pack(side="right")
        self.changed = False
        self.rebuild()

    @smooth
    def rebuild(self) -> None:
        for w in self.list.winfo_children():
            w.destroy()
        lib = self.app.preset.shared_variants
        if not lib:
            ctk.CTkLabel(self.list, text="Поки немає спільних варіантів.", text_color=MUTED,
                         font=self.app.f.body).pack(pady=40)
        for e in lib:
            fr = ctk.CTkFrame(self.list, corner_radius=12, fg_color=tint(V2_COLORS["end"], 0.16, 0.26))
            fr.pack(fill="x", padx=4, pady=4)
            n = len(self.app.preset.shared_usage(e["id"]))
            kids = len(e["node"].get("children") or [])
            ctk.CTkLabel(fr, text=f"⇄  {clip(variant_title(e['node']), 60)}" + (f"   ▸ {kids}" if kids else ""),
                         anchor="w", text_color=TEXT, font=self.app.f.dlg).pack(side="left", padx=12, pady=10,
                                                                               fill="x", expand=True)
            ctk.CTkButton(fr, text="✕", width=34, height=34, corner_radius=9, fg_color="transparent",
                          hover_color=DANGER_SOFT, text_color=DANGER, font=self.app.f.body,
                          command=lambda e=e: self.delete(e["id"])).pack(side="right", padx=(2, 10))
            ctk.CTkButton(fr, text=f"Записи… ({n})", width=120, height=34, corner_radius=9, fg_color=BTN2,
                          hover_color=BTN2_HOVER, text_color=TEXT, font=self.app.f.body,
                          command=lambda e=e: self.links(e)).pack(side="right", padx=2)

    def links(self, e: dict) -> None:
        usage = self.app.preset.shared_usage(e["id"])
        res = SharedLinkDialog(self.app, variant_title(e["node"]), usage).run()
        try:
            self.grab_set()
        except tk.TclError:
            pass
        if res is None:
            return
        kind = "ctor"
        for sid in usage:
            found = self.app.preset.find_snippet(sid)
            if found and found[1].get("v2") and not found[1].get("ctor"):
                kind = "v2"
                break
        self.app.preset.link_shared(e["id"], res, kind)
        self.changed = True
        self.rebuild()

    def delete(self, sid: str) -> None:
        self.app.preset.delete_shared(sid)
        self.changed = True
        self.rebuild()

    def ok(self) -> None:
        self.result = self.changed
        self.destroy()


class CtorEditDialog(_Dialog):
    """Редактор конструктора: дерево продовжень. Кожен конструкт — ПОВНИЙ текст (новий одразу містить текст батька),
    у вікні вибору показується лише нова частина. «Продовження ▸» — конструкти наступного кроку для цього конструкту.
    «{ } Тег» вставляє тег ({{user}} — користувачі з буфера, або власний). Результат: {"options": [...]} ({} — без
    конструкторів) або None (скасовано)."""

    def __init__(self, app: "App", root_text: str, ctor: dict | None, fill_plan: dict | None = None,
                 view: str | None = None, record_id: str | None = None):
        super().__init__(app, "Конструктор копіпасти", 1040, 760)
        self.fill_plan = clean_fill_plan(fill_plan)
        self.plan_changed = False
        self.view = view if view in VARIANT_VIEWS else "tiles"     # вигляд вікна вибору (застосовує той, хто відкрив)
        self.record_id = record_id
        self.share_links: dict[str, set] = {}      # спільні варіанти: id → записи (застосовуються після «Готово»)
        self.view_changed = False
        self.root_text = (root_text or "").strip()
        self.root_opts: list[dict] = copy.deepcopy((ctor or {}).get("options", []))
        self.path: list[dict] = []
        self._known: dict[int, str] = {}           # текст конструкта, від якого написані його продовження
        card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        top = ctk.CTkFrame(card, fg_color="transparent")
        top.pack(fill="x", padx=18, pady=(14, 2))
        self.back_btn = ctk.CTkButton(top, text="◀ Назад", width=96, height=34, corner_radius=10, fg_color=BTN2,
                                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.up)
        self.crumb = ctk.CTkLabel(top, text="", anchor="w", text_color=TEXT, font=app.f.dlg_bold)
        # вигляд вибору (плитки / список як аппенди) і особливі конструкти (як в аппендах) — праворуч угорі
        self.view_btn = ctk.CTkButton(top, text="", width=150, height=34, corner_radius=10, fg_color=BTN2,
                                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.toggle_view)
        self.view_btn.pack(side="right")
        self.special_btn = ctk.CTkButton(top, text="＋ Особливий ▾", width=150, height=34, corner_radius=10,
                                         fg_color=BTN2, hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg,
                                         command=self.special)
        self.special_btn.pack(side="right", padx=8)
        self.crumb.pack(side="left", fill="x", expand=True)
        self.parent_lbl = ctk.CTkLabel(card, text="", anchor="w", justify="left", text_color=MUTED, font=app.f.body,
                                       wraplength=960)
        self.parent_lbl.pack(fill="x", padx=20, pady=(2, 4))
        self.list = ScrollFrame(card, fg_color="transparent", corner_radius=0,
                                           scrollbar_button_color=SCROLL, scrollbar_button_hover_color=SCROLL_HOVER)
        self.list.pack(fill="both", expand=True, padx=10, pady=4)
        bottom = ctk.CTkFrame(card, fg_color="transparent")
        bottom.pack(fill="x", padx=18, pady=(6, 16))
        self.add_btn = ctk.CTkButton(bottom, text="＋ Додати конструкт", width=190, height=40, corner_radius=12,
                                     fg_color=BTN2, hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg_bold,
                                     command=self.add)
        self.add_btn.pack(side="left")
        ctk.CTkButton(bottom, text="Теги…", width=96, height=40, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.manage_tags
                      ).pack(side="left", padx=10)
        # варіанти через буфер обміну: скопіювати тут → «Вставити варіанти» в іншому конструкторі
        self.copy_btn = ctk.CTkButton(bottom, text="⧉ Копіювати варіанти", width=180, height=40, corner_radius=12,
                                      fg_color=BTN2, hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg,
                                      command=self.copy_variants)
        self.copy_btn.pack(side="left")
        self.paste_btn = ctk.CTkButton(bottom, text="⎘ Вставити варіанти", width=170, height=40, corner_radius=12,
                                       fg_color=BTN2, hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg,
                                       command=self.paste_variants)
        self.paste_btn.pack(side="left", padx=10)
        self.note = ctk.CTkLabel(card, text="", anchor="w", text_color=MUTED, font=app.f.body)
        self.note.pack(fill="x", padx=20, pady=(0, 4), before=bottom)
        ctk.CTkButton(bottom, text="Готово", width=112, height=40, corner_radius=12, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, font=app.f.dlg_bold, command=self.accept).pack(side="right")
        ctk.CTkButton(bottom, text="Скасувати", width=112, height=40, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.cancel).pack(side="right", padx=10)
        self.rebuild()

    def restem(self, nodes: list[dict] | None = None) -> None:
        """Текст конструкта відредаговано — його продовження одразу починаються з нового тексту."""
        for n in self.root_opts if nodes is None else nodes:
            text = n.get("text", "")
            if text.strip():                       # порожній — ще редагують: старий текст не забуваємо
                if not (n.get("folder") or n.get("pass") or n.get("addon")):
                    restem_children(n, self._known.get(id(n), text), text)
                self._known[id(n)] = text
            self.restem(n.get("children") or [])

    def stems(self) -> list[str]:
        """Текст, від якого пишуться конструкти кожного рівня шляху: стовбур; у папці — порожньо (окремі шматки);
        у прохідній групі — як у її батька (її назва не додається)."""
        out = [self.root_text]
        for n in self.path:
            out.append("" if n.get("folder") else out[-1] if n.get("pass") else n["text"])
        return out

    def parent_text(self) -> str:
        return (self.stems()[-1] or "").strip()

    def toggle_view(self) -> None:
        self.view = "list" if self.view == "tiles" else "tiles"
        self.view_changed = True
        self.view_btn.configure(text="Вигляд: " + ("список" if self.view == "list" else "плитки"))

    def special(self) -> None:
        """«＋ Особливий ▾»: додатковий (галочка), прохідна група, папка, спільний варіант з бібліотеки."""
        m = tk.Menu(self, tearoff=0, font=self.app.f.dlg)
        m.add_command(label="◆ Додатковий — у виборі галочка, шматок дописується в кінець",
                      command=lambda: self.add("addon"))
        m.add_command(label="▶ Прохідна група — лише відкриває продовження (без свого тексту)",
                      command=lambda: self.add("pass"))
        if not self.path:
            m.add_command(label="■ Папка — шлях з неї дописується, потім вибір знову", command=lambda: self.add("folder"))
        m.add_separator()

        def add_shared(e):
            node = variant_node_to_ctor(e["node"], self.parent_text(), len(self.path))
            node["shared"] = e["id"]
            self.current().append(node)
            self.rebuild()
        m.add_cascade(label="⇄ Спільний варіант з бібліотеки", menu=_library_menu(self, _tree_sids(self.root_opts),
                                                                                  add_shared))
        w = self.special_btn
        m.tk_popup(w.winfo_rootx(), w.winfo_rooty() + w.winfo_height())

    def in_folder(self) -> bool:
        return any(n.get("folder") for n in self.path)

    def copy_variants(self) -> None:
        """Варіанти поточного рівня (разом із вкладеними продовженнями) → буфер обміну."""
        data = ctor_to_clip({"options": self.current()}, self.parent_text())
        if not data:
            self.note.configure(text="Немає варіантів для копіювання — спершу додайте конструкти", text_color=DANGER)
            return
        self.app.copy_to_clipboard(data)
        n = ctor_count({"options": self.current()})
        self.note.configure(text=f"✓ Скопійовано варіантів: {n}. Відкрийте інший конструктор → «⎘ Вставити варіанти»",
                            text_color=COPIED)

    def paste_variants(self) -> None:
        """Варіанти з буфера → у кінець поточного рівня; початок варіантів (старий стовбур) замінюється на тутешній."""
        try:
            raw = self.clipboard_get()
        except tk.TclError:
            raw = ""
        got = ctor_from_clip(raw, self.parent_text())
        if not got:
            self.note.configure(text="У буфері немає скопійованих варіантів конструкта (кнопка «⧉ Копіювати варіанти»)",
                                text_color=DANGER)
            return
        self.current().extend(got["options"])
        self.rebuild()
        self.note.configure(text=f"✓ Вставлено варіантів: {ctor_count(got)}", text_color=COPIED)

    def current(self) -> list[dict]:
        return self.path[-1].setdefault("children", []) if self.path else self.root_opts

    def add(self, kind: str | None = None) -> None:
        """«＋ Додати конструкт»: на першому кроці — вибір «Конструкт» чи «Папка» (папка — окремий артефакт:
        її продовження дописуються до копіпасти, після чого вибір відкривається знову)."""
        if kind is None and not self.path:
            m = tk.Menu(self, tearoff=0, font=self.app.f.dlg)
            m.add_command(label="Конструкт — продовження тексту", command=lambda: self.add("ctor"))
            m.add_command(label="Папка — шлях з неї дописується, потім вибір знову", command=lambda: self.add("folder"))
            w = self.add_btn
            m.tk_popup(w.winfo_rootx(), w.winfo_rooty() - int(80 * self.app.scaling()))
            return
        if kind == "folder" and not self.path:
            self.current().append({"id": uuid.uuid4().hex, "folder": True, "text": "Нова папка"})
            self.rebuild(focus_last=True)
            return
        if kind == "addon":
            self.current().append({"id": uuid.uuid4().hex, "addon": True, "text": ""})
            self.rebuild(focus_last=True)
            return
        if kind == "pass":
            self.current().append({"id": uuid.uuid4().hex, "pass": True, "text": "Нова група"})
            self.rebuild(focus_last=True)
            return
        base = self.parent_text()
        self.current().append({"id": uuid.uuid4().hex, "text": base + " " if base else ""})
        self.rebuild(focus_last=True)

    def up(self) -> None:
        if self.path:
            self.path.pop()
            self.rebuild()

    def open_node(self, node: dict) -> None:
        if not node.get("text", "").strip():
            return
        self.path.append(node)
        self.rebuild()

    def _regrab(self) -> None:
        try:
            self.grab_set()
        except tk.TclError:
            pass

    def new_tag(self, insert=None) -> None:
        tag = TagDialog(self.app, None).run()
        self._regrab()
        if tag and insert is not None and tag.get("name"):
            insert(tag_ref(tag["name"]))

    def blank_system(self) -> None:
        """Система ______ замість тегів для цього запису (діє і на конструкти)."""
        res = FillPlanDialog(self.app, self.fill_plan, sample=self.root_text, own=True).run()
        self._regrab()
        if res is None:
            return
        self.fill_plan = None if res == "inherit" else res
        self.plan_changed = True
        self.note.configure(text="Система ______: " + (fill_plan_label(self.fill_plan) if self.fill_plan else
                                                        "як у загальних налаштуваннях (⚙)"), text_color=COPIED)

    def manage_tags(self) -> None:
        m = tk.Menu(self, tearoff=0, font=self.app.f.dlg)
        for t in self.app.preset.tags:
            m.add_command(label=f"✎  {tag_ref(t['name'])}", command=lambda t=t: (TagDialog(self.app, t).run(), self._regrab()))
        if self.app.preset.tags:
            m.add_separator()
        m.add_command(label="＋ Новий тег…", command=self.new_tag)
        m.tk_popup(self.winfo_pointerx(), self.winfo_pointery())

    @smooth
    def rebuild(self, focus_last: bool = False) -> None:
        self.restem()
        for w in self.list.winfo_children():
            w.destroy()
        if self.path:
            self.back_btn.pack(side="left", padx=(0, 10), before=self.crumb)
        else:
            self.back_btn.pack_forget()
        self.view_btn.configure(text="Вигляд: " + ("список" if self.view == "list" else "плитки"))
        parents = self.stems()
        names = ["Стовбур"] + [("Папка «" + clip(n["text"], 18) + "»") if n.get("folder") else
                               ("Група «" + clip(n["text"], 18) + "»") if n.get("pass") else
                               clip(ctor_display(parents[i], n), 22) for i, n in enumerate(self.path)]
        self.crumb.configure(text="  ›  ".join(names) + (f"   — крок {len(self.path) + 1}"))
        base = self.parent_text()
        if self.path and self.path[-1].get("folder"):
            self.parent_lbl.configure(text="Папка «" + clip(self.path[-1]["text"], 60) + "»: кожен конструкт тут — "
                                      "окремий шматок (з власними продовженнями). Обраний шлях ДОПИСУЄТЬСЯ до "
                                      "копіпасти через пробіл, і вибір відкривається знову — можна взяти іншу "
                                      "папку чи конструкт або цю саму ще раз.")
        else:
            self.parent_lbl.configure(text=("Попередній текст: «" + clip(base, 300) + "»\n" if base else "") +
                                  "Кожен конструкт пишіть ПОВНІСТЮ (новий уже починається з попереднього тексту); "
                                  "у виборі буде видно лише нову частину — або те, що впишете в поле «У виборі» "
                                  "під текстом. «None» додається автоматично.")
        items = self.current()
        last = None
        for c in range(self.COLS):
            self.list.grid_columnconfigure(c, weight=1, uniform="tile")
        for i, node in enumerate(items):
            last = self._row(items, node, base, i)
        if not items:
            ctk.CTkLabel(self.list, text="Поки порожньо. Натисніть «＋ Додати конструкт».", text_color=MUTED,
                         font=self.app.f.body).grid(row=0, column=0, columnspan=self.COLS, pady=40)
        if focus_last and last is not None:
            self.after(60, lambda: (last.focus_set(), last.mark_set("insert", "end-1c")))

    COLS = 3              # конструкти — квадратні плитки (як копіпасти), по 3 в ряд
    TILE = 310

    def _row(self, items: list[dict], node: dict, base: str, index: int = 0):
        app = self.app
        own = node.get("color")
        fill, _hover, border = card_colors(own or (V2_COLORS["addon"] if node.get("addon") else CTOR_DEFAULT), which=4)
        shared = bool(node.get("shared"))
        row = ctk.CTkFrame(self.list, corner_radius=14, fg_color=fill,
                           border_width=max(2, border_width(bool(own))) if shared else border_width(bool(own)),
                           border_color=ACCENT if shared else border, width=self.TILE, height=self.TILE + 40)
        muted = ink(fill, "muted")
        row.grid(row=index // self.COLS, column=index % self.COLS, padx=6, pady=6, sticky="nsew")
        row.grid_propagate(False)
        row.grid_rowconfigure(0, weight=1)
        for c in range(4):
            row.grid_columnconfigure(c, weight=1)
        box = ctk.CTkTextbox(row, wrap="word", corner_radius=10, border_width=1, border_color=PANEL_BORDER,
                             fg_color=INPUT, text_color=TEXT, font=app.f.dlg, undo=True)
        box.grid(row=0, column=0, columnspan=4, sticky="nsew", padx=10, pady=(10, 4))
        box.insert("1.0", node.get("text", ""))
        hint = ctk.CTkLabel(row, text="", anchor="w", justify="left", text_color=muted, font=app.f.body,
                            wraplength=self.TILE - 30, height=40)
        hint.grid(row=1, column=0, columnspan=4, sticky="ew", padx=12, pady=(0, 2))
        # як показувати плитку у вікні вибору: порожньо — авто (нова частина тексту), або свій підпис
        lab = ctk.CTkEntry(row, height=32, corner_radius=9, border_width=1, border_color=PANEL_BORDER,
                           fg_color=INPUT, text_color=TEXT, font=app.f.body,
                           placeholder_text="У виборі: як показувати (порожньо — авто)")
        is_folder = bool(node.get("folder"))
        if not is_folder:
            lab.grid(row=2, column=0, columnspan=4, sticky="ew", padx=10, pady=(0, 6))
        if node.get("label"):
            lab.insert(0, node["label"])

        def sync(_e=None, n=node, b=box, h=hint, e=lab):
            n["text"] = b.get("1.0", "end-1c")
            own = e.get().strip()
            if own:
                n["label"] = own
            else:
                n.pop("label", None)
            t = n["text"].strip()
            if n.get("folder"):
                h.configure(text=("Папка «" + clip(t, 60) + "» — у виборі плитка з цією назвою") if t else
                            "Папка без назви не збережеться", text_color=muted)
            elif n.get("addon"):
                h.configure(text=("◆ Додатковий: у виборі — галочка; «" + clip(t, 50) + "» дописується в кінець")
                            if t else "◆ Додатковий: впишіть шматок, що дописується в кінець", text_color=muted)
            elif n.get("pass"):
                h.configure(text=("▶ Прохідна група «" + clip(t, 40) + "»: її назва не додається, продовження — від "
                                  "попереднього тексту") if t else "Група без назви не збережеться", text_color=muted)
            elif not t:
                h.configure(text="Порожній конструкт не збережеться", text_color=muted)
            elif own:
                h.configure(text="У виборі (свій підпис): «" + clip(own, 80) + "»", text_color=muted)
            elif base and not t.casefold().startswith(base.casefold()):
                h.configure(text="⚠ Попередню частину змінено — у виборі буде видно весь текст. "
                                 "Впишіть нижче, як показувати", text_color=DANGER)
            else:
                h.configure(text="У виборі: «" + clip(ctor_label(base, t), 90) + "»", text_color=muted)
        box.bind("<KeyRelease>", sync, add="+")
        lab.bind("<KeyRelease>", sync, add="+")
        for ev in ("<<Paste>>", "<<Cut>>"):
            lab.bind(ev, lambda e, f=sync: self.after(20, f), add="+")
        box.label_entry = lab                     # для тестів
        box.sync_node = sync                      # для тестів / вставки тегів
        for ev in ("<<Paste>>", "<<Cut>>", "<<Undo>>", "<<Redo>>"):
            box.bind(ev, lambda e, f=sync: self.after(20, f), add="+")
        sync()

        def insert(ref, b=box, f=sync):
            b.insert("insert", ref)
            f()
            b.focus_set()
        n_ch = len(node.get("children", []))
        sh = shape_for_color(own) if own else "●"
        btns = ctk.CTkFrame(row, fg_color="transparent")          # колір / фігура і «⇄ спільний»
        btns.grid(row=3, column=0, sticky="w", padx=(10, 4), pady=(0, 6))
        ctk.CTkButton(btns, text=sh, width=40, height=34, corner_radius=9, text_color="#ffffff" if own else TEXT,
                      fg_color=own or BTN2, hover_color=blend(own, "#000000", 0.2) if own else BTN2_HOVER,
                      font=app.f.icon, command=lambda n=node: self.pick_color(n)).pack(side="left")
        inside = any(p.get("shared") for p in self.path)
        shb = ctk.CTkButton(btns, text="⇄", width=34, height=34, corner_radius=9,
                            text_color="#ffffff" if shared else TEXT, fg_color=ACCENT if shared else BTN2,
                            hover_color=ACCENT_HOVER if shared else BTN2_HOVER, font=app.f.body)
        shb.configure(command=lambda n=node, w=shb: _share_menu(self, n, inside, self.rebuild).tk_popup(
            w.winfo_rootx(), w.winfo_rooty() + w.winfo_height()))
        shb.pack(side="left", padx=(4, 0))
        if node.get("addon"):                     # додатковий: галочка за замовчуванням замість продовжень
            on = tk.BooleanVar(value=bool(node.get("on")))
            ctk.CTkCheckBox(row, text="увімкнено за замовч.", variable=on, font=app.f.body, text_color=TEXT,
                            checkbox_width=22, checkbox_height=22, corner_radius=6, border_width=2, fg_color=ACCENT,
                            hover_color=ACCENT_HOVER,
                            command=lambda n=node, v=on: n.__setitem__("on", True) if v.get() else n.pop("on", None)
                            ).grid(row=3, column=1, columnspan=3, sticky="w", padx=(0, 10), pady=(0, 6))
        else:
            ctk.CTkButton(row, text=(f"Відкрити папку ▸ ({n_ch})" if is_folder else f"Відкрити групу ▸ ({n_ch})"
                                     if node.get("pass") else f"Продовження ▸ ({n_ch})"), height=34, corner_radius=9,
                          fg_color=ACCENT, hover_color=ACCENT_HOVER, font=app.f.body,
                          command=lambda n=node: self.open_node(n)
                          ).grid(row=3, column=1, columnspan=3, sticky="ew", padx=(0, 10), pady=(0, 6))
        tag_btn = ctk.CTkButton(row, text="{ } Тег", width=80, height=34, corner_radius=9, fg_color=BTN2,
                                hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.body)
        tag_btn.configure(command=lambda i=insert, w=tag_btn: _tag_menu(
            self, app, i, lambda: self.new_tag(i), self.blank_system).tk_popup(w.winfo_rootx(),
                                                                                w.winfo_rooty() + w.winfo_height()))
        if not is_folder:
            tag_btn.grid(row=4, column=0, sticky="w", padx=(10, 2), pady=(0, 10))
        for col, (text, delta) in enumerate((("◀", -1), ("▶", 1)), start=1):     # порядок плиток: лівіше / правіше
            ctk.CTkButton(row, text=text, width=34, height=34, corner_radius=9, fg_color=BTN2, hover_color=BTN2_HOVER,
                          text_color=TEXT, font=app.f.body, command=lambda d=delta, n=node: self._move(n, d)
                          ).grid(row=4, column=col, padx=2, pady=(0, 10))
        ctk.CTkButton(row, text="✕", width=34, height=34, corner_radius=9, fg_color="transparent", hover_color=DANGER_SOFT,
                      text_color=DANGER, font=app.f.body, command=lambda n=node: self._delete(n)
                      ).grid(row=4, column=3, sticky="e", padx=(2, 10), pady=(0, 10))
        return box

    def _move(self, node: dict, delta: int) -> None:
        items = self.current()
        i = items.index(node)
        j = i + delta
        if 0 <= j < len(items):
            items[i], items[j] = items[j], items[i]
            self.rebuild()

    def pick_color(self, node: dict) -> None:
        """Колір конструкту (кнопка з фігурою в плитці): від кольору залежить і фігура."""
        res = ColorDialog(self.app, "Колір конструкту", node.get("color"), allow_reset=True,
                          reset_label="Без кольору").run()
        self._regrab()
        if not res:
            return
        if res[0] == "set":
            node["color"] = res[1]
        else:
            node.pop("color", None)
        self.rebuild()

    def _delete(self, node: dict) -> None:
        self.current().remove(node)
        self.rebuild()

    def accept(self) -> None:
        self.restem()
        self.result = clean_ctor({"options": self.root_opts}) or {}
        sids = _tree_sids(self.result.get("options"))
        self.share_links = {k: v for k, v in self.share_links.items() if k in sids}
        self.destroy()


VIEW_LABELS = {"tiles": "Плитки", "list": "Список (як аппенди)"}


class CtorDialog(_Dialog):
    """Вибір варіантів продовження — спільний рушій конструктора й аппендів. Зверху — уже побудований текст, нижче —
    продовження поточного кроку (лише нова частина). Два вигляди (на вибір для кожного запису): «Плитки» — квадратні
    плитки свого кольору й останньою «None» (скопіювати побудоване); «Список (як аппенди)» — рядки на всю ширину з
    позначкою ● / ▶ / ◆. Конструкт без продовжень одразу копіюється; з продовженнями — відкриває наступний крок;
    прохідна група — відкриває продовження, не додаючи свого тексту; ◆ додатковий — галочка (його шматок дописується
    в кінець); папка — шлях з неї дописується, і вибір відкривається знову.
    Клавіші: стрілки або Alt+W/S/D — по пунктах, Enter / Space — обрати, Alt+Space / Alt+Enter — обрати й сховати,
    цифри 1–9, 0 — None («Копіювати зараз»), Alt+A / Backspace / Esc — крок назад (з першого кроку — закрити).
    ПКМ по пункту — скопіювати й згорнути. Результат: {"text": готовий текст, "hide": bool} або None."""

    def __init__(self, app: "App", root_text: str, ctor: dict, finalize, on_edit=None, display: str = "tiles",
                 on_view=None, title: str = "Конструктор", edit_label: str = "✎ Конструкти…", link: dict | None = None):
        super().__init__(app, title, 800, 760)
        self.finalize = finalize               # текст → (готовий текст з тегами/користувачами, попередження або "")
        self.on_edit = on_edit
        self.on_view = on_view                 # вигляд змінено кнопкою у вікні → зберегти в записі
        self.root_text = root_text
        self.display = display if display in VARIANT_VIEWS else "tiles"
        if self.display == "list":
            self.COLS = 1                      # список: ↑/↓ — по рядках
        # рівні вибору: (текст конструкту, його продовження, стовбур, назва папки або None). Побудоване — self.acc:
        # стовбур запису + шматки, дописані з папок конструктів (після кожного шляху з папки вибір відкривається знову)
        self.acc = root_text
        self.pieces = 0
        self.stack: list[tuple] = [(root_text, ctor["options"], root_text, None)]
        self.hl = 0
        self.rows: list[tuple[tk.Frame, tk.Label, tuple, tuple]] = []
        self.row_nodes: list[dict | None] = []
        self.ticked: dict[str, bool] = {}      # id додаткового → стан галочки
        self.addons: list[dict] = []           # додаткові з усіх відвіданих кроків (у порядку появи)
        card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        ctk.CTkLabel(card, text="ПОБУДОВАНО", anchor="w", text_color=MUTED, font=app.f.caps).pack(
            fill="x", padx=20, pady=(14, 2))
        self.preview = ctk.CTkTextbox(card, height=120, wrap="word", corner_radius=12, border_width=1,
                                      border_color=PANEL_BORDER, fg_color=INPUT, text_color=TEXT, font=app.f.dlg_bold)
        self.preview.pack(fill="x", padx=18)
        self.warn = ctk.CTkLabel(card, text="", anchor="w", text_color=DANGER, font=app.f.body)
        self.warn.pack(fill="x", padx=20)
        self.level = ctk.CTkLabel(card, text="", anchor="w", text_color=MUTED, font=app.f.body)
        self.level.pack(fill="x", padx=20, pady=(4, 2))
        self.list = ScrollFrame(card, fg_color="transparent", corner_radius=0,
                                           scrollbar_button_color=SCROLL, scrollbar_button_hover_color=SCROLL_HOVER)
        self.list.pack(fill="both", expand=True, padx=10, pady=2)
        # галочка «Append in {LINK:USER:…:E}» (останній користувач з історії буфера) — як у вікні аппендів
        self.link_var = tk.BooleanVar(value=bool(link and link.get("on")))
        self.link_cb = None
        if link is not None:
            extra = ctk.CTkFrame(card, fg_color="transparent")
            extra.pack(fill="x", padx=18, pady=(6, 0))
            self.link_cb = ctk.CTkCheckBox(
                extra, text=link.get("text", ""), variable=self.link_var, font=app.f.dlg, text_color=TEXT,
                checkbox_width=24, checkbox_height=24, corner_radius=7, border_width=2, fg_color=ACCENT,
                hover_color=ACCENT_HOVER, state="normal" if link.get("enabled", True) else "disabled",
                command=self._refresh_preview)
            self.link_cb.pack(side="left")
        bottom = ctk.CTkFrame(card, fg_color="transparent")
        bottom.pack(fill="x", padx=18, pady=(10, 16))
        self.back_btn = ctk.CTkButton(bottom, text="◀ Назад", width=96, height=42, corner_radius=12, fg_color=BTN2,
                                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.back)
        self.back_btn.pack(side="left")
        # «Копіювати зараз» — те саме, що «None»: побудоване без подальшого вибору (Alt + клік — ще й сховати)
        self.now_btn = ctk.CTkButton(bottom, text="Копіювати зараз", width=150, height=42, corner_radius=12,
                                     fg_color=ACCENT, hover_color=ACCENT_HOVER, font=app.f.dlg_bold)
        self.now_btn.pack(side="left", padx=(8, 0))
        for w in (self.now_btn._canvas, getattr(self.now_btn, "_text_label", None)):
            if w is not None:
                w.bind("<ButtonPress-1>", lambda e: setattr(self, "_ctrl", bool(e.state & ALT_MASK)), add="+")
        self._ctrl = False
        self.now_btn.configure(command=lambda: self.finish(self.current_text(), getattr(self, "_ctrl", False)))
        if on_edit is not None:
            ctk.CTkButton(bottom, text=edit_label, width=130, height=42, corner_radius=12, fg_color=BTN2,
                          hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.edit
                          ).pack(side="left", padx=(8, 0))
        ctk.CTkButton(bottom, text="Скасувати", width=96, height=42, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.cancel).pack(side="right")
        # вигляд вибору (плитки / список як аппенди) — перемикається тут і запам'ятовується для запису
        self.view_btn = ctk.CTkButton(bottom, text="", width=150, height=42, corner_radius=12, fg_color=BTN2,
                                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.toggle_view)
        self.view_btn.pack(side="right", padx=(0, 8))
        self.bind("<Escape>", lambda e: self.step_back())
        # у редагованому тексті угорі (після папки) клавіші друкують, а не ходять по плитках
        self.bind("<BackSpace>", lambda e: None if self._typing(e) else self.back())
        self.bind("<Left>", lambda e: None if self._typing(e) else self._hl(-1))     # плитки: стрілки по сітці
        self.bind("<Right>", lambda e: None if self._typing(e) else self._hl(1))
        self.bind("<Up>", lambda e: None if self._typing(e) else self._hl(-self.COLS))
        self.bind("<Down>", lambda e: None if self._typing(e) else self._hl(self.COLS))
        self.bind("<Return>", lambda e: None if self._typing(e) and not e.state & ALT_MASK else
                  self._activate(self.hl, hide=bool(e.state & ALT_MASK)))
        self.bind("<KP_Enter>", lambda e: self._activate(self.hl, hide=bool(e.state & ALT_MASK)))
        self.bind("<Key>", self._digit)
        # як у головному вікні: Alt+W/S/D — по плитках, Alt+A — крок назад (з першого кроку — закрити вікно),
        # Space — обрати, Alt+Space — обрати й сховати програму (незалежно від розкладки)
        self.bind("<Alt-KeyPress>", self._alt_key)
        self.bind("<KeyPress-space>", self._space)
        self.render_level()
        self.after(120, self.focus_set)

    def _alt_key(self, e):
        k = self.app._nav_key(e)
        if k == "a":
            self.step_back()
        elif k == "w":
            self._hl(-self.COLS)
        elif k == "s":
            self._hl(self.COLS)
        elif k == "d":
            self._hl(1)
        elif k == "space":
            self.alt_space()
        else:
            return None
        return "break"

    def _typing(self, e) -> bool:
        return getattr(e, "widget", None) is self.preview._textbox

    def _space(self, e):
        if self._typing(e) and not e.state & ALT_MASK:
            return None
        if e.state & ALT_MASK:
            self.alt_space()
        else:
            self._activate(self.hl)
        return "break"

    def alt_space(self) -> None:
        self._activate(self.hl, hide=True)

    def step_back(self) -> None:
        """Крок назад: попередній крок конструктора; з першого — закрити вибір (назад до папки)."""
        if len(self.stack) > 1:
            self.back()
        else:
            self.cancel()

    def current_text(self) -> str:
        self._sync_acc()
        text, _opts, stem, _folder = self.stack[-1]
        return ctor_compose(self.acc, text, stem)

    def options(self) -> list[dict]:
        return self.stack[-1][1]

    def editable(self) -> bool:
        """Після шляху з папки (на першому кроці) побудований текст угорі можна редагувати."""
        return self.pieces > 0 and len(self.stack) == 1

    def _sync_acc(self) -> None:
        if self.editable() and str(self.preview.cget("state")) == "normal":
            self.acc = self.preview.get("1.0", "end-1c")

    def _in_folder(self) -> bool:
        return any(f is not None for _t, _o, _s, f in self.stack)

    def _leaf(self, node: dict) -> str:
        """Готовий текст, якщо обрати конструкт ``node`` на поточному рівні."""
        self._sync_acc()
        return ctor_compose(self.acc, node.get("text", ""), self.stack[-1][2])

    def _with_addons(self, text: str) -> str:
        """Позначені ◆ додаткові — у кінець (як в аппендах)."""
        extra = [a["text"] for a in self.addons if self.ticked.get(a["id"])]
        return v2_compose(text, [], extra) if extra else text

    def _piece_done(self, text: str) -> None:
        """Шлях у папці пройдено: шматок дописано, вибір знову з першого кроку (там і та сама папка ще раз)."""
        self.acc = text
        self.pieces += 1
        root = self.stack[0]
        self.stack = [root]
        self.render_level()

    def toggle_view(self) -> None:
        """Плитки ⇄ список (як аппенди); вибір лишається на тому самому кроці."""
        self._sync_acc()
        self.display = "list" if self.display == "tiles" else "tiles"
        if self.display == "list":
            self.COLS = 1
        else:
            self.__dict__.pop("COLS", None)
        self.render_level()
        if self.on_view is not None:
            self.on_view(self.display)

    @smooth
    def render_level(self) -> None:
        for w in self.list.winfo_children():
            w.destroy()
        self.rows = []
        self.row_nodes = []
        depth = len(self.stack) - 1
        self.back_btn.configure(state="normal" if depth else "disabled")
        self.view_btn.configure(text="Вигляд: " + ("список" if self.display == "list" else "плитки"))
        folder = self.stack[-1][3]
        if folder is not None:
            self.level.configure(text=f"Папка «{clip(folder, 40)}» — оберіть, що дописати (після цього вибір "
                                      f"відкриється знову):")
        elif self.editable():
            self.level.configure(text="Дописано. Текст угорі можна редагувати; оберіть ще конструкт чи папку — "
                                      "або None, щоб скопіювати:")
        else:
            self.level.configure(text="Оберіть продовження:" if not depth else
                                 f"Крок {depth + 1} — оберіть продовження:")
        stem_text = self.stack[-1][0]
        tiles = self.display == "tiles"
        for c in range(3):
            if tiles:
                self.list.grid_columnconfigure(c, weight=1, uniform="tile")
            else:
                self.list.grid_columnconfigure(c, weight=1 if c == 0 else 0, uniform="")
        for i, node in enumerate(self.options()):              # лише текст продовження — без номерів і значків
            if node.get("addon") and node["id"] not in self.ticked:
                self.ticked[node["id"]] = bool(node.get("on"))
                self.addons.append(node)
            more = bool(node.get("children"))
            color = node.get("color")
            label = ctor_display(stem_text, node)
            if tiles:
                if node.get("addon"):
                    label = ("✓ " if self.ticked.get(node["id"]) else "◆ ") + label
                    color = color or V2_COLORS["addon"]
                self._option(i, label, color or (CTOR_DEFAULT if more or node.get("folder") else CTOR_LEAF))
            else:
                kind = "addon" if node.get("addon") else "group" if more or node.get("folder") else "end"
                self._option_row(i, node, label, color or V2_COLORS[kind], kind)
            self.row_nodes.append(node)
        if tiles:
            self._option(len(self.options()), "None — залишити як є і скопіювати", None)
            self.row_nodes.append(None)
        self.hl = 0
        self._paint()
        self._refresh_preview()

    def _refresh_preview(self) -> None:
        base = self.current_text()
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        if self.editable():                         # сирий текст (______ і теги заповняться під час копіювання)
            self.preview.insert("1.0", base)
            self.warn.configure(text="")
            return
        text, warn = self.finalize(self._with_addons(base))
        self.preview.insert("1.0", text)
        self.preview.configure(state="disabled")
        self.warn.configure(text=warn or "")

    COLS = 3              # продовження — квадратні плитки (як копіпасти в режимі плиток)
    TILE = 228

    RADIUS = 24           # заокруглені плитки

    def _bind_row(self, i: int, widgets) -> None:
        for w in widgets:
            w.bind("<Button-1>", lambda e, n=i: self._activate(n, hide=bool(e.state & ALT_MASK)))
            w.bind("<Button-3>", lambda e, n=i: self._right_copy(n))     # правий клік — скопіювати й згорнути
            w.bind("<Enter>", lambda e, n=i: self._hover(n, True))
            w.bind("<Leave>", lambda e, n=i: self._hover(n, False))

    def _option(self, i: int, label: str, color: str | None) -> None:
        # плитки вибору: своя насиченість (⚙ → «Кольори й рамки»), інакше — як записи, але щонайменше «середньо»
        lv = sat_params(_SAT[4] if _SAT[4] is not None else max(_SAT[0], LEVEL_SAT[1]))
        base = tint(color, *lv[0]) if color else BTN2
        hover = tint(color, *lv[2]) if color else BTN2_HOVER
        sc = self.app.scaling()
        fr = ctk.CTkFrame(self.list, width=self.TILE, height=self.TILE, corner_radius=self.RADIUS, fg_color=base,
                          border_width=3, border_color=base, cursor="hand2")
        fr.grid(row=i // self.COLS, column=i % self.COLS, padx=6, pady=6)
        fr.pack_propagate(False)
        lbl = tk.Label(fr, text=label, font=self.app.pf.card, anchor="w", justify="left", bg=self.app.col(base),
                       fg=self.app.col(ink(base) if color else MUTED),
                       wraplength=int((self.TILE - 44) * sc), padx=4, pady=4, cursor="hand2")
        lbl.pack(fill="both", expand=True, padx=int(14 * sc), pady=int(14 * sc))   # жирний; по центру по висоті
        self._bind_row(i, (fr, lbl))
        self.rows.append((fr, lbl, base, hover))

    def _option_row(self, i: int, node: dict, label: str, color: str, kind: str) -> None:
        """Рядок у вигляді «Список (як аппенди)»: світлий заокруглений рядок на всю ширину, ● / ▶ / ◆ і текст."""
        base, hover = tint(color, 0.22, 0.34), tint(color, 0.38, 0.5)
        sc = self.app.scaling()
        fr = ctk.CTkFrame(self.list, corner_radius=14, fg_color=base, border_width=2, border_color=base,
                          cursor="hand2")
        fr.grid(row=i, column=0, columnspan=3, sticky="ew", padx=6, pady=4)
        fr._cm_cb = None
        if kind == "addon":
            var = tk.BooleanVar(value=self.ticked.get(node["id"], False))
            cb = ctk.CTkCheckBox(fr, text="", variable=var, width=30, checkbox_width=26, checkbox_height=26,
                                 corner_radius=8, border_width=2, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                 bg_color=base, command=lambda n=node, v=var: self._tick(n, v.get()))
            cb.pack(side="left", padx=(12, 0), pady=8)
            fr._cm_cb, fr._cm_var = cb, var
        mark = {"addon": "◆", "group": "▶"}.get(kind, "●")
        lbl = tk.Label(fr, text=f"{mark}  {label}", font=self.app.pf.phrase, anchor="w", justify="left",
                       bg=self.app.col(base), fg=self.app.col(ink(base)), wraplength=int(620 * sc),
                       padx=10, pady=10, cursor="hand2")
        lbl.pack(side="left", fill="x", expand=True, padx=(4, 10), pady=3)
        self._bind_row(i, (fr, lbl))
        self.rows.append((fr, lbl, base, hover))

    def _fill_of(self, i: int, hovered: bool) -> tuple:
        fr, lbl, base, hover = self.rows[i]
        if hovered or (self.display == "list" and i == self.hl):
            return hover                             # у списку підсвічений рядок — темніший (як на знімку)
        return base

    def _hover(self, i: int, on: bool) -> None:
        if 0 <= i < len(self.rows):
            fr, lbl, base, hover = self.rows[i]
            fill = self._fill_of(i, on)
            if getattr(fr, "_cm_fill", None) == fill:
                return
            fr._cm_fill = fill
            fr._cm_edge = ACCENT if i == self.hl else fill
            fr.configure(fg_color=fill, border_color=fr._cm_edge)
            lbl.configure(bg=self.app.col(fill), fg=self.app.col(ink(fill) if fill not in (BTN2, BTN2_HOVER) else MUTED))
            if getattr(fr, "_cm_cb", None) is not None:
                fr._cm_cb.configure(bg_color=fill)

    def _paint(self) -> None:
        for n, (fr, lbl, base, hover) in enumerate(self.rows):
            if self.display == "list":
                fill = self._fill_of(n, False)
                if getattr(fr, "_cm_fill", base) != fill:
                    fr._cm_fill = fill
                    fr.configure(fg_color=fill)
                    lbl.configure(bg=self.app.col(fill), fg=self.app.col(ink(fill)))
                    if getattr(fr, "_cm_cb", None) is not None:
                        fr._cm_cb.configure(bg_color=fill)
            edge = ACCENT if n == self.hl else getattr(fr, "_cm_fill", base)
            if getattr(fr, "_cm_edge", None) != edge:
                fr._cm_edge = edge
                fr.configure(border_color=edge)

    def _hl(self, d: int) -> str:
        if self.rows:
            n = self.hl + d
            if abs(d) == 1:
                n %= len(self.rows)                  # ←/→ — по колу
            elif not 0 <= n < len(self.rows):
                n = self.hl if d < 0 else len(self.rows) - 1    # ↑/↓ — рядом вище/нижче (униз — до останньої)
            self.hl = n
            self._paint()
        return "break"

    def _digit(self, e) -> None:
        if self._typing(e):
            return
        if e.char and e.char.isdigit():
            n = int(e.char)
            self._activate(len(self.options()) if n == 0 else n - 1)

    def _tick(self, node: dict, on: bool) -> None:
        """◆ додатковий: галочка (у плитках — ✓ / ◆ перед текстом)."""
        self.ticked[node["id"]] = bool(on)
        i = next((k for k, n in enumerate(self.row_nodes) if n is node), None)
        if i is not None and i < len(self.rows):
            fr, lbl = self.rows[i][0], self.rows[i][1]
            if getattr(fr, "_cm_cb", None) is not None:
                fr._cm_var.set(bool(on))
            elif self.display == "tiles":
                lbl.configure(text=("✓ " if on else "◆ ") + ctor_display(self.stack[-1][0], node))
        self._refresh_preview()

    def _activate(self, i: int, enter_only: bool = False, hide: bool = False) -> None:
        """hide=True (Alt + клік / Alt+Enter) — після копіювання ще й згорнути програму."""
        opts = self.options()
        if i == len(opts):                         # None — копіюємо вже побудоване
            if not enter_only:
                self.finish(self.current_text(), hide)
            return
        if not 0 <= i < len(opts):
            return
        node = opts[i]
        if node.get("addon"):                      # ◆ додатковий — лише галочка
            if not enter_only:
                self._tick(node, not self.ticked.get(node["id"]))
            return
        if node.get("folder"):                     # папка: її продовження — шматки, що дописуються
            if node.get("children"):
                self._sync_acc()
                self.stack.append(("", node["children"], "", node.get("label") or node["text"]))
                self.render_level()
            return
        stem = self.stack[-1][2]
        if node.get("children"):
            self._sync_acc()
            text = self.stack[-1][0] if node.get("pass") else node["text"]   # прохідна — без власного тексту
            self.stack.append((text, node["children"], stem, self.stack[-1][3]))
            self.render_level()
        elif enter_only:
            return
        elif self._in_folder():
            self._piece_done(self._leaf(node))
        else:
            self.finish(self._leaf(node), hide)

    def _right_copy(self, i: int) -> None:
        """Правий клік по плитці: скопіювати й згорнути програму. Плитка з продовженнями — текст ДО неї включно
        (без вибору далі), «нічого» / папка / прохідна група — те, що вже побудовано; ◆ — з цим додатковим."""
        opts = self.options()
        if 0 <= i < len(opts) and opts[i].get("addon"):
            self.ticked[opts[i]["id"]] = True
            self.finish(self.current_text(), True)
        elif i == len(opts) or (0 <= i < len(opts) and (opts[i].get("folder") or opts[i].get("pass"))):
            self.finish(self.current_text(), True)
        elif 0 <= i < len(opts):
            self.finish(self._leaf(opts[i]), True)

    def back(self) -> None:
        if len(self.stack) > 1:
            self.stack.pop()
            self.render_level()

    def _convert(self, new):
        """Нові варіанти після «✎» (у V2Dialog — аппенди перетворюються на конструкти)."""
        return new

    def edit(self) -> None:
        new = self._convert(self.on_edit())
        try:
            self.grab_set()
        except tk.TclError:
            pass
        if not new or not new.get("options"):
            if new is not None:
                self.cancel()
            return
        self.stack = [(self.root_text, new["options"], self.root_text, None)]
        self.ticked, self.addons = {}, []
        self.render_level()

    def finish(self, text: str, hide: bool = False) -> None:
        self.result = {"text": self.finalize(self._with_addons(text))[0], "hide": bool(hide)}
        self.destroy()


class V2Dialog(CtorDialog):
    """Вікно вибору аппендів копіпасти v.2 — той самий рушій, що й у конструктора: аппенди перетворюються на
    конструкти без втрат (v2_to_ctor), тож тут є все, що вміє конструктор (клавіші, ПКМ — скопіювати й згорнути,
    кольори, підписи, теги, папки, плитки), а конструктор — усе, що вміють аппенди (◆ додаткові з галочкою,
    підгрупи без власного тексту, «Копіювати зараз», «Append in {LINK…}»). Типовий вигляд — список.
    ▶ підгрупа: клік додає її текст (якщо ввімкнено) і відкриває наступну групу; ● кінцевий: додає текст і копіює;
    ◆ додатковий — галочка (додається в кінець). Результат: {"text": ..., "hide": bool} або None."""

    def __init__(self, app: "App", main: str, v2: dict, uid=None, link_on: bool = False, on_edit=None, filler=None,
                 display: str = "list", on_view=None):
        self.main = main
        self.uid = uid
        self.filler = filler                   # заповнення заглушок з історії (email, користувачі по черзі)
        self.on_edit_v2 = on_edit
        who = (user_links(uid) if isinstance(uid, list) else user_link(uid)) if uid else ""
        link = {"text": f"Append  in {clip(who, 70)}" if uid else
                "Append  in {LINK:USER:…:E} — у історії немає користувача",
                "on": bool(link_on and uid), "enabled": bool(uid)}
        super().__init__(app, main, v2_to_ctor(main, v2) or {"options": []}, self._finalize,
                         on_edit=self._edit_v2 if on_edit is not None else None, display=display, on_view=on_view,
                         title="Копіпаста з варіантами", edit_label="✎ Пункти…", link=link)

    def _finalize(self, text: str) -> tuple[str, str]:
        on = self.link_var.get()
        if self.filler is not None:
            return self.filler(text, on), ""
        return (apply_user_link(text, self.uid) if on else text), ""

    def _edit_v2(self):
        return self.on_edit_v2()

    def _convert(self, new):
        if new is None:
            return None
        return v2_to_ctor(self.main, new) or {}

    def refresh_preview(self) -> None:
        self._refresh_preview()

    def edit_options(self) -> None:
        """«✎ Пункти…»: додати / прибрати / змінити пункти просто з вікна вибору (зберігаються в записі)."""
        self.edit()

    def compose(self) -> str:
        return self.finalize(self._with_addons(self.current_text()))[0]


SAT_QUICK = list(range(0, 101, 10))         # швидкі рівні насиченості, %


class ColorsDialog(_Dialog):
    """⚙ → «Кольори й рамки — точно…»: насиченість окремо для записів, папок, швидких фраз, форматування й плиток
    вибору конструкта (повзунки 0…100 %), швидкі рівні 0…100 % для всього разом, товщина та яскравість рамок.
    Зміни видно одразу у вікні програми; «Скасувати» повертає як було. Власна насиченість окремої папки чи
    запису — у їхньому меню «⋯» → «Насиченість…»."""

    def __init__(self, app: "App"):
        super().__init__(app, "Кольори й рамки", 600, 780)
        self.before = (tuple(_SAT), tuple(_BORDER))
        card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        ctk.CTkLabel(card, text="ШВИДКО: НАСИЧЕНІСТЬ УСЬОГО", anchor="w", text_color=MUTED, font=app.f.caps).pack(
            fill="x", padx=22, pady=(16, 4))
        for chunk in (SAT_QUICK[:6], SAT_QUICK[6:]):
            quick = ctk.CTkFrame(card, fg_color="transparent")
            quick.pack(fill="x", padx=18, pady=2)
            for v in chunk:
                ctk.CTkButton(quick, text=f"{v} %", height=32, width=70, corner_radius=10, fg_color=BTN2,
                              hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.body,
                              command=lambda v=v: self.quick(v)).pack(side="left", padx=3, expand=True, fill="x")
        self.sliders = {}
        self.values = {}
        self._job = None
        rows = [(k, f"Насиченість: {n.lower()}" + ("" if k in ("cards", "folders") else "  (без змін — як у записів)"),
                 0, 100, 100, sat_of(i) * 100) for i, (k, n) in enumerate(zip(SAT_KEYS, SAT_NAMES))]
        rows += [("width", "Товщина рамки, px", 1, 6, 5, _BORDER[0]),
                 ("glow", "Яскравість рамки", 0, 100, 100, _BORDER[1] * 100)]
        self.touched: set = set()
        for key, label, lo, hi, steps, cur in rows:
            row = ctk.CTkFrame(card, fg_color="transparent")
            row.pack(fill="x", padx=22, pady=(10, 0))
            ctk.CTkLabel(row, text=label, anchor="w", text_color=TEXT, font=app.f.dlg).pack(side="left")
            val = ctk.CTkLabel(row, text="", anchor="e", text_color=MUTED, font=app.f.dlg, width=60)
            val.pack(side="right")
            sl = ctk.CTkSlider(card, from_=lo, to=hi, number_of_steps=steps, height=18, button_color=ACCENT,
                               button_hover_color=ACCENT_HOVER, progress_color=ACCENT,
                               command=lambda v, k=key: self.moved(k, v))
            sl.pack(fill="x", padx=22, pady=(4, 0))
            sl.set(cur)
            self.sliders[key], self.values[key] = sl, val
            self._show(key, cur)
        bottom = ctk.CTkFrame(card, fg_color="transparent")
        bottom.pack(fill="x", side="bottom", padx=18, pady=(10, 16))
        ctk.CTkButton(bottom, text="Готово", width=112, height=40, corner_radius=12, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, font=app.f.dlg_bold, command=self.ok).pack(side="right")
        ctk.CTkButton(bottom, text="Скасувати", width=112, height=40, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.revert
                      ).pack(side="right", padx=10)
        self.protocol("WM_DELETE_WINDOW", self.revert)
        self.bind("<Escape>", lambda e: self.revert())

    def _show(self, key: str, v: float) -> None:
        self.values[key].configure(text=f"{int(round(v))} px" if key == "width" else f"{int(round(v))} %")

    def moved(self, key: str, v: float) -> None:
        self._show(key, v)
        self.touched.add(key)
        if self._job is not None:
            self.after_cancel(self._job)
        self._job = self.after(120, self.apply)               # під час руху повзунка — не частіше ніж раз на 120 мс

    def apply(self) -> None:
        self._job = None
        g = {k: s.get() for k, s in self.sliders.items()}
        # фрази / формати / конструктор, яких не чіпали, лишаються «як у записів»
        more = {k: (g[k] / 100 if (k in self.touched or _SAT[n] is not None) else -1)
                for n, k in enumerate(SAT_KEYS[2:], 2)}
        set_saturation(g["cards"] / 100, g["folders"] / 100, **more)
        set_border(round(g["width"]), g["glow"] / 100)
        self.app._save_colors()
        self.app._recolor()

    def quick(self, v: int) -> None:
        set_saturation_all(v / 100)
        self.touched -= set(SAT_KEYS)
        for k in SAT_KEYS:
            self.sliders[k].set(v)
            self._show(k, v)
        set_border(round(self.sliders["width"].get()), self.sliders["glow"].get() / 100)
        self.app._save_colors()
        self.app._recolor()

    def ok(self) -> None:
        if self._job is not None:
            self.after_cancel(self._job)
            self.apply()
        self.result = True
        self.destroy()

    def revert(self) -> None:
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        sat, (w, gl) = self.before
        set_saturation(sat[0], sat[1], **{k: (-1 if sat[n] is None else sat[n])
                                         for n, k in enumerate(SAT_KEYS[2:], 2)})
        set_border(w, gl)
        self.app._save_colors()
        self.app._recolor()
        self.cancel()


class FillPlanDialog(_Dialog):
    """Система «______» (замість тегів): що підставляє КОЖЕН ______ — акаунт користувача, картку, пошту, цифрове
    значення чи запис буфера обміну, наступне по черзі або саме N-те (1 — останнє). Режими: як в опціях (галочки) /
    черга (1-й ______ — картки, 2-й — email…) / одне для всіх / усі ______ по черзі з одного джерела. Галочка
    «розбивати на числа»: запис буфера «12345, 35463» — це два значення для двох ______ поспіль.
    Для запису ще «як у загальних (⚙)». Результат: план | "inherit" | None."""

    MODES = (("inherit", "Як у загальних налаштуваннях (⚙)"), ("auto", "Як в опціях запису (галочки email / картки)"),
             ("queue", "Черга: кожен ______ — своє"), ("same", "Одне для всіх: в усі ______ — те саме"),
             ("seq", "Усі ______ по черзі з одного джерела"))
    NTH = ["по черзі"] + ["останнє (1-ше)"] + [f"{n}-те" for n in (2, 3, 4, 5, 6, 7, 8, 9, 10, 15, 20, 30, 50)]

    def __init__(self, app: "App", plan, sample: str = "", own: bool = False):
        super().__init__(app, "Підстановка замість ______", 700, 780)
        self.sample = sample if has_user_placeholder(sample or "") else "1) ______\n2) ______\n3) ______"
        plan = clean_fill_plan(plan)
        start = "inherit" if own and plan is None else (plan or {"mode": "auto"})["mode"]
        self.names = dict(FILL_SOURCES)
        self.by_name = {v: k for k, v in self.names.items()}
        card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        ctk.CTkLabel(card, text="Що вставляти замість ______", anchor="w", text_color=TEXT,
                     font=app.f.dlg_bold).pack(fill="x", padx=22, pady=(16, 4))
        self.mode = tk.StringVar(value=start)
        for key, label in self.MODES:
            if key == "inherit" and not own:
                continue
            ctk.CTkRadioButton(card, text=label, value=key, variable=self.mode, font=app.f.dlg, text_color=TEXT,
                               fg_color=ACCENT, hover_color=ACCENT_HOVER, command=self.changed
                               ).pack(fill="x", padx=26, pady=3)
        split0 = (plan or {}).get("split", bool(app.settings["split_numbers"]))
        self.split = tk.BooleanVar(value=split0)
        self.split_cb = ctk.CTkCheckBox(card, text="Розбивати записи буфера на числа («12345, 35463» → 12345 і 35463 "
                                                   "у два ______)", variable=self.split, command=self.changed,
                                        font=app.f.body, text_color=TEXT, checkbox_width=22, checkbox_height=22,
                                        corner_radius=6, border_width=2, fg_color=ACCENT, hover_color=ACCENT_HOVER)
        self.split_cb.pack(fill="x", padx=26, pady=(8, 0))
        self.slot = ctk.CTkFrame(card, fg_color="transparent")       # місце під чергу / «одне для всіх» / «по черзі»
        self.slot.pack(fill="x", padx=22, pady=(8, 0))
        self.queue_box = ctk.CTkFrame(self.slot, fg_color="transparent")
        self.queue_rows = ctk.CTkScrollableFrame(self.queue_box, fg_color="transparent", height=180)
        self.queue_rows.pack(fill="x")
        self.add_btn = ctk.CTkButton(self.queue_box, text="＋ Додати ще один ______", height=32, corner_radius=10,
                                     fg_color=BTN2, hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.body,
                                     command=lambda: self.add_row("num"))
        self.add_btn.pack(anchor="w", padx=4, pady=(6, 0))
        self.same_box = ctk.CTkFrame(self.slot, fg_color="transparent")
        ctk.CTkLabel(self.same_box, text="В усі ______:", text_color=TEXT, font=app.f.dlg).pack(side="left")
        s_src, s_n = split_fill_item((plan or {}).get("same", "email"))
        self.same_var, self.same_nth = self._pickers(self.same_box, s_src, s_n)
        self.seq_box = ctk.CTkFrame(self.slot, fg_color="transparent")
        ctk.CTkLabel(self.seq_box, text="Усі ______ по черзі:", text_color=TEXT, font=app.f.dlg).pack(side="left")
        self.seq_var = tk.StringVar(value=self.names.get((plan or {}).get("seq", "num"), self.names["num"]))
        ctk.CTkOptionMenu(self.seq_box, values=[v for k, v in self.names.items() if k != "skip"],
                          variable=self.seq_var, width=300, font=app.f.body, fg_color=BTN2, button_color=BTN2_HOVER,
                          text_color=TEXT, command=lambda _v: self.changed()).pack(side="left", padx=10)
        ctk.CTkLabel(card, text="Попередній перегляд (з поточної історії):", anchor="w", text_color=MUTED,
                     font=app.f.body).pack(fill="x", padx=22, pady=(10, 2))
        self.preview = ctk.CTkLabel(card, text="", anchor="nw", justify="left", text_color=TEXT, font=app.f.body,
                                    wraplength=620, fg_color=BG, corner_radius=10)
        self.preview.pack(fill="both", expand=True, padx=22)
        bottom = ctk.CTkFrame(card, fg_color="transparent")
        bottom.pack(fill="x", side="bottom", padx=18, pady=(10, 16))
        ctk.CTkButton(bottom, text="Готово", width=112, height=40, corner_radius=12, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, font=app.f.dlg_bold, command=self.ok).pack(side="right")
        ctk.CTkButton(bottom, text="Скасувати", width=112, height=40, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.cancel
                      ).pack(side="right", padx=10)
        self.rows: list[tuple] = []
        for item in (plan or {}).get("queue") or ["card", "email"]:
            self.add_row(item)
        self.changed()

    def _pickers(self, parent, src: str, nth: int):
        """Два списки: джерело і яке саме значення (по черзі / останнє / N-те)."""
        var = tk.StringVar(value=self.names.get(src, self.names["email"]))
        ctk.CTkOptionMenu(parent, values=list(self.names.values()), variable=var, width=260, font=self.app.f.body,
                          fg_color=BTN2, button_color=BTN2_HOVER, text_color=TEXT,
                          command=lambda _v: self.changed()).pack(side="left", padx=6)
        nvar = tk.StringVar(value=self._nth_label(nth))
        ctk.CTkOptionMenu(parent, values=self.NTH, variable=nvar, width=150, font=self.app.f.body,
                          fg_color=BTN2, button_color=BTN2_HOVER, text_color=TEXT,
                          command=lambda _v: self.changed()).pack(side="left", padx=(0, 6))
        return var, nvar

    def _nth_label(self, n: int) -> str:
        if n <= 0:
            return self.NTH[0]
        if n == 1:
            return self.NTH[1]
        lab = f"{n}-те"
        return lab if lab in self.NTH else self.NTH[0]

    @staticmethod
    def _nth_value(label: str) -> int:
        if label.startswith("останнє"):
            return 1
        head = label.split("-")[0]
        return int(head) if head.isdigit() else 0

    def _item(self, var, nvar) -> str:
        src = self.by_name[var.get()]
        n = self._nth_value(nvar.get())
        return clean_fill_item(f"{src}#{n}" if n else src) or src

    def add_row(self, item: str) -> None:
        if len(self.rows) >= MAX_FILL_QUEUE:
            return
        src, n = split_fill_item(clean_fill_item(item) or "email")
        row = ctk.CTkFrame(self.queue_rows, fg_color="transparent")
        row.pack(fill="x", pady=2)
        lab = ctk.CTkLabel(row, text="", width=80, anchor="w", text_color=TEXT, font=self.app.f.dlg)
        lab.pack(side="left")
        var, nvar = self._pickers(row, src, n)
        entry = (row, lab, var, nvar)
        ctk.CTkButton(row, text="✕", width=34, height=30, corner_radius=9, fg_color=BTN2, hover_color=BTN2_HOVER,
                      text_color=TEXT, font=self.app.f.body, command=lambda: self.remove_row(entry)
                      ).pack(side="left")
        self.rows.append(entry)
        self.changed()

    def remove_row(self, entry) -> None:
        if len(self.rows) <= 1:
            return
        self.rows.remove(entry)
        entry[0].destroy()
        self.changed()

    def plan(self):
        mode = self.mode.get()
        if mode == "inherit":
            return "inherit"
        if mode == "auto":
            return {"mode": "auto"}
        if mode == "queue":
            raw = {"mode": "queue", "queue": [self._item(v, nv) for _r, _l, v, nv in self.rows]}
        elif mode == "same":
            raw = {"mode": "same", "same": self._item(self.same_var, self.same_nth)}
        else:
            raw = {"mode": "seq", "seq": self.by_name[self.seq_var.get()]}
        raw["split"] = bool(self.split.get())
        return clean_fill_plan(raw) or {"mode": "auto"}

    def changed(self) -> None:
        mode = self.mode.get()
        for i, (_r, lab, _v, _n) in enumerate(self.rows, 1):
            lab.configure(text=f"{i}-й ______")
        for box in (self.queue_box, self.same_box, self.seq_box):
            box.pack_forget()
        box = {"queue": self.queue_box, "same": self.same_box, "seq": self.seq_box}.get(mode)
        if box is not None:
            box.pack(fill="x")
        self.split_cb.configure(state="normal" if mode in ("queue", "same", "seq") else "disabled")
        plan = self.plan()
        eff = clean_fill_plan(self.app.settings["fill_plan"]) if plan == "inherit" else plan
        try:
            texts = self.app._history_texts()
        except Exception:
            texts = []
        if eff and eff["mode"] != "auto":
            out, info = fill_by_plan(self.sample, texts, eff, split=self.app.settings["split_numbers"])
            if info["missing"]:
                out += "\n\n⚠ В історії бракує: " + ", ".join(FILL_SOURCES[m].split(" {")[0] for m in info["missing"])
        else:
            out = "Як в опціях запису: користувач / email / картки — за галочками в «⋯» запису."
        self.preview.configure(text=clip(out, 700))

    def ok(self) -> None:
        self.result = self.plan()
        self.destroy()


class SatDialog(_Dialog):
    """Власна насиченість кольору ОДНІЄЇ папки чи запису: повзунок 0…100 % або «як у загальних налаштуваннях».
    Видно одразу (apply(value|None)); «Скасувати» повертає як було. Результат: ("set", n) | ("reset", None) | None."""

    def __init__(self, app: "App", title: str, current: int | None, general: float, apply):
        super().__init__(app, title, 520, 330)
        self.apply, self.before = apply, current
        card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        self.own = tk.BooleanVar(value=current is not None)
        ctk.CTkCheckBox(card, text="Власна насиченість (інакше — як у загальних налаштуваннях: "
                                   f"{round(general * 100)} %)", variable=self.own, font=app.f.dlg, text_color=TEXT,
                        checkbox_width=24, checkbox_height=24, corner_radius=7, border_width=2, fg_color=ACCENT,
                        hover_color=ACCENT_HOVER, command=self.changed).pack(fill="x", padx=22, pady=(18, 8))
        row = ctk.CTkFrame(card, fg_color="transparent")
        row.pack(fill="x", padx=22)
        ctk.CTkLabel(row, text="Насиченість", anchor="w", text_color=TEXT, font=app.f.dlg).pack(side="left")
        self.val = ctk.CTkLabel(row, text="", anchor="e", text_color=MUTED, font=app.f.dlg, width=60)
        self.val.pack(side="right")
        self.slider = ctk.CTkSlider(card, from_=0, to=100, number_of_steps=100, height=20, button_color=ACCENT,
                                    button_hover_color=ACCENT_HOVER, progress_color=ACCENT,
                                    command=lambda v: (self.own.set(True), self.changed()))
        self.slider.pack(fill="x", padx=22, pady=(6, 0))
        self.slider.set(current if current is not None else round(general * 100))
        quick = ctk.CTkFrame(card, fg_color="transparent")
        quick.pack(fill="x", padx=18, pady=(10, 0))
        for v in (0, 20, 40, 60, 80, 100):
            ctk.CTkButton(quick, text=f"{v} %", height=30, width=60, corner_radius=9, fg_color=BTN2,
                          hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.body,
                          command=lambda v=v: (self.slider.set(v), self.own.set(True), self.changed())
                          ).pack(side="left", padx=3, expand=True, fill="x")
        bottom = ctk.CTkFrame(card, fg_color="transparent")
        bottom.pack(fill="x", side="bottom", padx=18, pady=(10, 16))
        ctk.CTkButton(bottom, text="Готово", width=112, height=40, corner_radius=12, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, font=app.f.dlg_bold, command=self.ok).pack(side="right")
        ctk.CTkButton(bottom, text="Скасувати", width=112, height=40, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg, command=self.revert
                      ).pack(side="right", padx=10)
        self.protocol("WM_DELETE_WINDOW", self.revert)
        self.bind("<Escape>", lambda e: self.revert())
        self._job = None
        self._show()

    def value(self) -> int | None:
        return int(round(self.slider.get())) if self.own.get() else None

    def _show(self) -> None:
        v = self.value()
        self.val.configure(text=f"{v} %" if v is not None else "загальна")

    def changed(self) -> None:
        self._show()
        if self._job is not None:
            self.after_cancel(self._job)
        self._job = self.after(120, self._apply_now)

    def _apply_now(self) -> None:
        self._job = None
        self.apply(self.value())

    def ok(self) -> None:
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        v = self.value()
        self.apply(v)
        self.result = ("set", v) if v is not None else ("reset", None)
        self.destroy()

    def revert(self) -> None:
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        self.apply(self.before)
        self.cancel()


class ShapeDialog(_Dialog):
    """Вибір фігури (чорного значка) для папки. Результат: фігура або None."""

    COLUMNS = 5

    def __init__(self, app: "App", title: str, current: str | None):
        rows = (len(SHAPES) + self.COLUMNS - 1) // self.COLUMNS
        super().__init__(app, title, 420, 150 + rows * 66)
        card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        ctk.CTkLabel(card, text="Оберіть фігуру", anchor="w", text_color=MUTED, font=app.f.body).pack(
            fill="x", padx=22, pady=(16, 8))
        grid = ctk.CTkFrame(card, fg_color="transparent")
        grid.pack(padx=18)
        self.buttons = {}
        for n, sh in enumerate(SHAPES):
            b = ctk.CTkButton(grid, text=sh, width=56, height=56, corner_radius=12, text_color=TEXT,
                              fg_color=ACCENT_SOFT if sh == current else BTN2, hover_color=BTN2_HOVER,
                              border_width=2 if sh == current else 0, border_color=ACCENT,
                              font=ctk.CTkFont(family=FONT, size=24), command=lambda v=sh: self.choose(v))
            b.grid(row=n // self.COLUMNS, column=n % self.COLUMNS, padx=4, pady=4)
            self.buttons[sh] = b
        ctk.CTkButton(card, text="Скасувати", width=100, height=38, corner_radius=12, fg_color="transparent",
                      hover_color=BTN2, text_color=MUTED, font=app.f.dlg, command=self.cancel).pack(
            side="bottom", anchor="e", padx=22, pady=(8, 14))

    def choose(self, shape: str) -> None:
        self.result = shape
        self.destroy()


class FolderShapesDialog(_Dialog):
    """⚙ → «Фігури папок…»: усі папки з їхніми фігурами; клік по фігурі — замінити."""

    def __init__(self, app: "App"):
        super().__init__(app, "Фігури папок", 520, 560)
        card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        ctk.CTkLabel(card, text="Клік по фігурі — обрати іншу", anchor="w", text_color=MUTED, font=app.f.body).pack(
            fill="x", padx=22, pady=(16, 6))
        self.list = ScrollFrame(card, fg_color="transparent", corner_radius=0,
                                           scrollbar_button_color=SCROLL, scrollbar_button_hover_color=SCROLL_HOVER)
        self.list.pack(fill="both", expand=True, padx=10, pady=4)
        ctk.CTkButton(card, text="Готово", width=112, height=40, corner_radius=12, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, font=app.f.dlg_bold, command=self.cancel).pack(
            side="bottom", anchor="e", padx=18, pady=(6, 14))
        self.rebuild()

    @smooth
    def rebuild(self) -> None:
        for w in self.list.winfo_children():
            w.destroy()
        self.buttons = {}
        for c in self.app.preset.categories:
            fill = row_colors(c["color"])[0]
            row = ctk.CTkFrame(self.list, corner_radius=12, fg_color=fill, border_width=1,
                               border_color=row_colors(c["color"])[3])
            row.pack(fill="x", padx=4, pady=4)
            b = ctk.CTkButton(row, text=c.get("shape") or "●", width=48, height=44, corner_radius=10, fg_color=BTN2,
                              hover_color=BTN2_HOVER, text_color=TEXT, font=ctk.CTkFont(family=FONT, size=22),
                              command=lambda cid=c["id"]: self.change(cid))
            b.pack(side="left", padx=10, pady=8)
            ctk.CTkLabel(row, text=c["name"], anchor="w", text_color=TEXT, font=self.app.f.dlg_bold).pack(
                side="left", fill="x", expand=True)
            self.buttons[c["id"]] = b

    def change(self, cat_id: str) -> None:
        cat = self.app.preset.category(cat_id)
        shape = ShapeDialog(self.app, f"Фігура папки «{clip(cat['name'], 20)}»", cat.get("shape")).run()
        try:
            self.grab_set()
        except tk.TclError:
            pass
        if shape and self.app.preset.set_category_shape(cat_id, shape):
            self.rebuild()


class ColorDialog(_Dialog):
    """Вибір кольору: сітка плашок, «МОЇ КОЛЬОРИ» (збережені власні; правий клік — прибрати), «ОСТАННІ» (історія
    обраних кольорів) + «Інший колір…» / «＋ Зберегти свій…» (+ «Як у папки» для запису).
    Результат: None (скасовано) | ("set", "#rrggbb") | ("reset", None). Кожен обраний колір потрапляє в історію."""

    COLUMNS = 6

    def __init__(self, app: "App", title: str, current: str | None, allow_reset: bool = False,
                 reset_label: str = "Як у папки"):
        self.saved = app.settings.colors("colors_saved")
        self.recent = [c for c in app.settings.colors("colors_recent") if c not in {x.lower() for x in SWATCHES}]
        super().__init__(app, title, 470, self._height())
        self.current = (current or "").lower()
        self.allow_reset, self.reset_label = allow_reset, reset_label
        self.card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        self.card.pack(fill="both", expand=True, padx=14, pady=14)
        self.build()

    def _rows(self, n: int) -> int:
        return (n + self.COLUMNS - 1) // self.COLUMNS

    def _height(self) -> int:
        h = 236 + self._rows(len(SWATCHES)) * 58                         # + рядок «Насиченість»
        h += 34 + max(1, self._rows(len(self.saved) + 1)) * 58          # «Мої кольори» + плашка «＋»
        if self.recent:
            h += 34 + self._rows(len(self.recent)) * 58
        return h

    def build(self) -> None:
        app = self.app
        for w in self.card.winfo_children():
            w.destroy()
        ctk.CTkLabel(self.card, text="Оберіть колір", anchor="w", text_color=MUTED, font=app.f.body).pack(
            fill="x", padx=22, pady=(18, 8))
        self.swatches: dict[str, ctk.CTkButton] = {}
        self._grid(SWATCHES)
        ctk.CTkLabel(self.card, text="МОЇ КОЛЬОРИ   (правий клік — прибрати)", anchor="w", text_color=MUTED,
                     font=app.f.caps).pack(fill="x", padx=22, pady=(10, 2))
        self._grid(self.saved, add_btn=True, removable=True)
        if self.recent:
            ctk.CTkLabel(self.card, text="ОСТАННІ", anchor="w", text_color=MUTED, font=app.f.caps).pack(
                fill="x", padx=22, pady=(10, 2))
            self._grid(self.recent)
        row = ctk.CTkFrame(self.card, fg_color="transparent")
        row.pack(fill="x", padx=22, pady=(12, 18), side="bottom")
        ctk.CTkLabel(self.card, text="НАСИЧЕНІСТЬ УСІХ КОЛЬОРІВ (записи й папки)", anchor="w", text_color=MUTED,
                     font=app.f.caps).pack(fill="x", padx=22, pady=(12, 2))
        self.level = ctk.CTkSegmentedButton(self.card, values=COLOR_LEVEL_SHORT,
                                            command=self._set_level, font=app.f.body, height=34)
        self.level.pack(fill="x", padx=20)
        if _COLOR_LEVEL[0] >= 0:
            self.level.set(self.level._value_list[_COLOR_LEVEL[0]])
        ctk.CTkButton(row, text="Інший колір…", width=124, height=40, corner_radius=12, fg_color=BTN2,
                      hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg,
                      command=self.custom).pack(side="left")
        if self.allow_reset:
            ctk.CTkButton(row, text=self.reset_label, width=110, height=40, corner_radius=12, fg_color=BTN2,
                          hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.dlg,
                          command=self.reset).pack(side="left", padx=(8, 0))
        self.random_btn = ctk.CTkButton(row, text="⚄", width=44, height=40, corner_radius=12, fg_color=BTN2,
                                        hover_color=BTN2_HOVER, text_color=TEXT, font=app.f.icon,
                                        command=lambda: self.choose(random_color(self.current or None)))
        self.random_btn.pack(side="left", padx=(8, 0))     # випадковий колір (насиченість — з налаштувань)
        ctk.CTkButton(row, text="Скасувати", width=100, height=40, corner_radius=12, fg_color="transparent",
                      hover_color=BTN2, text_color=MUTED, font=app.f.dlg,
                      command=self.cancel).pack(side="right")

    def _set_level(self, value: str) -> None:
        """Насиченість кольорів — прямо у вікні вибору кольору (діє одразу на всі записи й папки)."""
        vals = self.level._value_list
        if value in vals:
            self.app.set_color_level(vals.index(value))

    def _grid(self, colors, add_btn: bool = False, removable: bool = False) -> None:
        app = self.app
        grid = ctk.CTkFrame(self.card, fg_color="transparent")
        grid.pack(padx=18, anchor="center" if colors is SWATCHES else "w")
        n = -1
        for n, color in enumerate(colors):
            mark = "✓" if color.lower() == self.current else ""
            r_, g_, b_ = _rgb(color)
            light = (0.299 * r_ + 0.587 * g_ + 0.114 * b_) > 170          # на світлих кольорах — темна галочка
            b = ctk.CTkButton(grid, text=mark, width=48, height=48, corner_radius=24, fg_color=color,
                              hover_color=blend(color, "#000000", 0.18), text_color="#1b1b1b" if light else "#ffffff",
                              font=app.f.icon, command=lambda c=color: self.choose(c))
            b.grid(row=n // self.COLUMNS, column=n % self.COLUMNS, padx=5, pady=5)
            if removable:
                for w in (b, getattr(b, "_canvas", None), getattr(b, "_text_label", None)):
                    if w is not None:
                        w.bind("<Button-3>", lambda e, c=color: self.forget(c))
            self.swatches.setdefault(color, b)
        if add_btn:
            n += 1
            ctk.CTkButton(grid, text="＋", width=48, height=48, corner_radius=24, fg_color=BTN2, hover_color=BTN2_HOVER,
                          text_color=TEXT, font=app.f.icon, command=self.save_new
                          ).grid(row=n // self.COLUMNS, column=n % self.COLUMNS, padx=5, pady=5)

    def _relayout(self) -> None:
        self.saved = self.app.settings.colors("colors_saved")
        self.build()
        self.geometry(f"470x{self._height()}")             # ctk сам масштабує розміри вікна

    def choose(self, color: str) -> None:
        self.app.settings.note_color(color)
        self.result = ("set", color.lower())
        self.destroy()

    def reset(self) -> None:
        self.result = ("reset", None)
        self.destroy()

    def _regrab(self) -> None:
        try:
            self.grab_set()                       # після вкладеного діалогу повертаємо захоплення собі
        except tk.TclError:
            pass

    def custom(self) -> None:
        hex_color = RGBDialog(self.app, self.current or None).run()
        self._regrab()
        if hex_color:
            self.choose(hex_color)

    def save_new(self) -> None:
        """«＋» у «Мої кольори»: свій колір зберігається (і його одразу видно серед збережених)."""
        hex_color = RGBDialog(self.app, self.current or None).run()
        self._regrab()
        if hex_color:
            self.app.settings.save_color(hex_color)
            self._relayout()

    def forget(self, color: str) -> None:
        self.app.settings.forget_color(color)
        self._relayout()


class RGBDialog(_Dialog):
    """Свій колір — на спектрі, без повзунків: зверху смуга відтінків (клік або перетягування — відтінок), нижче
    квадрат цього відтінку — координати x / y: ліворуч → праворуч насиченість (від білого до чистого кольору),
    згори → вниз яскравість (до чорного). Поле HEX — для точного значення, попередній перегляд.
    Результат: "#rrggbb" або None."""

    SQ = (420, 230)            # квадрат насиченість × яскравість, px до масштабу
    HUE_H = 30                 # смуга відтінків

    def __init__(self, app: "App", current: str | None):
        super().__init__(app, "Свій колір", 490, 560)
        start = (current or "#0f6cbd").lower()
        if not COLOR_RE.match(start):
            start = "#0f6cbd"
        self.h, self.s, self.v = colorsys.rgb_to_hsv(*(c / 255 for c in _rgb(start)))
        sc = app.scaling()
        self.W, self.H, self.HH = int(self.SQ[0] * sc), int(self.SQ[1] * sc), int(self.HUE_H * sc)
        card = ctk.CTkFrame(self, corner_radius=16, fg_color=PANEL, border_width=1, border_color=PANEL_BORDER)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        self.preview = ctk.CTkFrame(card, height=48, corner_radius=14, fg_color=start, border_width=1,
                                    border_color=PANEL_BORDER)
        self.preview.pack(fill="x", padx=22, pady=(18, 10))
        bg = app.col(PANEL)
        ctk.CTkLabel(card, text="ВІДТІНОК — клік або перетягніть по спектру", anchor="w", text_color=MUTED,
                     font=app.f.caps).pack(fill="x", padx=22, pady=(0, 2))
        self.hue = tk.Canvas(card, width=self.W, height=self.HH, highlightthickness=0, bd=0, bg=bg, cursor="hand2")
        self.hue.pack(padx=22)
        ctk.CTkLabel(card, text="НАСИЧЕНІСТЬ (← →)  ·  ЯСКРАВІСТЬ (↑ ↓)", anchor="w", text_color=MUTED,
                     font=app.f.caps).pack(fill="x", padx=22, pady=(10, 2))
        self.sq = tk.Canvas(card, width=self.W, height=self.H, highlightthickness=0, bd=0, bg=bg, cursor="crosshair")
        self.sq.pack(padx=22)
        from PIL import Image                          # pillow — уже в збірці (іконка програми)
        self._Image = Image
        grad = Image.linear_gradient("L")              # 256×256: згори 0 → униз 255
        self._grad_v = grad.resize((self.W, self.H))                           # чорне — унизу
        self._grad_h = grad.rotate(-90).resize((self.W, self.H))               # біле — ліворуч
        full = Image.new("L", (self.W, self.HH), 255)
        hue_img = Image.merge("HSV", (grad.rotate(90).resize((self.W, self.HH)), full, full)).convert("RGB")
        self._hue_img = self._photo(hue_img, self.hue)
        self.hue.create_image(0, 0, anchor="nw", image=self._hue_img)
        self._sq_img = None
        self._sq_hue = None
        self._sq_item = self.sq.create_image(0, 0, anchor="nw")
        r = int(8 * sc)
        self._mark_o = self.sq.create_oval(0, 0, 2 * r, 2 * r, outline="#ffffff", width=max(2, int(2 * sc)))
        self._mark_i = self.sq.create_oval(0, 0, 2 * r - 4, 2 * r - 4, outline="#000000", width=1)
        self._hue_mark = self.hue.create_rectangle(0, 0, 1, self.HH, outline="#ffffff", width=max(2, int(3 * sc)))
        for w, fn in ((self.sq, self._pick_sv), (self.hue, self._pick_hue)):
            w.bind("<Button-1>", fn)
            w.bind("<B1-Motion>", fn)
        hexrow = ctk.CTkFrame(card, fg_color="transparent")
        hexrow.pack(fill="x", padx=22, pady=(12, 4))
        ctk.CTkLabel(hexrow, text="HEX", width=40, text_color=MUTED, font=app.f.dlg_bold).pack(side="left")
        self.hex = ctk.CTkEntry(hexrow, width=130, height=36, corner_radius=10, fg_color=INPUT,
                                border_color=PANEL_BORDER, font=app.f.dlg, text_color=TEXT)
        self.hex.pack(side="left", padx=(6, 0))
        self.hex.insert(0, start)
        self.hex.bind("<KeyRelease>", lambda e: self._from_hex())
        for ev_ in ("<<Paste>>", "<<Cut>>"):
            self.hex.bind(ev_, lambda e: self.after(30, self._from_hex), add="+")
        self.bind("<Return>", lambda e: self.accept())
        btns = ctk.CTkFrame(card, fg_color="transparent")
        btns.pack(fill="x", padx=22, pady=(14, 18), side="bottom")
        ctk.CTkButton(btns, text="Обрати", width=110, height=40, corner_radius=12, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, text_color="#ffffff", font=app.f.dlg_bold,
                      command=self.accept).pack(side="left")
        ctk.CTkButton(btns, text="Скасувати", width=100, height=40, corner_radius=12, fg_color="transparent",
                      hover_color=BTN2, text_color=MUTED, font=app.f.dlg, command=self.cancel).pack(side="right")
        self._refresh()

    def color(self) -> str:
        return "#%02x%02x%02x" % tuple(int(round(c * 255)) for c in colorsys.hsv_to_rgb(self.h, self.s, self.v))

    @staticmethod
    def _photo(img, master) -> tk.PhotoImage:
        """PIL-зображення → tk.PhotoImage через PNG (Tk 8.6 читає його сам; без PIL.ImageTk)."""
        import base64
        import io
        buf = io.BytesIO()
        img.save(buf, "PNG", compress_level=0)
        return tk.PhotoImage(master=master, data=base64.b64encode(buf.getvalue()).decode("ascii"))

    def _draw_square(self) -> None:
        """Квадрат поточного відтінку: колір → білий ліворуч, → чорний донизу (точно HSV, без попіксельного циклу)."""
        if self._sq_hue == self.h:
            return
        self._sq_hue = self.h
        Image = self._Image
        rgb = tuple(int(round(c * 255)) for c in colorsys.hsv_to_rgb(self.h, 1, 1))
        img = Image.composite(Image.new("RGB", (self.W, self.H), (255, 255, 255)),
                              Image.new("RGB", (self.W, self.H), rgb), self._grad_h)
        img = Image.composite(Image.new("RGB", (self.W, self.H), (0, 0, 0)), img, self._grad_v)
        self._sq_img = self._photo(img, self.sq)
        self.sq.itemconfigure(self._sq_item, image=self._sq_img)

    def _refresh(self, hex_too: bool = True) -> None:
        self._draw_square()
        x, y = self.s * (self.W - 1), (1 - self.v) * (self.H - 1)
        x1, y1, x2, y2 = self.sq.coords(self._mark_o)
        r = (x2 - x1) / 2
        self.sq.coords(self._mark_o, x - r, y - r, x + r, y + r)
        self.sq.coords(self._mark_i, x - r + 2, y - r + 2, x + r - 2, y + r - 2)
        hx = self.h * (self.W - 1)
        w = max(3, int(4 * self.app.scaling()))
        self.hue.coords(self._hue_mark, hx - w, 1, hx + w, self.HH - 1)
        c = self.color()
        self.preview.configure(fg_color=c)
        if hex_too and self.hex.get().lower() != c:
            self.hex.delete(0, "end")
            self.hex.insert(0, c)
            self.hex.configure(border_color=PANEL_BORDER)

    def _pick_sv(self, e) -> None:
        self.s = min(1.0, max(0.0, e.x / max(1, self.W - 1)))
        self.v = 1 - min(1.0, max(0.0, e.y / max(1, self.H - 1)))
        self._refresh()

    def _pick_hue(self, e) -> None:
        self.h = min(0.9999, max(0.0, e.x / max(1, self.W - 1)))
        if self.s < 0.05 and self.v > 0.95:          # білий/сірий — інакше зміна відтінку нічого б не показала
            self.s = 1.0
        self._refresh()

    def _from_hex(self) -> None:
        text = self.hex.get().strip().lower()
        if not text.startswith("#"):
            text = "#" + text
        if len(text) == 4 and re.fullmatch(r"#[0-9a-f]{3}", text):          # короткий запис #f0a → #ff00aa
            text = "#" + "".join(ch * 2 for ch in text[1:])
        ok = bool(COLOR_RE.match(text))
        self.hex.configure(border_color=PANEL_BORDER if ok or len(text) <= 1 else DANGER)
        if ok:
            h, s_, v = colorsys.rgb_to_hsv(*(c / 255 for c in _rgb(text)))
            self.h = h if s_ > 0 else self.h               # сірий — відтінок лишається попередній
            self.s, self.v = s_, v
            self._refresh(hex_too=False)

    def accept(self) -> None:
        self.result = self.color()
        self.destroy()


# --------------------------------------------------------------------------- #
#  Швидкі «рядки»: ОДИН ctk-фрейм (заокруглення, рамка) + прості tk-віджети всередині
# --------------------------------------------------------------------------- #
# Композит із ctk-міток/фреймів коштував ~14 мс на картку (кожен CTk-віджет — окреме полотно, яке
# перемальовується при створенні й при кожній зміні розміру). Простий tk.Label створюється за ~0,1 мс.
# Вигляд той самий: заокруглену підкладку малює один CTkFrame, решту — звичайні tk-віджети.

def _eff(fill) -> object:
    """Фон, який реально видно під прозорим рядком."""
    return PANEL if fill == "transparent" else fill


def _ctk_resize(frame, width: int | None = None, height: int | None = None) -> None:
    """Новий бажаний розмір CTkFrame БЕЗ негайного перемальовування. Штатний configure(width=…, height=…) малює
    фрейм двічі (окремо на ширину й висоту) ще за СТАРИМ розміром — справжній розмір приходить пізніше подією
    <Configure>, і тоді ctk однаково перемальовує його вдруге. Тут: лише розмір (як у ctk), малює подія <Configure>
    (а якщо фактичний розмір не змінився — малювати й нічого)."""
    try:
        ctk.CTkBaseClass._set_dimensions(frame, width, height)     # бажаний розмір + розмір самого tk.Frame
        frame._canvas.configure(width=frame._apply_widget_scaling(frame._desired_width),
                                height=frame._apply_widget_scaling(frame._desired_height))
    except AttributeError:
        kw = {k: v for k, v in (("width", width), ("height", height)) if v is not None}
        frame.configure(**kw)


def fill_flags(it: dict | None) -> dict:
    """Опції підстановки запису / фрази (email замість «___», «email ___», картки) зі значеннями за замовчуванням."""
    it = it or {}
    return {k: it.get(k, d) if isinstance(it.get(k, d), bool) else d for k, d in FILL_FLAGS.items()}


def phrases_flags(chosen) -> dict:
    """Опції кількох обраних фраз разом: увімкнене хоч в одній — увімкнене (вимкнене «email ___» — якщо в будь-якій)."""
    fl = [fill_flags(p) for p in chosen]
    return {"email_any": any(f["email_any"] for f in fl), "cards": any(f["cards"] for f in fl),
            "email_word": all(f["email_word"] for f in fl)}


def random_color(avoid: str | None = None) -> str:
    """Випадковий яскравий колір (відтінок — будь-який; насиченість фону задають налаштування, не він)."""
    import colorsys
    import random
    for _ in range(12):
        r, g, b = colorsys.hsv_to_rgb(random.random(), random.uniform(0.55, 0.8), random.uniform(0.72, 0.9))
        c = "#%02x%02x%02x" % (round(r * 255), round(g * 255), round(b * 255))
        if not avoid or sum(abs(x - y) for x, y in zip(_rgb(c), _rgb(avoid))) > 90:
            return c
    return c


def card_style(it: dict) -> dict | None:
    """Оформлення тексту запису (лише записи пресета, не історія буфера)."""
    return clean_style(it.get("style"), it.get("text", "")) if "category" in it else None


class RichBody(tk.Text):
    """Текст картки з оформленням (увесь текст і окремі фрагменти: жирний, колір). tk.Text, що поводиться як
    tk.Label картки: configure(text=…, wraplength=…), cget("wraplength"); висота — рівно за кількістю рядків.
    Без класу «Text» у bindtags: не виділяється, не редагується, не перехоплює колесо й кліки."""

    def __init__(self, master, full: str, shown: str, style, font, bold_font, wraplength: int, bg: str, fg: str,
                 pady: int):
        super().__init__(master, wrap="word", borderwidth=0, highlightthickness=0, padx=1, pady=pady, width=1,
                         height=1, font=font, bg=bg, fg=fg, cursor="hand2", insertwidth=0, takefocus=0,
                         relief="flat", exportselection=False, selectbackground=bg, inactiveselectbackground=bg)
        self.bindtags(tuple(t for t in self.bindtags() if t != "Text"))
        self._wrap, self._font, self._bold, self._fg, self._lines = wraplength, font, bold_font, fg, 0
        self.tag_configure("b", font=bold_font)
        self.set_text(full, shown, style)
        self.bind("<Configure>", lambda e: self._fit(), add="+")

    def set_text(self, full: str, shown: str, style) -> None:
        st = clean_style(style, full) or {}
        self._color = st.get("color")
        super().configure(state="normal", font=self._bold if st.get("bold") else self._font,
                          fg=self._color or self._fg)
        self.delete("1.0", "end")
        self.insert("1.0", shown)
        for r in (remap_style(full, shown, st) or {}).get("runs", []):
            a, b = tk_text_index(self, shown, r["s"]), tk_text_index(self, shown, r["e"])
            if r.get("b"):
                self.tag_add("b", a, b)
            if r.get("c"):
                tag = "c" + r["c"]
                self.tag_configure(tag, foreground=r["c"])
                self.tag_add(tag, a, b)
        super().configure(state="disabled")
        self._fit()

    def _fit(self) -> None:
        """Висота = кількість рядків тексту з переносами (як у tk.Label з wraplength)."""
        try:
            n = self.count("1.0", "end", "displaylines")
            n = max(1, int(n[0] if isinstance(n, tuple) else n or 1))
            if n != self._lines:
                self._lines = n
                super().configure(height=n)
        except (tk.TclError, TypeError, ValueError):
            pass

    def configure(self, cnf=None, **kw):
        kw.update(cnf or {})
        if "wraplength" in kw:
            self._wrap = kw.pop("wraplength")
        kw.pop("justify", None)
        kw.pop("anchor", None)
        if "fg" in kw:
            self._fg = kw["fg"]
            kw["fg"] = self._color or kw["fg"]          # власний колір усього тексту — замість кольору теми
        if "bg" in kw:
            kw.update(selectbackground=kw["bg"], inactiveselectbackground=kw["bg"])
        return super().configure(**kw) if kw else None

    config = configure

    def cget(self, key):
        if key == "wraplength":
            return self._wrap
        if key == "text":
            return self.get("1.0", "end-1c")
        return super().cget(key)

    __getitem__ = cget


def tk_text_index(w, text: str, k: int) -> str:
    """Позиція символу Python-рядка ``k`` → індекс tk.Text (емодзі поза BMP у Tk 8.6 займають 2 «символи»)."""
    extra = sum(1 for ch in text[:k] if ord(ch) > 0xFFFF)
    return w.index(f"1.0 + {k + extra} chars")


def card_user_link(it: dict) -> bool:
    """Чи підставляє запис користувача з історії: явний прапорець запису або (за замовчуванням) заглушка «in ____»."""
    if "category" not in it and "user_link" not in it:
        return False                                    # історія буфера — без підстановки
    flag = it.get("user_link")
    return bool(flag) if isinstance(flag, bool) else has_user_placeholder(it.get("text", ""))


class Card:
    """Картка запису. Живе між перебудовами списку: змінений текст/колір оновлюється на місці.
    В історії (checkable) праворуч, перед «⋯», є галочка для вибору кількох значень."""

    def __init__(self, app: "App", parent, it: dict, pad: int, wrap_px: int, selected: bool = False,
                 checkable: bool = False, checked: bool = False, tile: bool = False):
        self.app, self.iid, self.tile = app, it["id"], tile
        self.text, self.ts, self.color, self.bcolor = it["text"], it["ts"], it.get("color"), it.get("border")
        self.v2 = "ctor" if it.get("ctor") else bool(it.get("v2"))
        self.folder, self.own_shape = it.get("folder"), it.get("shape")      # картка підпапки: скільки в ній записів
        self.ulink = card_user_link(it)
        self.sat = it.get("sat") if "category" in it else None       # власна насиченість запису
        self.fill, self.hover, self.border = card_colors(self.color, self.bcolor, self.sat)
        self.bw = border_width()
        self.cur = self.fill
        self.clip = None                               # плитка: рамка, в якій довгий текст прокручується колесом
        self._off = 0
        self.hovering = False
        self.selected = selected
        self.checked = bool(checked)
        pf, col = app.pf, app.col
        bg = col(self.fill)
        # усі кольори й тексти — одразу в конструкторах: кожен зайвий configure() ctk-фрейма = ще одне перемальовування
        self.frame = f = ctk.CTkFrame(parent, corner_radius=14 if tile else 12, fg_color=self.fill, cursor="hand2",
                                      border_width=border_width(selected),
                                      border_color=ACCENT if selected else self.border,
                                      **({"width": getattr(app, "_rec_tile_w", 10), "height": app._rec_tile_h}
                                         if tile else {}))
        f.grid_columnconfigure(1 if tile else 2, weight=1)
        if tile:                                       # плитка — «квадрат»: зверху службова смужка зі значками, нижче текст
            f.grid_propagate(False)
            f.grid_rowconfigure(1, weight=1)
        self.bar = tk.Frame(f, width=6, height=8, cursor="hand2", bg=col(self.color or NEUTRAL))
        self.bar.grid(row=0, column=0, rowspan=2, sticky="ns", padx=(9, 0), pady=10)
        c0 = 1 if tile else 0                           # у плитці перед значками є розпірка (колонка 0)
        # ліва частина (смужка + текст) — зона копіювання: клік копіює запис; права — «службова», там клік нічого не робить,
        # лише значки: галочка (історія), «⋯» (редагування, колір, переміщення…) і «✕» (видалити)
        fg = col(ink(self.fill))
        self.style = card_style(it)
        rim = math.ceil(4 * app.scaling())             # рамка й заокруглений кут картки: вміст їх не зафарбовує
        self.rich = bool(self.style)                   # оформлений текст (жирний / колір фрагментів) — tk.Text
        if tile:
            # плитка має фіксовану висоту: увесь текст лежить у «вікні» clip і прокручується колесом миші
            self.clip = tk.Frame(f, bg=bg, cursor="hand2")
            self.clip.grid(row=1, column=1, sticky="nsew", padx=(12, 10), pady=(0, 8))
            self.body = self._make_body(self.clip, "nw", wrap_px, bg, fg, 2)
            self.body.place(x=0, y=0, relwidth=1)
        else:
            self.body = self._make_body(f, "w", wrap_px, bg, fg, 8)
        if tile:
            self.more_hint = tk.Label(self.clip, text="▼", font=pf.small, bg=bg, fg=col(MUTED), cursor="hand2")
            for w in (self.clip, self.body, self.more_hint):
                w.bind("<MouseWheel>", self._wheel)
                w.bind("<Button-4>", self._wheel)
                w.bind("<Button-5>", self._wheel)
            self.clip.bind("<Configure>", lambda e: self._sync_hint(), add="+")
            self.body.bind("<Configure>", lambda e: self._sync_hint(), add="+")
            self.zone = tk.Frame(f, bg=bg, height=int((60 if checkable else 34) * app.scaling()), cursor="arrow")
            self.zone.grid(row=0, column=1, sticky="ew", padx=(0, rim), pady=(rim, 0))
            self.zone.grid_columnconfigure(0, weight=1)
            self.lead = tk.Frame(self.zone, bg=bg)               # зліва у верхній смужці: фігура кольору + плашка
            self.lead.grid(row=0, column=0, sticky="w", padx=(6, 0))
            self.icon = tk.Label(self.lead, font=pf.card_shape, bg=bg, fg=fg, padx=0, pady=0)
        else:
            self.icon = tk.Label(f, font=pf.card_shape, bg=bg, fg=fg, padx=0, pady=0, cursor="hand2")
            self.icon.grid(row=0, column=1, sticky="w", padx=(10, 0))
            self.body.grid(row=0, column=2, sticky="nsew", padx=(8, 4), pady=rim)   # відступ 4: видно заокруглену рамку
            f.grid_rowconfigure(0, weight=1, minsize=int(CARD_MIN_H * app.scaling()))
            self.zone = tk.Frame(f, bg=bg, width=int((ZONE_W + (70 if checkable else 0)) * app.scaling()), cursor="arrow")
            self.zone.grid(row=0, column=3, sticky="ns", padx=(0, rim), pady=rim)
            self.zone.grid_propagate(False)
            self.zone.grid_rowconfigure(0, weight=1)
        self.check = None
        if checkable:
            self.size = max(32, int(CHECK_SIZE * app.scaling()))
            self.check = tk.Canvas(self.zone, width=self.size, height=self.size, highlightthickness=0,
                                   cursor="hand2", bg=bg)
            self.check.grid(row=0, column=c0, padx=(6, 6))
            self._draw_check()
        self.more = app._icon_button(self.zone, "⋯", lambda e: app.show_menu(e.x_root, e.y_root, self.iid),
                                     bg_fn=self.bg_now, fg_fn=self.muted_now)
        self.dele = app._icon_button(self.zone, "✕", lambda e: app.on_delete(self.iid), hover_text=DANGER,
                                     bg_fn=self.bg_now, fg_fn=self.muted_now)
        self.more.grid(row=0, column=c0 + 1, padx=(0, 2), pady=(0 if tile else 8, 0), sticky="n")
        self.dele.grid(row=0, column=c0 + 2, padx=(0, 4 if tile else 8), pady=(0 if tile else 8, 0), sticky="n")
        self.plain = (self.body, self.more, self.dele, self.icon) + ((self.check,) if self.check else ()) + \
            ((self.clip, self.more_hint, self.lead) if self.clip is not None else ())
        self._sync_icon()
        self.flash_job = None
        self.flash_lbl = None
        self.badge = None
        self._sync_badge()
        self._ink(self.fill)                           # «⋯» і «✕» — той самий відтінок, що й після оновлення картки
        if self.folder is not None:
            self.body.configure(font=pf.card)
        # одна пара «bindtag» на всі картки замість ~25 прив'язок на кожну (див. App._init_tags);
        # клік у правій зоні ігнорується в App._drag_press (порівняння з лівим краєм self.zone)
        for w in (f._canvas, self.bar, self.body) + ((self.clip, self.more_hint) if self.clip is not None else (self.icon,)):
            w._cm_iid = self.iid
            w.bindtags(("CMCardClick", "CMCardHover") + w.bindtags())
        for w in (self.more, self.dele, self.zone) + ((self.check,) if self.check else ()):
            w._cm_iid = self.iid
            w.bindtags(("CMCardHover",) + w.bindtags())
            if w is not self.zone:
                w.bind("<Button-3>", lambda e: app.show_menu(e.x_root, e.y_root, self.iid), add="+")
        if self.check is not None:      # клік по галочці НЕ копіює запис (власні bindtags без CMCardClick)
            self.check.bind("<Button-1>", lambda e: (app.toggle_check(self.iid), "break")[1])

    def flash(self) -> None:
        """Ефект «скопійовано»: зелена плашка «✓ Скопійовано» поверх тексту на ~0,5 с."""
        self.unflash()
        try:
            self.flash_lbl = lbl = tk.Label(self.frame, text="✓  Скопійовано", font=self.app.pf.bold, fg="#ffffff",
                                            bg=self.app.col(COPIED), cursor="hand2")
            lbl.place(in_=self.clip or self.body, x=0, y=0, relwidth=1, relheight=1)
            self.flash_job = self.frame.after(550, self.unflash)
        except tk.TclError:
            self.flash_lbl = self.flash_job = None

    def unflash(self) -> None:
        if self.flash_job is not None:
            try:
                self.frame.after_cancel(self.flash_job)
            except tk.TclError:
                pass
            self.flash_job = None
        if self.flash_lbl is not None:
            try:
                self.flash_lbl.destroy()
            except tk.TclError:
                pass
            self.flash_lbl = None

    def _make_body(self, parent, anchor: str, wrap_px: int, bg: str, fg: str, pady: int):
        pf = self.app.pf
        if self.rich:
            return RichBody(parent, self.text, self.shown_text(), self.style, pf.card_plain, pf.card, wrap_px, bg, fg,
                            pady)
        return tk.Label(parent, anchor=anchor, justify="left", font=pf.card, wraplength=wrap_px, cursor="hand2",
                        text=self.shown_text(), bg=bg, fg=fg, pady=pady)

    def shown_text(self) -> str:
        """Текст картки (у плитці — повністю, з прокруткою); позначки: «▶ v.2» — клік відкриває вибір аппендів,
        «@ user» — підставляється користувач з історії (in {LINK:USER:…:E})."""
        body = self.text.strip() if self.tile else preview(self.text)
        mark = "" if self.v2 == "ctor" else ("   ▶ v.2" if self.v2 else "")     # конструктор — окрема плашка
        return body + mark + ("   @ user" if self.ulink else "")

    def shape(self) -> str:
        return self.own_shape or "▸" if self.folder is not None else shape_for_color(self.color)

    def _sync_icon(self) -> None:
        """Фігура кольору запису — окремим великим значком (у списку — перед текстом, у плитці — зверху зліва)."""
        sh = self.shape()
        self.icon.configure(text=sh)
        if sh:
            if self.tile:
                self.icon.pack(side="left", padx=(0, 6))
            else:
                self.icon.grid()
        elif self.tile:
            self.icon.pack_forget()
        else:
            self.icon.grid_remove()

    def _sync_badge(self) -> None:
        """Яскрава плашка «⧉ КОНСТРУКТОР» у службовій зоні картки (клік — відкрити вибір)."""
        want = self.v2 == "ctor" or self.folder is not None
        text = "⧉ КОНСТРУКТОР" if self.folder is None else f"▣ ПАПКА · {self.folder}"
        badge = getattr(self, "badge", None)
        if want and badge is not None and badge.cget("text") != text:
            badge.configure(text=text)
        if want and badge is None:
            a = self.app
            self.badge = tk.Label(self.lead if self.tile else self.zone, text=text, font=a.pf.badge,
                                  fg="#ffffff", bg=a.col(BADGE), padx=7, pady=3, cursor="hand2")
            if self.tile:
                self.badge.pack(side="left", pady=(2, 0))
            else:
                self.badge.grid(row=1, column=0, columnspan=3, sticky="sw", padx=(0, 0), pady=(0, 8))
            self.badge.bind("<Button-1>", lambda e: (a.copy_item(self.iid), "break")[1])
            self.badge.bind("<Button-3>", lambda e: a.card_right_click(e, self.iid))
        elif not want and badge is not None:
            badge.destroy()
            self.badge = None

    # -- прокрутка довгого тексту в плитці --------------------------------------------------------
    def _overflow(self) -> int:
        try:
            return max(0, self.body.winfo_reqheight() - self.clip.winfo_height())
        except tk.TclError:
            return 0

    def _wheel(self, e):
        """Колесо над текстом плитки прокручує сам текст; коли він уже в кінці (або вміщується) — прокручується список."""
        over = self._overflow()
        if over <= 0:
            return None
        up = getattr(e, "num", 0) == 4 or getattr(e, "delta", 0) > 0
        step = max(1, int(36 * SCROLL_FACTOR * self.app.scaling()))
        new = max(0, min(over, self._off + (-step if up else step)))
        if new == self._off:
            return None                                 # край тексту — колесо далі гортає список
        self._off = new
        self.body.place_configure(y=-new)
        self._sync_hint()
        return "break"

    def _sync_hint(self) -> None:
        """Стрілка «▼» у кутку — є ще текст нижче."""
        if self.clip is None:
            return
        over = self._overflow()
        try:
            if over <= 0:                       # текст вміщається — по центру плитки по висоті
                self._off = 0
                y = max(0, (self.clip.winfo_height() - self.body.winfo_reqheight()) // 2)
            else:
                self._off = min(self._off, over)
                y = -self._off
            if int(float(self.body.place_info().get("y", 0) or 0)) != y:
                self.body.place_configure(y=y)
        except (tk.TclError, ValueError):
            pass
        try:
            if over > 0 and self._off < over:
                self.more_hint.place(relx=1.0, rely=1.0, anchor="se")
                self.more_hint.lift()
            else:
                self.more_hint.place_forget()
        except tk.TclError:
            pass

    def bg_now(self) -> str:
        return self.app.col(self.cur)

    def muted_now(self) -> str:
        return self.app.col(ink(self.cur, "muted"))

    def inert(self, x_root: int, y_root: int) -> bool:
        """Точка в службовій зоні картки (там клік нічого не копіює): праворуч у списку, у верхній смужці — у плитці."""
        if self.tile:
            return y_root < (self.clip or self.body).winfo_rooty()
        return x_root >= self.zone.winfo_rootx()

    def set_drop(self, on: bool) -> None:
        """Підсвітка плитки-цілі під час перетягування (перестановка)."""
        self.frame.configure(border_color=ACCENT if (on or self.selected) else self.border,
                             border_width=border_width(True) + 1 if on else border_width(self.selected))

    def set_tile_h(self, h: int) -> None:
        if self.tile and h != getattr(self, "_tile_h", None):      # configure ctk-фрейма = повне перемалювання
            self._tile_h = h
            _ctk_resize(self.frame, height=h)                        # малює вже подія <Configure> — один раз

    def _draw_check(self) -> None:
        """Галочка: заокруглений квадрат — порожній (рамка) або заповнений акцентом із білою «пташкою»."""
        c, a, z = self.check, self.app, self.size
        c.delete("all")
        m, r = max(2, z // 12), max(3, z // 4)
        pts = [m + r, m, z - m - r, m, z - m, m, z - m, m + r, z - m, z - m - r, z - m, z - m, z - m - r, z - m,
               m + r, z - m, m, z - m, m, z - m - r, m, m + r, m, m]
        if self.checked:
            c.create_polygon(pts, smooth=True, fill=ACCENT, outline=ACCENT)
            c.create_line(z * 0.27, z * 0.53, z * 0.43, z * 0.69, z * 0.74, z * 0.32, fill="#ffffff",
                          width=max(2, int(z / 9)), capstyle="round", joinstyle="round")
        else:
            c.create_polygon(pts, smooth=True, fill="", outline=a.col(META), width=max(2, z // 11))

    def set_checked(self, on: bool) -> None:
        if self.check is not None and on != self.checked:
            self.checked = on
            self._draw_check()

    def retarget(self, iid: str) -> None:
        """Та сама картка — для іншого запису (створити нову ≈ 5 мс, на Windows — більше). Далі — sync(запис)."""
        self.iid, self._off = iid, 0
        for w in (self.frame._canvas, self.bar, self.body, self.clip, getattr(self, "more_hint", None), self.icon,
                  self.more, self.dele, self.zone, self.check):
            if w is not None and hasattr(w, "_cm_iid"):
                w._cm_iid = iid

    def sync(self, it: dict) -> None:
        """Оновлює картку на місці, якщо змінились текст, час або колір (інакше нічого не робить)."""
        text, ts, color, bcolor = it["text"], it["ts"], it.get("color"), it.get("border")
        v2, ulink = "ctor" if it.get("ctor") else bool(it.get("v2")), card_user_link(it)
        style = card_style(it)
        if (it.get("folder"), it.get("shape")) != (self.folder, self.own_shape):
            self.folder, self.own_shape = it.get("folder"), it.get("shape")
            self._sync_badge()
            self._sync_icon()
        if (text != self.text or ts != self.ts or v2 != self.v2 or ulink != self.ulink or color != self.color
                or style != self.style):
            self.text, self.ts, self.v2, self.ulink, self.color, self.style = text, ts, v2, ulink, color, style
            if self.rich:
                self.body.set_text(self.text, self.shown_text(), self.style)
            else:
                self.body.configure(text=self.shown_text())
            self._sync_badge()
            self._sync_icon()                                  # фігура залежить від кольору
        self.bcolor = bcolor
        self.sat = it.get("sat") if "category" in it else None
        colors = card_colors(color, bcolor, self.sat)
        if colors != (self.fill, self.hover, self.border) or self.bw != border_width():   # колір, насиченість, рамка
            self.fill, self.hover, self.border = colors
            self.bw = border_width()
            self.frame.configure(border_color=ACCENT if self.selected else self.border,
                                 border_width=border_width(self.selected))
            self.colorize()

    def colorize(self, frame: bool = True) -> None:
        """Розставляє кольори за поточними станом і темою. frame=False (зміна теми): ctk-фрейм перемальовується сам."""
        a = self.app
        fill = self.hover if self.hovering else self.fill
        self.cur = fill
        if frame:
            self.frame.configure(fg_color=fill)
        bg = a.col(fill)
        self.bar.configure(bg=a.col(self.color or NEUTRAL))
        self.body.configure(bg=bg)
        self.icon.configure(bg=bg)
        self.zone.configure(bg=bg)
        if self.clip is not None:
            self.clip.configure(bg=bg)
            self.lead.configure(bg=bg)
            self.more_hint.configure(bg=bg)
        for w in (self.more, self.dele):
            w.configure(bg=bg)
        self._ink(fill)
        if self.check is not None:
            self.check.configure(bg=bg)
            self._draw_check()
        if getattr(self, "badge", None) is not None:
            self.badge.configure(bg=a.col(BADGE))

    def paint(self, fill) -> None:
        self.cur = fill
        self.frame.configure(fg_color=fill)
        bg = self.app.col(fill)
        for w in self.plain:
            w.configure(bg=bg)
        self.zone.configure(bg=bg)
        self._ink(fill)

    def _ink(self, fill) -> None:
        """Текст і значки — під фон (на насиченому кольорі — білі або чорні, щоб читалось)."""
        a = self.app
        t, m = a.col(ink(fill)), a.col(ink(fill, "muted"))
        self.body.configure(fg=t)
        self.icon.configure(fg=t)
        for w in (self.more, self.dele):
            w.configure(fg=m)
        if self.clip is not None:
            self.more_hint.configure(fg=m)

    def hover_on(self) -> None:
        if not self.hovering:
            self.hovering = True
            self.paint(self.hover)

    def hover_off(self) -> None:
        if self.hovering:
            self.hovering = False
            self.paint(self.fill)

    def set_selected(self, sel: bool) -> None:
        if sel != self.selected:
            self.selected = sel
            self.frame.configure(border_color=ACCENT if sel else self.border, border_width=border_width(sel))

    def destroy(self) -> None:
        lens = getattr(self.app, "_clens", None)
        if lens is not None and lens is not self and lens.iid == self.iid:
            self.app._drop_card_lens()                 # збільшена копія цього запису зникає разом із ним
        try:
            self.unflash()
            self.frame.destroy()
        except Exception:                # збій знищення одного віджета не повинен зупиняти перебудову всього списку
            self.app._report_exception(*sys.exc_info())
            try:
                self.frame.pack_forget()
            except Exception:
                pass


class SideRow:
    """Рядок категорії (або «Історія буфера») в лівій колонці: смужка, кружечок-кнопка кольору, назва,
    лічильник, «⋯». ВЕЛИКИЙ (≥ 52 px) і залитий кольором папки повністю — як картки записів. Створюється один
    раз, далі оновлюється на місці. Рядки категорій можна перетягувати (міняти порядок)."""

    SHAPE_BOX = (44, 36)          # плитка папки: місце під велику фігуру (ширина, висота), px до масштабу

    def __init__(self, app: "App", parent, key: str, real: bool, tile: bool = False):
        self.app, self.key, self.real, self.tile = app, key, real, tile
        self.bcolor = None
        self.sig = None
        self.selected = False
        self.hovering = False
        self.fill = self.hover = self.sel_fill = self.border = None
        self.color = None
        self.cur = "transparent"
        pf = app.pf
        if tile:                                       # плитка: «⋯» зверху, велика фігура + назва (по центру), лічильник
            self.row = ctk.CTkFrame(parent, corner_radius=14, fg_color="transparent", border_width=0,
                                    border_color=PANEL_BORDER, cursor="hand2", width=10, height=96)
            self.row.grid_propagate(False)
            self.row.grid_columnconfigure(1, weight=1)
            self.row.grid_rowconfigure(1, weight=1)
            self.bar = tk.Frame(self.row, width=0, height=0)            # не показується; потрібна лише для colorize()
            # велика фігура — ліворуч від назви, у рамці фіксованого розміру (рядок не вищає, назві лишається місце)
            sc = app.scaling()
            self.dot_box = tk.Frame(self.row, width=int(self.SHAPE_BOX[0] * sc), height=int(self.SHAPE_BOX[1] * sc),
                                    bd=0, highlightthickness=0, cursor="hand2")
            self.dot_box.grid(row=1, column=0, sticky="w", padx=(8, 0))
            self.dot = app._shape_button(self.dot_box, key, big=True)
            self.dot.place(relx=0.5, rely=0.5, anchor="center", y=int(1 * sc))
            # self.key, а не key: «лінза» — одна на всі плитки, її перенаправляють на іншу папку (див. _grow_now)
            self.more = app._icon_button(self.row, "⋯",
                                         lambda e: app.show_category_menu(e.x_root, e.y_root, self.key),
                                         bg_fn=lambda: app.col(_eff(self.cur)),
                                         fg_fn=lambda: app.col(ink(self.cur, "muted")))
            self.more.grid(row=0, column=2, sticky="ne", padx=(0, 4), pady=(4, 0))
            self.label = tk.Label(self.row, anchor="w", justify="left", cursor="hand2", font=pf.bold,
                                  wraplength=int(90 * app.scaling()))
            self.label.grid(row=1, column=1, columnspan=2, sticky="nsew", padx=(6, 6))
            self.num = tk.Label(self.row, font=pf.meta, cursor="hand2", anchor="w")
            self.num.grid(row=2, column=0, columnspan=3, sticky="w", padx=(12, 6), pady=(0, 8))
            self.plain = [self.label, self.num, self.more, self.dot, self.dot_box]
            parts = [self.row, self.label, self.num, self.dot, self.dot_box]
            app._bind_all(parts, "<ButtonPress-1>", lambda e: app._reorder_press("cat", self.key, e))   # клік — вибір,
            app._bind_all(parts, "<B1-Motion>", lambda e: app._reorder_motion(e))               # перетягування —
            app._bind_all(parts, "<ButtonRelease-1>", lambda e: app._reorder_release(e))        # перестановка
            app._bind_all(parts + [self.more], "<Button-3>",
                          lambda e: app.show_category_menu(e.x_root, e.y_root, self.key))
            app._hoverable(self.row, parts + [self.more], self._enter, self._leave)
            self.apply_inset()
            return
        self.row = ctk.CTkFrame(parent, corner_radius=12, fg_color="transparent", border_width=0,
                                border_color=PANEL_BORDER, cursor="hand2", height=ROW_H)
        self.row.grid_propagate(False)                 # висота рядка фіксована: ROW_H
        self.row.grid_columnconfigure(2, weight=1)
        self.row.grid_rowconfigure(0, weight=1)
        self.bar = tk.Frame(self.row, width=6, height=8, cursor="hand2")
        self.bar.grid(row=0, column=0, sticky="ns", padx=(9, 0), pady=10)
        if real:
            self.dot = app._shape_button(self.row, key)
        else:
            self.dot = tk.Label(self.row, text="●", font=pf.body, width=2, cursor="hand2")
        self.dot.grid(row=0, column=1, padx=(7, 6), pady=6)
        self.label = tk.Label(self.row, anchor="w", cursor="hand2", font=pf.card)
        self.label.grid(row=0, column=2, sticky="we", pady=7)
        self.num = tk.Label(self.row, font=pf.meta, cursor="hand2")
        self.num.grid(row=0, column=3, padx=(4, 4 if real else 12))
        self.more = None
        if real:
            self.more = app._icon_button(self.row, "⋯", lambda e: app.show_category_menu(e.x_root, e.y_root, key),
                                         bg_fn=lambda: app.col(_eff(self.cur)),
                                         fg_fn=lambda: app.col(ink(self.cur, "muted")))
            self.more.grid(row=0, column=4, padx=(0, 6))
        self.plain = [w for w in (self.label, self.num, self.more) if w is not None]
        self.plain.append(self.dot)
        parts = [self.row, self.bar, self.label, self.num] + ([self.dot] if real else [])
        if real:                                       # клік — вибір, перетягування — перестановка
            app._bind_all(parts, "<ButtonPress-1>", lambda e: app._reorder_press("cat", key, e))
            app._bind_all(parts, "<B1-Motion>", lambda e: app._reorder_motion(e))
            app._bind_all(parts, "<ButtonRelease-1>", lambda e: app._reorder_release(e))
            app._bind_all(parts + [self.more], "<Button-3>",
                          lambda e: app.show_category_menu(e.x_root, e.y_root, key))
        else:
            app._bind_all(parts + [self.dot], "<Button-1>", lambda e: app.select_category(key))
        app._hoverable(self.row, parts + ([] if real else [self.dot]) + ([self.more] if self.more else []),
                       self._enter, self._leave)
        self.apply_inset()

    def apply_inset(self) -> None:
        """Вміст — УСЕРЕДИНІ заокругленої рамки. Мітки й «⋯» — прості прямокутні tk-віджети: з малими відступами
        вони налазили на рамку та її кути («два квадрати й рамка»). Відступ — під найтовщу можливу рамку
        (курсор / вибрана папка), тож при підсвітці нічого не зсувається."""
        sc = self.app.scaling()
        bw = max(NAV_MARK_W, border_width(True))
        i = int((bw + 4) * sc)
        if i == getattr(self, "_inset", None):
            return
        self._inset = i
        if self.tile:
            # кути: заокруглення 14 px — «⋯» і лічильник відсунуті від бічного краю далі за радіус, тоді зверху/знизу
            # досить відступу на товщину рамки (висота плитки лишається для назви)
            v = self._inset_v = int((bw + 1) * sc)
            corner = int(max(bw + 4, 16) * sc)
            self.dot_box.grid_configure(padx=(v + int(3 * sc), 0))
            self.more.grid_configure(padx=(0, corner), pady=(v, 0))
            self.label.grid_configure(padx=(int(6 * sc), v + int(2 * sc)))
            self.num.grid_configure(padx=(corner, int(6 * sc)), pady=(0, v))
        else:
            self.bar.grid_configure(padx=(i, 0), pady=max(10, i))
            self.dot.grid_configure(pady=max(6, i))
            self.label.grid_configure(pady=max(7, i))
            if self.more is not None:
                self.more.grid_configure(padx=(0, i))
            else:
                self.num.grid_configure(padx=(4, i))

    def set_size(self, height: int, wrap_px: int, font=None, width: int | None = None) -> None:
        """Лише для плиток: висота «квадрата», ширина переносу назви й шрифт (на сторінці вибору папки — більший).
        width — бажана ширина плитки (сторінка вибору папки); None — не змінювати."""
        font = font or self.app.pf.bold
        if font is not getattr(self, "_font", None):
            self._font = font
            self._size = None
            self.label.configure(font=font)
        # ширина й висота — ОДНИМ викликом і без перемальовування за старим розміром (див. _ctk_resize)
        w = width if width is not None and width != getattr(self, "_width", None) else None
        h = height if height != getattr(self, "_height", None) else None
        if w is not None or h is not None:
            _ctk_resize(self.row, w, h)
            if w is not None:
                self._width = w
            self._height = height
        wrap_px = max(40, wrap_px - int((self.SHAPE_BOX[0] + 8) * self.app.scaling()))   # ліворуч — фігура
        if (height, wrap_px) != getattr(self, "_size", None):
            self._size = (height, wrap_px)
            self.label.configure(wraplength=wrap_px, text=self._tile_text())

    def _tile_text(self) -> str:
        """Назва в плитці — не більше двох рядків (далі «…»), щоб не налазила на лічильник."""
        name = getattr(self, "_name", "") or ""
        size = getattr(self, "_size", None)
        if not size:
            return name
        font = getattr(self, "_font", None) or self.app.pf.bold
        per_line = max(6, int(size[1] / max(1, font.measure("n"))))
        # скільки рядків справді вміщається між «⋯» і лічильником: на низькому вікні з великим шрифтом (⚙ → «Розмір
        # назв папок») другий рядок обрізався навпіл — тоді лише один рядок і «…»
        try:
            sc = self.app.scaling()
            inset = getattr(self, "_inset_v", int(4 * sc))                # відступ від рамки (apply_inset)
            top = self.more.winfo_reqheight() + inset                     # зверху лише «⋯» (фігура — біля назви)
            room = size[0] * sc - top - inset - 2 * sc - self.num.winfo_reqheight()
            lines = max(1, min(2, int((room + 2) // max(1, font.metrics("linespace")))))
        except tk.TclError:
            lines = 2
        if lines == 1:                               # один рядок — міряємо точно (назви короткі, ≤ 30 символів)
            if font.measure(name) <= size[1]:
                return name
            n = len(name)
            while n > 1 and font.measure(name[:n - 1].rstrip() + "…") > size[1]:
                n -= 1
            return name[:n - 1].rstrip() + "…"
        return clip(name, per_line * lines - 2)

    def _enter(self) -> None:
        if not self.selected:
            self.hovering = True
            self.paint(self.hover)

    def _leave(self) -> None:
        if self.hovering:
            self.hovering = False
            if not self.selected:
                self.paint(self.fill)

    def paint(self, fill) -> None:
        self.cur = fill
        self.row.configure(fg_color=fill)
        bg = self.app.col(_eff(fill))
        for w in self.plain:
            w.configure(bg=bg)
        self._ink(fill)

    def mark(self, on: bool) -> None:
        """Клавіатурний «курсор» / ціль перетягування: жирна яскрава рамка, колір папки лишається свій
        (раніше вся папка заливалась синім — плутало)."""
        self.marked = bool(on)
        if on:
            self.row.configure(border_width=NAV_MARK_W, border_color=NAV_MARK)
        elif self.real:
            self.row.configure(border_width=border_width(self.selected),
                               border_color=ACCENT if self.selected else self.border)
        else:
            self.row.configure(border_width=0)

    def update(self, name: str, color: str, count: int, selected: bool, shape: str = "", border: str | None = None,
               sat: int | None = None) -> None:
        a = self.app
        self.apply_inset()                     # товщину рамок могли змінити (⚙ → «Рамки»)
        sig = (name, color, count, selected, a._name_chars, shape, border, sat)
        if sig == self.sig:
            return
        old = self.sig
        self.sig = sig
        if old is None or old[1] != color or old[6] != border or old[7] != sat:
            self.color, self.bcolor = color, border
            self.fill, self.hover, self.sel_fill, self.border = row_colors(color if self.real else None, border, sat)
            a._row_fills[self.key] = (self.fill, self.sel_fill)
        if self.real and (old is None or old[5] != shape):
            self.dot.configure(text=shape or "●")
        if old is None or old[0] != name or old[4] != a._name_chars:
            self._name = name
            self.label.configure(text=self._tile_text() if self.tile else clip(name, a._name_chars) if self.real else name)
        if old is None or old[2] != count:
            self.num.configure(text=str(count))
        self.selected = selected
        self.hovering = False if selected else self.hovering
        fill = self.sel_fill if selected else (self.hover if self.hovering else self.fill)
        self.cur = fill
        if old is None or old[1] != color or old[3] != selected or old[6] != border:   # configure ctk = перемалювання
            if self.real:
                self.row.configure(fg_color=fill, border_width=border_width(selected),
                                   border_color=ACCENT if selected else self.border)
            else:
                self.row.configure(fg_color=fill)
            if getattr(self, "marked", False):
                self.mark(True)                # перемальований рядок не губить рамку «курсора»
        self.colorize()

    def colorize(self) -> None:
        a = self.app
        bg = a.col(_eff(self.cur))
        self.bar.configure(bg=a.col(self.color if self.real else NEUTRAL))
        self._ink(self.cur)
        for w in self.plain:
            w.configure(bg=bg)

    def _ink(self, fill) -> None:
        """Колір тексту під фон: на дуже насиченому фоні назва, лічильник і фігура стають білими (або чорними)."""
        a = self.app
        fill = _eff(fill)
        self.label.configure(fg=a.col(ink(fill)))
        self.num.configure(fg=a.col(ink(fill, "meta")))
        self.dot.configure(fg=a.col(ink(fill) if self.real else self.color))   # фігура папки — чорна (або біла)
        if self.more is not None:
            self.more.configure(fg=a.col(ink(fill, "muted")))
        if self.more is not None:
            self.more.configure(fg=a.col(MUTED))

    def destroy(self) -> None:
        self.row.destroy()


class FormatRow:
    """Рядок формату в правій колонці (смужка, кружечок кольору, назва, опис, «⋯»). Залитий кольором формату
    (та сама рецептура, що в карток і папок); рядки можна перетягувати (міняти порядок)."""

    def __init__(self, app: "App", parent, fmt: dict):
        self.app, self.fid = app, fmt["id"]
        self.sig = None
        self.known = fmt.get("type") in FORMATTERS
        self.selected = False
        self.hovering = False
        self.fill = self.hover = self.border = None
        self.color = None
        self.cur = CARD
        pf, fid = app.pf, self.fid
        self.row = ctk.CTkFrame(parent, corner_radius=12, fg_color=CARD, border_width=1, border_color=CARD_BORDER,
                                cursor="hand2" if self.known else "arrow")
        self.row.grid_columnconfigure(2, weight=1)
        self.bar = tk.Frame(self.row, width=6, height=8)
        self.bar.grid(row=0, column=0, rowspan=2, sticky="ns", padx=(9, 0), pady=9)
        if self.known:
            self.swatch = app._swatch(self.row, fmt["color"], lambda: app.on_format_color(fid))
            app._swatches["fmt:" + fid] = self.swatch
        else:
            self.swatch = tk.Label(self.row, text="●", font=pf.body, width=2)
        self.swatch.grid(row=0, column=1, rowspan=2, padx=(9, 2))
        self.name = tk.Label(self.row, anchor="w", font=pf.card)
        self.name.grid(row=0, column=2, sticky="we", padx=(8, 4), pady=(8, 0))
        self.sub = tk.Label(self.row, anchor="w", font=pf.small)
        self.sub.grid(row=1, column=2, sticky="we", padx=(8, 4), pady=(0, 8))
        self.more = None
        if self.known:
            self.more = app._icon_button(self.row, "⋯", lambda e: app.show_format_menu(e.x_root, e.y_root, fid),
                                         bg_fn=lambda: app.col(self.cur))
            self.more.grid(row=0, column=3, rowspan=2, padx=(0, 6))
        self.plain = [w for w in (self.name, self.sub, self.more) if w is not None]
        if not self.known:
            self.plain.append(self.swatch)
        if self.known:
            parts = [self.row, self.bar, self.name, self.sub]
            app._bind_all(parts, "<ButtonPress-1>", lambda e: app._reorder_press("fmt", fid, e))
            app._bind_all(parts, "<B1-Motion>", lambda e: app._reorder_motion(e))
            app._bind_all(parts, "<ButtonRelease-1>", lambda e: app._reorder_release(e))
            app._bind_all(parts + [self.swatch, self.more], "<Button-3>",
                          lambda e: app.format_right_click(e, fid))
            app._hoverable(self.row, parts + [self.swatch, self.more], self._enter, self._leave)

    def _enter(self) -> None:
        if not self.selected:
            self.hovering = True
            self.paint(self.hover)

    def _leave(self) -> None:
        if self.hovering:
            self.hovering = False
            if not self.selected:
                self.paint(self.fill)

    def paint(self, fill) -> None:
        self.cur = fill
        self.row.configure(fg_color=fill)
        self.colorize()

    def update(self, fmt: dict, selected: bool) -> None:
        sig = (fmt["name"], fmt["color"], fmt.get("type"), selected, sat_of(3), _BORDER[0], _BORDER[1])
        if sig == self.sig:
            return
        self.sig = sig
        self.known = fmt.get("type") in FORMATTERS
        color = fmt["color"]
        self.color = color if self.known else None
        self.fill, self.hover, self.border = card_colors(color, which=3) if self.known else (CARD, CARD, CARD_BORDER)
        info = FORMAT_INFO.get(fmt.get("type"), ("Невідомий тип (з новішої версії програми)", ""))
        self.name.configure(text=clip(fmt["name"], 22))
        self.sub.configure(text=clip(info[0], 38))
        if self.known:
            self.swatch.configure(fg_color=color)
        self.selected = selected
        if selected:
            self.hovering = False
        self.row.configure(border_width=2 if selected else 1, border_color=ACCENT if selected else self.border)
        self.paint(self.hover if self.hovering else self.fill)
        self.colorize()

    def colorize(self) -> None:
        a = self.app
        self.bar.configure(bg=a.col(self.color or NEUTRAL))
        self.name.configure(fg=a.col(ink(self.cur) if self.known else FAINT))
        self.sub.configure(fg=a.col(ink(self.cur, "meta") if self.known else FAINT))
        if not self.known:
            self.swatch.configure(fg=a.col(NEUTRAL))
        bg = a.col(self.cur)
        for w in self.plain:
            w.configure(bg=bg)
        if self.more is not None:
            self.more.configure(fg=a.col(ink(self.cur, "muted")))

    def destroy(self) -> None:
        self.row.destroy()


class WakeQueue(queue.Queue):
    """Черга подій, що будить цикл Tk відразу після put() з іншого потоку (гаряча клавіша, трей,
    друга копія програми). Жодного постійного опитування: у фоні немає зайвих пробуджень, а реакція
    миттєва. Якщо розбудити не вдалося (цикл ще не запущено), повільне опитування підстрахує."""

    root = None

    def put(self, item, block: bool = True, timeout=None) -> None:
        super().put(item, block, timeout)
        r = self.root
        if r is not None:
            try:
                r.event_generate("<<CMEvents>>", when="tail")
            except Exception:       # RuntimeError (цикл не запущено), TclError (вікно знищено)
                pass


# --------------------------------------------------------------------------- #
#  Головне вікно
# --------------------------------------------------------------------------- #

class _Fonts:
    def __init__(self):
        mk = lambda size, weight="normal": ctk.CTkFont(family=FONT, size=size, weight=weight)  # noqa: E731
        self.body = mk(13)
        self.small = mk(11)
        self.tiny = mk(10)
        self.bold = mk(13, "bold")
        self.title = mk(17, "bold")
        self.caps = mk(10, "bold")
        self.icon = mk(15, "bold")
        self.dlg = mk(14)                 # діалоги: крупніше й зручніше
        self.dlg_bold = mk(14, "bold")
        self.card = mk(15, "bold")        # текст самого копіпасту
        self.meta = mk(12)                # дата і довжина під записом
        self.phrase = mk(15)              # текст швидких фраз
        self.big = mk(16, "bold")         # великі кнопки (Об'єднати і копіювати)
        self.mono = ctk.CTkFont(family=MONO, size=12)


def _append_log(directory: str, name: str, text: str) -> None:
    """Дописує в <directory>/<name>; при > LOG_LIMIT старий файл відкладається в *.1 (розмір обмежений).
    Ніколи не кидає винятків: журнал не повинен ламати програму."""
    try:
        os.makedirs(directory, exist_ok=True)
        path = os.path.join(directory, name)
        try:
            if os.path.getsize(path) > LOG_LIMIT:
                os.replace(path, path + ".1")
        except OSError:
            pass
        with open(path, "a", encoding="utf-8") as f:
            f.write(text if text.endswith("\n") else text + "\n")
    except Exception:
        pass


def _lazy_fmt(name: str) -> property:
    """Властивість, що будує область введення форматування при першому зверненні."""
    def getter(self):
        if not self._fmt_built:
            self._ensure_fmt()
        return getattr(self, "_" + name)
    return property(getter)


class App:
    def __init__(self, root: ctk.CTk, preset: Preset, history: History, settings: Settings,
                 events: "queue.Queue[str]", use_hotkey: bool = True, use_tray: bool = True,
                 start_hidden: bool = False, relaunch_ok: bool = False):
        _mark("app_init_start")
        self._grown = None                  # (папка, лінза) — збільшена копія плитки під «курсором» (поверх сітки)
        self._lens = None                   # SideRow-копія плитки; сама плитка в сітці не змінюється
        self._lens_geo = None
        self._grow_job = None
        self._clens = None                  # Card-копія вибраного запису (на 15 % більша, поверх списку)
        self._clens_geo = None
        self._clens_job = None
        self.root = root
        self.preset = preset
        self.history = history
        self.settings = settings
        set_saturation(settings["sat_cards"] / 100, settings["sat_folders"] / 100,
                       **{k: settings["sat_" + k] / 100 for k in SAT_KEYS[2:]})
        set_border(settings["border_w"], settings["border_glow"] / 100)
        self.events = events
        self.view: str = HISTORY            # HISTORY або id категорії
        self.sel_id: str | None = None
        self.shown: list[dict] = []
        self.limit = PAGE
        self._modal = 0
        self._ctor_dlg = None                  # відкрите вікно вибору конструкта
        self.curtain = Curtain()
        self._still = False                    # зараз діє «завіса»
        self.quitting = False
        self._cooled = 0                               # скільки разів поспіль вікно довелось ховати з-під «плаща»
        self._warm = False                             # сховане вікно вже намальоване під «плащем» (див. _warm_up)
        self._warm_job = None
        self._clip_fails = 0
        self._wait_before_painting()
        self._page_at = 0.0                            # коли востаннє змінилась сторінка (див. _busy_input)
        self.still_count = 0
        self._icon_fade = False                # вікно згорнули в панель завдань: прозоре до повного відновлення
        self.recent: list[dict] = [{"id": uuid.uuid4().hex, "text": i["text"]} for i in history.items[:self.CLIP_ROWS]]
        self._recent_job = None
        self.overlay: ClipOverlay | None = None        # вікно «Останні копіпасти» (створюється при першому показі)
        self._back_on_show = False             # згорнули під час вибору конструкта → при показі назад до папок
        self._hidden = False                # вікно сховане (withdraw): малюємо у фоні, показ лишається миттєвим
        self._dirty = False                 # дані змінились, поки вікно було сховане
        self._dirty_top = False
        self._flush_job: str | None = None
        self._revealing = False             # іде показ вікна (невидиме вікно домальовується) — події з черги чекають
        self._relayout_job: str | None = None
        self.reveal_count = 0               # скільки разів вікно з'являлось «одним кроком» (для тестів)
        self.render_count = 0               # скільки разів перебудовувався список карток (для тестів/виміру)
        self.sidebar_render_count = 0
        self._last_toggle = 0.0
        self.sel_format: str | None = None  # вибраний формат у правій колонці
        self._card_border: dict[str, tuple] = {}
        self._last_seen: str | None = None
        self._clip_seq: int | None = None   # номер вмісту буфера (Windows): без змін — буфер не відкриваємо
        self._last_query = ""
        self._search_text = ""                 # внутрішній фільтр (поля пошуку в інтерфейсі немає)
        self.nav_zone = "cards"                # клавіатурна навігація: "folders" (ліва колонка) або "cards" (записи)
        self.nav_cat: str | None = None        # папка під «курсором» у зоні папок
        self._cell_of: dict[str, tuple[int, int]] = {}     # плитка → клітинка (рядок, колонка) у сітці папки
        self._cell_taken: dict[tuple[int, int], str] = {}
        self._cell_ph: dict[tuple[int, int], tk.Frame] = {}  # рамки порожніх клітинок
        self.nav_right: tuple | None = None    # пункт правої колонки під «курсором»: ("fmt", id) | ("phr", id) | ("head", None)
        self._nav_prev: tuple = ("cards", None)   # звідки прийшли в праву колонку (зона, папка під курсором)
        self._last_cat: str | None = None
        self._status_job: str | None = None
        self._search_job: str | None = None
        self._wrap_labels: list[tk.Label] = []
        self._cards: dict[str, ctk.CTkFrame] = {}      # id → фрейм картки (для тестів/сумісності)
        self._card_objs: dict[str, Card] = {}
        self._pool: dict[str, Card] = {}            # картки, що вийшли з показу, — для наступних записів (_retire/_reuse)
        self._packed: list[str] = []                   # порядок карток у pack
        self._todo: list[dict] = []                    # картки, які ще не створено (малюються порціями)
        self._order: list[str] = []                    # бажаний порядок id у поточному списку
        self._chunk_job: str | None = None
        self._more_btn: ctk.CTkButton | None = None
        self._empty_box: ctk.CTkFrame | None = None
        self._row_keys: dict[tk.Widget, str] = {}
        self._rows: dict[str, ctk.CTkFrame] = {}
        self._row_objs: dict[str, SideRow] = {}
        self._row_order: list[str] = []
        self._row_fills: dict[str, tuple] = {}
        self._fmt_rows: dict[str, FormatRow] = {}
        self._fmt_order: list[str] = []
        self._fmt_heights = (72, 74)
        self._fit_job: str | None = None
        self._finish_pending = False
        self._cat_hint: tk.Label | None = None
        self._swatches: dict[str, ctk.CTkFrame] = {}     # кружечки-кнопки кольору: id категорії / формату
        self._drag: dict | None = None
        self._left_w, self._right_w = LEFT_W, RIGHT_W
        self._name_chars = 18               # скільки символів назви категорії вміщується в рядок
        self._mid_w = 600
        self._wrap = 330
        self._wrap_job: str | None = None
        self._card_pad = 6                  # бокові поля карток (на широкому екрані центрують обмежену колонку)
        self._maximized = False             # ми розгорнули вікно (на show) і маємо його повернути до звичайного
        self.maximize_count = 0             # скільки разів просили розгорнути (для тестів)
        self._max_ts = 0.0
        self._size: tuple[int, int] | None = None
        self._icon = None
        self._first_map_done = False
        self._tick_marked = False
        self._themed: list[tuple] = []     # (проста мітка, фон, колір тексту) — для зміни теми
        self._fmt_built = False            # область введення форматування будується при першому виборі формату
        self._hold_chunks = True            # на старті порції карток чекають, поки вікно буде показано
        self.menu: MenuModel | None = None  # останнє показане меню (для тестів)
        self._popups: list[PopupMenu] = []
        self.checked: set[str] = set()      # відмічені галочками записи історії (для «Об'єднати і копіювати»)
        self.armed_src: str | None = None   # що «заряджено» для Append: "format" | "refund"
        self.append_armed = False           # режим Append: наступний клік по запису допише результат формату
        self._rd: dict | None = None        # перетягування рядка категорії/формату (перестановка)
        self._indicators: dict = {}         # індикатори місця вставки (по контейнерах)
        self._hotkey_tries = 0
        self.relaunch_ok = relaunch_ok      # є ще один шлях назад: повторний запуск exe показує вікно
        self.log_dir = os.path.dirname(os.path.abspath(settings.path))
        self._log_buf: list[str] = []
        self._log_job: str | None = None
        self.tray = None
        self.hotkey_ok = False
        self._use_hotkey, self._use_tray = use_hotkey, use_tray
        self._dark = ctk.get_appearance_mode() == "Dark"
        root.report_callback_exception = self._report_exception     # винятки в обробниках Tk → error.log
        self.f = _Fonts()
        self._make_pfonts()
        startup_hidden = root.state() == "withdrawn"       # main() будує вікно схованим і показує вже готовим
        self._hidden = bool(start_hidden)

        root.title(APP_NAME)
        root.geometry(f"{settings['width']}x{settings['height']}")
        root.minsize(1040, 520)
        root.configure(fg_color=BG)
        root.attributes("-topmost", settings["topmost"])
        if os.name == "nt":
            self.apply_icon_to(root)        # .ico з кешу — майже безкоштовно; ставимо ДО першого показу
        # режим «спочатку папка»: сторінка "folders" (лише плитки папок) → "records" (записи папки, «Назад» / Esc)
        self.folder_first = bool(settings["folder_first"])
        self.page = "folders"
        self.cat_tiles = settings["cat_view"] == "tiles" or self.folder_first   # папки плитками (у режимі папок — завжди)
        self.rec_tiles = settings["rec_view"] == "tiles"       # копіпасти плитками
        self._left_user = int(settings["left_w"] or 0)          # ширина лівої колонки від користувача (0 — авто)
        self._cat_cols = 2
        self._cat_sig = None
        self._rec_cols, self._rec_tile_h, self._rec_sig = 1, 140, None
        self._plan_layout(int(settings["width"] * self.scaling()))   # ширини колонок/переносів — одразу остаточні

        self._build_ui()
        self._apply_page()
        DPI_HOOKS[root] = (self._reset_cards, self._check_scaling)   # див. _debounced_dpi_check
        if self.folder_first:                  # старт — на сторінці вибору папки, «курсор» на поточній папці
            self.nav_zone, self.nav_cat = "folders", self.view
        self._update_title()
        self._init_tags()
        # Прив'язка root.bind("<Configure>") успадковується КОЖНИМ дочірнім віджетом (≈500 викликів на кожен
        # прохід розкладки). Власний bindtag є лише в кореня — обробник викликається лише для самого вікна.
        root.bindtags(("CMRoot",) + root.bindtags())
        root.bind_class("CMRoot", "<Configure>", self._on_root_configure)
        root.bind_class("CMRoot", "<Map>", self._on_first_map)
        # програму згорнули, поки відкритий вибір конструкта, — при наступному розгортанні назад до папок
        root.bind_class("CMRoot", "<FocusIn>", lambda e: self._cool_down(e), add="+")
        root.bind_class("CMRoot", "<Unmap>", self._on_root_unmap, add="+")
        root.bind_class("CMRoot", "<Map>", self._on_root_map_back, add="+")
        root.bind_class("CMRoot", "<Unmap>", self._fade_iconic, add="+")
        root.bind_class("CMRoot", "<Map>", self._unfade_iconic, add="+")
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        _mark("ui_built")
        root.update_idletasks()             # розкладка під ХОВАНИМ вікном: висоти полотен відомі до першого малювання
        self._render_now()
        _mark("first_render")

        self.hotkeys = HotkeyListener(events)
        self.extra_hotkeys: list[HotkeyListener] = []   # другий і третій способи виклику
        self.hotkey_busy: list[str] = []
        self.local_keys = LocalKeys(events)  # Alt+Space, поки вікно програми активне (інакше Windows відкриває меню вікна)
        self._picker = None                 # відкрите вікно вибору (конструктор / аппенди) — йому Alt+Space та Alt+A
        history.lazy = True                 # запис історії — з таймера, а не на кожне копіювання
        if isinstance(events, WakeQueue):
            events.root = root
            root.bind("<<CMEvents>>", lambda e: self._drain_events(), add="+")
        if start_hidden:                    # вікна не буде: гарячу клавішу й трей можна підняти одразу
            self._late_init(sync_tray=True)
            if self._can_hide():
                root.withdraw()
                self._hidden = True
                self._warm_later(1500)
            else:
                self._hidden = False
                self._reveal_startup(startup_hidden)
        else:
            self._reveal_startup(startup_hidden)
            root.after(30, self._late_init)
        self._hold_chunks = False           # вікно вже показано — дороблюємо решту карток порціями
        if self._todo and self._chunk_job is None:
            self._chunk_job = root.after(1, self._chunk_step)
        self._poll_events()
        root.after(250, self._tick)
        self._start_watchdog()

    # -- сторож зависання: якщо цикл подій Tk мовчить > 4 с, у error.log потрапляє, ЩО саме робив головний потік --
    def _start_watchdog(self) -> None:
        self._beat = time.monotonic()
        main_id = threading.get_ident()

        def watch() -> None:
            reported = False
            while True:
                time.sleep(2.0)
                lag = time.monotonic() - self._beat
                if lag > 4.0 and not reported:
                    reported = True
                    frame = sys._current_frames().get(main_id)
                    stack = "".join(traceback.format_stack(frame)) if frame else "(немає стеку)"
                    _append_log(self.log_dir, "error.log",
                                f"=== {time.strftime('%Y-%m-%d %H:%M:%S')} ІНТЕРФЕЙС НЕ ВІДПОВІДАЄ {lag:.1f} с. "
                                f"Головний потік зараз:\n{stack}")
                elif lag <= 4.0:
                    reported = False

        threading.Thread(target=watch, name="cm-watchdog", daemon=True).start()

    # -- запуск: показ готового вікна і відкладені ініціалізації -------------------------
    def _reveal_startup(self, was_hidden: bool) -> None:
        """Вікно було сховане на час побудови: показуємо його, коли розкладку вже обчислено — без
        «збирання» на очах, без стрибка розміру. Для звичайного (видимого) root — нічого не робимо."""
        if not was_hidden:
            return
        try:
            self.root.update()              # CTk.update: позначає, що вікно «існує» (інакше ctk сховає його ще раз)
        except tk.TclError:
            pass
        self._arrange_cats()                # місце під шапкою відоме лише тепер — висота плиток точна одразу
        self._fill_viewport()               # картки першого екрана — до показу (решта порціями, нижче видимого)
        self._reveal(self.root.deiconify, render=False)
        _mark("revealed")

    # -- безшовний показ ------------------------------------------------------------------------------------------
    # Чому вікно раніше «збиралось на очах»: (1) прозорість знімалась одразу після update_idletasks(), а той НЕ
    # обробляє віконних подій — WM_PAINT/Expose і Configure (новий розмір після розгортання) доходили вже до видимого
    # вікна, і кожен з сотень дочірніх віджетів домальовувався окремо; (2) кроки розкладки, відкладені таймером
    # (переноси тексту, «Історія» над плитками, смуги прокрутки, поле формату), спрацьовували вже після показу;
    # (3) на старті до показу було лише FIRST_CHUNK карток, решта першого екрана з'являлась порціями на очах.
    # Тепер: невидиме вікно (Windows: -alpha 0) показується, усе домальовується й розкладається ДО зняття
    # прозорості, і вікно з'являється одним кроком. Без прозорості (Linux) усе можливе доводиться до deiconify.
    FADE_REVEAL = os.name == "nt"           # показ через прозорість: -alpha 0 → показ і домальовування → 1
    SETTLE_ROUNDS = 6                       # скільки разів поспіль «події → розкладка → малювання», поки є робота
    # відкладені таймером кроки розкладки (атрибут з ідентифікатором таймера, метод) — на показі виконуються одразу
    _LAYOUT_JOBS = (("_wrap_job", "_apply_wrap"), ("_pick_arr_job", "_pick_arrange"),
                    ("_pick_job", "_after_pick_resize"), ("_hist_job", "_center_history"),
                    ("_fit_job", "_fit_after_resize"), ("_relayout_job", "_relayout_now"))

    # -- «завіса»: перебудова видимого вікна показується одним кадром ----------------------------------------
    SMOOTH = os.name == "nt"

    @contextlib.contextmanager
    def still(self, top=None):
        """Усе всередині блоку відбувається під знімком вікна (top — вікно вибору; None — головне); знімок зникає,
        коли під ним усе домальовано. Вкладені виклики — без окремої завіси."""
        win = top if top is not None else self.root
        up, at = False, time.monotonic()
        if self.SMOOTH and not self._still and not self._revealing and not (top is None and self._hidden) \
                and foreground_is_ours():              # активна інша програма — знімок нашого вікна ліг би поверх неї
            try:
                if win.winfo_viewable() and win.state() not in ("iconic", "withdrawn"):
                    self._still = True
                    up = self.curtain.up(win.winfo_rootx(), win.winfo_rooty(), win.winfo_width(), win.winfo_height(),
                                         win.winfo_id())
                    self._still = up
            except tk.TclError:
                self._still = False
        try:
            yield
        finally:
            if up and self._still:                     # (False — завісу вже прибрали: відкрилось вікно чи меню)
                try:
                    if top is None:
                        self._fill_viewport()          # видимі картки — зараз, решта порціями нижче екрана
                        self._settle(render=False)
                    else:
                        self.settle_window()
                except Exception:
                    self._report_exception(*sys.exc_info())
                finally:
                    self._page_at = time.monotonic() if self._page_at > at else self._page_at
                    self._still = False
                    self.curtain.down()
                    self.still_count += 1

    def _wait_before_painting(self) -> None:
        """Tk малює лише в update / update_idletasks: перед ними завіса вже має бути на екрані (Curtain.wait)."""
        app = self
        for name in ("update", "update_idletasks"):
            real = getattr(tk.Misc, name)
            real = getattr(real, "_cm_real", real)

            def call(widget, _real=real):
                app.curtain.wait()
                return _real(widget)
            call._cm_real = real
            setattr(tk.Misc, name, call)

    def curtain_off(self) -> None:
        """Прибирає завісу негайно: під нею відкривається вікно вибору чи меню (воно чекає на людину)."""
        if self._still:
            self._still = False
            self.curtain.down()

    def _busy_input(self, e=None) -> bool:
        """Клік / клавіша, що прийшли, поки сторінка перебудовується під завісою, або другий клік подвійного кліку
        одразу після зміни сторінки: людина цілилась у те, чого вже нема, — пропускаємо."""
        if self._still:
            return True
        real = isinstance(getattr(e, "time", None), int) and e.time > 0          # справжня подія, а не з тесту
        return real and time.monotonic() - self._page_at < 0.25

    def settle_window(self) -> None:
        """Домальовує все, що вже чекає у вікнах програми (події вікон і відкладене перемальовування)."""
        for _ in range(self.SETTLE_ROUNDS):
            busy = self._pump_window_events()
            try:
                self.root.update_idletasks()
            except tk.TclError:
                return
            if not busy:
                break

    def pending_layout(self) -> list[str]:
        """Які відкладені кроки розкладки ще чекають на таймер (для тестів і _settle)."""
        return [attr for attr, _ in self._LAYOUT_JOBS if getattr(self, attr, None) is not None]

    def _pump_window_events(self, limit: int = 5000) -> int:
        """Обробляє вже наявні ВІКОННІ події (Configure, Map, Expose / WM_PAINT) — без таймерів і без очікування:
        ctk-віджети перемальовуються за новим розміром, Tk ставить у чергу перемальовування відкритих ділянок.
        На Windows один виклик — одне повідомлення, і повідомлення без події Tk дає 0, тож зупиняємось лише після
        кількох «порожніх» викликів поспіль."""
        import _tkinter
        flags = _tkinter.WINDOW_EVENTS | _tkinter.DONT_WAIT
        self.curtain.wait()
        one = self.root.tk.dooneevent
        done = empty = 0
        try:
            if self.root._windowingsystem == "x11":
                # X11: події (Map, Expose) сервер надсилає асинхронно — запит з відповіддю (round trip) гарантує,
                # що все, що він уже згенерував у відповідь на наші запити (показ, розмір), вже в черзі
                self.root.winfo_pointerxy()
            for _ in range(limit):
                if one(flags):
                    done += 1
                    empty = 0
                else:
                    empty += 1
                    if empty >= 4:
                        break
        except tk.TclError:
            pass
        return done

    def _run_layout_jobs(self) -> bool:
        """Відкладені таймером кроки розкладки — зараз (поки вікно невидиме), а не вже на видимому вікні."""
        ran = False
        for attr, meth in self._LAYOUT_JOBS:
            job = getattr(self, attr, None)
            if job is None:
                continue
            try:
                self.root.after_cancel(job)
            except tk.TclError:
                pass
            setattr(self, attr, None)
            ran = True
            try:
                getattr(self, meth)()
            except Exception:
                self._report_exception(*sys.exc_info())
        return ran

    def _settle(self, render: bool = True) -> None:
        """Доводить вигляд до остаточного: відкладене малювання карток (render=False — лише вже розпочате, без
        решти порцій: старт), віконні події, кроки розкладки, перемальовування. Повторюється, поки є робота."""
        if render:
            self.flush_render()
        for n in range(self.SETTLE_ROUNDS):
            busy = self._pump_window_events() > 0 or n == 0        # update_idletasks сам створює події — щонайменше двічі
            busy = self._run_layout_jobs() or busy
            if render and self.pending_render():
                self.flush_render()
                busy = True
            try:
                self.root.update_idletasks()
            except tk.TclError:
                return
            if not busy:
                break

    # -- миттєвий показ: сховане вікно тримаємо намальованим ----------------------------------------------------
    # withdraw() скидає намальоване: на показі Windows просить сотні віджетів перемалюватись (60–100 мс — та сама
    # затримка на Ctrl+X). Тому невдовзі після ховання вікно тихо показується знову, але під «плащем» DWM (його не
    # видно, миша й клавіатура — повз), і там домальовується. Показ — лише зняти «плащ». Не вийшло — звичайний шлях.
    WARM_MS = 150

    def _hwnd(self) -> int:
        try:
            return int(self.root.wm_frame(), 16)
        except (tk.TclError, ValueError):
            return 0

    def _warm_later(self, ms: int | None = None) -> None:
        if not self.FADE_REVEAL or not self._hidden:
            return
        if self._warm_job is not None:
            self.root.after_cancel(self._warm_job)
        self._warm_job = self.root.after(self.WARM_MS if ms is None else ms, self._warm_up)

    def _warm_up(self) -> None:
        self._warm_job = None
        if not self._hidden or self._warm or self._modal or self.quitting:
            return
        try:
            if self.root.state() != "withdrawn":
                return
            self.flush_render()
            self.root.attributes("-topmost", False)
            if not cloak(self._hwnd(), True):
                return
            self._warm = True
            if not show_quietly(self._hwnd()):
                self._cool_down()
                return
            self._pump_window_events()
            self._relayout_now()
            self._settle()
            self._warm_size = (self.root.winfo_width(), self.root.winfo_height())
        except tk.TclError:
            self._cool_down()

    def _cool_down(self, e=None) -> None:
        """Справді сховати вікно під «плащем» (Windows віддала йому фокус — клавіші йшли б у невидиме вікно)."""
        if not self._warm or not self._hidden or getattr(e, "widget", self.root) is not self.root:
            return
        self._warm = False
        self.root.withdraw()
        cloak(self._hwnd(), False)
        if self._cooled < 3:                       # готуємо ще раз: інакше наступний показ був би повільним
            self._cooled += 1
            self._warm_later(400)

    def _reveal(self, show, render: bool = True, fade: bool | None = None, prepare=None) -> None:
        """Показ одним кроком. show() — сам показ (deiconify / розгортання), prepare() — синхронна розкладка за
        новим розміром (уже показаного, але ще невидимого вікна). З прозорістю: -alpha 0 → show → усе домальовано →
        -alpha 1 (рівно один перехід). Без неї: усе, що можна, — до show(), після — лише домальовування."""
        if fade is None:
            fade = self.FADE_REVEAL
        self._revealing = True
        transparent = False
        warm, self._warm = self._warm, False
        try:
            if warm:
                fade = False                       # усе вже намальовано під «плащем» — лишається зняти його
            elif not fade:
                self._settle(render)
            else:
                self.root.attributes("-alpha", 0.0)
                transparent = True
            show()
            if prepare is not None:
                self._pump_window_events()         # новий розмір (розгортання) — до синхронної розкладки
                if not warm or self._warm_size != (self.root.winfo_width(), self.root.winfo_height()):
                    prepare()
            self._settle(render)
            if fade:
                self.root.attributes("-alpha", 1.0)
                transparent = False
            self.reveal_count += 1
        except tk.TclError:
            pass
        except Exception:
            self._report_exception(*sys.exc_info())
        finally:
            self._revealing = False
            if warm:
                cloak(self._hwnd(), False)
            if transparent:                        # збій посеред показу — вікно не повинне лишитись невидимим
                try:
                    self.root.attributes("-alpha", 1.0)
                except tk.TclError:
                    pass
        try:
            if not self.events.empty():            # гаряча клавіша / трей під час показу — опрацюємо вже зараз
                self.root.after_idle(self._drain_events)
        except (tk.TclError, AttributeError):
            pass

    def _fill_viewport(self) -> None:
        """Старт: усі картки, що видно на першому екрані, створюються ДО показу (на великому екрані FIRST_CHUNK
        замало). Решта — порціями вже після показу, нижче видимої ділянки."""
        if not self._todo or (self.folder_first and self.page != "records"):
            return                                  # сторінка вибору папки: записів на першому екрані не видно
        canvas = self.cards._parent_canvas
        try:
            self.root.update_idletasks()
            h = canvas.winfo_height()
            if h < 80:                              # розкладки ще не було — висота з розміру вікна
                h = int(self.settings["height"] * self.scaling()) - 190
            for _ in range(PAGE // NEXT_CHUNK + 2):
                last = self._card_objs.get(self._packed[-1]) if self._packed else None
                if last is not None:
                    self.cards.update_idletasks()
                    if last.frame.winfo_y() + last.frame.winfo_height() >= h + canvas.canvasy(0):
                        break
                self._create_cards(NEXT_CHUNK)
                if not self._todo:
                    break
        except tk.TclError:
            pass
        if not self._todo and self._finish_pending:
            self._finish_render()

    def _on_first_map(self, event) -> None:
        if event.widget is self.root and not self._first_map_done:
            self._first_map_done = True
            _mark("first_map")
            self.root.after_idle(self._sync_scrollbars)     # тепер висоти відомі — точне виправлення смуг

    def _late_init(self, sync_tray: bool = False) -> None:
        """Усе, що не потрібне для першого малювання: гаряча клавіша, трей (у фоновому потоці), іконка."""
        if self._use_hotkey:
            self.apply_hotkey(announce=False)
        self._sync_autostart()
        try:
            self.local_keys.start()
        except Exception as ex:             # без цього Alt+Space просто лишиться за Tk (як раніше)
            self.log(f"local keys failed: {ex!r}")
        if self._use_tray:
            if sync_tray:
                self.tray = start_tray(self.events, APP_NAME)
            else:
                import threading

                def make_tray() -> None:
                    self.tray = start_tray(self.events, APP_NAME)
                    if self.quitting and self.tray:          # вийшли, поки іконка ще створювалась
                        self.tray.stop()
                    _append_log(self.log_dir, "app.log", f"{time.strftime('%H:%M:%S')} tray started: {bool(self.tray)}")

                threading.Thread(target=make_tray, daemon=True).start()
        if os.name != "nt":
            self.apply_icon_to(self.root)
        if not self._hidden:
            self._announce_hotkey()
        self.log(f"late_init hotkey_ok={self.hotkey_ok} tray_requested={self._use_tray} relaunch_ok={self.relaunch_ok} "
                 f"autohide={self.settings['autohide']} can_hide={self._can_hide()}")
        _mark("late_init_done")

    # -- допоміжне ---------------------------------------------------------
    def scaling(self) -> float:
        try:
            return float(self.root._get_window_scaling())
        except Exception:
            return 1.0

    def col(self, c) -> str:
        """Колір для ПРОСТИХ tk-віджетів: ctk-кортеж (світла, темна) → рядок для поточної теми."""
        if isinstance(c, str):
            return c
        return c[1] if self._dark else c[0]

    def _make_pfonts(self) -> None:
        """Шрифти для простих tk-міток (розмір у фізичних пікселях з урахуванням масштабу екрана)."""
        s = self._pf_scale = self.scaling()
        spec = dict(body=(13, "normal"), small=(11, "normal"), tiny=(10, "normal"), bold=(13, "bold"),
                    caps=(10, "bold"), icon=(15, "bold"), card=(15, "bold"), card_plain=(15, "normal"), meta=(12, "normal"), phrase=(14, "normal"),
                    title=(17, "bold"), menu=(14, "normal"), pick=(self._pick_font_size(), "bold"),
                    shape=(25, "normal"), shape_big=(30, "normal"), card_shape=(21, "normal"), badge=(11, "bold"))
        old = getattr(self, "pf", None)
        if old is not None:             # зміна масштабу: розмір шрифтів міняється НА МІСЦІ — усі віджети оновлюються самі
            for name, (size, _) in spec.items():
                getattr(old, name).configure(size=-max(1, round(size * s)))
            return
        self.pf = SimpleNamespace(**{n: tkfont.Font(root=self.root, family=FONT, size=-max(1, round(sz * s)),
                                                    weight=w) for n, (sz, w) in spec.items()})

    def set_color_level(self, level: int) -> None:
        """⚙ → «Насиченість кольорів»: наскільки сильно картки, папки й фрази залиті своїм кольором."""
        set_color_level(level)
        self._save_colors()
        self._recolor()
        self.set_status(f"Насиченість кольорів: {COLOR_LEVEL_NAMES[_COLOR_LEVEL[0]].lower()}", 3000)

    def set_saturation_pct(self, v: int) -> None:
        """⚙ → «Насиченість кольорів» → 0…100 %: одна насиченість для записів, папок, фраз, форматування."""
        set_saturation_all(v / 100)
        self._save_colors()
        self._recolor()
        self.set_status(f"Насиченість кольорів: {v} %", 3000)

    def set_border_level(self, level: int) -> None:
        """⚙ → «Рамки»: товщина й соковитість рамок карток і папок."""
        set_border_level(level)
        self._save_colors()
        self._recolor()
        self.set_status(f"Рамки: {BORDER_LEVEL_NAMES[_BORDER_LEVEL[0]].lower()}", 3000)

    def set_saturation(self, cards: float | None = None, folders: float | None = None) -> None:
        """Точна насиченість (0…1) записів і/або папок (⚙ → «Кольори й рамки…»)."""
        set_saturation(cards, folders)
        self._save_colors()
        self._recolor()

    def set_border(self, width: int | None = None, glow: float | None = None) -> None:
        """Точні рамки: товщина 1…6 px і яскравість 0…1 (⚙ → «Кольори й рамки…»)."""
        set_border(width, glow)
        self._save_colors()
        self._recolor()

    def _save_colors(self) -> None:
        self.settings["sat_cards"] = round(_SAT[0] * 100)
        self.settings["sat_folders"] = round(_SAT[1] * 100)
        for n, k in enumerate(SAT_KEYS[2:], 2):
            self.settings["sat_" + k] = -1 if _SAT[n] is None else round(_SAT[n] * 100)
        self.settings["border_w"] = int(_BORDER[0])
        self.settings["border_glow"] = round(_BORDER[1] * 100)

    def on_colors_dialog(self) -> None:
        ColorsDialog(self).run()

    def _recolor(self) -> None:
        for obj in self._row_objs.values():
            obj.sig = None                                  # рядки папок перерахують кольори
        self.render()
        self.flush_render()
        self._render_phrases()
        self._render_formats()
        self._paint_clip_box()

    def on_folder_shapes(self) -> None:
        FolderShapesDialog(self).run()
        for obj in self._row_objs.values():
            obj.sig = None
        self.render()

    def on_category_shape(self, cat_id: str) -> None:
        cat = self.preset.category(cat_id)
        if not cat:
            return
        shape = ShapeDialog(self, f"Фігура папки «{clip(cat['name'], 20)}»", cat.get("shape")).run()
        if shape and self.preset.set_category_shape(cat_id, shape):
            self.render()
            self.set_status(f"✓ Фігура папки: {shape}", 3000)

    def _pick_font_size(self) -> float:
        try:
            return max(10.0, min(30.0, float(self.settings["pick_font"])))
        except (TypeError, ValueError, KeyError):
            return 16.5

    def set_pick_font(self, size: float) -> None:
        """Розмір назв папок на сторінці вибору папки (⚙ → «Розмір назв папок»)."""
        size = max(10.0, min(30.0, float(size)))
        self.settings["pick_font"] = size
        self.v_pick_font.set(f"{size:g}")
        self.pf.pick.configure(size=-max(1, round(size * self.scaling())))
        for obj in self._row_objs.values():
            if getattr(obj, "tile", False):
                obj._size = None                     # назва переноситься/обрізається під новий розмір
        self._cat_sig = None
        self._arrange_cats()
        self.set_status(f"Розмір назв папок: {size:g}", 3000)

    def _label(self, parent, text: str, bg, fg, font, **kw) -> tk.Label:
        """Проста tk-мітка (≈0,4 мс замість ≈1,9 мс у ctk) з реєстрацією для перефарбування при зміні теми."""
        lbl = tk.Label(parent, text=text, bg=self.col(bg), fg=self.col(fg), font=font, **kw)
        self._themed.append((lbl, bg, fg))
        return lbl

    def _set_dark(self, dark: bool) -> None:
        """Змінилась тема: ctk перемальовує свої віджети сам, прості tk-віджети перефарбовуємо тут."""
        if dark == self._dark:
            return
        self._dark = dark
        self.root.after_idle(self._sync_banner)
        alive = []
        for item in self._themed:
            w, bg, fg = item
            try:
                if not w.winfo_exists():               # віджет уже знищено (видалена фраза тощо) — прибираємо зі списку
                    continue
                if fg is None:                          # звичайний tk.Frame (без кольору тексту)
                    w.configure(bg=self.col(bg))
                else:
                    w.configure(bg=self.col(bg), fg=self.col(fg))
                alive.append(item)
            except tk.TclError:
                continue
        self._themed = alive
        for obj in (*self._card_objs.values(), *self._pool.values()):
            obj.colorize(frame=False)
        if self._clens is not None:
            try:
                self._clens.colorize(frame=False)
            except tk.TclError:
                pass
        for obj in (*self._row_objs.values(), *self._fmt_rows.values()):
            obj.colorize()
        if self._cat_hint is not None:
            self._cat_hint.configure(bg=self.col(PANEL), fg=self.col(MUTED))
        for ph in self._cell_ph.values():
            ph.configure(bg=self.col(PANEL), highlightbackground=self.col(CELL_LINE))
        self._paint_clip_box()
        self._paint_phrase_badges()

    def apply_icon_to(self, win) -> None:
        """Іконка вікна: .ico (кешований) на Windows, PNG-iconphoto на Linux/macOS — усе в try, це лише оздоба."""
        try:
            if not win.winfo_exists():
                return
            if os.name == "nt":
                path = icon_ico_path()
                if path:
                    win.iconbitmap(path)    # CTk.iconbitmap ще й забороняє ctk підмінити іконку своєю
            else:
                if self._icon is None:
                    data = icon_png_base64(64)
                    if data is None:
                        return
                    self._icon = tk.PhotoImage(data=data)
                win.iconphoto(True, self._icon)
        except Exception:
            pass

    @staticmethod
    def _bind_all(parts, seq: str, fn) -> None:
        for w in parts:
            w.bind(seq, fn, add="+")

    def _hoverable(self, box, parts, on_enter, on_leave) -> None:
        """Ховер для контейнера з дітьми: Leave з дитини не знімає ховер, поки курсор усередині контейнера."""
        def check() -> None:
            try:
                x, y = box.winfo_pointerxy()
                inside = (box.winfo_rootx() <= x < box.winfo_rootx() + box.winfo_width()
                          and box.winfo_rooty() <= y < box.winfo_rooty() + box.winfo_height())
                if not inside:
                    on_leave()
            except tk.TclError:
                pass

        self._bind_all(parts, "<Enter>", lambda e: on_enter())
        self._bind_all(parts, "<Leave>", lambda e: self.root.after(15, check))

    def _icon_button(self, parent, text: str, command, hover_text=TEXT, hover_bg=BTN2, bg_fn=None, fg_fn=None) -> tk.Label:
        """Маленька кнопка-піктограма («⋯», «✕»): проста tk-мітка (створення ≈ 0,1 мс замість ≈ 2 мс у ctk).
        bg_fn повертає колір фону контейнера, який відновлюється, коли курсор іде."""
        lbl = tk.Label(parent, text=text, font=self.pf.icon, padx=7, pady=2, cursor="hand2",
                       fg=self.col(MUTED), bg=bg_fn() if bg_fn else self.col(PANEL))

        def enter(e=None):
            if bg_fn is not None:                     # на кольоровій картці/рядку — лише колір значка, без сірого квадрата
                lbl.configure(fg=self.col(hover_text if hover_text != TEXT else ACCENT))
            else:
                lbl.configure(bg=self.col(hover_bg), fg=self.col(hover_text))

        def leave(e=None):
            lbl.configure(bg=bg_fn() if bg_fn else self.col(PANEL), fg=fg_fn() if fg_fn else self.col(MUTED))

        lbl.bind("<Enter>", enter, add="+")
        lbl.bind("<Leave>", leave, add="+")
        lbl.bind("<Button-1>", lambda e: command(e), add="+")
        return lbl

    def _new_menu(self, parent=None) -> MenuModel:
        """Порожнє меню (модель). Малює його PopupMenu — велике, у стилі застосунку (див. _popup)."""
        return MenuModel()

    def _is_history(self) -> bool:
        return self.view == HISTORY

    # -- побудова вікна -----------------------------------------------------
    def _panel(self, parent, **kw) -> ctk.CTkFrame:
        return ctk.CTkFrame(parent, corner_radius=16, fg_color=PANEL, border_width=1,
                            border_color=PANEL_BORDER, **kw)

    def _build_ui(self) -> None:
        root = self.root
        root.grid_columnconfigure(0, weight=1)
        root.grid_rowconfigure(1, weight=1)

        # верхня панель: пошук · додати · налаштування
        top = ctk.CTkFrame(root, fg_color="transparent")
        top.grid(row=0, column=0, sticky="ew", padx=14, pady=(14, 8))
        top.grid_columnconfigure(1, weight=1)
        # банер відкритої папки (замість пошуку): назва, кількість записів, фон — колір папки
        self.banner = ctk.CTkFrame(top, height=42, corner_radius=14, fg_color=ROW_SEL, border_width=1,
                                   border_color=PANEL_BORDER)
        self.banner.grid(row=0, column=1, sticky="ew")
        self.banner.grid_propagate(False)
        self.banner.grid_rowconfigure(0, weight=1)
        self.banner.grid_columnconfigure(1, weight=1)
        self.banner_bar = tk.Frame(self.banner, width=6, height=8)
        self.banner_bar.grid(row=0, column=0, sticky="ns", padx=(10, 0), pady=8)
        # назва папки + кількість — точно посередині банера (place поверх сітки)
        self.banner_mid = tk.Frame(self.banner, bd=0, highlightthickness=0)
        self.banner_mid.place(relx=0.5, rely=0.5, anchor="center")
        self.title_lbl = tk.Label(self.banner_mid, text="", font=self.pf.title)
        self.title_lbl.pack(side="left")
        self.count_lbl = tk.Label(self.banner_mid, text="", font=self.pf.body)
        self.count_lbl.pack(side="left", padx=(10, 0), pady=(3, 0))
        self.keys_lbl = tk.Label(self.banner, text="Alt+W/A/S/D — навігація · Space — відкрити / копіювати · "
                                                   "Alt+Space — копіювати й сховати", font=self.pf.small, anchor="e")
        self.keys_lbl.grid(row=0, column=2, sticky="e", padx=(10, 14))
        self.banner.bind("<Configure>", lambda e: self._fit_banner(), add="+")
        self.add_btn = ctk.CTkButton(top, text="＋  Додати", height=42, width=120, corner_radius=14,
                                     fg_color=ACCENT, hover_color=ACCENT_HOVER, font=self.f.bold,
                                     command=self.on_add_button)
        self.add_btn.grid(row=0, column=2, padx=(10, 0))
        self.gear = ctk.CTkButton(top, text="⚙", height=42, width=42, corner_radius=14, fg_color=BTN2,
                                  hover_color=BTN2_HOVER, text_color=TEXT, font=self.f.icon,
                                  command=self._popup_settings)
        self.gear.grid(row=0, column=3, padx=(8, 0))

        # три колонки
        cols = ctk.CTkFrame(root, fg_color="transparent")
        cols.grid(row=1, column=0, sticky="nsew", padx=14)
        self.cols = cols
        cols.grid_rowconfigure(0, weight=1)
        cols.grid_columnconfigure(0, weight=0)
        cols.grid_columnconfigure(1, weight=0)
        cols.grid_columnconfigure(2, weight=1)
        cols.grid_columnconfigure(3, weight=0)
        self._build_left(cols)
        self._build_splitter(cols)
        self._build_middle(cols)
        self._build_right(cols)

        # статус
        self.status = self._label(root, "", BG, MUTED, self.pf.small, anchor="w")
        self.status.grid(row=2, column=0, sticky="ew", padx=20, pady=(6, 8))

        # клавіатура
        root.bind("<Down>", lambda e: None if self._in_format_input(e) else self._arrow_v(1))
        root.bind("<Up>", lambda e: None if self._in_format_input(e) else self._arrow_v(-1))
        root.bind("<Right>", lambda e: self._arrow_h(e, 1))
        root.bind("<Left>", lambda e: self._arrow_h(e, -1))
        root.bind("<Return>", self._on_return)
        root.bind("<Alt-Return>", lambda e: (self.submit_with_phrases(), "break")[1])
        root.bind("<Alt-KP_Enter>", lambda e: (self.submit_with_phrases(), "break")[1])
        # навігація: Alt+W/S — вище/нижче, Alt+A/D — ліворуч/праворуч (між папками й записами), Space — відкрити папку
        # або скопіювати запис, Alt+Space — скопіювати й сховати вікно. Працює і з українською/російською розкладкою.
        root.bind("<Alt-KeyPress>", self._on_alt_key)
        root.bind("<KeyPress-space>", self._on_space)
        root.bind_all("<ButtonPress-1>", self._nav_focus, add="+")
        root.bind_all("<ButtonPress-1>", self._auto_close_format, add="+")
        # Ctrl+V / C / X / A / Z / Y у полях введення — за КОДОМ клавіші: з українською (будь-якою нелатинською)
        # розкладкою Tk отримує «Cyrillic_em» замість «v» і стандартна вставка не спрацьовувала
        root.bind_all("<Control-KeyPress>", self._on_ctrl_edit_key, add="+")
        root.bind("<Escape>", self._on_escape)
        root.bind("<Delete>", self._on_delete_key)
        root.bind("<Control-n>", lambda e: self.on_add())

        self.v_paused = tk.BooleanVar(value=self.settings["paused"])
        self.v_topmost = tk.BooleanVar(value=self.settings["topmost"])
        self.v_autohide = tk.BooleanVar(value=self.settings["autohide"])
        self.v_fullscreen = tk.BooleanVar(value=self.settings["fullscreen"])
        self.v_clear_exit = tk.BooleanVar(value=self.settings["clear_on_exit"])
        self.v_folder_first = tk.BooleanVar(value=self.settings["folder_first"])
        self.v_split_numbers = tk.BooleanVar(value=self.settings["split_numbers"])
        self.v_auto_close = tk.BooleanVar(value=self.settings["auto_close_format"])
        self.v_right_copy = tk.BooleanVar(value=self.settings["right_click_copy"])
        self.v_pick_font = tk.StringVar(value=f"{self._pick_font_size():g}")
        self.v_hotkey = tk.StringVar(value=self.settings["hotkey"])
        self.v_autostart = tk.BooleanVar(value=self.settings["autostart"])
        self.v_clip_box = tk.BooleanVar(value=self.settings["clip_box_on"])
        self.v_overlay = tk.BooleanVar(value=self.settings["overlay_on"])
        self.v_theme = tk.StringVar(value=self.settings["theme"])

    def _build_left(self, cols) -> None:
        left = self._panel(cols, width=self._left_w)
        left.grid(row=0, column=0, sticky="nsew")
        left.pack_propagate(False)          # ширина колонки фіксована, довгі назви не розпирають її
        self.left = left
        # картка поточного пресета
        # картка пресета більше не показується тут (пресет — у ⚙, окремим кольоровим пунктом); мітки лишаються
        # як джерело назви / файлу для інших місць
        self.preset_chip = ctk.CTkFrame(left, corner_radius=12, fg_color=ACCENT_SOFT, cursor="hand2")
        pf = self.pf
        chip_text = tk.Frame(self.preset_chip, bg=self.col(ACCENT_SOFT))
        self._themed.append((chip_text, ACCENT_SOFT, None))
        chip_text.pack(side="left", fill="x", expand=True, padx=(12, 0), pady=7)
        self.preset_cap = self._label(chip_text, "ПРЕСЕТ", ACCENT_SOFT, ACCENT, pf.caps, anchor="w")
        self.preset_cap.pack(fill="x", ipady=5)
        self.preset_name = self._label(chip_text, "", ACCENT_SOFT, TEXT, pf.bold, anchor="w")
        self.preset_name.pack(fill="x", ipady=5)
        self.preset_file = self._label(chip_text, "", ACCENT_SOFT, MUTED, pf.tiny, anchor="w")
        self.preset_file.pack(fill="x", ipady=5)
        chev = self._label(self.preset_chip, "▾", ACCENT_SOFT, ACCENT, pf.icon, width=2)
        chev.pack(side="right", padx=(0, 8))
        parts = [self.preset_chip, chip_text, self.preset_cap, self.preset_name, self.preset_file, chev]
        self._bind_all(parts, "<Button-1>", lambda e: self._popup_preset_menu(e.x_root, e.y_root))
        for w in parts[1:]:
            w.configure(cursor="hand2")

        # заголовок «Категорії» + кнопка створення
        head = ctk.CTkFrame(left, fg_color="transparent")
        head.pack(fill="x", padx=14, pady=(12, 2))
        self._label(head, "КАТЕГОРІЇ", PANEL, MUTED, pf.caps, anchor="w").pack(side="left")
        self.new_cat_btn = ctk.CTkButton(head, text="＋ Нова", width=92, height=32, corner_radius=10,
                                         fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#ffffff",
                                         font=self.f.bold, command=self.on_new_category)
        self.new_cat_btn.pack(side="right")
        self.cat_view_btn = ctk.CTkButton(head, text="☰" if self.cat_tiles else "▦", width=38, height=32,
                                          corner_radius=10, fg_color=BTN2, hover_color=BTN2_HOVER, text_color=TEXT,
                                          font=self.f.icon,
                                          command=lambda: self.set_cat_view("list" if self.cat_tiles else "tiles"))
        self.cat_view_btn.pack(side="right", padx=(0, 6))
        # головний екран (вибір папки): очистити історію буфера, не заходячи в неї; згорнути праву колонку
        self.home_clear_btn = ctk.CTkButton(head, text="Очистити історію", width=150, height=32, corner_radius=10,
                                            fg_color="transparent", hover_color=DANGER_SOFT, text_color=DANGER,
                                            border_width=2, border_color=DANGER, font=self.f.bold,
                                            command=self.on_clear)
        self.v_hide_home = tk.BooleanVar(value=bool(self.settings["hide_right_home"]))
        self.hide_home_cb = self._hide_check(head, self.v_hide_home,
                                             lambda: self.set_home_hide_right(self.v_hide_home.get()))
        self._home_head = head
        self._build_clip_box(left)

        self.history_slot = ctk.CTkFrame(left, fg_color="transparent")
        self.history_slot.pack(fill="x", padx=2)
        ctk.CTkFrame(left, height=1, fg_color=PANEL_BORDER).pack(fill="x", padx=14, pady=(4, 4))
        self.cat_list = ScrollFrame(left, fg_color="transparent", corner_radius=0,
                                               scrollbar_button_color=SCROLL, scrollbar_button_hover_color=SCROLL_HOVER)
        self.cat_list.pack(fill="both", expand=True, padx=(2, 2), pady=(0, 8))
        self._speed_up_scroll(self.cat_list, CAT_SCROLL_FACTOR)
        left.bind("<Configure>", self._on_left_resize, add="+")
        # висота списку папок змінюється й без зміни вікна (відступ «Історії» над блоком плиток) — смугу
        # прокрутки й місце «Історії» звіряємо тоді заново (інакше лишалась непотрібна смуга й зсунута «Історія»)
        self.cat_list._parent_canvas.bind("<Configure>", self._on_cat_canvas_resize, add="+")

    # -- «Буфер обміну»: 3 останні значення на головному екрані ------------------------------------------
    CLIP_ROWS = 3

    def note_recent(self, text: str) -> None:
        """Останні значення буфера — і скопійовані в інших програмах, і вставлені звідси (історія містить лише перші).
        Живуть до виходу з програми; перше — те, що в буфері зараз."""
        if not text or not text.strip():
            return
        old = next((r for r in self.recent if r["text"] == text), None)
        if old is not None and self.recent[0] is old:
            return
        self.recent = [old or {"id": uuid.uuid4().hex, "text": text}] + [r for r in self.recent if r is not old]
        del self.recent[self.CLIP_ROWS:]
        if self._recent_job is None:           # не одразу: копіювання зазвичай тут же ховає вікно
            self._recent_job = self.root.after(60, self._refresh_recent)

    def _refresh_recent(self) -> None:
        self._recent_job = None
        self._render_clip_box()
        if self.overlay is not None and self.overlay.visible:
            self.overlay.refresh()

    def forget_recent(self, text: str | None = None) -> None:
        """Очищено історію (або видалено один запис) — і з віконець ці значення зникають."""
        self.recent = [] if text is None else [r for r in self.recent if r["text"] != text]
        self._clip_order = [k for k in self._clip_order if self._recent_find(k)]
        self._refresh_recent()

    def _recent_find(self, rid: str) -> dict | None:
        return next((r for r in self.recent if r["id"] == rid), None)

    def _build_clip_box(self, left) -> None:
        """Низька смуга: 3 останні значення буфера поруч, кожне наступне — праворуч (висота завжди та сама, тож плитки
        папок під нею не зменшуються). ЛКМ — вибрати (номери 1, 2, 3 — порядок
        склеювання), тоді активні Copy / Append; ПКМ — одразу скопіювати саме це значення (і згорнути)."""
        self._clip_order: list[str] = []
        self._clip_rows: list[dict] = []
        self._clip_sig = None
        box = self.clip_box = tk.Frame(left, bd=0, highlightthickness=2)
        box.pack(anchor="w", padx=14, pady=(6, 4))
        head = self._clip_head = tk.Frame(box, bd=0)
        self.clip_cap = tk.Label(head, text="БУФЕР ОБМІНУ\nостанні 3", font=self.pf.caps, anchor="w", justify="left")
        self.clip_cap.pack(side="left")
        self.clip_list = tk.Frame(box, bd=0)
        pair = self.clip_pair = tk.Frame(box, bd=0)
        self.clip_more = tk.Label(pair, text="⋯", font=self.pf.icon, cursor="hand2")
        self.clip_more.grid(row=0, column=2, padx=(8, 2))
        self.clip_more.bind("<Button-1>", lambda e: self._popup(self._clip_menu(), e.x_root, e.y_root))
        self.clip_copy = ctk.CTkButton(pair, text="Copy", width=76, height=34, corner_radius=11, fg_color=BTN2,
                                       hover_color=BTN2_HOVER, text_color=FAINT, font=self.f.bold, state="disabled",
                                       command=self.submit_clip)
        self.clip_copy.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        self.clip_copy.bind("<Button-3>", lambda e: self.submit_clip(hide=True))
        self.clip_append = ctk.CTkButton(pair, text="Append", width=84, height=34, corner_radius=11, fg_color=BTN2,
                                         hover_color=BTN2_HOVER, text_color=FAINT, border_width=2, border_color=BTN2,
                                         font=self.f.bold, state="disabled", command=self.arm_clip_append)
        self.clip_append.grid(row=0, column=1, sticky="ew", padx=(5, 0))
        head.grid(row=0, column=0, sticky="w", padx=(10, 6), pady=6)
        pair.grid(row=0, column=2, sticky="e", padx=(6, 8), pady=6)
        self._paint_clip_box()
        if not self.settings["clip_box_on"]:
            box.pack_forget()

    def _clip_bg(self) -> tuple:
        color = self.settings["clip_box_tint"]
        sat = self.settings["clip_box_sat"]
        if color in ("", "#ffffff"):           # типово — білий фон (у темній темі — колір карток) і синя рамка
            return CARD, CARD_HOVER, ACCENT
        return card_colors(color, sat=sat if sat >= 0 else None, which=1)

    def _paint_clip_box(self) -> None:
        bg, hover, border = self._clip_bg()
        c = self.col(bg)
        try:
            self.clip_box.configure(bg=c, highlightbackground=self.col(border), highlightcolor=self.col(border))
            for w in (self._clip_head, self.clip_list, self.clip_pair):
                w.configure(bg=c)
            self.clip_cap.configure(bg=c, fg=self.col(ink(bg, "muted")))
            self.clip_more.configure(bg=c, fg=self.col(ink(bg, "muted")))
            for btn in (self.clip_copy, self.clip_append):
                btn.configure(bg_color=bg)
        except tk.TclError:
            pass
        self._clip_sig = None
        self._render_clip_box()

    def _clip_width(self) -> int:
        """Найбільша ширина смуги — ширина лівої колонки (на головному екрані — весь екран папок)."""
        w = self._pick_w if self._picking() else self._left_w
        return int(max(250, w - 44))

    def _fit_text(self, text: str, font, px: int) -> str:
        """Один рядок, що вміщується в px пікселів (з «…» у кінці)."""
        text = " ".join(text[:600].split())
        if font.measure(text) <= px:
            return text
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if font.measure(text[:mid] + "…") <= px:
                lo = mid
            else:
                hi = mid - 1
        return text[:lo].rstrip() + "…"

    def _render_clip_box(self) -> None:
        if not self.settings["clip_box_on"]:
            return
        if self.folder_first and self.page != "folders":
            return                             # колонку сховано (відкрита папка): перебудується при поверненні, якщо треба
        items = self.recent[:self.CLIP_ROWS]
        w = self._clip_width()
        sig = (tuple((i["id"], i["text"]) for i in items), w, tuple(self._clip_order))
        if sig == self._clip_sig:
            return
        self._clip_sig = sig
        ids = [i["id"] for i in items]
        self._clip_order = [k for k in self._clip_order if k in ids]
        bg = self._clip_bg()[0]
        c = self.col(bg)
        for row in self._clip_rows:
            row["frame"].destroy()
        self._clip_rows = []
        s = self.scaling()
        narrow = w < 620                       # вузька ліва колонка: значення — другим рядком, теж поруч
        self.clip_list.grid(row=1 if narrow else 0, column=0 if narrow else 1, columnspan=3 if narrow else 1,
                            sticky="w", padx=8, pady=(0, 6) if narrow else 6)
        room = w * s - (24 * s if narrow else
                        self._clip_head.winfo_reqwidth() + self.clip_pair.winfo_reqwidth() + 60 * s)
        cell = int(min(420 * s, room / self.CLIP_ROWS) - 52 * s)      # місце під текст одного значення
        nums = {k: n + 1 for n, k in enumerate(self._clip_order)}
        for it in items:
            fr = tk.Frame(self.clip_list, bg=c, cursor="hand2")
            fr.pack(side="left", padx=(0, 8))
            n = nums.get(it["id"])
            badge = tk.Label(fr, text=str(n) if n else "", width=2, font=self.pf.bold, bd=0, highlightthickness=2,
                             bg=self.col(ACCENT if n else CARD), fg="#ffffff",
                             highlightbackground=self.col(ACCENT if n else MUTED),
                             highlightcolor=self.col(ACCENT if n else MUTED), cursor="hand2")
            badge.pack(side="left", padx=(2, 8), pady=3)
            lbl = tk.Label(fr, text=self._fit_text(it["text"], self.pf.bold, max(20, cell)), font=self.pf.bold,
                           anchor="w", bg=c, fg=self.col(ink(bg)), cursor="hand2")
            lbl.pack(side="left")
            for wdg in (fr, badge, lbl):
                wdg.bind("<Button-1>", lambda e, iid=it["id"]: self.clip_toggle(iid))
                wdg.bind("<Button-3>", lambda e, iid=it["id"]: self.clip_right_click(e, iid))
            self._clip_rows.append({"id": it["id"], "frame": fr, "badge": badge, "label": lbl})
        if not items:
            fr = tk.Frame(self.clip_list, bg=c)
            fr.pack(side="left")
            # невидимий «квадратик»: порожня смуга — тієї ж висоти, що й зі значеннями (плитки під нею не рухаються)
            tk.Label(fr, text="", font=self.pf.bold, bd=0, highlightthickness=2, bg=c, highlightbackground=c,
                     highlightcolor=c).pack(side="left", pady=3)
            tk.Label(fr, text=self._fit_text("Тут з'являться 3 останні скопійовані значення", self.pf.bold,
                                             int(max(60, room))), font=self.pf.bold, bg=c,
                     fg=self.col(ink(bg, "muted")), anchor="w").pack(side="left", padx=4)
            self._clip_rows.append({"id": None, "frame": fr})
        self._sync_clip_buttons()

    def clip_toggle(self, iid: str) -> None:
        if iid in self._clip_order:
            self._clip_order.remove(iid)
        else:
            self._clip_order.append(iid)
        self._clip_sig = None
        self._render_clip_box()

    def _clip_text(self) -> str:
        """Вибрані значення в порядку кліків → текст (кілька — через кому, як «Об'єднати» в історії)."""
        texts = [(self._recent_find(k) or {}).get("text") for k in self._clip_order]
        texts = [t for t in texts if t]
        return join_values(texts) if len(texts) > 1 else (texts[0] if texts else "")

    def _sync_clip_buttons(self) -> None:
        ready = bool(self._clip_text())
        sig = (ready, self.append_armed and self.armed_src == "clip")
        if sig == getattr(self, "_clip_btn_sig", None):
            return                                 # без зайвих перемальовувань кнопок на кожен render
        self._clip_btn_sig = sig
        st = "normal" if ready else "disabled"
        self.clip_copy.configure(state=st, fg_color=ACCENT if ready else BTN2,
                                 hover_color=ACCENT_HOVER if ready else BTN2_HOVER,
                                 text_color="#ffffff" if ready else FAINT)
        armed = self.append_armed and self.armed_src == "clip"
        if armed and not ready:
            self._set_armed(False)
            armed = False
        if armed:
            self.clip_append.configure(state=st, fg_color=ARMED, hover_color=ARMED, border_color=ARMED,
                                       text_color=("#ffffff", "#1b1b1b"))
        else:
            self.clip_append.configure(state=st, fg_color=BTN2, hover_color=BTN2_HOVER, border_color=BTN2,
                                       text_color=TEXT if ready else FAINT)

    def _clear_clip_sel(self) -> None:
        if self._clip_order:
            self._clip_order = []
            self._clip_sig = None
            self._render_clip_box()

    def submit_clip(self, hide: bool | None = None) -> None:
        out = self._clip_text()
        if not out:
            self.set_status("Клікніть значення в «Буфер обміну», які скопіювати")
            return
        self.copy_to_clipboard(out)
        self.append_armed = False
        self._finish_pick("✓ Скопійовано: " + clip(out.replace("\n", " "), 60), lambda: self._after_format_pick("clip"),
                          hide=hide)

    def arm_clip_append(self) -> None:
        if self.append_armed and self.armed_src == "clip":
            self._set_armed(False)
            self._sync_clip_buttons()
            self.set_status("Режим Append скасовано")
            return
        out = self._clip_text()
        if not out:
            return
        self._set_armed(True, "clip")
        self._refresh_banner(out)
        self._sync_clip_buttons()
        self.set_status("Append: відкрийте папку й клікніть запис — значення буде дописане в його кінець "
                        "(Esc — скасувати)", 9000)

    def clip_right_click(self, e, iid: str) -> None:
        """ПКМ по значенню: скопіювати саме його (і згорнути, як ПКМ по запису)."""
        it = self._recent_find(iid)
        if not it:
            return
        self.copy_to_clipboard(it["text"])
        self._finish_pick("✓ Скопійовано: " + clip(" ".join(it["text"].split()), 60),
                          hide=True if self.settings["right_click_copy"] else None)

    def _clip_menu(self) -> MenuModel:
        m = self._new_menu()
        m.add_command("Колір віконця…", self.on_clip_color, icon="●")
        sat = self.settings["clip_box_sat"]
        m.add_command("Насиченість…" + (f"  ({sat} %)" if sat >= 0 else ""), self.on_clip_sat, icon="◐")
        m.add_separator()
        m.add_command("Сховати віконце (повернути — ⚙)", lambda: self.set_clip_box(False), icon="✕")
        return m

    def set_clip_box(self, on: bool) -> None:
        self.settings["clip_box_on"] = bool(on)
        if hasattr(self, "v_clip_box"):
            self.v_clip_box.set(bool(on))
        if on and not self.clip_box.winfo_manager():
            self.clip_box.pack(anchor="w", padx=14, pady=(6, 4), after=self._home_head)
            self._clip_sig = None
            self._render_clip_box()
        elif not on and self.clip_box.winfo_manager():
            self.clip_box.pack_forget()
            self._clear_clip_sel()

    def on_clip_color(self) -> None:
        res = ColorDialog(self, "Колір віконця «Буфер обміну»", self.settings["clip_box_tint"] or "#ffffff").run()
        if res and res[0] == "set":
            self.settings["clip_box_tint"] = res[1]
            self.settings.note_color(res[1])
            self._paint_clip_box()

    def on_clip_sat(self) -> None:
        cur = self.settings["clip_box_sat"]

        def apply(v):
            self.settings["clip_box_sat"] = -1 if v is None else int(v)
            self._paint_clip_box()
        SatDialog(self, "Насиченість віконця «Буфер обміну»", cur if cur >= 0 else None, sat_of(1), apply).run()

    @staticmethod
    def _speed_up_scroll(sf, factor: int) -> None:
        """Прискорює прокрутку колесом миші в CTkScrollableFrame у ``factor`` разів: ctk прокручує на N «одиниць»,
        а одиниця — це yscrollincrement полотна (Windows 1 px, macOS 8, Linux 30). Більша одиниця = швидше."""
        try:
            canvas = sf._parent_canvas
            base = int(float(canvas.cget("yscrollincrement")) or 1)
            canvas.configure(yscrollincrement=base * factor)
        except (tk.TclError, AttributeError, ValueError):
            pass

    def _build_splitter(self, cols) -> None:
        """Границя між папками й копіпастами: тягнеться мишею (подвійний клік — скинути)."""
        h = self.splitter = tk.Frame(cols, width=16, bg=self.col(BG), cursor="sb_h_double_arrow")
        self._themed.append((h, BG, None))
        h.grid(row=0, column=1, sticky="ns")
        grip = tk.Frame(h, width=4, bg=self.col(PANEL_BORDER), cursor="sb_h_double_arrow")
        self._themed.append((grip, PANEL_BORDER, None))
        grip.place(relx=0.5, rely=0.5, anchor="center", relheight=0.08)
        for w in (h, grip):
            w.bind("<ButtonPress-1>", self._splitter_press)
            w.bind("<B1-Motion>", self._splitter_motion)
            w.bind("<ButtonRelease-1>", self._splitter_release)
            w.bind("<Double-Button-1>", self._splitter_reset)
        for w in (h, grip):
            w.bind("<Enter>", lambda e: grip.configure(bg=self.col(ACCENT)))
            w.bind("<Leave>", lambda e: self.root.after(20, self._grip_leave, h, grip))

    def _grip_leave(self, h, grip) -> None:
        try:
            x, y = h.winfo_pointerxy()
            if not (h.winfo_rootx() <= x < h.winfo_rootx() + h.winfo_width()
                    and h.winfo_rooty() <= y < h.winfo_rooty() + h.winfo_height()):
                grip.configure(bg=self.col(PANEL_BORDER))
        except tk.TclError:
            pass

    def _hide_check(self, parent, var, command) -> ctk.CTkCheckBox:
        return ctk.CTkCheckBox(parent, text="Сховати форматування й фрази", variable=var, command=command,
                               font=self.f.body, text_color=MUTED, checkbox_width=20, checkbox_height=20,
                               corner_radius=6, border_width=2, fg_color=ACCENT, hover_color=ACCENT_HOVER)

    def _build_middle(self, cols) -> None:
        mid = self._panel(cols)
        mid.grid(row=0, column=2, sticky="nsew", padx=(0, 7))
        self.mid = mid
        head = ctk.CTkFrame(mid, fg_color="transparent")
        head.pack(fill="x", padx=18, pady=(14, 4))
        self.mid_head = head
        self.rec_view_btn = ctk.CTkButton(head, text="☰ Список" if self.rec_tiles else "▦ Плитки", width=112,
                                          height=32, corner_radius=10, fg_color=BTN2, hover_color=BTN2_HOVER,
                                          text_color=TEXT, font=self.f.bold,
                                          command=self.toggle_rec_view)
        self.rec_view_btn.pack(side="right")
        # згорнути вправо форматування й фрази в ЦІЙ папці (записи — на всю ширину, по центру)
        self.v_hide_folder = tk.BooleanVar(value=False)
        self.hide_folder_cb = self._hide_check(head, self.v_hide_folder,
                                               lambda: self.set_folder_hide_right(self.view, self.v_hide_folder.get()))
        self.hide_folder_cb.pack(side="right", padx=(0, 12))
        # кольори записів цієї папки: вимкнути (лише показ) / очистити (усім — білий)
        self.colors_clear_btn = ctk.CTkButton(head, text="Очистити кольори", width=140, height=32, corner_radius=10,
                                              fg_color=BTN2, hover_color=BTN2_HOVER, text_color=TEXT,
                                              font=self.f.body, command=self.on_clear_colors)
        self.colors_off_btn = ctk.CTkButton(head, text="Вимкнути кольори", width=150, height=32, corner_radius=10,
                                            fg_color=BTN2, hover_color=BTN2_HOVER, text_color=TEXT,
                                            font=self.f.body, command=self.toggle_folder_colors)
        self._folder_tools_on = False
        # режим «спочатку папка»: повернення до вибору папки (те саме — Esc)
        self.back_btn = ctk.CTkButton(head, text="←  Назад", width=112, height=36, corner_radius=10, fg_color=BTN2,
                                      hover_color=BTN2_HOVER, text_color=TEXT, font=self.f.bold,
                                      command=self.back_to_folders)
        self.clear_btn = ctk.CTkButton(head, text="Очистити історію", width=150, height=32, corner_radius=10,
                                       fg_color="transparent", hover_color=DANGER_SOFT, text_color=DANGER,
                                       border_width=2, border_color=DANGER, font=self.f.bold,
                                       command=self.on_clear)
        # «Об'єднати і копіювати (N)»: з'являється, коли в історії відмічено ≥ 1 запис (в шапці, ліворуч від
        # «Очистити історію»; у вузькій панелі — у рядку вибору під шапкою)
        self.merge_btn = ctk.CTkButton(head, text="Об'єднати і копіювати", width=300, height=48, corner_radius=12,
                                       fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#ffffff",
                                       font=self.f.big, command=lambda: self.merge_checked(self.merge_btn))
        self.sel_bar = ctk.CTkFrame(mid, fg_color="transparent")
        self.sel_all_btn = ctk.CTkButton(self.sel_bar, text="Вибрати все", width=118, height=30, corner_radius=9,
                                         fg_color=BTN2, hover_color=BTN2_HOVER, text_color=TEXT, font=self.f.body,
                                         command=self.toggle_check_all)
        self.sel_all_btn.pack(side="left")
        self.sel_count = self._label(self.sel_bar, "", PANEL, MUTED, self.pf.body, anchor="w")
        self.sel_count.pack(side="left", padx=(10, 0))
        self.merge_btn2 = ctk.CTkButton(self.sel_bar, text="Об'єднати і копіювати", width=280, height=46,
                                        corner_radius=12, fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                        text_color="#ffffff", font=self.f.big,
                                        command=lambda: self.merge_checked(self.merge_btn2))
        # режим Append: помітний банер над списком записів
        self.armed_banner = ctk.CTkFrame(mid, corner_radius=10, fg_color=ARMED_SOFT, border_width=1,
                                         border_color=ARMED)
        self.armed_label = self._label(self.armed_banner, "", ARMED_SOFT, TEXT, self.pf.body, anchor="w",
                                       justify="left")
        self.armed_label.pack(fill="x", padx=14, pady=8)
        self.cards = ScrollFrame(mid, fg_color="transparent", corner_radius=0,
                                            scrollbar_button_color=SCROLL, scrollbar_button_hover_color=SCROLL_HOVER)
        self.cards.pack(fill="both", expand=True, padx=(8, 4), pady=(0, 10))
        mid.bind("<Configure>", self._on_mid_resize, add="+")

    def _build_right(self, cols) -> None:
        right = self._panel(cols, width=self._right_w)
        right.grid(row=0, column=3, sticky="nsew")
        right.pack_propagate(False)
        self.right = right
        head = ctk.CTkFrame(right, fg_color="transparent")
        head.pack(fill="x", padx=14, pady=(16, 4))
        self._label(head, "ФОРМАТУВАННЯ", PANEL, MUTED, self.pf.caps, anchor="w").pack(side="left")

        self.formats_slot = ctk.CTkFrame(right, fg_color="transparent")
        self.formats_slot.pack(fill="x", padx=2)
        # швидкі фрази — посередині правої колонки (expand центрує блок у вільному місці під форматами)
        self._build_refund_box(right)
        # область введення вибраного формату (два CTkTextbox — найважчі віджети вікна) будується ЛІНИВО,
        # при першому виборі формату: див. _ensure_fmt і властивості fmt_box, fmt_input, …

    def _build_refund_box(self, right) -> None:
        """Постійний блок «Швидкі фрази» (видно в усіх папках): фрази з галочками, кнопки Copy / Append, «＋» додає власну
        фразу, «✕» біля фрази видаляє її. Фрази лежать у пресеті (preset.phrases)."""
        box = self.refund_box = ctk.CTkFrame(right, corner_radius=12, fg_color=CARD, border_width=1,
                                             border_color=CARD_BORDER)
        box.pack(side="top", fill="x", expand=True, padx=8, pady=8)
        self._phrases_collapsed = bool(self.settings["phrases_collapsed"])
        head = self.phrase_head = tk.Frame(box, bg=self.col(CARD), cursor="hand2")
        self._themed.append((head, CARD, None))
        head.pack(fill="x", padx=(12, 8), pady=(8, 2))
        # ▾ — згорнути / розгорнути блок; велика кольорова кнопка «ШВИДКІ ФРАЗИ» — відкрити папку «Швидкі фрази»
        # (усі записи, як звичайна папка; тут, праворуч, — лише позначені ★)
        self.phrase_chev = self._label(head, "▾", CARD, MUTED, self.pf.icon, cursor="hand2", width=2)
        self.phrase_chev.pack(side="left", padx=(0, 4))
        self.phrase_chev.bind("<Button-1>", lambda e: self.toggle_phrases())
        pc = self.preset.phrases_cat.get("color") or ACCENT
        self.phrase_open_btn = ctk.CTkButton(head, text="ШВИДКІ ФРАЗИ  ▸", height=40, corner_radius=11,
                                             fg_color=pc, hover_color=pc, text_color=ink(pc), font=self.f.bold,
                                             anchor="w", command=self.open_phrases_folder)
        self.phrase_open_btn.pack(side="left", fill="x", expand=True)
        self.phrase_open_btn.bind("<Button-3>", lambda e: self.show_category_menu(e.x_root, e.y_root, PHRASES_ID))
        self._phrase_btn_color = pc
        head.bind("<Button-1>", lambda e: self.toggle_phrases())
        self.phrase_add_btn = ctk.CTkButton(head, text="＋", width=34, height=28, corner_radius=9, fg_color=BTN2,
                                            hover_color=BTN2_HOVER, text_color=TEXT, font=self.f.icon,
                                            command=self.on_add_phrase)
        self.phrase_add_btn.pack(side="right", padx=(8, 0))
        self.phrase_list = tk.Frame(box, bg=self.col(CARD))
        self._themed.append((self.phrase_list, CARD, None))
        self.phrase_list.pack(fill="x", padx=2)              # не зафарбовує бічні рамки картки
        self._phrase_rows: dict[str, dict] = {}
        self._phrase_sig = None
        pair = self.phrase_pair = tk.Frame(box, bg=self.col(CARD))
        self._themed.append((pair, CARD, None))
        pair.pack(fill="x", padx=(16, 12), pady=(6, 12))
        pair.grid_columnconfigure((0, 1, 2), weight=1, uniform="refpair")
        self.refund_copy = ctk.CTkButton(pair, text="Copy", height=36, corner_radius=12, fg_color=BTN2,
                                         hover_color=BTN2_HOVER, text_color=FAINT, font=self.f.bold,
                                         state="disabled", command=self.submit_refund)
        self.refund_copy.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        self.refund_copy.bind("<Button-3>", lambda e: self.submit_refund(hide=True))   # ПКМ — у буфер і згорнути
        self.refund_append = ctk.CTkButton(pair, text="Append", height=36, corner_radius=12, fg_color=BTN2,
                                           hover_color=BTN2_HOVER, text_color=FAINT, border_width=2,
                                           border_color=BTN2, font=self.f.bold, state="disabled",
                                           command=self.arm_refund_append)
        self.refund_append.grid(row=0, column=1, sticky="ew", padx=(5, 0))
        # зняти всі номери одразу (самі фрази лишаються)
        self.refund_clear = ctk.CTkButton(pair, text="Очистити", width=60, height=36, corner_radius=12, fg_color=BTN2,
                                          hover_color=BTN2_HOVER, text_color=FAINT, font=self.f.bold,
                                          state="disabled", command=self._clear_refunds)
        self.refund_clear.grid(row=0, column=2, sticky="ew", padx=(10, 0))
        if self._phrases_collapsed:
            self._apply_phrases_collapse()

    @smooth
    def toggle_phrases(self) -> None:
        """Згорнути / розгорнути блок «Швидкі фрази» (стан запам'ятовується)."""
        if getattr(self, "_phr_auto", False):              # тимчасово згорнуті — клік розгортає їх
            self._phr_auto = False
            self._phr_no_auto = True                       # і більше не згортаємо самі, доки формат відкритий
            self._apply_phrases_collapse()
            return
        self._phrases_collapsed = not self._phrases_collapsed
        self.settings["phrases_collapsed"] = self._phrases_collapsed
        self._apply_phrases_collapse()

    def _apply_phrases_collapse(self) -> None:
        if self._phrases_collapsed or getattr(self, "_phr_auto", False):
            for w in (self.phrase_list, self.phrase_pair, self.phrase_add_btn):
                w.pack_forget()
            self.phrase_chev.configure(text="▸")
        else:
            self.phrase_list.pack(fill="x", padx=2, after=self.phrase_head)
            self.phrase_pair.pack(fill="x", padx=(16, 12), pady=(6, 12), after=self.phrase_list)
            self.phrase_add_btn.pack(side="right", padx=(8, 0))
            self.phrase_chev.configure(text="▾")
        self.root.after_idle(self._fit_format_box)

    def _render_phrases(self) -> None:
        """Малює рядки фраз за preset.phrases (лише коли список змінився); стан галочок збережених фраз лишається."""
        phrases = self.preset.phrases
        pc = self.preset.phrases_cat.get("color") or ACCENT
        if pc != getattr(self, "_phrase_btn_color", None):          # колір папки «Швидкі фрази» змінили
            self._phrase_btn_color = pc
            self.phrase_open_btn.configure(fg_color=pc, hover_color=pc, text_color=ink(pc))
        sig = tuple((p["id"], p["text"], p.get("color"), bool(p.get("user_link"))) for p in phrases) + (sat_of(2),)
        if sig == self._phrase_sig:
            return
        self._phrase_sig = sig
        style = {p["id"]: (p.get("color"), bool(p.get("user_link")), sat_of(2)) for p in phrases}
        for pid in [k for k in self._phrase_rows if style.get(k) != self._phrase_rows[k]["style"]]:
            gone = self._phrase_rows.pop(pid)          # видалена фраза або змінився колір / «@ користувач» — рядок наново
            if pid in style:
                self._phrase_checked_keep = getattr(self, "_phrase_checked_keep", {})
                self._phrase_checked_keep[pid] = gone["var"].get()
            dead = {gone["frame"], gone["label"], gone["more"], gone["user"], gone["badge"]}
            self._themed = [t for t in self._themed if t[0] not in dead]
            gone["frame"].destroy()
        wrap = int(max(120, self._right_w - 158) * self.scaling())
        for row in self._phrase_rows.values():
            row["frame"].pack_forget()
            row["label"].configure(wraplength=wrap)
        for p in phrases:
            row = self._phrase_rows.get(p["id"])
            if row is None:
                row = self._phrase_rows[p["id"]] = self._make_phrase_row(p, wrap)
                keep = getattr(self, "_phrase_checked_keep", {}).pop(p["id"], False)
                if keep:
                    row["var"].set(True)
            row["phrase"] = p
            row["label"].configure(text=p["text"])
            row["frame"].pack(fill="x", padx=10, pady=2)
        self._phr_order = [k for k in getattr(self, "_phr_order", []) if k in self._phrase_rows]
        self._sync_refund_buttons()
        if not phrases:
            self.set_status("Фраз немає — додайте свою кнопкою «＋»", 4000)
        self.root.after_idle(self._fit_format_box)

    def _make_phrase_row(self, p: dict, wrap: int) -> dict:
        # власний колір фрази — як у карток
        bgc = card_colors(p["color"], which=2)[0] if p.get("color") else CARD
        frame = tk.Frame(self.phrase_list, bg=self.col(bgc), cursor="fleur")
        self._themed.append((frame, bgc, None))
        var = tk.BooleanVar(value=False)
        # замість галочки — номер у порядку вибору (1, 2, 3…): у такому порядку фрази й склеюються
        badge = tk.Label(frame, text="", width=2, font=self.pf.bold, cursor="hand2", bd=0, highlightthickness=2,
                         bg=self.col(CARD), fg="#ffffff", highlightbackground=self.col(MUTED),
                         highlightcolor=self.col(MUTED))
        badge.pack(side="left", padx=(8, 8), pady=5, ipady=1)
        badge.bind("<Button-1>", lambda e, pid=p["id"]: self._phrase_click(pid))
        cb = _OrderToggle(var, lambda pid=p["id"]: self._refund_toggle(pid))
        # «⋯» — опції фрази (редагувати, колір, користувач з історії, видалити); те саме — права кнопка миші
        more = self._icon_button(frame, "⋯", lambda e, pid=p["id"]: self.show_phrase_menu(e.x_root, e.y_root, pid),
                                 bg_fn=lambda c=bgc: self.col(c))
        more.pack(side="right", padx=(2, 4))
        more.configure(fg=self.col(ink(bgc, "muted")))
        self._themed.append((more, bgc, ink(bgc, "muted")))      # фон значка перефарбовується зі зміною теми
        user = None
        if p.get("user_link"):                       # фраза дописує користувача з історії
            user = tk.Label(frame, text="@", font=self.pf.small, bg=self.col(bgc), fg=self.col(ACCENT))
            user.pack(side="right", padx=(2, 0))
            self._themed.append((user, bgc, ACCENT))
        label = tk.Label(frame, text=p["text"], font=self.pf.phrase, anchor="w", justify="left", cursor="hand2",
                         bg=self.col(bgc), fg=self.col(ink(bgc)), wraplength=wrap, pady=4)
        self._themed.append((label, bgc, ink(bgc)))
        label.pack(side="left", fill="x", expand=True)
        # клік по тексту — вибрати / зняти (номер); перетягування за текст чи фон рядка — сортування
        for w in (label, frame):
            w.bind("<ButtonPress-1>", lambda e, pid=p["id"]: self._phrase_press(pid, e))
            w.bind("<B1-Motion>", self._phrase_motion)
            w.bind("<ButtonRelease-1>", self._phrase_release)
        for w in [label, frame, badge] + ([user] if user else []):
            w.bind("<Button-3>", lambda e, pid=p["id"]: self.phrase_right_click(e, pid))
        more.bind("<Button-3>", lambda e, pid=p["id"]: self.show_phrase_menu(e.x_root, e.y_root, pid))
        return {"frame": frame, "var": var, "cb": cb, "badge": badge, "label": label, "more": more, "user": user,
                "phrase": p, "style": (p.get("color"), bool(p.get("user_link")), sat_of(2))}

    def _phrase_click(self, pid: str) -> None:
        row = self._phrase_rows.get(pid)
        if row is not None:
            row["cb"].toggle()

    def open_phrases_folder(self) -> None:
        """Кнопка «ШВИДКІ ФРАЗИ»: відкрити папку «Швидкі фрази» (усі записи — як звичайна папка)."""
        self.select_category(PHRASES_ID)

    def show_phrase_menu(self, x: int, y: int, pid: str) -> None:
        self._popup(self._build_phrase_menu(pid), x, y)

    def _build_phrase_menu(self, pid: str) -> MenuModel:
        ph = next((p for p in self.preset.phrases if p["id"] == pid), None)
        m = self._new_menu()
        if ph is None:
            return m
        m.add_command("Редагувати…", lambda: self.on_edit_phrase(pid), icon="✎")
        m.add_command("Колір фрази…", lambda: self.on_phrase_color(pid), icon="●")
        on = bool(ph.get("user_link"))
        fill = self._new_menu()
        fill.add_command(("✓ " if on else "") + "Додавати користувача з історії (in {LINK:USER:…:E})",
                         lambda: self.on_phrase_user_link(pid, not on), icon="@")
        if on:
            fill.add_cascade("Скільки користувачів брати", self._count_menu(
                ph.get("user_count", 0), lambda n: self._set_phrase_count(pid, n)), icon="#")
        self._fill_flag_items(fill, fill_flags(ph), lambda key, val: self.on_phrase_flag(pid, key, val))
        fill.add_separator()
        fill.add_command("Черга / одне для всіх ______…  (" + fill_plan_label(self.settings["fill_plan"]) + ", ⚙)",
                         self.on_global_plan, icon="⇢")
        m.add_cascade("Підстановка замість ______", fill, icon="@")
        m.add_command("☆ Прибрати зі швидкого доступу (лишиться в папці)", lambda: self.on_star(pid, False), icon="☆")
        m.add_command("Відкрити папку «Швидкі фрази»", self.open_phrases_folder, icon="▸")
        m.add_separator()
        m.add_command("Видалити фразу", lambda: self.on_remove_phrase(pid), danger=True, icon="✕")
        return m

    def on_star(self, item_id: str, on: bool) -> None:
        """★ — запис папки «Швидкі фрази» видно й праворуч (швидкий доступ); ☆ — лише в папці."""
        if self.preset.set_snippet_star(item_id, on):
            self._render_phrases()
            self.render()
            self.set_status("★ Фраза — у швидкому доступі праворуч" if on
                            else "☆ Фразу прибрано зі швидкого доступу (вона лишилась у папці «Швидкі фрази»)", 4000)

    def _count_menu(self, current: int, apply) -> "MenuModel":
        """Підменю «скільки значень підтягувати»: усі з останньої серії номерних записів буфера, 1…10 найновіших
        або «Лише N-те» — саме одне значення (2-ге: найновіше пропускається, підставляється друге)."""
        sub = self._new_menu()
        sub.add_command("Усі з останніх записів", lambda: apply(0), checked=not current)
        for n in (1, 2, 3, 4, 5, 6, 8, 10):
            sub.add_command(f"{n} найновіш{'е' if n == 1 else 'і'}", lambda n=n: apply(n), checked=current == n)
        only = self._new_menu()
        for n in range(1, 11):
            only.add_command(f"Лише {n}-те" + ("  (найновіше)" if n == 1 else "  (пропустити новіші)" if n == 2 else ""),
                             lambda n=n: apply(-n), checked=current == -n)
        sub.add_separator()
        sub.add_cascade("Лише одне — N-те значення", only)
        return sub

    def _fill_flag_items(self, m: "MenuModel", fl: dict, toggle) -> None:
        """Опції підстановки з історії замість «______»: email (будь-яка заглушка / лише після слова email), картки."""
        m.add_command(("✓ " if fl["email_any"] else "") + "Додавати емейл з історії замість ______",
                      lambda: toggle("email_any", not fl["email_any"]), icon="✉")
        m.add_command(("✓ " if fl["email_word"] else "") + "Додавати емейл з історії замість «email ______»",
                      lambda: toggle("email_word", not fl["email_word"]), icon="✉")
        m.add_command(("✓ " if fl["cards"] else "") + "Додавати карти з історії замість ______",
                      lambda: toggle("cards", not fl["cards"]), icon="▭")

    FLAG_NAMES = {"email_any": "email з історії замість «___»", "email_word": "email з історії замість «email ___»",
                  "cards": "картки з історії замість «___»"}

    def on_snippet_flag(self, item_id: str, key: str, on: bool) -> None:
        if self.preset.set_snippet_flag(item_id, key, on):
            self.render()
            self.set_status(("✓ Запис підставлятиме " if on else "Запис більше не підставляє ") + self.FLAG_NAMES[key],
                            4000)

    def on_phrase_flag(self, pid: str, key: str, on: bool) -> None:
        if self.preset.set_phrase_flag(pid, key, on):
            self._render_phrases()
            self._sync_refund_buttons()
            self.set_status(("✓ Фраза підставлятиме " if on else "Фраза більше не підставляє ") + self.FLAG_NAMES[key],
                            4000)

    def _set_phrase_count(self, pid: str, n: int) -> None:
        if self.preset.set_phrase_user_count(pid, n):
            self.set_status(f"Фраза братиме користувачів: {count_label(n)}", 3000)

    def _set_snippet_count(self, item_id: str, n: int) -> None:
        if self.preset.set_snippet_user_count(item_id, n):
            self.render()
            self.set_status(f"Запис братиме користувачів: {count_label(n)}", 3000)

    def on_phrase_color(self, pid: str) -> None:
        ph = next((p for p in self.preset.phrases if p["id"] == pid), None)
        if ph is None:
            return
        res = ColorDialog(self, f"Колір фрази «{clip(ph['text'], 20)}»", ph.get("color"), allow_reset=True,
                          reset_label="Без кольору").run()
        if not res:
            return
        if self.preset.set_phrase_color(pid, res[1] if res[0] == "set" else None):
            self._render_phrases()
            self.set_status("✓ Колір фрази змінено", 3000)

    def on_phrase_user_link(self, pid: str, on: bool) -> None:
        if self.preset.set_phrase_user_link(pid, on):
            self._render_phrases()
            self._sync_refund_buttons()
            self.set_status("Фраза дописуватиме користувача з історії ({LINK:USER:…:E})" if on
                            else "Фраза — без користувача з історії", 4000)

    # -- перетягування фраз (сортування) ---------------------------------------------------------
    def _phrase_press(self, pid: str, e) -> None:
        self._pd = {"id": pid, "x": e.x_root, "y": e.y_root, "active": False, "ghost": None, "k": None}

    def _phrase_motion(self, e) -> None:
        d = getattr(self, "_pd", None)
        if not d:
            return
        if not d["active"]:
            if abs(e.x_root - d["x"]) + abs(e.y_root - d["y"]) < 8:
                return
            d["active"] = True
            ph = next((p for p in self.preset.phrases if p["id"] == d["id"]), {"text": ""})
            d["ghost"] = self._make_ghost(clip(ph["text"], 48))
        d["ghost"].geometry(f"+{e.x_root + 14}+{e.y_root + 14}")
        if self._inside(self.phrase_list, e.x_root, e.y_root, slack=24):
            frames = [self._phrase_rows[p["id"]]["frame"] for p in self.preset.phrases
                      if p["id"] != d["id"] and p["id"] in self._phrase_rows]
            d["k"], iy = self._insert_point(frames, e.y_root)
            self._show_indicator(self.phrase_list, iy, 6)
        else:
            d["k"] = None
            self._hide_indicators()

    def _phrase_release(self, e) -> None:
        d, self._pd = getattr(self, "_pd", None), None
        if not d:
            return
        if not d["active"]:                                   # просто клік по фразі = вибір (номер)
            row = self._phrase_rows.get(d["id"])
            if row is not None:
                row["cb"].toggle()
            return
        d["ghost"].destroy()
        self._hide_indicators()
        if d["k"] is not None and self.preset.move_phrase_to(d["id"], d["k"]):
            self._phrase_sig = None
            self._render_phrases()
            self.set_status("✓ Порядок фраз змінено", 3000)

    def _refund_selected(self) -> list[dict]:
        """Вибрані фрази — у порядку КЛІКІВ (номери 1, 2, 3 біля фраз); вибрані інакше (без кліку) — у кінці."""
        rows = self._phrase_rows
        order = [k for k in getattr(self, "_phr_order", []) if k in rows and rows[k]["var"].get()]
        rest = [p["id"] for p in self.preset.phrases
                if p["id"] in rows and rows[p["id"]]["var"].get() and p["id"] not in order]
        self._phr_order = order + rest
        return [rows[k]["phrase"] for k in self._phr_order]

    def _refund_toggle(self, pid: str) -> None:
        """Вибір / зняття фрази: будь-які фрази поєднуються; порядок — як клікали."""
        order = [k for k in getattr(self, "_phr_order", []) if k != pid]
        row = self._phrase_rows.get(pid)
        if row is not None and row["var"].get():
            order.append(pid)
        self._phr_order = order
        self._sync_refund_buttons()

    def _paint_phrase_badges(self) -> None:
        nums = {k: i + 1 for i, k in enumerate(getattr(self, "_phr_order", []))}
        for k, r in self._phrase_rows.items():
            n = nums.get(k)
            try:
                if n:
                    r["badge"].configure(text=str(n), bg=self.col(ACCENT), fg="#ffffff",
                                         highlightbackground=self.col(ACCENT), highlightcolor=self.col(ACCENT))
                else:
                    r["badge"].configure(text="", bg=self.col(CARD), highlightbackground=self.col(MUTED),
                                         highlightcolor=self.col(MUTED))
            except tk.TclError:
                pass

    def _sync_refund_buttons(self) -> None:
        chosen = self._refund_selected()
        ready = bool(compose_phrases(chosen))
        self._paint_phrase_badges()
        self.refund_clear.configure(state="normal" if chosen else "disabled", text_color=TEXT if chosen else FAINT)
        st = "normal" if ready else "disabled"
        self.refund_copy.configure(state=st, fg_color=ACCENT if ready else BTN2,
                                   hover_color=ACCENT_HOVER if ready else BTN2_HOVER,
                                   text_color="#ffffff" if ready else FAINT)
        armed = self.append_armed and self.armed_src == "refund"
        if armed and not ready:
            self._set_armed(False)
            armed = False
        self.refund_append.configure(state=st, text_color=TEXT if ready else FAINT)
        if not armed:
            self.refund_append.configure(fg_color=BTN2, hover_color=BTN2_HOVER, border_color=BTN2)
        else:
            self._refresh_banner(self._phrase_text())

    def _clear_refunds(self) -> None:
        if any(r["var"].get() for r in self._phrase_rows.values()):
            for r in self._phrase_rows.values():
                r["var"].set(False)
            self._phr_order = []
            self._sync_refund_buttons()

    def on_add_phrase(self) -> None:
        text = TextDialog(self, "Нова швидка фраза", "Текст фрази:").run()
        if text is None:
            return
        if not self.preset.add_phrase(text):
            self.set_status("Порожня фраза або така вже є", 4000)
            return
        self._render_phrases()
        self.set_status("✓ Фразу додано", 3000)

    def on_edit_phrase(self, pid: str) -> None:
        ph = next((p for p in self.preset.phrases if p["id"] == pid), None)
        if ph is None:
            return
        text = TextDialog(self, "Редагувати фразу", "Текст фрази:", ph["text"]).run()
        if text is None:
            return
        if not self.preset.edit_phrase(pid, text):
            self.set_status("Порожня фраза або така вже є", 4000)
            return
        self._render_phrases()
        self._sync_refund_buttons()
        self.set_status("✓ Фразу змінено", 3000)

    def on_remove_phrase(self, pid: str) -> None:
        if self.preset.remove_phrase(pid):
            self._render_phrases()
            self.set_status("Фразу видалено", 3000)

    def _phrase_text(self, chosen: list[dict] | None = None) -> str:
        """Обрані швидкі фрази → текст; «Email ___» отримує останній email з історії, «___» — користувачів."""
        chosen = self._refund_selected() if chosen is None else chosen
        out = compose_phrases(chosen)
        if not out:
            return out
        if any(p.get("user_link") for p in chosen):
            # «… subscriptions.» → «… subscriptions in {LINK:USER:…:E}.» (крапка лишається в кінці)
            dot = out.endswith(".") and not has_user_placeholder(out)
            cnt = next((p.get("user_count", 0) for p in chosen if p.get("user_link")), 0)
            out = self._fill_snippet(out[:-1] if dot else out, True, count=cnt, flags=phrases_flags(chosen))
            return out + "." if dot else out
        fl, texts = phrases_flags(chosen), self._history_texts()
        plan = self._plan_for(None)
        out = fill_from_history(out, texts, email_word=fl["email_word"], email_any=fl["email_any"], cards=fl["cards"],
                                split=self.settings["split_numbers"], plan=plan)[0]
        if has_user_placeholder(out) and not plan:   # решта «___» — користувачі по черзі (як і раніше)
            out = apply_user_link(out, user_ids_from_history(texts, split=self.settings["split_numbers"]))
        return out

    def phrase_right_click(self, e, pid: str) -> None:
        """Правий клік по фразі: скопіювати саме її (з підстановками з історії) і згорнути програму; Shift + правий
        клік або вимкнене в ⚙ — меню фрази (як «⋯»)."""
        if not self.settings["right_click_copy"] or (getattr(e, "state", 0) & 0x0001):
            self.show_phrase_menu(e.x_root, e.y_root, pid)
            return
        ph = next((p for p in self.preset.phrases if p["id"] == pid), None)
        out = self._phrase_text([ph]) if ph else ""
        if not out:
            return
        self.copy_to_clipboard(out)
        self._finish_pick("✓ Скопійовано: " + clip(out.replace("\n", " "), 60), hide=True)

    def format_result_for(self, fid: str) -> str:
        """Результат формату для правого кліку: відкритий формат із текстом у полі — цей текст; інакше — останнє
        значення з історії буфера (для «Added cards» — усі останні 4-цифрові записи)."""
        fmt = self.preset.format(fid)
        if not fmt or fmt.get("type") not in FORMATTERS:
            return ""
        if fid == self.sel_format and self._fmt_built and self._typed().strip():
            return self._format_result()
        texts = self._history_texts()
        if fmt["type"] in SINGLE_RESULT_FORMATS:
            inp = ", ".join(recent_four_digit_entries(texts))
        else:
            inp = ", ".join(recent_numbers(texts, 1))
        return apply_format(fmt["type"], inp) if inp.strip() else ""

    def format_right_click(self, e, fid: str) -> None:
        """Правий клік по формату: скопіювати його результат і згорнути програму; Shift + правий клік або
        вимкнене в ⚙ — меню формату (як «⋯»)."""
        if not self.settings["right_click_copy"] or (getattr(e, "state", 0) & 0x0001):
            self.show_format_menu(e.x_root, e.y_root, fid)
            return
        out = self.format_result_for(fid)
        if not out:
            fmt = self.preset.format(fid)
            self.set_status(f"В історії буфера немає значення для «{fmt['name'] if fmt else '?'}»", 5000)
            return
        self.copy_to_clipboard(out)
        self._finish_pick("✓ Скопійовано: " + clip(out.replace("\n", " "), 60), hide=True)

    def submit_refund(self, hide: bool | None = None) -> None:
        """Copy: обрані фрази (у порядку вибору) → буфер. ПКМ по Copy (hide=True) — у буфер і згорнути програму."""
        out = self._phrase_text()
        if not out:
            self.set_status("Клікніть фрази, які скопіювати (номери — порядок у тексті)")
            return
        self.copy_to_clipboard(out)
        self.append_armed = False
        self._finish_pick("✓ Скопійовано: " + clip(out, 60), lambda: self._after_format_pick("refund"), hide=hide)

    def arm_refund_append(self) -> None:
        if self.append_armed and self.armed_src == "refund":
            self._set_armed(False)
            self.set_status("Режим Append скасовано")
            return
        out = self._phrase_text()
        if not out:
            return
        self._set_armed(True, "refund")
        self._refresh_banner(out)
        self.set_status("Append: клікніть запис — фраза буде дописана в його кінець (Esc — скасувати)", 9000)

    def _armed_result(self) -> str:
        """Що дописується в режимі Append: результат вибраного формату або обрана швидка фраза."""
        if self.armed_src == "refund":
            return self._phrase_text()
        if self.armed_src == "clip":
            return self._clip_text()
        return self._format_result(2 if self.armed_src == "format_all" else 1)

    def _ensure_fmt(self) -> None:
        """Будує область введення форматування (заголовок, підказка, поле, перегляд, кнопки)."""
        if self._fmt_built:
            return
        self._fmt_built = True
        right, pf = self.right, self.pf
        self._fmt_box = box = ctk.CTkFrame(right, fg_color=PANEL, corner_radius=0)
        self._fmt_title = self._label(box, "", PANEL, TEXT, pf.bold, anchor="w")
        self._fmt_title.pack(fill="x", padx=16, pady=(10, 0))
        self._fmt_title.pack_configure(pady=(10, 6))
        self._fmt_input = ctk.CTkTextbox(box, height=self._fmt_heights[0], wrap="word", corner_radius=10,
                                         border_width=1, border_color=PANEL_BORDER, fg_color=INPUT, text_color=TEXT,
                                         font=self.f.body, undo=True)
        self._fmt_input.pack(fill="x", padx=14)
        self._label(box, "Результат", PANEL, MUTED, pf.caps, anchor="w").pack(fill="x", padx=16, pady=(8, 2))
        self._fmt_preview = ctk.CTkTextbox(box, height=self._fmt_heights[1], wrap="word", corner_radius=10,
                                           border_width=1, border_color=PANEL_BORDER, fg_color=INPUT,
                                           text_color=TEXT, font=self.f.mono)
        self._fmt_preview.pack(fill="x", padx=14)
        self._fmt_preview.configure(state="disabled")
        # кнопки дій: для формату з однією дією — «Копіювати і сховати»; з двома — «Copy» і «Append»
        self._fmt_actions = ctk.CTkFrame(box, fg_color="transparent")
        self._fmt_actions.pack(fill="x", padx=14, pady=(10, 4))
        self._fmt_btn = ctk.CTkButton(self._fmt_actions, text="Копіювати і сховати", height=38, corner_radius=12,
                                      fg_color=ACCENT, hover_color=ACCENT_HOVER, font=self.f.bold,
                                      command=self.submit_format)
        self._fmt_btn.pack(fill="x")
        self._fmt_pair = ctk.CTkFrame(self._fmt_actions, fg_color="transparent")
        self._fmt_pair.grid_columnconfigure((0, 1), weight=1, uniform="fmtpair")
        self._fmt_copy = ctk.CTkButton(self._fmt_pair, text="Copy", height=38, corner_radius=12, fg_color=ACCENT,
                                       hover_color=ACCENT_HOVER, font=self.f.bold, command=self.submit_format)
        self._fmt_copy.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        self._fmt_append = ctk.CTkButton(self._fmt_pair, text="Append", height=38, corner_radius=12, fg_color=BTN2,
                                         hover_color=BTN2_HOVER, text_color=TEXT, border_width=2,
                                         border_color=BTN2, font=self.f.bold, command=self.arm_append)
        self._fmt_append.grid(row=0, column=1, sticky="ew", padx=(5, 0))
        # друге вікно результату: УСІ останні числові значення з буфера (через «,», «.», «;», «:» чи пробіл);
        # неактивне, коли в поле введення щось вставлено (тоді результат — лише в першому вікні)
        self._fmt_lbl2 = self._label(box, "Результат 2 — усі останні значення з буфера", PANEL, MUTED, pf.caps,
                                     anchor="w")
        self._fmt_lbl2.pack(fill="x", padx=16, pady=(6, 2))
        self._fmt_preview2 = ctk.CTkTextbox(box, height=self._fmt_heights[1], wrap="word", corner_radius=10,
                                            border_width=1, border_color=PANEL_BORDER, fg_color=INPUT,
                                            text_color=TEXT, font=self.f.mono)
        self._fmt_preview2.pack(fill="x", padx=14)
        self._fmt_preview2.configure(state="disabled")
        self._fmt_actions2 = ctk.CTkFrame(box, fg_color="transparent")
        self._fmt_actions2.pack(fill="x", padx=14, pady=(10, 4))
        self._fmt_actions2.grid_columnconfigure((0, 1), weight=1, uniform="fmtpair2")
        self._fmt_copy2 = ctk.CTkButton(self._fmt_actions2, text="Copy усі", height=38, corner_radius=12,
                                        fg_color=ACCENT, hover_color=ACCENT_HOVER, font=self.f.bold,
                                        command=lambda: self.submit_format(2))
        self._fmt_copy2.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        self._fmt_append2 = ctk.CTkButton(self._fmt_actions2, text="Append усі", height=38, corner_radius=12,
                                          fg_color=BTN2, hover_color=BTN2_HOVER, text_color=TEXT, border_width=2,
                                          border_color=BTN2, font=self.f.bold, command=lambda: self.arm_append(2))
        self._fmt_append2.grid(row=0, column=1, sticky="ew", padx=(5, 0))
        self._fmt_armed_hint = self._label(box, "Оберіть запис у папці — результат буде дописано в кінець",
                                           PANEL, ARMED, pf.small, anchor="w", justify="left",
                                           wraplength=int((self._right_w - 40) * self.scaling()))
        # Enter — виконати (Copy), Shift+Enter — новий рядок, Ctrl+A — виділити все
        inner = self._fmt_input._textbox
        inner.bind("<Return>", self._on_format_return)
        inner.bind("<KP_Enter>", self._on_format_return)
        inner.bind("<KeyRelease>", lambda e: self._update_format_preview(), add="+")
        inner.bind("<<Paste>>", lambda e: self.root.after_idle(self._update_format_preview), add="+")
        inner.bind("<Control-a>", lambda e: (inner.tag_add("sel", "1.0", "end-1c"), "break")[1])
        self._sync_submit_label()

    fmt_box = _lazy_fmt("fmt_box")
    fmt_title = _lazy_fmt("fmt_title")
    fmt_input = _lazy_fmt("fmt_input")
    fmt_preview = _lazy_fmt("fmt_preview")
    fmt_preview2 = _lazy_fmt("fmt_preview2")
    fmt_btn = _lazy_fmt("fmt_btn")

    def _plan_layout(self, width_px: int) -> None:
        """Остаточні ширини колонок, назв і переносу тексту ОБЧИСЛЮЄМО за шириною вікна ще до побудови
        віджетів — тоді вони одразу створюються правильного розміру й нічого не «стрибає» після показу."""
        w = width_px / self.scaling()
        self._left_w = self._left_for(w)
        self._cat_cols = 3 if self._left_w >= CAT_TILE_MIN_LEFT else 2
        self._right_w = int(min(RIGHT_MAX, max(RIGHT_W, w * RIGHT_FRAC)))
        self._name_chars = max(12, int((self._left_w - 150) / 9.0))
        self._mid_w = int(w - 28 - self._left_w - self._right_w - 28)    # відступи рамки, колонок і панелей
        self._pick_w = int(w - 28 - self._right_w - 7)                   # ліва панель на всю ширину (режим папок)
        if self.folder_first:
            self._mid_w = self._pick_w                                   # записи займають усе місце зліва
        self._usable0 = self._mid_w - 16                                 # мінус поля й рамка прокручуваної області
        self._sb_cur = 0                                                 # скільки з цього забирає смуга прокрутки
        self._card_pad, self._wrap = self._wrap_for(self._usable0)

    @staticmethod
    def _left_cap(window_w: float, want: float) -> float:
        """Ліва колонка не повинна «задушити» середню: лишаємо їй щонайменше MID_MIN (з правою колонкою й відступами)."""
        right = min(RIGHT_MAX, max(RIGHT_W, window_w * RIGHT_FRAC))
        return max(LEFT_MIN, min(want, LEFT_MAX_USER, window_w * 0.6, window_w - right - 56 - MID_MIN))

    def _left_for(self, window_w: float) -> int:
        """Ширина лівої колонки: від користувача (границя, яку можна пересунути) або за шириною вікна."""
        if self._left_user:
            return int(self._left_cap(window_w, self._left_user))
        return int(min(LEFT_MAX, max(LEFT_W, window_w * LEFT_FRAC)))

    def _wrap_for(self, usable: int) -> tuple[int, int]:
        """(бокові поля карток, ширина переносу тексту) для доступної ширини списку. У режимі плиток заодно
        рахує кількість колонок і висоту плитки (self._rec_cols / self._rec_tile_h)."""
        usable = max(240, usable)
        if self.rec_tiles:
            usable -= 14
            gap = 12
            cols = max(1, min(5, int((usable + gap) // (REC_TILE_MIN + gap))))
            tile_w = (usable - 12 - (cols - 1) * gap) / cols
            self._rec_cols = cols
            self._rec_tile_h = int(max(104, min(190, tile_w * 0.66)))
            # ширина, яку плитці фактично дасть сітка (рівні колонки на всю ширину полотна, padx=6 з кожного боку):
            # плитка одразу створюється такою — ctk малює її один раз, а не спершу вузькою, а потім ще раз
            self._rec_tile_w = max(10, int((usable + 14) / cols) - 12)
            return 6, int(max(90, tile_w - 48))
        pad = max(6, (usable - CARD_MAX) // 2)
        reserve = CARD_RESERVE if self._is_history() else CARD_RESERVE_FOLDER     # у папках немає великої галочки
        return pad, max(140, usable - 2 * pad - reserve)

    def _set_scroll_space(self, need: bool, sb_w: int) -> None:
        """Смуга прокрутки забирає частину ширини списку: враховуємо це ДО створення карток (а не після)."""
        sb = sb_w if need else 0
        if sb != self._sb_cur:
            self._sb_cur = sb
            self._apply_wrap_values(*self._wrap_for(self._usable0 - sb))

    def _apply_wrap_values(self, pad: int, wrap: int) -> None:
        if self.rec_tiles:
            sig = (self._rec_cols, self._rec_tile_h)
            if sig != self._rec_sig:                  # змінилась кількість колонок або висота плиток
                self._rec_sig = sig
                self._regrid_cards()
        elif pad != self._card_pad:
            self._card_pad = pad
            for card in self._card_objs.values():
                try:
                    card.frame.pack_configure(padx=pad)
                except tk.TclError:
                    pass
        if wrap != self._wrap:
            self._wrap = wrap
            wrap_px = int(wrap * self.scaling())
            for lbl in self._wrap_labels:
                try:
                    lbl.configure(wraplength=wrap_px)
                except tk.TclError:
                    pass
        self._sync_card_lens()                         # ширина списку змінилась — копія вибраного запису за карткою

    def _init_tags(self) -> None:
        """Один набір прив'язок на ВСІ картки (через bindtags), а не ~25 прив'язок на кожну картку."""
        r = self.root
        r.bind_class("CMCardClick", "<ButtonPress-1>", lambda e: self._drag_press(e, e.widget._cm_iid))
        r.bind_class("CMCardClick", "<B1-Motion>", lambda e: self._drag_motion(e))
        r.bind_class("CMCardClick", "<ButtonRelease-1>", lambda e: self._drag_release(e))
        r.bind_class("CMCardClick", "<Button-3>", lambda e: self.card_right_click(e, e.widget._cm_iid))
        r.bind_class("CMCardHover", "<Enter>", self._card_enter)
        r.bind_class("CMCardHover", "<Leave>", self._card_leave)

    def _card_enter(self, e) -> None:
        card = self._card_for(e.widget, getattr(e.widget, "_cm_iid", None))
        if card:
            card.hover_on()

    def _card_leave(self, e) -> None:
        iid = getattr(e.widget, "_cm_iid", None)
        if iid:
            self.root.after(15, self._hover_check, iid)     # Leave з дитини ≠ курсор вийшов із картки

    def _hover_check(self, iid: str) -> None:
        lens = self._clens if self._clens is not None and self._clens.iid == iid else None
        for card in (self._card_objs.get(iid), lens):     # картка і її збільшена копія — кожна за своїм місцем
            if not card:
                continue
            try:
                x, y = card.frame.winfo_pointerxy()
                f = card.frame
                if not (f.winfo_rootx() <= x < f.winfo_rootx() + f.winfo_width()
                        and f.winfo_rooty() <= y < f.winfo_rooty() + f.winfo_height()):
                    card.hover_off()
            except tk.TclError:
                pass

    # -- відображення -----------------------------------------------------
    def _update_title(self) -> None:
        self.root.title(f"{APP_NAME} v{APP_VERSION} — {self.preset.name}")
        self.preset_name.configure(text=clip(self.preset.name, 26))
        self.preset_file.configure(text=clip(os.path.basename(self.preset.path), 36))

    # Перебудова віджетів. Поки вікно сховане, вона НЕ виконується одразу, а відкладається у фон
    # (після ховання), тож показ вікна — це лише deiconify, без жодної роботи.
    def _defer(self, scroll_top: bool = False) -> bool:
        if not self._hidden:
            return False
        self._dirty = True
        self._dirty_top = self._dirty_top or scroll_top
        if self._flush_job is None:
            self._flush_job = self.root.after(30, self._flush)
        return True

    def _flush(self) -> None:
        self._flush_job = None
        if self._dirty:
            top, self._dirty, self._dirty_top = self._dirty_top, False, False
            self._render_now(top)

    def render(self, scroll_top: bool = False) -> None:
        if self._defer(scroll_top):
            return
        with self.still():
            self._render_now(scroll_top)

    def _render_now(self, scroll_top: bool = False) -> None:
        if self.view != HISTORY and not self.preset.category(self.view):
            self.view = HISTORY
        for stage, is_list in ((self._render_sidebar_now, False), (lambda: self._render_list_now(scroll_top), True),
                               (self._render_formats, False), (self._render_phrases, False)):
            try:
                stage()
            except Exception:
                # одна зламана ділянка не повинна «вбивати» весь інтерфейс: пишемо в error.log й
                # для списку записів пробуємо перебудувати картки з нуля
                self._report_exception(*sys.exc_info())
                if is_list:
                    self._reset_cards()
                    try:
                        self._render_list_now(True)
                    except Exception:
                        self._report_exception(*sys.exc_info())

    def _reset_cards(self, keep: bool = False) -> None:
        """Очищення списку записів: усі картки знищуються й будуть створені заново (збій, інший масштаб екрана).
        keep=True (папка з іншим виглядом: плитки ↔ список) — картки лишаються в запасі для наступних папок."""
        if self._chunk_job is not None:
            self.root.after_cancel(self._chunk_job)
            self._chunk_job = None
        self._todo = []
        for card in list(self._card_objs.values()):
            try:
                self._retire(card) if keep else card.destroy()
            except Exception:
                pass
        self._card_objs.clear()
        if not keep:
            self._drop_pool()
        self._cards.clear()
        self._card_border.clear()
        for ph in self._cell_ph.values():
            try:
                ph.destroy()
            except Exception:
                pass
        self._cell_ph.clear()
        self._packed = []
        self._order = []
        for attr in ("_empty_box", "_more_btn"):
            w = getattr(self, attr, None)
            if w is not None:
                try:
                    w.destroy()
                except Exception:
                    pass
                setattr(self, attr, None)

    def pending_render(self) -> bool:
        """Є відкладена робота з малювання (картки порціями, фонова перебудова) — для тестів і виміру."""
        return bool(self._todo or self._chunk_job or self._flush_job or self._dirty)

    def flush_render(self) -> None:
        """Синхронно дороблює все відкладене (на показі вікна й у тестах)."""
        if self._flush_job is not None:
            self.root.after_cancel(self._flush_job)
            self._flush_job = None
        if self._dirty:
            self._dirty, top, self._dirty_top = False, self._dirty_top, False
            was, self._hidden = self._hidden, False
            try:
                self._render_now(top)
            finally:
                self._hidden = was
        if self._chunk_job is not None:
            self.root.after_cancel(self._chunk_job)
            self._chunk_job = None
        if self._todo:
            self._create_cards(len(self._todo))
        if self._finish_pending:
            self._finish_render()

    def render_sidebar(self) -> None:
        if self._defer():
            return
        self._render_sidebar_now()

    # -- ліва колонка: рядки категорій оновлюються на місці ---------------------------------
    def _render_sidebar_now(self) -> None:
        self.sidebar_render_count += 1
        hist = self._row_objs.get(HISTORY)
        if hist is None:
            hist = self._row_objs[HISTORY] = SideRow(self, self.history_slot, HISTORY, real=False)
            hist.row.pack(fill="x", padx=6, pady=2)
            self._rows[HISTORY] = hist.row
        hist.update("Історія буфера", "#8a93a0", len(self.history.items), self.view == HISTORY)
        self._render_clip_box()

        roots = self.home_cats()                      # головний екран — лише кореневі папки (підпапки — всередині)
        wanted = [c["id"] for c in roots]
        for key in [k for k in self._row_objs if k != HISTORY and k not in wanted]:
            obj = self._row_objs.pop(key)
            self._rows.pop(key, None)
            self._row_fills.pop(key, None)
            self._swatches.pop(key, None)
            self._row_keys.pop(obj.row, None)
            obj.destroy()
        created = False
        for c in roots:
            obj = self._row_objs.get(c["id"])
            if obj is None:
                obj = self._row_objs[c["id"]] = SideRow(self, self.cat_list, c["id"], real=True, tile=self.cat_tiles)
                self._rows[c["id"]] = obj.row
                self._swatches[c["id"]] = obj.dot
                self._row_keys[obj.row] = c["id"]
                created = True
            obj.update(c["name"], c["color"], self.preset.count(c["id"]), c["id"] == self.view, c.get("shape") or "",
                       c.get("border"), c.get("sat"))
        if created or self._row_order != wanted:
            self._row_order = wanted
            self._cat_sig = None
        if self.nav_zone == "folders" and self.nav_cat in self._row_objs:
            self._mark_target(self.nav_cat, True)         # перемальований рядок не губить клавіатурний «курсор»
        if wanted and self._cat_hint is not None:        # підказку (pack) прибираємо ДО розкладки плиток (grid)
            self._cat_hint.destroy()
            self._cat_hint = None
        self._arrange_cats()
        if self._lens is not None:
            self._sync_grow()                            # назва / колір / лічильник збільшеної копії — як у плитки
        if not wanted:
            if self._cat_hint is None:
                self._cat_hint = tk.Label(
                    self.cat_list, anchor="w", justify="left", font=self.pf.small, fg=self.col(MUTED),
                    bg=self.col(PANEL), wraplength=int(max(190, self._left_w - 70) * self.scaling()),
                    text="Категорій ще немає.\nНатисніть «＋ Нова», щоб створити першу — "
                         "а потім перетягніть у неї записи.")
                self._cat_hint.pack(fill="x", padx=12, pady=10)
        elif self._cat_hint is not None:
            self._cat_hint.destroy()
            self._cat_hint = None
        if self.cat_tiles:
            cols, _, th = self._tile_dims()
            if self._picking() or not self.folder_first:       # колонку сховано — смуга не «блимає» дарма
                self._predict_scrollbar(self.cat_list, -(-len(wanted) // cols) * (th + 6))
        else:
            self._predict_scrollbar(self.cat_list, len(wanted) * (ROW_H + 6) + 12)

    def home_cats(self) -> list[dict]:
        """Плитки головного екрана: кореневі папки і (якщо не прибрано) посилання на папку «Швидкі фрази»."""
        cats = list(self.preset.roots())
        if cats and self.settings["phrases_tile"]:
            at = self.settings["phrases_tile_at"]
            cats.insert(at if 0 <= at < len(cats) else len(cats), self.preset.phrases_cat)
        return cats

    def _place_home(self, key: str, k: int) -> bool:
        """Ставить папку (або посилання на «Швидкі фрази») на місце k серед плиток головного екрана."""
        old = [c["id"] for c in self.home_cats()]
        if key not in old:
            return False
        new = [i for i in old if i != key]
        new.insert(max(0, min(len(new), k)), key)
        if new == old:
            return False
        if PHRASES_ID in new:
            at = new.index(PHRASES_ID)
            self.settings["phrases_tile_at"] = at if at < len(new) - 1 else -1
        self.preset.order_roots([i for i in new if i != PHRASES_ID])
        return True

    def set_phrases_tile(self, on: bool) -> None:
        self.settings["phrases_tile"] = bool(on)
        self.render()
        self.set_status("✓ «Швидкі фрази» — серед папок" if on else
                        "✓ «Швидкі фрази» прибрано з папок (повернути — права кнопка на «ШВИДКІ ФРАЗИ»)", 5000)

    def _tile_dims(self) -> tuple[int, float, int]:
        """(колонок, ширина плитки, висота плитки) для папок-плиток за поточною шириною лівої колонки.
        У режимі «спочатку папка» на сторінці вибору папки плитки займають усю ширину: 2–6 у ряд, більші."""
        if self._picking():
            w = max(300, self._pick_w)
            cols = max(2, min(6, int((w - 44) // PICK_TILE_MIN)))
            n = len(self.home_cats())                  # підпапки місця на головному екрані не займають
            rows = 1
            if n:                                      # рівні ряди: 6 папок → 3×2, а не 4 + 2; блок — по центру
                rows = -(-n // cols)
                cols = max(1, -(-n // rows))
            # ширина — за ФАКТИЧНОЮ кількістю колонок (7 папок на широкому екрані — 4 + 3 ширші плитки, а не вузькі,
            # пораховані на 6 у ряд); 1 колонка — не ширша, ніж була б при двох
            tile_w = min(PICK_TILE_MAX, (w - 30 - 8 * (max(2, cols) - 1) - 14) / max(2, cols))
            th = max(110, min(170, tile_w * 0.6))
            ph = getattr(self, "_pick_h", 0)
            if ph > 200:                               # на низькому вікні плитки нижчі, щоб ряди вміщались
                try:
                    head = self.history_slot.winfo_y() / self.scaling()
                except tk.TclError:
                    head = 175
                fit = (ph - head - (ROW_H + 25)) / rows - 6
                th = max(92, min(th, fit))
            return cols, tile_w, int(th)
        cols = 3 if self._left_w >= CAT_TILE_MIN_LEFT else 2
        tile_w = (self._left_w - 30 - 8 * (cols - 1) - 14) / cols
        return cols, tile_w, int(max(84, min(132, tile_w * 0.86)))

    def _arrange_cats(self) -> None:
        """Розкладає рядки/плитки папок у лівій колонці (список — pack, плитки — grid по 2 або 3 в ряд)."""
        wanted = self._row_order
        picking = self._picking()
        self._render_clip_box()                    # ширина колонки могла змінитись (без змін — нічого не робить)
        if self.folder_first and not picking:
            # сторінка записів: ліва колонка схована — розкладати плитки нема для кого (раніше тут їх щоразу
            # перекладало в «класичні» 2–3 в ряд, а при поверненні — назад: ~25 перемальовувань ctk-фреймів туди й
            # назад). Розкладка сторінки вибору лишається як є і при поверненні не потребує жодної роботи.
            return
        top = spare = 0
        if self.cat_tiles:
            cols, tile_w, th = self._tile_dims()
            if picking:                                  # стартова сторінка: блок плиток — по центру і по вертикалі
                rows = -(-len(wanted) // cols) if wanted else 0
                try:                                     # місце під шапкою (пресет, «Категорії») — не залежить від відступу
                    avail = (self.left.winfo_height() - self.history_slot.winfo_y()) / self.scaling() - 12
                except (tk.TclError, AttributeError):
                    avail = 0
                content = ROW_H + 4 + 9 + rows * (th + 6)   # «Історія» + лінія + плитки
                # без жодної папки — не центруємо: під «Історією» лише підказка «Категорій ще немає» (зверху списку)
                top = int(max(0, (avail - content) / 2)) if avail > 80 and wanted else 0
                if self.settings["clip_box_on"]:         # є «Буфер обміну» — папки одразу під ним, а не посередині
                    top = min(top, 10)
                # запас унизу: збільшена копія плитки з останнього ряду інакше обрізається краєм списку
                spare = int(max(0, min(avail - content - top, th * (TILE_GROW - 1) + 4)))
            sig = (True, picking, cols, th, tuple(wanted), int(tile_w // 10), top // 8, spare // 8)     # ширина плитки — кроками по 10 px (менше перемальовувань при тягненні границі)
        else:
            sig = (False, 1, 0, tuple(wanted), 0)
        if sig == self._cat_sig:
            if picking and self.cat_tiles:
                self._sync_grow()                        # блок плиток міг зсунутись (центрування) — лінза за ним
            return
        self._cat_sig = sig
        self._lens_geo = None                          # розкладка — заново; лінза — на нове місце після неї
        for key in wanted:
            obj = self._row_objs.get(key)
            if obj is not None and not obj.tile:
                obj.row.pack_forget()
        sc = self.scaling()
        if self.cat_tiles:
            off = 1 if picking else 0                    # у режимі вибору — порожні колонки-розпірки з боків
            for c in range(8):
                if picking:
                    side = c == 0 or c == cols + 1
                    self.cat_list.grid_columnconfigure(c, weight=1 if side else 0,
                                                       minsize=int(tile_w * sc) if 1 <= c <= cols else 0,
                                                       uniform="cattile" if 1 <= c <= cols else "")
                else:
                    self.cat_list.grid_columnconfigure(c, weight=1 if c < cols else 0, minsize=0,
                                                       uniform="cattile" if c < cols else "")
            rows = -(-len(wanted) // cols) if wanted else 0
            for i in range(self.cat_list.grid_size()[1] + 1):
                self.cat_list.grid_rowconfigure(i, minsize=0)
            self.cat_list.grid_rowconfigure(rows, minsize=int(spare * sc))
            wrap = int(max(40, tile_w - 24) * sc)
            font = self.pf.pick if picking else self.pf.bold
            for i, key in enumerate(wanted):
                obj = self._row_objs[key]
                obj.set_size(th, wrap, font, int(tile_w) if picking else None)
                obj.row.grid(row=i // cols, column=off + i % cols, padx=3, pady=3, sticky="nsew")
                obj.row.grid_propagate(False)               # висота плитки фіксована
            self._sync_grow()                            # не сторінка вибору — лінза ховається
        else:
            for key in wanted:
                self._row_objs[key].row.pack(fill="x", padx=6, pady=2)
        hist = self._row_objs.get(HISTORY)
        if hist is not None:
            # pack_configure — це tkinter напряму (ctk масштабує лише pack()): відступи — уже в пікселях
            self._hist_pad = None                        # розкладка змінилась (або масштаб) — місце «Історії» заново
            if picking and self.cat_tiles:
                hist.row.pack_configure(pady=(int((2 + top) * sc), int(2 * sc)))
                if not wanted:                           # папок не лишилось — «Історія» знову на всю ширину
                    hist.row.pack_configure(padx=int(6 * sc))
                elif getattr(self, "_hist_job", None) is None:
                    self._hist_job = self.root.after(30, self._center_history)
            else:
                hist.row.pack_configure(padx=int(6 * sc), pady=int(2 * sc))

    def _center_history(self) -> None:
        """Сторінка вибору папки: рядок «Історія буфера» — рівно над блоком плиток (за їхнім фактичним місцем)."""
        self._hist_job = None
        hist = self._row_objs.get(HISTORY)
        tiles = [self._row_objs[k].row for k in self._row_order if k in self._row_objs]
        if hist is None or not tiles or not self._picking() or not self.cat_tiles:
            return
        try:
            self.root.update_idletasks()
            cols = self._tile_dims()[0]
            first, last = tiles[0], tiles[min(cols, len(tiles)) - 1]
            sx, sw = self.history_slot.winfo_rootx(), self.history_slot.winfo_width()
            left = first.winfo_rootx() - sx
            right = sx + sw - (last.winfo_rootx() + last.winfo_width())
            if left < 0 or right < 0 or first.winfo_width() < 20:
                return
            pad = (left, right)                          # пікселі: pack_configure ctk не масштабує
            if pad != getattr(self, "_hist_pad", None):
                self._hist_pad = pad
                hist.row.pack_configure(padx=pad)
        except tk.TclError:
            pass

    def set_cat_view(self, mode: str) -> None:
        """Папки: список або плитки (по 2 чи 3 в ряд — залежно від ширини лівої колонки)."""
        tiles = mode == "tiles"
        if tiles == self.cat_tiles:
            return
        self.settings["cat_view"] = mode
        self._rebuild_cat_rows(tiles)

    def _rebuild_cat_rows(self, tiles: bool) -> None:
        self._drop_lens()
        self.cat_tiles = tiles
        for key in [k for k in self._row_objs if k != HISTORY]:     # рядки іншого вигляду — знищуємо, створяться заново
            obj = self._row_objs.pop(key)
            self._rows.pop(key, None)
            self._row_fills.pop(key, None)
            self._swatches.pop(key, None)
            self._row_keys.pop(obj.row, None)
            obj.destroy()
        self._row_order = []
        self._cat_sig = None
        self._sync_view_buttons()
        self._render_sidebar_now()

    @smooth
    def set_rec_view(self, mode: str) -> None:
        """Копіпасти: список або плитки («квадрати» із заокругленими краями) — загальний вигляд (і відкритої папки,
        якщо в неї свій)."""
        self.settings["rec_view"] = mode
        cat = self.preset.category(self.view)
        if cat and cat.get("view"):
            self.preset.set_category_view(self.view, mode)
        self._apply_rec_tiles(mode == "tiles")

    @smooth
    def toggle_rec_view(self) -> None:
        """Кнопка «▦ Плитки / ☰ Список»: у папці — вигляд САМЕ цієї папки (запам'ятовується окремо), в історії —
        загальний."""
        mode = "list" if self.rec_tiles else "tiles"
        if self.preset.category(self.view):
            self.preset.set_category_view(self.view, mode)
            self._apply_rec_tiles(mode == "tiles")
            self.set_status(f"Папка «{self._view_name()}»: " + ("плитки" if mode == "tiles" else "список"), 3000)
        else:
            self.set_rec_view(mode)

    def _effective_tiles(self) -> bool:
        cat = self.preset.category(self.view)
        return ((cat or {}).get("view") or self.settings["rec_view"]) == "tiles"

    def _apply_rec_tiles(self, tiles: bool, render: bool = True) -> None:
        if tiles == self.rec_tiles:
            return
        self.rec_tiles = tiles
        self._reset_cards(keep=True)
        for w in (self._empty_box, self._more_btn):
            if w is not None:
                w.destroy()
        self._empty_box = self._more_btn = None
        self._rec_sig = None
        self._card_pad, self._wrap = self._wrap_for(self._usable0 - self._sb_cur)
        self._sync_view_buttons()
        if render:
            self.render_list(scroll_top=True)
        self.root.after(50, self._apply_wrap)

    def _sync_view_buttons(self) -> None:
        self.cat_view_btn.configure(text="☰" if self.cat_tiles else "▦")
        self.rec_view_btn.configure(text="☰ Список" if self.rec_tiles else "▦ Плитки")

    def _shape_button(self, parent, cat_id: str, big: bool = False) -> tk.Label:
        """Чорна фігура папки (замість кружечка). Клік — як по самій папці (вибір / відкриття), колір і фігура —
        у меню «⋯» / правий клік (раніше лівий клік біля фігури випадково відкривав «Колір категорії»)."""
        return tk.Label(parent, text="●", font=self.pf.shape_big if big else self.pf.shape, cursor="hand2",
                        fg=self.col(TEXT), bg=self.col(PANEL), padx=2, pady=0)

    def _swatch(self, parent, color: str, on_click=None) -> ctk.CTkFrame:
        """Кружечок кольору. З on_click — це видима кнопка «змінити колір» (рамка при наведенні, рука)."""
        sw = ctk.CTkFrame(parent, width=18, height=18, corner_radius=9, fg_color=color, border_width=2,
                          border_color=PANEL, cursor="hand2" if on_click else "arrow")
        if on_click:
            def click(e):
                on_click()
                return "break"

            sw.bind("<Button-1>", click)
            sw.bind("<Enter>", lambda e: (sw.configure(border_color=TEXT),
                                          self.set_status("Клік по кружечку — змінити колір", 2500)))
            sw.bind("<Leave>", lambda e: sw.configure(border_color=PANEL))
        return sw

    # -- форматування (права колонка) -------------------------------------------
    def _visible_formats(self) -> list[dict]:
        """Формати, видимі у відкритому розділі: «Added cards» лише в папці «Suspicious login», USER — скрізь."""
        return self.preset.formats_for(None if self._is_history() else self.view)

    def _render_formats(self) -> None:
        visible = self._visible_formats()
        wanted = [f["id"] for f in visible]
        if self.sel_format and self.sel_format not in wanted:
            self.sel_format = None
            self._set_armed(False)
        for fid in [k for k in self._fmt_rows if k not in wanted]:
            self._fmt_rows.pop(fid).destroy()
            self._swatches.pop("fmt:" + fid, None)
        created = False
        for fmt in visible:
            row = self._fmt_rows.get(fmt["id"])
            if row is None:
                row = self._fmt_rows[fmt["id"]] = FormatRow(self, self.formats_slot, fmt)
                created = True
            row.update(fmt, fmt["id"] == self.sel_format)
        if created or self._fmt_order != wanted:
            for fid in self._fmt_order:
                if fid in self._fmt_rows:
                    self._fmt_rows[fid].row.pack_forget()
            for fid in wanted:
                self._fmt_rows[fid].row.pack(fill="x", padx=6, pady=3)
            self._fmt_order = wanted
        self._sync_format_panel()

    def _sync_format_panel(self) -> None:
        """Показує область введення для вибраного формату (або підказку, якщо нічого не вибрано)."""
        fmt = self.preset.format(self.sel_format) if self.sel_format else None
        if fmt and fmt.get("type") in FORMATTERS:
            self.fmt_title.configure(text=fmt["name"])
            self._show_actions("append" in format_actions(fmt["type"]))
            self._show_result2(fmt["type"] not in SINGLE_RESULT_FORMATS)
            if not self.fmt_box.winfo_manager():
                self.fmt_box.pack(fill="x", padx=2, after=self.formats_slot)
        elif self._fmt_built:
            self._fmt_box.pack_forget()

    def _show_result2(self, on: bool) -> None:
        """Друге вікно результату («усі останні значення»): у «Added cards» його немає — там одне вікно."""
        parts = (self._fmt_lbl2, self._fmt_preview2, self._fmt_actions2)
        if on == bool(self._fmt_lbl2.winfo_manager()):
            return
        if not on:
            for w in parts:
                w.pack_forget()
            return
        self._fmt_lbl2.pack(fill="x", padx=16, pady=(6, 2), after=self._fmt_actions)
        self._fmt_preview2.pack(fill="x", padx=14, after=self._fmt_lbl2)
        self._fmt_actions2.pack(fill="x", padx=14, pady=(10, 4), after=self._fmt_preview2)

    def _show_actions(self, two: bool) -> None:
        """Одна кнопка (USER) або пара «Copy» / «Append» залежно від дій формату (і так само під другим вікном)."""
        self._fmt_copy2.configure(text="Copy усі" if two else
                                  ("Копіювати всі і сховати" if self.settings["autohide"] else "Копіювати всі"))
        if two:
            self._fmt_copy2.grid_configure(columnspan=1, padx=(0, 5))
            if not self._fmt_append2.winfo_manager():
                self._fmt_append2.grid(row=0, column=1, sticky="ew", padx=(5, 0))
        else:
            if self._fmt_append2.winfo_manager():
                self._fmt_append2.grid_remove()
            self._fmt_copy2.grid_configure(columnspan=2, padx=0)
        if two:
            if self._fmt_btn.winfo_manager():
                self._fmt_btn.pack_forget()
            if not self._fmt_pair.winfo_manager():
                self._fmt_pair.pack(fill="x")
        else:
            if self._fmt_pair.winfo_manager():
                self._fmt_pair.pack_forget()
            if not self._fmt_btn.winfo_manager():
                self._fmt_btn.pack(fill="x")

    def _fit_format_box(self) -> None:
        """На низькому вікні поле введення й перегляд результату стискаються (мін. 30 px), щоб кнопки не
        виходили за край правої колонки; якщо й цього мало — швидкі фрази тимчасово згортаються (до закриття формату
        або збільшення вікна; збережене налаштування не змінюється)."""
        try:
            fmt_open = self._fmt_built and bool(self._fmt_box.winfo_manager())
            if not fmt_open:
                self._phr_no_auto = False
            if getattr(self, "_phr_auto", False) and not fmt_open:
                self._phr_auto = False                      # формат закрито — фрази знову розгорнуті
                self._apply_phrases_collapse()
            if not fmt_open:
                return
            s = self.scaling()
            right_h = self.right.winfo_height() / s
            if right_h < 200:                       # колонку ще не розкладено
                return
            n_out = 2 if self._fmt_preview2.winfo_manager() else 1
            overhead = (self._fmt_box.winfo_reqheight() / s - self._fmt_heights[0]
                        - n_out * self._fmt_heights[1])       # усе в блоці, крім полів (введення + 1–2 результати)
            room = (right_h - 52 - self.formats_slot.winfo_reqheight() / s - self.refund_box.winfo_reqheight() / s
                    - overhead - 22 - (28 if self.append_armed else 0))
            auto = getattr(self, "_phr_auto", False)
            if not auto and not self._phrases_collapsed and room < 60 and not getattr(self, "_phr_no_auto", False):
                self._phr_full_h = self.refund_box.winfo_reqheight() / s
                self._phr_auto = True
                self._apply_phrases_collapse()             # місця замало — фрази згортаються, кнопки формату видно
                return
            if auto and room - (getattr(self, "_phr_full_h", 0) - self.refund_box.winfo_reqheight() / s) >= 60:
                self._phr_auto = False
                self._apply_phrases_collapse()
                return
            h_in = int(max(30, min(72, room / (1 + n_out))))
            h_out = int(max(30, min(74, (room - h_in) / n_out)))
            if (h_in, h_out) != self._fmt_heights:
                self._fmt_heights = (h_in, h_out)
                self.fmt_input.configure(height=h_in)
                self.fmt_preview.configure(height=h_out)
                self.fmt_preview2.configure(height=h_out)
        except tk.TclError:
            pass

    @smooth
    def select_format(self, fid: str) -> None:
        """Формат відкривається лише кліком по ньому; повторний клік згортає. Зміна формату скасовує Append."""
        new = None if fid == self.sel_format else fid
        if new != self.sel_format:
            self._set_armed(False)
            self._clear_format_input()
        self.sel_format = new
        self._render_formats()
        if self.sel_format:
            self._update_format_preview()          # з порожнім полем — одразу значення з історії буфера
        self.right.update_idletasks()
        self._fit_format_box()
        if self.sel_format:
            self.fmt_input.focus_set()

    def _collapse_format(self) -> None:
        """Згортає формат: без вибраного формату, без Append, з порожнім полем (при старті/ховання/зміна папки)."""
        self._clear_refunds()
        if self.sel_format is None and not self.append_armed and not self._fmt_built:
            return
        had = self.sel_format is not None
        self.sel_format = None
        self._set_armed(False)
        self._clear_format_input()
        if had:
            self._render_formats()

    def _sync_submit_label(self) -> None:
        if not self._fmt_built:
            return
        self._fmt_btn.configure(text="Копіювати і сховати" if self.settings["autohide"] else "Копіювати")

    def _in_format_input(self, event) -> bool:
        return self._fmt_built and getattr(event, "widget", None) is self._fmt_input._textbox

    def _on_format_return(self, event) -> str | None:
        if event.state & ALT_MASK:      # Alt+Enter — результат форматування + обрані швидкі фрази
            self.submit_with_phrases()
            return "break"
        if event.state & 0x1:           # Shift+Enter — звичайний новий рядок
            return None
        self.submit_format()
        return "break"

    def _on_return(self, event) -> None:
        if self._in_format_input(event) or self._picking():     # на сторінці вибору папки записів не видно
            return
        if self.sel_id:
            self.copy_item(self.sel_id)

    def _typed(self) -> str:
        return self.fmt_input.get("1.0", "end-1c") if self._fmt_built else ""

    def _format_input(self, fmt: dict, which: int = 1) -> str:
        """Що форматувати. Є текст у полі — він (і лише для першого вікна результату; друге тоді неактивне).
        Поле порожнє: перше вікно — ОДНЕ останнє числове значення з буфера, друге — УСІ останні числові значення
        (кілька записів поспіль і кілька чисел в одному записі через «,», «.», «;», «:» чи пробіл)."""
        raw = self._typed()
        if raw.strip():
            return raw if which == 1 else ""
        if fmt.get("type") in SINGLE_RESULT_FORMATS:     # «Added cards»: усі останні записи з 4 цифр, вікно одне
            return ", ".join(recent_four_digit_entries(self._history_texts())) if which == 1 else ""
        nums = recent_numbers(self._history_texts(), 1 if which == 1 else MAX_RECENT_NUMBERS)
        return ", ".join(nums)

    def _format_result(self, which: int = 1) -> str:
        fmt = self.preset.format(self.sel_format) if self.sel_format else None
        if not fmt or not self._fmt_built:
            return ""
        return apply_format(fmt["type"], self._format_input(fmt, which))

    def _update_format_preview(self) -> None:
        out = self._format_result()
        self._set_preview(out)
        typed = bool(self._typed().strip())
        self._set_preview2("" if typed else self._format_result(2), active=not typed)
        fmt = self.preset.format(self.sel_format) if self.sel_format else None
        if fmt and self._fmt_built:
            self.fmt_title.configure(text=fmt["name"] + ("   ·  значення з історії буфера" if not typed and out else ""))
        if self.append_armed and self.armed_src != "refund":
            if typed and self.armed_src == "format_all":
                self._set_armed(False)                  # друге вікно стало неактивним — його Append знімається
            else:
                self._refresh_banner(self._armed_result())

    def _set_preview(self, text: str) -> None:
        if getattr(self, "_prev1", None) == text:      # configure ctk-поля = повне перемалювання: лише коли є що міняти
            return
        self._prev1 = text
        self.fmt_preview.configure(state="normal")
        self.fmt_preview.delete("1.0", "end")
        if text:
            self.fmt_preview.insert("1.0", text)
        self.fmt_preview.configure(state="disabled")

    def _set_preview2(self, text: str, active: bool = True) -> None:
        """Друге вікно результату: неактивне (сіре, кнопки вимкнено), коли в поле введення щось вставлено."""
        if not self._fmt_built:
            return
        box = self._fmt_preview2
        sig = (text, active, self.append_armed and self.armed_src == "format_all", self._dark)
        if getattr(self, "_prev2", None) == sig:
            return
        self._prev2 = sig
        box.configure(state="normal")
        box.delete("1.0", "end")
        if text:
            box.insert("1.0", text)
        elif not active:
            box.insert("1.0", "Неактивне — використовується текст із поля введення (результат — у першому вікні)")
        box.configure(state="disabled", text_color=TEXT if active else FAINT,
                      fg_color=INPUT if active else PANEL)
        self._fmt_lbl2.configure(fg=self.col(MUTED if active else FAINT))
        ready = active and bool(text)
        for b in (self._fmt_copy2, self._fmt_append2):
            b.configure(state="normal" if ready else "disabled")
        self._fmt_copy2.configure(fg_color=ACCENT if ready else BTN2, text_color="#ffffff" if ready else FAINT)
        if not (self.append_armed and self.armed_src == "format_all"):
            self._fmt_append2.configure(text_color=TEXT if ready else FAINT)

    def _clear_format_input(self) -> None:
        if not self._fmt_built:
            return
        if self.fmt_input.get("1.0", "end-1c"):
            self.fmt_input.delete("1.0", "end")
        self._set_preview("")
        self._set_preview2("")

    def submit_format(self, which: int = 1) -> None:
        """Copy: результат форматування (перше вікно; which=2 — друге, «усі останні значення») → буфер обміну;
        поле вводу очищується; вікно ховається."""
        fmt = self.preset.format(self.sel_format) if self.sel_format else None
        if not fmt:
            return
        out = self._format_result(which)
        if not out:
            self.set_status("Не знайдено жодного числа — нічого копіювати")
            return
        self.copy_to_clipboard(out)
        self.append_armed = False
        self._finish_pick("✓ Скопійовано: " + clip(out, 60), self._after_format_pick)

    @smooth
    def _after_format_pick(self, src: str = "format") -> None:
        """Після копіювання чистимо лише те джерело, з якого копіювали (поле формату або швидкі фрази). Скопійовано
        з форматування — воно закривається, а швидкі фрази розгортаються назад."""
        self._set_armed(False)
        if src == "refund":
            self._clear_refunds()
            return
        if src == "clip":
            self._clear_clip_sel()
            self._sync_clip_buttons()
            return
        self._clear_format_input()
        if self.sel_format is not None:
            self._collapse_format()
            try:
                self.right.update_idletasks()
            except tk.TclError:
                pass
            self._fit_format_box()

    # -- режим Append: допис результату форматування до вибраного запису -----------------------------
    def arm_append(self, which: int = 1) -> None:
        """Кнопка «Append» (which=2 — «Append усі» під другим вікном): вмикає режим «заряджено» (повторне натискання
        — скасовує). Далі клік по запису копіює «текст запису + результат» (сам запис не змінюється) і ховає вікно."""
        src = "format_all" if which == 2 else "format"
        if self.append_armed and self.armed_src == src:
            self._set_armed(False)
            self.set_status("Режим Append скасовано")
            return
        fmt = self.preset.format(self.sel_format) if self.sel_format else None
        if not fmt or "append" not in format_actions(fmt["type"]):
            return
        out = self._format_result(which)
        if not out:
            self.set_status("Введіть номери карток — поки немає що дописувати")
            return
        self._set_armed(True, src)
        self._refresh_banner(out)
        self.set_status("Append: клікніть запис — результат буде дописано в його кінець (Esc — скасувати)", 9000)

    def _set_armed(self, on: bool, src: str | None = None) -> None:
        self.append_armed = on
        self.armed_src = src if on else None
        if on and src == "refund" and self._fmt_built:
            on_fmt = False
        else:
            on_fmt = on
        if hasattr(self, "refund_append"):
            if on and src == "refund":
                self.refund_append.configure(fg_color=ARMED, hover_color=ARMED, border_color=ARMED,
                                             text_color=("#ffffff", "#1b1b1b"))
            elif self.refund_append.cget("state") == "normal":
                self.refund_append.configure(fg_color=BTN2, hover_color=BTN2_HOVER, border_color=BTN2, text_color=TEXT)
            else:
                self.refund_append.configure(fg_color=BTN2, border_color=BTN2)
        if self._fmt_built:
            for btn, bsrc in ((self._fmt_append, "format"), (self._fmt_append2, "format_all")):
                if on_fmt and src == bsrc:
                    btn.configure(fg_color=ARMED, hover_color=ARMED, border_color=ARMED,
                                  text_color=("#ffffff", "#1b1b1b"))
                else:
                    btn.configure(fg_color=BTN2, hover_color=BTN2_HOVER, border_color=BTN2,
                                  text_color=TEXT if (btn is self._fmt_append or btn.cget("state") == "normal")
                                  else FAINT)
            if on_fmt:
                if not self._fmt_armed_hint.winfo_manager():
                    self._fmt_armed_hint.pack(fill="x", padx=16, pady=(0, 8))
            elif self._fmt_armed_hint.winfo_manager():
                self._fmt_armed_hint.pack_forget()
        if on:
            if not self.armed_banner.winfo_manager():
                self.armed_banner.pack(fill="x", padx=18, pady=(0, 6), before=self.cards._parent_frame)
        elif self.armed_banner.winfo_manager():
            self.armed_banner.pack_forget()

    def _refresh_banner(self, result: str) -> None:
        self.armed_label.configure(
            text="Режим Append — клікніть запис: до нього допишеться\n«" + clip(result, 90) + "»  (Esc — скасувати)"
            if result else "Режим Append — клікніть запис (поле введення порожнє)  ·  Esc — скасувати")

    def _sync_banner(self) -> None:
        """Банер угорі: колір відкритої папки (як у її рядку ліворуч), для історії — нейтральний."""
        cat = None if (self._is_history() or self._picking()) else \
            self.preset.category(self.view)
        color = cat["color"] if cat else None
        _fill, _hover, sel, border = row_colors(color)
        sig = (color, self._dark)
        if getattr(self, "_banner_sig", None) == sig:          # configure ctk-фрейму = перемалювання — лише при зміні
            return
        self._banner_sig = sig
        bg = self.col(sel)
        self.banner.configure(fg_color=sel, border_color=border)
        self.banner_bar.configure(bg=self.col(color or NEUTRAL))
        self.banner_mid.configure(bg=bg)
        for w, fg in ((self.title_lbl, TEXT), (self.count_lbl, MUTED), (self.keys_lbl, MUTED)):
            w.configure(bg=bg, fg=self.col(fg))

    def _fit_banner(self) -> None:
        """Підказка клавіш праворуч ховається, якщо не влазить поруч із назвою по центру."""
        try:
            w = self.banner.winfo_width()
            if w <= 1:
                return
            mid_right = w / 2 + self.banner_mid.winfo_reqwidth() / 2
            keys_left = w - 14 - self.keys_lbl.winfo_reqwidth()
            fits = mid_right + 16 <= keys_left
            shown = bool(self.keys_lbl.winfo_manager())
            if fits and not shown:
                self.keys_lbl.grid()
            elif not fits and shown:
                self.keys_lbl.grid_remove()
            self.banner_mid.lift()
        except tk.TclError:
            pass

    def _view_name(self) -> str:
        if self._is_history():
            return "Історія буфера"
        return self.preset.category_path(self.view) if self.preset.category(self.view) else ""

    def _query(self) -> str:
        return self._search_text

    def _collect(self) -> list[dict]:
        q = self._query()
        if self._is_history():
            return self.history.view(q)
        items = self.preset.snippets(self.view, q) if q.strip() else self.preset.folder_items(self.view)
        if (self.preset.category(self.view) or {}).get("no_colors"):     # «Вимкнути кольори»: лише показ
            items = [i if "folder" in i else dict(i, color=None, border=None) for i in items]
        return items

    def render_list(self, scroll_top: bool = False) -> None:
        if self._defer(scroll_top):
            return
        self._render_list_now(scroll_top)

    # -- список записів: інкрементально і порціями --------------------------------------
    # Картки, що вже існують, лишаються (оновлюються лише змінені); нові з'являються так: перші
    # FIRST_CHUNK — одразу (вистачає на перший екран), решта — порціями між подіями. Тому вікно
    # з'являється миттєво, а пошук/зміна кольору/видалення не перебудовують усе з нуля.
    def _render_list_now(self, scroll_top: bool = False) -> None:
        self.render_count += 1
        if hasattr(self, "_usable0"):                        # історія й папки резервують різну ширину справа
            self._apply_wrap_values(*self._wrap_for(self._usable0 - self._sb_cur))
        if self._chunk_job is not None:
            self.root.after_cancel(self._chunk_job)
            self._chunk_job = None
        self._todo = []
        canvas = self.cards._parent_canvas
        y = canvas.yview()[0]
        keep_pos = not scroll_top and y > 0.001
        self.shown = self._collect()
        if self.sel_id not in {i["id"] for i in self.shown}:
            self.sel_id = self.shown[0]["id"] if self.shown else None
        if self.checked:                       # галочки є лише в історії і лише для наявних записів
            self.checked = (self.checked & {i["id"] for i in self.history.items}) if self._is_history() else set()

        self._sync_title()
        self._sync_banner()
        self._layout_header()

        cells = self._cells_on()
        visible = self.shown if cells else self.shown[: self.limit]    # у сітці клітинок — усі плитки одразу
        self._order = ids = [i["id"] for i in visible]
        if cells:
            self._compute_cells(visible)
        keep = set(ids)
        rich = {i["id"]: bool(card_style(i)) for i in visible}
        for iid in [k for k, c in self._card_objs.items() if k not in keep or c.rich != rich.get(k)]:
            self._retire(self._card_objs.pop(iid))
            self._cards.pop(iid, None)
            self._card_border.pop(iid, None)
        if self._empty_box is not None:
            self._empty_box.destroy()
            self._empty_box = None
        if self._more_btn is not None:
            self._more_btn.destroy()
            self._more_btn = None
        for it in visible:
            card = self._card_objs.get(it["id"])
            if card:
                card.sync(it)
                card.set_checked(it["id"] in self.checked)
                self._card_border[it["id"]] = card.border
        have = [i for i in ids if i in self._card_objs]
        if self.rec_tiles:
            self._packed = have
            self._regrid_cards(cells_ready=cells)
        else:
            if self._cell_ph:
                self._sync_cells()                 # рамки клітинок (grid) — геть до pack карток
            if [i for i in self._packed if i in self._card_objs] != have or len(self._packed) != len(have):
                for iid in self._packed:
                    if iid in self._card_objs:
                        self._card_objs[iid].frame.pack_forget()
                for iid in have:
                    self._card_objs[iid].frame.pack(fill="x", padx=self._card_pad, pady=4)
            self._packed = have
        if not self.shown:
            self._empty_state()
        if cells:
            est = self._cell_rows() * (self._rec_tile_h + 12) + 40
        elif self.rec_tiles:
            est = -(-len(visible) // self._rec_cols) * (self._rec_tile_h + 12) + 40
        else:
            est = len(visible) * CARD_EST_H + 40
        need_bar = self._predict_scrollbar(self.cards, est)
        self._set_scroll_space(need_bar, SCROLLBAR_W)

        self._todo = [it for it in visible if it["id"] not in self._card_objs]
        # при збереженій позиції прокрутки висоту потрібно знати одразу — тоді малюємо все (це рідкісний випадок)
        self._create_cards(len(self._todo) if keep_pos else FIRST_CHUNK)
        if scroll_top or not keep_pos:
            canvas.yview_moveto(0)
        else:
            self.cards.update_idletasks()
            canvas.yview_moveto(y)
        self._finish_pending = True
        if self._todo:
            if not self._hold_chunks:
                self._chunk_job = self.root.after(1, self._chunk_step)
        else:
            self._finish_render()

    def _regrid_cards(self, cells_ready: bool = False) -> None:
        """Плитки: розставляє вже створені картки за номером у списку, виставляє висоту й рівні колонки.
        cells_ready — клітинки щойно пораховано (_render_list_now), вдруге не рахуємо."""
        cols = self._rec_cols
        for c in range(5):
            self.cards.grid_columnconfigure(c, weight=1 if c < cols else 0, uniform="rectile" if c < cols else "")
        cells = self._cells_on()
        if cells and not cells_ready:
            order = set(self._order)                   # множина — один раз, а не на кожен запис (було O(n²))
            self._compute_cells([i for i in self.shown if i["id"] in order])
        for i, iid in enumerate(self._order):
            card = self._card_objs.get(iid)
            if card is None:
                continue
            card.set_tile_h(self._rec_tile_h)
            r, c = self._cell_of[iid] if cells and iid in self._cell_of else (i // cols, i % cols)
            card.frame.grid(row=r, column=c, padx=6, pady=6, sticky="nsew")
        self._sync_cells()
        self._sync_card_lens()

    # -- сітка клітинок: плитки записів стоять на своїх місцях (режим «спочатку папка») --------------------
    def _cells_on(self) -> bool:
        """Вільна сітка клітинок: режим «спочатку папка», записи плитками, папка (не історія), без фільтра."""
        return self.folder_first and self.rec_tiles and not self._is_history() and not self._query().strip()

    def _compute_cells(self, items: list[dict]) -> None:
        """Клітинка кожної плитки: збережена (якщо вміщається в поточну кількість колонок і не зайнята),
        решта — у перші вільні клітинки по порядку."""
        cols = max(1, self._rec_cols)
        out: dict[str, tuple[int, int]] = {}
        taken: dict[tuple[int, int], str] = {}
        for it in items:
            cell = it.get("cell")
            if cell and cell[1] < cols and tuple(cell) not in taken:
                rc = (int(cell[0]), int(cell[1]))
                out[it["id"]], taken[rc] = rc, it["id"]
        pos = 0
        for it in items:
            if it["id"] in out:
                continue
            while (pos // cols, pos % cols) in taken:
                pos += 1
            rc = (pos // cols, pos % cols)
            out[it["id"]], taken[rc] = rc, it["id"]
            pos += 1
        self._cell_of, self._cell_taken = out, taken

    def _cell_rows(self) -> int:
        last = max((r for r, _ in self._cell_of.values()), default=-1)
        try:
            vis = int(self.cards._parent_canvas.winfo_height() / ((self._rec_tile_h + 12) * self.scaling()))
        except (tk.TclError, AttributeError):
            vis = 0
        return max(last + 1 + CELL_EXTRA_ROWS, vis)

    def _sync_cells(self) -> None:
        """Рамки порожніх клітинок (ледь помітні): видно, куди можна поставити плитку."""
        want: set[tuple[int, int]] = set()
        if self._cells_on() and self.shown:
            cols = self._rec_cols
            for r in range(self._cell_rows()):
                for c in range(cols):
                    if (r, c) not in self._cell_taken:
                        want.add((r, c))
        for rc in [k for k in self._cell_ph if k not in want]:
            self._cell_ph.pop(rc).destroy()
        s = self.scaling()
        h, pad = int(self._rec_tile_h * s), int(6 * s)
        same_h = h == getattr(self, "_cell_ph_h", None)     # висота наявних рамок уже та — не питаємо кожну (cget)
        self._cell_ph_h = h
        for rc in sorted(want - self._cell_ph.keys()) if same_h else sorted(want):
            ph = self._cell_ph.get(rc)
            if ph is None:
                ph = self._cell_ph[rc] = tk.Frame(self.cards, bg=self.col(PANEL), height=h, highlightthickness=1,
                                                  highlightbackground=self.col(CELL_LINE))
                ph.grid(row=rc[0], column=rc[1], padx=pad, pady=pad, sticky="nsew")
            elif int(ph.cget("height")) != h:
                ph.configure(height=h)

    def _cell_at(self, x: int, y: int) -> tuple[int, int] | None:
        """Клітинка сітки під курсором (зокрема порожня й нижче останнього ряду)."""
        canvas = self.cards._parent_canvas
        if not self._inside(canvas, x, y):
            return None
        try:
            c, r = self.cards.grid_location(x - self.cards.winfo_rootx(), y - self.cards.winfo_rooty())
        except tk.TclError:
            return None
        if r < 0 or c < 0 or c >= self._rec_cols:
            return None
        return (min(r, self._cell_rows() + CELL_EXTRA_ROWS), c)

    def _mark_cell(self, rc: tuple[int, int] | None, on: bool) -> None:
        ph = self._cell_ph.get(rc) if rc else None
        if ph is not None:
            try:
                ph.configure(highlightthickness=2 if on else 1,
                             highlightbackground=self.col(ACCENT if on else CELL_LINE))
            except tk.TclError:
                pass

    def _move_to_cell(self, iid: str, rc: tuple[int, int]) -> bool:
        """Ставить плитку в клітинку; зайнята клітинка — плитки міняються місцями. Зберігає всю розкладку папки."""
        old = self._cell_of.get(iid)
        if old is None or old == rc:
            return False
        other = self._cell_taken.get(rc)
        # плитки, чия збережена клітинка — правіше, ніж є колонок у вузькому вікні, стоять тимчасово в першій вільній:
        # їхнє справжнє місце не перезаписуємо (у ширшому вікні вони повернуться туди)
        wide = {i["id"] for i in self.shown if i.get("cell") and i["cell"][1] >= self._rec_cols}
        cells = {k: v for k, v in self._cell_of.items() if k not in wide or k in (iid, other)}
        cells[iid] = rc
        if other is not None and other != iid:
            cells[other] = old
        self.preset.set_snippet_cells(cells)
        return True

    def _nav_cells(self, k: str, edges: bool = True) -> None:
        """Alt+W/A/S/D у сітці клітинок: W/S — до найближчої заповненої клітинки в тому ж стовпчику (немає — стоїмо);
        A/D — у тому ж ряду, а якщо там порожньо — до найближчої плитки лівіше/правіше в інших рядах.
        edges=False (стрілки) — з краю нікуди не переходимо (ні до папок, ні в праву колонку)."""
        cur = self._cell_of.get(self.sel_id)
        if cur is None and edges and k in ("a", "d"):
            # нічого ще не вибрано — як у списку й звичайних плитках: Alt+A — до папок, Alt+D — у праву колонку
            self.back_to_folders() if k == "a" else self._nav_enter_right()
            return
        if cur is None:
            first = min(self._cell_of.items(), key=lambda kv: kv[1], default=None)
            if first:
                self._select_card(first[0])
            return
        cr, cc = cur
        if k in ("w", "s"):
            # строго в тому ж стовпчику: найближча заповнена клітинка вище/нижче (порожні пропускаються);
            # немає — лишаємось на місці (у сусідній стовпчик — лише Alt+A / Alt+D)
            cand = [(abs(r - cr), 0, iid) for iid, (r, c) in self._cell_of.items()
                    if c == cc and (r < cr if k == "w" else r > cr)]
        else:
            # A/D: спершу той самий ряд; якщо там порожньо — найближча плитка лівіше/правіше в БУДЬ-ЯКОМУ ряду
            # (найменша різниця стовпчиків, потім рядків); лише якщо в цьому напрямку плиток немає зовсім —
            # до папок (A) чи у швидкі фрази (D)
            side = [(r, c, iid) for iid, (r, c) in self._cell_of.items() if (c < cc if k == "a" else c > cc)]
            cand = [(abs(c - cc), 0, iid) for r, c, iid in side if r == cr] or \
                   [(abs(c - cc), abs(r - cr), iid) for r, c, iid in side]
        if cand:
            self._select_card(min(cand)[2])
        elif k == "a" and edges:
            self.back_to_folders()
        elif k == "d" and edges:
            self._nav_enter_right()

    def _select_card(self, iid: str) -> None:
        self.sel_id = iid
        self._highlight_selection()
        card = self._card_objs.get(iid)
        if card is not None:
            self._ensure_visible_in(self.cards, card.frame)

    def _place_extra(self, widget, **kw) -> None:
        """«Показати ще…» і порожній стан: у плитках — окремий рядок сітки, у списку — pack."""
        if self.rec_tiles:
            widget.grid(row=5000, column=0, columnspan=5, sticky="ew", pady=kw.get("pady", 6))
        else:
            widget.pack(**kw)

    # Раніше кожне відкриття папки знищувало всі картки й створювало нові (≈10 віджетів на картку) — головна причина
    # «лагів». Тепер картки, що зникли з показу, чекають тут і отримують текст та колір наступного запису.
    POOL = 60

    def _retire(self, card: Card) -> None:
        lens = self._clens
        if lens is not None and lens.iid == card.iid:
            self._hide_card_lens()
        try:
            if card.folder is not None:                 # картки підпапок — рідкісні, без повторного використання
                card.destroy()
                return
            card.unflash()
            card.hover_off()
            card.set_selected(False)
            if card.tile:
                card.frame.grid_forget()
                card.frame.grid_propagate(False)        # grid_forget скидає і це: плитка стискалась би до вмісту
            else:
                card.frame.pack_forget()
        except tk.TclError:
            card.destroy()
            return
        old = self._pool.pop(card.iid, None)
        if old is not None:
            old.destroy()
        self._pool[card.iid] = card
        while len(self._pool) > self.POOL:
            self._pool.pop(next(iter(self._pool))).destroy()

    def _drop_pool(self) -> None:
        for card in self._pool.values():
            card.destroy()
        self._pool.clear()

    def _reuse(self, it: dict, wrap_px: int) -> Card | None:
        """Готова картка для запису: його власна (папку вже відкривали) або будь-яка такої ж будови."""
        if it.get("folder") is not None:
            return None
        rich, check = bool(card_style(it)), self._is_history()

        def fits(c: Card) -> bool:
            return c.tile == self.rec_tiles and c.rich == rich and bool(c.check) == check
        own = self._pool.get(it["id"])
        key = it["id"] if own is not None and fits(own) else next((k for k, c in self._pool.items() if fits(c)), None)
        if key is None:
            return None
        card = self._pool.pop(key)
        try:
            if key != it["id"]:
                card.retarget(it["id"])
            if int(str(card.body.cget("wraplength"))) != wrap_px:
                card.body.configure(wraplength=wrap_px)
            card.sync(it)
            tile_w = getattr(self, "_rec_tile_w", 10)
            if card.tile and card.frame.cget("width") != tile_w:      # одразу потрібна ширина — малюється один раз
                _ctk_resize(card.frame, tile_w)
            card.set_tile_h(self._rec_tile_h)
            card.set_checked(it["id"] in self.checked)
            card.set_selected(it["id"] == self.sel_id)
            if card.tile:
                card._off = 0
                card._sync_hint()
        except tk.TclError:
            card.destroy()
            return None
        return card

    def _create_cards(self, n: int) -> None:
        if not self._todo or n <= 0:
            return
        wrap_px = int(self._wrap * self.scaling())
        for _ in range(min(n, len(self._todo))):
            it = self._todo.pop(0)
            iid = it["id"]
            card = self._reuse(it, wrap_px) or Card(
                self, self.cards, it, self._card_pad, wrap_px, selected=iid == self.sel_id,
                checkable=self._is_history(), checked=iid in self.checked, tile=self.rec_tiles)
            self._card_objs[iid] = card
            self._cards[iid] = card.frame
            self._card_border[iid] = card.border
            idx = self._order.index(iid)
            if self.rec_tiles:                     # плитки: клітинка сітки за номером у списку (або вільна клітинка)
                cell = self._cell_of.get(iid) if self._cells_on() else None
                r, c = cell if cell else (idx // self._rec_cols, idx % self._rec_cols)
                card.frame.grid(row=r, column=c, padx=6, pady=6, sticky="nsew")
                continue
            # список: ставимо ПЕРЕД найближчою наступною вже створеною карткою
            nxt = next((self._card_objs[j].frame for j in self._order[idx + 1:] if j in self._card_objs), None)
            card.frame.pack(fill="x", padx=self._card_pad, pady=4, **({"before": nxt} if nxt is not None else {}))
        self._packed = [i for i in self._order if i in self._card_objs]
        self._wrap_labels = [self._card_objs[i].body for i in self._packed]

    def _chunk_step(self) -> None:
        self._chunk_job = None
        self._create_cards(NEXT_CHUNK)
        if self._todo:
            self._chunk_job = self.root.after(1, self._chunk_step)
        else:
            self._finish_render()

    def _finish_render(self) -> None:
        self._finish_pending = False
        self._wrap_labels = [self._card_objs[i].body for i in self._order if i in self._card_objs]
        if len(self.shown) > self.limit and self._more_btn is None and not self._cells_on():
            more = len(self.shown) - self.limit
            self._more_btn = ctk.CTkButton(self.cards, text=f"Показати ще ({more})", height=34, corner_radius=10,
                                           fg_color=BTN2, hover_color=BTN2_HOVER, text_color=TEXT,
                                           font=self.f.body, command=self._show_more)
            self._place_extra(self._more_btn, pady=8)
        self._highlight_selection()
        self.root.after_idle(self._sync_scrollbars)

    def _show_more(self) -> None:
        self.limit += PAGE
        self.render_list()

    # -- шапка історії: «Очистити», «Об'єднати і копіювати (N)», рядок вибору -----------------------
    def _sync_folder_tools(self) -> None:
        """Шапка відкритої папки: «Вимкнути / Увімкнути кольори», «Очистити кольори» і рядок підпапок."""
        cat = self.preset.category(self.view)
        on = cat is not None
        if on != self._folder_tools_on:
            self._folder_tools_on = on
            for w in (self.colors_off_btn, self.colors_clear_btn):
                if w.winfo_manager():
                    w.pack_forget()
            if on:
                self.colors_off_btn.pack(side="right", padx=(0, 8), after=self.hide_folder_cb)
                self.colors_clear_btn.pack(side="right", padx=(0, 8), after=self.colors_off_btn)
        # вузька панель: підписи коротші — інакше крайня кнопка обрізалась
        room = 2 if self._mid_w >= 870 else 1 if self._mid_w >= 755 else 0
        hide = "Сховати форматування й фрази" if room == 2 else "Сховати формати" if room else "Лише записи"
        if self.hide_folder_cb.cget("text") != hide:
            self.hide_folder_cb.configure(text=hide)
            self.back_btn.configure(width=112 if room else 92)
        if on:
            txt = ("Увімк" if cat.get("no_colors") else "Вимк") + ("нути кольори" if room else ". кольори")
            clear, w1, w2 = ("Очистити кольори", 150, 140) if room else ("Очист. кольори", 112, 112)
            if self.colors_off_btn.cget("text") != txt:
                self.colors_off_btn.configure(text=txt, width=w1)
            if self.colors_clear_btn.cget("text") != clear:
                self.colors_clear_btn.configure(text=clear, width=w2)
    @smooth
    def toggle_folder_colors(self) -> None:
        cat = self.preset.category(self.view)
        if cat and self.preset.set_category_no_colors(self.view, not cat.get("no_colors")):
            self._rec_sig = None
            self.render()
            self.set_status("Кольори записів у цій папці вимкнено (самі кольори збережено)" if cat.get("no_colors")
                            else "Кольори записів у цій папці увімкнено", 4000)

    def on_clear_colors(self) -> None:
        cat = self.preset.category(self.view)
        if not cat or not cat["snippets"]:
            return
        if not messagebox.askyesno(APP_NAME, f"Поставити білий колір усім записам папки «{cat['name']}» "
                                             f"({len(cat['snippets'])})?", parent=self.root):
            return
        n = self.preset.clear_colors(self.view)
        self._rec_sig = None
        self.render()
        self.set_status(f"✓ Колір усіх записів ({n}) — білий", 4000)

    def on_new_subfolder(self, parent_id: str) -> dict | None:
        parent = self.preset.category(parent_id)
        if not parent or parent_id == PHRASES_ID:
            return None
        name = TextDialog(self, "Нова підпапка", f"Назва підпапки в «{parent['name']}»:").run()
        if name is None:
            return None
        cat = self.preset.add_category(name, parent=parent_id)
        if not cat:
            messagebox.showinfo(APP_NAME, "Порожня назва або така папка вже існує.", parent=self.root)
            return None
        self.render()
        self.set_status(f"✓ Підпапку «{cat['name']}» створено — перетягніть у неї записи", 5000)
        return cat

    def _layout_header(self) -> None:
        """Розкладає кнопки шапки (порядок справа наліво: перемикач вигляду, «Очистити історію», «Об'єднати і
        копіювати») і рядок вибору «Вибрати все / Вибрано: N» під нею. В історії «Об'єднати» видно ЗАВЖДИ, але вона
        неактивна, поки не відмічено хоча б 2 записи. У вузькій панелі ця кнопка йде в рядок вибору."""
        self._sync_folder_tools()
        in_hist = self._is_history()
        n = len(self.checked)
        wide = self._mid_w >= WIDE_HEADER
        can = n >= 2
        # викликається на кожен render і зміну ширини: configure ctk-кнопки = повне перемалювання, а pack_forget/pack —
        # перерозкладка шапки, тож усе це — лише коли щось справді змінилось
        packed = (bool(self.clear_btn.winfo_manager()), bool(self.merge_btn.winfo_manager()))
        if packed != (in_hist, in_hist and wide):
            for w in (self.clear_btn, self.merge_btn):
                if w.winfo_manager():
                    w.pack_forget()
            if in_hist:
                self.clear_btn.pack(side="right", padx=(0, 8))
                if wide:
                    self.merge_btn.pack(side="right", padx=(0, 8))
        label = f"Об'єднати і копіювати ({n})" if n else "Об'єднати і копіювати"
        if getattr(self, "_merge_sig", None) != (label, can):
            self._merge_sig = (label, can)
            for btn in (self.merge_btn, self.merge_btn2):
                btn.configure(text=label, state="normal" if can else "disabled",
                              fg_color=ACCENT if can else BTN2, text_color="#ffffff" if can else FAINT)
        if in_hist:
            empty = not self.history.items
            if getattr(self, "_clear_sig", None) != empty:
                self._clear_sig = empty
                self.clear_btn.configure(state="disabled" if empty else "normal",
                                         border_color=FAINT if empty else DANGER)
        # рядок вибору під шапкою
        if in_hist:
            all_on = bool(self.shown) and all(i["id"] in self.checked for i in self.shown)
            sel_text = "Зняти вибір" if all_on else "Вибрати все"
            if getattr(self, "_sel_all_text", None) != sel_text:
                self._sel_all_text = sel_text
                self.sel_all_btn.configure(text=sel_text)
            count_text = f"Вибрано: {n}" if n else ""
            if self.sel_count.cget("text") != count_text:
                self.sel_count.configure(text=count_text)
            if bool(self.merge_btn2.winfo_manager()) != (not wide):
                if self.merge_btn2.winfo_manager():
                    self.merge_btn2.pack_forget()
                if not wide:
                    self.merge_btn2.pack(side="right")
            if not self.sel_bar.winfo_manager():
                self.sel_bar.pack(fill="x", padx=18, pady=(0, 6), before=self.cards._parent_frame)
        elif self.sel_bar.winfo_manager():
            self.sel_bar.pack_forget()

    def toggle_check(self, iid: str) -> None:
        """Галочка біля запису історії: вибір кількох значень (клік по картці при цьому не копіює)."""
        if iid in self.checked:
            self.checked.discard(iid)
        else:
            self.checked.add(iid)
        card = self._card_objs.get(iid)
        if card:
            card.set_checked(iid in self.checked)
        if self._clens is not None and self._clens.iid == iid:
            self._clens.set_checked(iid in self.checked)
        self._layout_header()

    def toggle_check_all(self) -> None:
        ids = [i["id"] for i in self.shown]
        if ids and all(i in self.checked for i in ids):
            self.checked.difference_update(ids)
        else:
            self.checked.update(ids)
        for iid, card in self._card_objs.items():
            card.set_checked(iid in self.checked)
        self._layout_header()

    def clear_checked(self) -> None:
        if self.checked:
            self.checked.clear()
            for card in self._card_objs.values():
                card.set_checked(False)
            self._layout_header()

    def merge_checked(self, anchor=None) -> None:
        """«Об'єднати і копіювати»: при ≥ 2 відмічених записах історії відкриває меню варіантів склеювання
        (реєстр MERGE_ACTIONS у formats.py): Suspicious cards / Test cards / просто об'єднати."""
        if len(self._checked_texts()) < 2:
            self.set_status("Відмітьте галочками щонайменше 2 записи в історії")
            return
        m = self._new_menu()
        for aid, label, _tpl in MERGE_ACTIONS:
            m.add_command(label, lambda a=aid: self.merge_with(a), icon="⊕" if aid == "plain" else "❯")
        btn = anchor or (self.merge_btn if self.merge_btn.winfo_manager() else self.merge_btn2)
        self._popup(m, btn.winfo_rootx(), btn.winfo_rooty() + btn.winfo_height() + 4)

    def _checked_texts(self) -> list[str]:
        """Тексти відмічених записів історії у хронологічному порядку (від старішого до новішого)."""
        return [it["text"] for it in reversed(self.history.items) if it["id"] in self.checked]   # історія: найновіші — першими

    def merge_with(self, action_id: str) -> None:
        texts = self._checked_texts()
        out = apply_merge(action_id, texts)
        if len(texts) < 2 or not out:
            self.set_status("Відмітьте галочками щонайменше 2 записи в історії")
            return
        self.copy_to_clipboard(out)
        self.checked = set()
        self._finish_pick(f"✓ Об'єднано {len(texts)} і скопійовано: " + clip(out.replace("\n", " "), 60),
                          self._after_merge)

    def _after_merge(self) -> None:
        for card in self._card_objs.values():
            card.set_checked(False)
        self._layout_header()

    def _empty_state(self) -> None:
        if self._query().strip():
            title, text = "Нічого не знайдено", "Спробуйте інший запит або очистіть пошук (Esc)."
        elif self._is_history():
            title = "Історія порожня"
            text = ("Скопіюйте будь-який текст — він з'явиться тут.\n"
                    "Потрібні записи перетягніть мишею в категорію, щоб зберегти їх у пресеті.")
        elif not self.preset.categories:
            title, text = "Створіть першу категорію", "Натисніть «＋ Нова» ліворуч."
        else:
            title = "У цій категорії ще порожньо"
            # у режимі «спочатку папка» історія й папка не видно разом — перетягнути нема звідки
            text = ("Натисніть «＋ Додати» або збережіть запис з історії буфера: «⋯» → «Зберегти в категорію»."
                    if self.folder_first else
                    "Натисніть «＋ Додати» або перетягніть сюди запис з історії буфера.")
        box = self._empty_box = ctk.CTkFrame(self.cards, fg_color="transparent")
        self._place_extra(box, fill="x", pady=70)
        ctk.CTkLabel(box, text=title, text_color=TEXT, font=self.f.bold).pack()
        ctk.CTkLabel(box, text=text, text_color=MUTED, font=self.f.body, justify="center",
                     wraplength=max(200, self._wrap)).pack(pady=(6, 0))

    def _on_mid_resize(self, event: tk.Event) -> None:
        # bind() у CTkFrame вішається на його внутрішнє полотно, тож event.widget — це _canvas, а не сам фрейм
        if event.widget not in (self.mid, getattr(self.mid, "_canvas", None)):
            return
        mid_w = int(event.width / self.scaling())
        if abs(mid_w - self._mid_w) < 2 and self._wrap_job is None and self._first_map_done:
            return                              # розмір не змінився відносно плану — переносити нічого
        self._mid_w = mid_w
        if self._wrap_job:
            self.root.after_cancel(self._wrap_job)
        self._wrap_job = self.root.after(60, self._apply_wrap)

    def _apply_wrap(self) -> None:
        """Ширина й поля карток від ширини центральної панелі: картки не ширші за CARD_MAX
        (на великому екрані вони центруються), довгий текст переноситься по ширині картки."""
        self._wrap_job = None
        self._layout_header()                      # кнопка «Об'єднати» — у шапці чи під нею залежно від ширини
        if self._cell_ph or self._cells_on():
            self._sync_cells()                     # вища панель — більше рядів порожніх клітинок
        self._sync_scrollbars()                    # від цього залежить ширина полотна
        try:
            self.cards.update_idletasks()
            usable = int(self.cards._parent_canvas.winfo_width() / self.scaling())
        except (tk.TclError, AttributeError):
            usable = 0
        if usable < 200:                           # вікно ще не розкладено — груба оцінка
            usable = self._mid_w - 28
        else:
            self._usable0 = usable + self._sb_cur  # актуальна ширина списку (границю між колонками можна рухати)
        pad, wrap = self._wrap_for(usable)
        self._apply_wrap_values(pad, wrap)
        self._sync_scrollbars()

    def _relayout_now(self) -> None:
        """Синхронна розкладка за поточним розміром вікна (на показі — до того, як вікно стане видимим)."""
        if self._wrap_job:
            self.root.after_cancel(self._wrap_job)
            self._wrap_job = None
        if self._relayout_job is not None:
            self.root.after_cancel(self._relayout_job)
            self._relayout_job = None
        try:
            self._apply_layout(self.root.winfo_width())
            self.root.update_idletasks()
            self._mid_w = int(self.mid.winfo_width() / self.scaling())
            self._apply_wrap()
            self.root.update_idletasks()
        except tk.TclError:
            pass

    def _set_left_width(self, lw: int) -> None:
        """Нова ширина лівої колонки (вікно змінило розмір або користувач пересунув границю)."""
        self._left_w = lw
        self.left.configure(width=lw)
        cols = 3 if lw >= CAT_TILE_MIN_LEFT else 2
        chars = max(12, int((lw - 150) / 9.0))
        if chars != self._name_chars:
            self._name_chars = chars
            self.render_sidebar()
        if cols != self._cat_cols:
            self._cat_cols = cols
        if self.cat_tiles:
            self._arrange_cats()

    def _splitter_press(self, e) -> None:
        self._split = (e.x_root, self._left_w)

    def _splitter_motion(self, e) -> None:
        if not getattr(self, "_split", None):
            return
        x0, w0 = self._split
        s = self.scaling()
        lw = int(self._left_cap(self.root.winfo_width() / s, w0 + (e.x_root - x0) / s))
        self._split_pending = lw                       # застосовуємо не частіше ніж раз на 50 мс (без ривків)
        if getattr(self, "_split_job", None) is None:
            self._split_job = self.root.after(50, self._splitter_apply)

    def _splitter_apply(self) -> None:
        self._split_job = None
        lw = getattr(self, "_split_pending", None)
        if lw is not None and lw != self._left_w:
            self._left_user = lw
            self._set_left_width(lw)

    def _splitter_release(self, e) -> None:
        if getattr(self, "_split_job", None) is not None:
            self.root.after_cancel(self._split_job)
            self._split_job = None
        if getattr(self, "_split", None):
            self._splitter_apply()
            self._split = None
            self.settings["left_w"] = int(self._left_user)

    def _splitter_reset(self, e=None) -> None:
        """Подвійний клік по границі — повернути автоматичну ширину."""
        self._left_user = 0
        self.settings["left_w"] = 0
        self._set_left_width(self._left_for(self.root.winfo_width() / self.scaling()))

    def _apply_layout(self, width_px: int) -> None:
        """Бічні колонки ростуть разом із вікном: ліва clamp(280, 17%, 380), права clamp(344, 22%, 480)."""
        w = width_px / self.scaling()
        lw = self._left_for(w)
        rw = int(min(RIGHT_MAX, max(RIGHT_W, w * RIGHT_FRAC)))
        if abs(lw - self._left_w) >= 3:
            self._set_left_width(lw)
        if abs(rw - self._right_w) >= 3:
            self._right_w = rw
            self.right.configure(width=rw)
            if self._fmt_built:
                self._fmt_armed_hint.configure(wraplength=int((rw - 40) * self.scaling()))
            self._phrase_sig = None                  # фрази переносяться за новою шириною колонки
            self.root.after_idle(self._render_phrases)

    def _predict_scrollbar(self, sf, est_h: int) -> bool:
        """Смугу прокрутки вирішуємо за кількістю рядків ДО розкладки, а не після: інакше вона «вистрибує»
        посеред малювання й відбирає ~13 px ширини в уже намальованих карток. Повертає, чи вона потрібна."""
        try:
            canvas, bar = sf._parent_canvas, sf._scrollbar
            h = canvas.winfo_height()
            if h < 80:                              # розкладки ще не було — беремо висоту з розміру вікна
                h = int(self.settings["height"] * self.scaling()) - 190
            need = est_h * self.scaling() > h
            if need and not bar.winfo_manager():
                bar.grid()
            elif not need and bar.winfo_manager():
                bar.grid_remove()
                bar._last_geometry_manager_call = None   # інакше ctk покаже її знову при зміні DPI
            return need
        except (tk.TclError, AttributeError):
            return False

    def _sync_scrollbars(self) -> None:
        """Точне виправлення смуги прокрутки за фактичною висотою вмісту (виконується в паузі, без примусової розкладки)."""
        for sf in (self.cat_list, self.cards):
            try:
                canvas, bar = sf._parent_canvas, sf._scrollbar
                if canvas.winfo_height() < 80:       # ще не розкладено (вікно сховане) — лишаємо передбачення
                    continue
                box = canvas.bbox("all")
                need = bool(box) and (box[3] - box[1]) > canvas.winfo_height() + 1
                if need == bool(bar.winfo_manager()):
                    continue
                if need:
                    bar.grid()
                else:
                    bar.grid_remove()
                bar._last_geometry_manager_call = None   # інакше ctk покаже її знову при зміні DPI
                if sf is self.cat_list and self._picking() and getattr(self, "_hist_job", None) is None:
                    # смуга з'явилась / зникла — блок плиток зсунувся: «Історія» знову рівно над ним
                    self._hist_job = self.root.after(30, self._center_history)
            except (tk.TclError, AttributeError):
                pass

    # -- вибір і клавіатура -------------------------------------------------
    def _highlight_selection(self) -> None:
        for iid, card in self._card_objs.items():
            card.set_selected(iid == self.sel_id)      # змінюється рамка лише в тих, у кого змінився стан
        self._sync_card_lens()

    # -- вибраний запис — збільшена копія поверх списку (як папка під «курсором»); самі картки не змінюються ----------
    def _sync_card_lens(self) -> None:
        if getattr(self, "_clens_job", None) is None:
            try:
                self._clens_job = self.root.after_idle(self._card_lens_now)
            except tk.TclError:
                self._clens_job = None

    def _card_lens_target(self) -> str | None:
        iid = self.sel_id
        if not iid or iid not in self._card_objs or self._picking() or self.page != "records" and self.folder_first:
            return None
        return iid

    def _card_lens_now(self) -> None:
        """Вибраний запис (клавіатурний «курсор» або клік) — його копія на 15 % більша, з яскравою рамкою, поверх
        сусідніх карток. Картка в списку/сітці лишається на своєму місці й свого розміру."""
        self._clens_job = None
        iid = self._card_lens_target()
        card = self._card_objs.get(iid) if iid else None
        item = next((i for i in self.shown if i["id"] == iid), None) if card is not None else None
        if card is None or item is None:
            self._hide_card_lens()
            return
        f = card.frame
        try:
            self.root.update_idletasks()
            if not f.winfo_manager() or not f.winfo_ismapped():
                self._hide_card_lens()
                return
            w, h, x, y = f.winfo_width(), f.winfo_height(), f.winfo_x(), f.winfo_y()
            if w < 20 or h < 20:
                self._hide_card_lens()
                return
            sc = self.scaling()
            lens = self._clens
            if (lens is not None and lens.iid != iid and lens.frame.winfo_exists() and lens.tile == card.tile
                    and bool(lens.check) == bool(card.check) and lens.rich == card.rich):
                lens.retarget(iid)                 # та сама копія — інший запис
                self._clens_geo = None
            if (lens is None or lens.iid != iid or lens.tile != card.tile or not lens.frame.winfo_exists()
                    or lens.frame.master is not f.master or bool(lens.check) != bool(card.check)
                    or lens.rich != card.rich):
                self._drop_card_lens()
                lens = self._clens = Card(self, f.master, item, self._card_pad, int(card.body.cget("wraplength")),
                                          selected=True, checkable=card.check is not None,
                                          checked=iid in self.checked, tile=card.tile)
                lens.lens = True
                lens.frame.configure(bg_color=NAV_MARK, corner_radius=8)
                # службова смужка (⋯, ✕) і текст — усередині товстої рамки (інакше налазять на неї в кутку)
                v = int((NAV_MARK_W + 1) * sc)
                if card.tile:
                    lens.zone.grid_configure(padx=(0, int((NAV_MARK_W + 3) * sc)), pady=(v, 0))
                    lens.clip.grid_configure(pady=(0, max(8, v + 2)))
                else:
                    lens.zone.grid_configure(padx=(0, int((NAV_MARK_W + 3) * sc)), pady=v)
                    lens.body.grid_configure(pady=v)
                self._clens_geo = None
            else:
                lens.sync(item)
                lens.set_checked(iid in self.checked)
            if lens.frame.cget("border_width") != NAV_MARK_W or lens.frame.cget("border_color") != NAV_MARK:
                lens.frame.configure(border_width=NAV_MARK_W, border_color=NAV_MARK)
            if card.tile:
                gw, gh = round(w * TILE_GROW), round(h * TILE_GROW)
            else:                              # список — на всю ширину: убік лише в поля, решта — у висоту
                gw = min(round(w * TILE_GROW), w + 2 * int(self._card_pad * sc))
                gh = round(h * TILE_GROW)
            mw, mh = f.master.winfo_width(), f.master.winfo_height()
            gx = min(max(0.0, x - (gw - w) / 2), max(0.0, mw - gw))      # не вилазить за краї списку
            gy = min(max(0.0, y - (gh - h) / 2), max(0.0, mh - gh))
            geo = (x, y, w, h, gw, gh, gx, gy)
            if geo != self._clens_geo:
                lens.body.configure(wraplength=max(40, int(card.body.cget("wraplength")) + gw - w))
                _ctk_resize(lens.frame, int(gw / sc), int(gh / sc))
                lens.frame.place(x=gx / sc, y=gy / sc)
                lens.frame.grid_propagate(False)           # розмір — заданий, а не «за вмістом»
                lens.frame.pack_propagate(False)
                self._clens_geo = geo
            lens.frame.lift()
        except (tk.TclError, ValueError, AttributeError):
            self._hide_card_lens()

    def _hide_card_lens(self) -> None:
        self._clens_geo = None
        lens = self._clens
        if lens is not None:
            try:
                if lens.frame.winfo_manager():
                    lens.frame.place_forget()
            except tk.TclError:
                self._clens = None

    def _drop_card_lens(self) -> None:
        lens, self._clens = self._clens, None
        self._clens_geo = None
        if lens is not None:
            lens.destroy()

    def _card_for(self, widget, iid: str | None):
        """Картка, якій належить віджет: збільшена копія вибраного запису або сама картка."""
        lens = self._clens
        if lens is not None and lens.iid == iid and str(widget).startswith(str(lens.frame)):
            return lens
        return self._card_objs.get(iid) if iid else None

    def _flash_card(self, iid: str) -> None:
        for c in (self._card_objs.get(iid), self._clens if self._clens is not None and self._clens.iid == iid else None):
            if c is not None:
                c.flash()

    def _arrow_h(self, e, delta: int):
        """← / → у режимі плиток рухають виділення по ряду (у полях введення — звичайний рух курсора)."""
        if not self.rec_tiles or isinstance(e.widget, (tk.Entry, tk.Text)) or self._picking():
            return None
        if self._cells_on() and self._cell_of:          # сітка клітинок: сусідня плитка на екрані, а не в списку
            self._nav_cells("d" if delta > 0 else "a", edges=False)
            return "break"
        return self._move_sel(delta)

    def _arrow_v(self, delta: int):
        """↑ / ↓: на ряд вище/нижче (плитки) або на запис (список)."""
        if self._picking():                              # записів на сторінці вибору папки не видно
            return None
        if self._cells_on() and self._cell_of:
            self._nav_cells("s" if delta > 0 else "w", edges=False)
            return "break"
        return self._move_sel(delta * (self._rec_cols if self.rec_tiles else 1))

    # -- клавіатурна навігація Alt+W/A/S/D, Space, Alt+Space ---------------------------------------------
    _NAV_KEYSYMS = {
        "w": "w", "cyrillic_tse": "w",
        "s": "s", "ukrainian_i": "s", "cyrillic_yeru": "s",
        "a": "a", "cyrillic_ef": "a",
        "d": "d", "cyrillic_ve": "d",
        "space": "space",
    }
    _NAV_VK = {87: "w", 83: "s", 65: "a", 68: "d", 32: "space"}          # Windows: віртуальні коди не залежать від розкладки
    _NAV_X11 = {25: "w", 39: "s", 38: "a", 40: "d", 65: "space"}

    def _nav_key(self, e) -> str | None:
        k = self._NAV_KEYSYMS.get(str(getattr(e, "keysym", "")).lower())
        if k:
            return k
        table = self._NAV_VK if os.name == "nt" else self._NAV_X11
        return table.get(getattr(e, "keycode", None))

    _EDIT_VK = {86: "<<Paste>>", 67: "<<Copy>>", 88: "<<Cut>>", 65: "<<SelectAll>>", 90: "<<Undo>>", 89: "<<Redo>>"}
    _EDIT_X11 = {55: "<<Paste>>", 54: "<<Copy>>", 53: "<<Cut>>", 38: "<<SelectAll>>", 52: "<<Undo>>", 29: "<<Redo>>"}

    @classmethod
    def edit_event_for(cls, keysym: str, keycode: int, windows: bool | None = None) -> str | None:
        """Віртуальна подія редагування для Ctrl+клавіша з НЕлатинською розкладкою (None — латиниця чи інша клавіша:
        тоді працюють звичайні прив'язки Tk)."""
        ks = str(keysym or "")
        if len(ks) == 1 and ks.isascii():
            return None
        if ks in ("Control_L", "Control_R", "Shift_L", "Shift_R", "Alt_L", "Alt_R", "Return", "Tab", "BackSpace",
                  "Delete", "Escape", "Left", "Right", "Up", "Down", "Home", "End", "Insert", "space"):
            return None
        table = cls._EDIT_VK if (os.name == "nt" if windows is None else windows) else cls._EDIT_X11
        return table.get(keycode)

    def _on_ctrl_edit_key(self, e):
        w = getattr(e, "widget", None)
        if not isinstance(w, (tk.Entry, tk.Text)):
            return None
        ev = self.edit_event_for(getattr(e, "keysym", ""), getattr(e, "keycode", None))
        if ev is None:
            return None
        try:
            if ev == "<<SelectAll>>" and isinstance(w, tk.Text):
                w.tag_add("sel", "1.0", "end-1c")
            elif ev == "<<SelectAll>>":
                w.select_range(0, "end")
                w.icursor("end")
            else:
                w.event_generate(ev)
        except tk.TclError:
            return None
        return "break"

    def _auto_close_format(self, e=None) -> None:
        """Клік будь-де поза форматуванням (права колонка) — закрити відкрите форматування; швидкі фрази
        розгортаються назад (⚙ → «Клік поза форматуванням — закрити його»)."""
        if not self.settings["auto_close_format"] or not self.sel_format or self.append_armed or self._modal:
            return
        w = getattr(e, "widget", None)
        try:
            if w is None or w.winfo_toplevel() is not self.root:
                return
            path = str(w)
        except (tk.TclError, KeyError, AttributeError):
            return
        right = str(self.right)
        if path == right or path.startswith(right + "."):
            return
        fid = self.sel_format
        self.root.after_idle(lambda: self.sel_format == fid and self.select_format(fid))

    def _nav_focus(self, e=None) -> None:
        """Клік не в поле введення забирає фокус із поля (формат, фрази) — інакше Space і Alt+W/A/S/D
        «застрягали» в полі введення формату після його вибору."""
        w = getattr(e, "widget", None)
        if isinstance(w, (tk.Entry, tk.Text)):
            return
        try:
            if w is not None and w.winfo_toplevel() is not self.root:
                return
            if isinstance(self.root.focus_get(), (tk.Entry, tk.Text)):
                self.root.focus_set()
        except (tk.TclError, KeyError, AttributeError):
            pass

    def _typing(self, e) -> bool:
        return isinstance(getattr(e, "widget", None), (tk.Entry, tk.Text))

    def _on_alt_key(self, e):
        k = self._nav_key(e)
        if k is None:
            return None
        if self._still:
            return "break"
        if k == "space":
            self.on_alt_space()
        else:
            self.nav_move(k)
        return "break"                         # не віддаємо Alt+… системі (меню вікна) і полям введення

    def _on_space(self, e):
        if self._typing(e) or self._modal:
            return None
        if self._still:
            return "break"
        if getattr(e, "state", 0) & ALT_MASK:           # Alt+Space обробляє _on_alt_key
            return None
        self.log(f"space zone={self.nav_zone} sel={str(self.sel_id)[:8]}")
        self.nav_activate(hide=None)
        return "break"

    # -- режим «спочатку папка»: сторінка вибору папки → сторінка записів ---------------------------------
    def _picking(self) -> bool:
        """Зараз видно сторінку вибору папки (режим «спочатку папка»)."""
        return self.folder_first and self.page == "folders"

    def _apply_page(self) -> None:
        """Розкладка колонок за режимом: класичний (папки | границя | записи) або одна з двох сторінок."""
        self._page_at = time.monotonic()
        if not self.folder_first:
            self.left.grid(row=0, column=0, columnspan=1, sticky="nsew", padx=0)
            self.splitter.grid()
            self.mid.grid(row=0, column=2, columnspan=1, sticky="nsew", padx=(0, 7))
        elif self.page == "folders":
            self.mid.grid_forget()          # не grid_remove: ctk при зміні масштабу (DPI) повертає «сховані» так віджети
            self.splitter.grid_remove()
            self.left.grid(row=0, column=0, columnspan=3, sticky="nsew", padx=(0, 7))
        else:
            self.left.grid_forget()
            self.splitter.grid_remove()
            self.mid.grid(row=0, column=0, columnspan=3, sticky="nsew", padx=(0, 7))
        self._sync_right_hidden()
        show_back = self.folder_first and self.page == "records"
        if show_back and not self.back_btn.winfo_manager():
            self.back_btn.pack(side="left")
        elif not show_back and self.back_btn.winfo_manager():
            self.back_btn.pack_forget()
        picking = self._picking()
        if bool(self.home_clear_btn.winfo_manager()) != picking:
            for w in (self.home_clear_btn, self.hide_home_cb):
                if w.winfo_manager():
                    w.pack_forget()
            if picking:
                self.home_clear_btn.pack(side="right", padx=(0, 10))
                self.hide_home_cb.pack(side="right", padx=(0, 14))
        if self.folder_first and self.cat_view_btn.winfo_manager():
            self.cat_view_btn.pack_forget()            # у режимі папок вони завжди плитками
        elif not self.folder_first and not self.cat_view_btn.winfo_manager():
            self.cat_view_btn.pack(side="right", padx=(0, 6))
        # підпис розкладки (_cat_sig) уже враховує сторінку, режим і розміри: та сама сторінка вибору папки
        # після повернення із записів — нічого не перекладаємо й не перемальовуємо
        if picking:
            self._render_clip_box()            # скопійоване, поки була відкрита папка (без змін — нічого не робить)
        self._arrange_cats()
        if self._picking() and getattr(self, "_pick_job", None) is None:
            # поки була відкрита папка, смуга прокрутки списку папок могла з'явитись / зникнути — звіряємо її
            # й місце «Історії» над плитками
            self._pick_job = self.root.after(30, self._after_pick_resize)
        self._sync_banner()
        self._sync_title()

    def _set_page(self, page: str) -> None:
        if self.nav_zone == "right":
            self._right_mark(None)             # підсвітка формату / фрази не лишається на новій сторінці
        self.page = page
        self._apply_page()
        self._sync_card_lens()                 # збільшена копія вибраного запису — лише на сторінці записів
        if not self.folder_first:
            return
        if page == "folders":
            self.nav_zone = "folders"
            self._nav_mark(self.view if (self.view == HISTORY or self.view in self._row_objs) else HISTORY)
            if self._safe_focus() and isinstance(self.root.focus_get(), (tk.Entry, tk.Text)):
                self.root.focus_set()          # фокус лишався в полі формату — Space друкувався туди, а не відкривав папку
        else:
            self._nav_mark(None)
            self.nav_zone = "cards"
        self.log(f"page {page}")

    @smooth
    def back_to_folders(self) -> None:
        """Кнопка «Назад» / Esc / Alt+A з лівого краю записів: повернення до вибору папки (з підпапки — до
        батьківської папки)."""
        parent = self.preset.parent_of(self.view) if self.page == "records" else None
        if parent is not None and self._ctor_dlg is None:
            self.select_category(parent["id"])
            return
        if self.folder_first and self.page != "folders":
            if self.nav_zone == "right":
                self._nav_leave_right()
            self._set_page("folders")

    def set_folder_first(self, on: bool) -> None:
        """Перемикач режиму (меню ⚙): «спочатку папка» ↔ класичні три колонки."""
        on = bool(on)
        self.v_folder_first.set(on)
        if on == self.folder_first:
            return
        if self.nav_zone == "right":
            self._nav_leave_right()
        self.settings["folder_first"] = on
        self.folder_first = on
        want_tiles = on or self.settings["cat_view"] == "tiles"
        if want_tiles != self.cat_tiles:
            self._rebuild_cat_rows(want_tiles)
            self._sync_view_buttons()
        if on:
            self._set_page("folders")
        else:
            self._nav_mark(None)
            self.nav_zone = "cards"
            self._apply_page()
        self.root.after_idle(self._relayout_now)
        self.set_status("Режим «спочатку папка»: оберіть папку, потім запис (Esc — назад)" if on
                        else "Класичний вигляд: папки й записи поруч", 5000)

    def _on_left_resize(self, e) -> None:
        if e.widget not in (self.left, getattr(self.left, "_canvas", None)) or not self._picking():
            return
        w, h = int(e.width / self.scaling()), int(e.height / self.scaling())
        if w > 50 and (abs(w - self._pick_w) >= 4 or abs(h - getattr(self, "_pick_h", 0)) >= 8):
            self._pick_w, self._pick_h = w, h
            # тягнуть край вікна — <Configure> приходить десятками за секунду, а кожна розкладка перемальовує всі
            # плитки. Перша подія — одразу (без «стрибка» при розгортанні), далі — не частіше ніж раз на PICK_RESIZE_MS
            # (остання — обов'язково, за найсвіжішим розміром)
            if getattr(self, "_pick_arr_job", None) is None:
                if (time.monotonic() - getattr(self, "_pick_arr_t", 0.0)) * 1000 >= PICK_RESIZE_MS:
                    self._pick_arr_t = time.monotonic()
                    self._arrange_cats()
                else:
                    self._pick_arr_job = self.root.after(PICK_RESIZE_MS, self._pick_arrange)
        if getattr(self, "_pick_job", None) is None:      # після розкладки: смуга прокрутки й «Історія» над плитками
            self._pick_job = self.root.after(60, self._after_pick_resize)

    def _on_cat_canvas_resize(self, e) -> None:
        if self._picking() and getattr(self, "_pick_job", None) is None:
            self._pick_job = self.root.after(60, self._after_pick_resize)

    def _pick_arrange(self) -> None:
        self._pick_arr_job = None
        self._pick_arr_t = time.monotonic()
        if self._picking():
            self._arrange_cats()
            if getattr(self, "_pick_job", None) is None:
                self._pick_job = self.root.after(60, self._after_pick_resize)

    def _after_pick_resize(self) -> None:
        self._pick_job = None
        if getattr(self, "_pick_arr_job", None) is not None:
            return                                     # розкладка ще попереду — вона й запланує цей крок після себе
        try:
            self.root.update_idletasks()               # нова висота «Історії» (відступ) уже змінила висоту списку папок
        except tk.TclError:
            return
        self._sync_scrollbars()
        self._center_history()

    def _sync_title(self) -> None:
        """Назва в банері: на сторінці вибору папки — «Оберіть папку» й кількість папок."""
        if self._picking():
            title, count = "", ""                    # сторінка вибору папки — без напису «Оберіть папку»
            keys = "Alt+W/A/S/D — навігація · Space — відкрити папку · Esc — сховати"
        else:
            title, count = self._view_name(), str(sum("folder" not in i for i in self.shown))
            keys = ("Alt+W/S/D — навігація · Alt+A / Esc — назад · Space — копіювати · Alt+Space — копіювати й сховати"
                    if self.folder_first else
                    "Alt+W/A/S/D — навігація · Space — копіювати · Alt+Space — копіювати й сховати · "
                    "Alt+Enter — формат + фрази")
        # викликається на кожен render і перехід між сторінками: той самий текст — без configure (і без
        # перерахунку розміру міток та перемальовування банера)
        for lbl, text in ((self.title_lbl, title), (self.count_lbl, count), (self.keys_lbl, keys)):
            if lbl.cget("text") != text:
                lbl.configure(text=text)
        self._fit_banner()

    # -- клавіатурна навігація по правій колонці: формати й швидкі фрази --------------------------------
    def _nav_folders_right(self) -> None:
        if self._picking():
            self._nav_enter_right()
        else:
            self._nav_set_zone("cards")

    def _right_items(self) -> list[tuple]:
        items = [("fmt", fid) for fid in self._fmt_order if fid in self._fmt_rows]
        if self._phrases_collapsed or getattr(self, "_phr_auto", False):
            items.append(("head", None))
        else:
            items += [("phr", p["id"]) for p in self.preset.phrases if p["id"] in self._phrase_rows]
        return items

    def _nav_enter_right(self) -> None:
        items = self._right_items()
        if not items:
            return
        self._nav_prev = (self.nav_zone, self.nav_cat)
        if self.nav_zone == "folders":
            self._nav_mark(None)
        self.nav_zone = "right"
        self._right_mark(items[0])
        self.set_status("Форматування й фрази: Alt+W/S — вище/нижче, Space — вибрати, "
                        "Alt+Enter — формат + фрази, Alt+A — назад", 6000)

    def _nav_leave_right(self) -> None:
        self._right_mark(None)
        zone, cat = self._nav_prev
        self.nav_zone = zone if zone in ("folders", "cards") else "cards"
        if self.nav_zone == "folders":
            self._nav_mark(cat or self.view)
        if isinstance(self.root.focus_get() if self._safe_focus() else None, (tk.Entry, tk.Text)):
            self.root.focus_set()

    def _safe_focus(self) -> bool:
        try:
            self.root.focus_get()
            return True
        except (tk.TclError, KeyError):
            return False

    def _right_mark(self, item: tuple | None) -> None:
        """Підсвічує пункт правої колонки під клавіатурним «курсором» (попередній — гасить)."""
        old, self.nav_right = self.nav_right, item
        if old is not None:
            self._paint_right(old, False)
        if item is not None:
            self._paint_right(item, True)
            kind, key = item
            if kind == "fmt" and key == self.sel_format and self._fmt_built:
                self.fmt_input.focus_set()             # на відкритому форматі — одразу можна вводити
            elif self._safe_focus() and isinstance(self.root.focus_get(), (tk.Entry, tk.Text)):
                # на фразах пробіл ставить галочку, на іншому (закритому) форматі — відкриває його, а не друкується
                # в поле відкритого формату
                self.root.focus_set()
            self._ensure_right_visible(item)

    def _paint_right(self, item: tuple, on: bool) -> None:
        kind, key = item
        try:
            if kind == "fmt":
                row, fmt = self._fmt_rows.get(key), self.preset.format(key)
                if row is None or fmt is None:
                    return
                if on:
                    row.row.configure(border_width=3, border_color=ACCENT)
                elif row.sig == (fmt["name"], fmt["color"], fmt.get("type"), key == self.sel_format):
                    # «курсор» змінив лише рамку — повертаємо лише рамку (одне перемальовування замість трьох)
                    row.row.configure(border_width=2 if row.selected else 1,
                                      border_color=ACCENT if row.selected else row.border)
                else:
                    row.sig = None
                    row.update(fmt, key == self.sel_format)
            elif kind == "phr":
                r = self._phrase_rows.get(key)
                if r is not None:
                    r["frame"].configure(highlightthickness=2 if on else 0, highlightbackground=self.col(ACCENT),
                                         highlightcolor=self.col(ACCENT))
            else:
                self.phrase_head.configure(highlightthickness=2 if on else 0, highlightbackground=self.col(ACCENT),
                                           highlightcolor=self.col(ACCENT))
        except tk.TclError:
            pass

    def _ensure_right_visible(self, item: tuple) -> None:
        pass                                           # права колонка не прокручується — усе й так видно

    def _nav_move_right(self, k: str) -> None:
        items = self._right_items()
        if not items:
            self._nav_leave_right()
            return
        i = items.index(self.nav_right) if self.nav_right in items else 0
        if k == "a":
            self._nav_leave_right()
        elif k == "w":
            self._right_mark(items[max(0, i - 1)])
        elif k == "s":
            self._right_mark(items[min(len(items) - 1, i + 1)])

    def _nav_activate_right(self) -> None:
        """Space на пункті правої колонки: формат — відкрити/закрити, фраза — галочка, заголовок — розгорнути."""
        item = self.nav_right
        if item is None:
            return
        kind, key = item
        if kind == "fmt":
            self.select_format(key)
            self._right_mark(item)                     # перемальований рядок не губить «курсор»
        elif kind == "phr":
            r = self._phrase_rows.get(key)
            if r is not None:
                r["cb"].toggle()
        else:
            self.toggle_phrases()
            items = self._right_items()
            nxt = next((it for it in items if it[0] == "phr"), items[-1] if items else None)
            self.nav_right = None
            self._right_mark(nxt)

    def submit_with_phrases(self) -> None:
        """Alt+Enter: результат вибраного формату + обрані швидкі фрази (через пробіл) → буфер обміну."""
        fmt_out = self._format_result().strip() if self.sel_format else ""
        ph = (self._phrase_text() or "").strip()
        out = " ".join(x for x in (fmt_out, ph) if x)
        if not out:
            self.set_status("Немає що копіювати: відкрийте формат і/або позначте швидкі фрази", 5000)
            return
        self.copy_to_clipboard(out)
        self.append_armed = False

        def after() -> None:
            self._after_format_pick("format")
            self._clear_refunds()
        self._finish_pick("✓ Скопійовано: " + clip(out, 60), after)

    def _nav_folders(self) -> list[str]:
        return [HISTORY] + [k for k in self._row_order if k in self._row_objs]

    def _nav_set_zone(self, zone: str) -> None:
        if zone == self.nav_zone and (zone == "cards" or self.nav_cat):
            return
        self.nav_zone = zone
        if zone == "folders":
            self._nav_mark(self.nav_cat or self.view)
            self.set_status("Папки: Alt+W/S — вище/нижче, Space — відкрити, Alt+D — до записів", 4000)
        else:
            self._nav_mark(None)

    def _nav_mark(self, key: str | None) -> None:
        """Підсвітка папки під клавіатурним «курсором» (у зоні папок)."""
        if self.nav_cat and self.nav_cat in self._row_objs:
            self._mark_target(self.nav_cat, False)
        self.nav_cat = key
        if key and key in self._row_objs:
            self._mark_target(key, True)
            self._ensure_visible_in(self.cat_list, self._row_objs[key].row)
        self._sync_grow()

    # -- плитка під «курсором» — на 15 % більша (накладається на сусідні; сітка не змінюється) ------------------
    def _sync_grow(self) -> None:
        """Сторінка вибору папки, плитки: папка під клавіатурним «курсором» (після повернення — щойно відкрита)
        збільшується, щоб одразу було видно, яка вона. Робиться після розкладки (потрібні справжні розміри)."""
        if getattr(self, "_grow_job", None) is None:
            try:
                self._grow_job = self.root.after_idle(self._grow_now)
            except tk.TclError:
                self._grow_job = None

    def _grow_target(self) -> str | None:
        key = self.nav_cat if self.nav_zone == "folders" else None
        if key and key != HISTORY and self.cat_tiles and self._picking() and key in self._row_objs:
            return key
        return None

    def _grow_now(self) -> None:
        """Збільшена плитка — це ОКРЕМА копія плитки («лінза»), покладена поверх сітки. Самі плитки в сітці не
        чіпаються взагалі (раніше збільшувалась і переставлялась сама плитка, і після кількох переходів курсора
        плитки «їхали» — різні розміри й зсуви). Тепер сітка завжди та сама, рухається лише лінза."""
        self._grow_job = None
        key = self._grow_target()
        obj = self._row_objs.get(key) if key else None
        if obj is None or not obj.tile or obj.sig is None:
            self._hide_lens()
            return
        r = obj.row
        try:
            self.root.update_idletasks()
            if r.winfo_manager() != "grid":
                self._hide_lens()
                return
            w, h, x, y = r.winfo_width(), r.winfo_height(), r.winfo_x(), r.winfo_y()
            if w < 20 or h < 20:
                self._hide_lens()
                return
            lens = self._lens
            if lens is not None and lens.key != key and lens.row.winfo_exists() and lens.row.master is r.master:
                lens.key, lens.sig, lens._size, self._lens_geo = key, None, None, None      # та сама копія — інша папка
                self._row_keys[lens.row] = key
            if lens is None or lens.key != key or not lens.row.winfo_exists() or lens.row.master is not r.master:
                self._drop_lens()
                lens = self._lens = SideRow(self, r.master, key, real=True, tile=True)
                self._row_keys[lens.row] = key            # перетягнутий запис, кинутий на лінзу, — у цю папку
                # кути поза заокругленням ctk малює кольором bg_color — колір рамки «курсора»: охайна рамка
                lens.row.configure(bg_color=NAV_MARK, corner_radius=8)
                self._lens_geo = None
            s = obj.sig
            lens.update(s[0], s[1], s[2], s[3], s[5], s[6], s[7])
            if not getattr(lens, "marked", False):
                lens.mark(True)
            sc = self.scaling()
            gw, gh = round(w * TILE_GROW), round(h * TILE_GROW)
            font = getattr(obj, "_font", None)
            geo = (x, y, w, h, gw, gh, id(font))
            if geo != self._lens_geo:
                lens.set_size(int(gh / sc), int(max(40, gw / sc - 24) * sc), font, int(gw / sc))
                lens.row.place(x=max(0.0, x - (gw - w) / 2) / sc, y=max(0.0, y - (gh - h) / 2) / sc)
                lens.row.grid_propagate(False)        # розмір — заданий, а не «за вмістом»
                self._lens_geo = geo
            lens.row.lift()
            self._grown = (key, lens)
        except (tk.TclError, ValueError, AttributeError):
            self._hide_lens()

    def _hide_lens(self) -> None:
        self._grown = None
        self._lens_geo = None
        lens = self._lens
        if lens is not None:
            try:
                if lens.row.winfo_manager():
                    lens.row.place_forget()
            except tk.TclError:
                self._lens = None

    def _drop_lens(self) -> None:
        lens, self._lens = self._lens, None
        self._grown = None
        self._lens_geo = None
        if lens is not None:
            self._row_keys.pop(lens.row, None)
            try:
                lens.destroy()
            except tk.TclError:
                pass

    def _ensure_visible_in(self, sf, widget) -> None:
        try:
            sf.update_idletasks()
            canvas = sf._parent_canvas
            top, bottom = widget.winfo_y(), widget.winfo_y() + widget.winfo_height()
            total, view = max(1, sf.winfo_height()), canvas.winfo_height()
            y0 = canvas.canvasy(0)
            if top < y0:
                canvas.yview_moveto(max(0, (top - 6) / total))
            elif bottom > y0 + view:
                canvas.yview_moveto(min(1, (bottom + 6 - view) / total))
        except (tk.TclError, AttributeError):
            pass

    def nav_move(self, k: str) -> None:
        if self.nav_zone == "right":
            self._nav_move_right(k)
        elif self.nav_zone == "folders":
            self._nav_move_folders(k)
        else:
            self._nav_move_cards(k)

    def _nav_move_folders(self, k: str) -> None:
        order = self._nav_folders()
        cur = self.nav_cat if self.nav_cat in order else (self.view if self.view in order else HISTORY)
        i = order.index(cur)
        cats = order[1:]
        if not self.cat_tiles:
            if k == "w":
                i = max(0, i - 1)
            elif k == "s":
                i = min(len(order) - 1, i + 1)
            elif k == "d":
                self._nav_folders_right()
                return
            else:
                return
            self._nav_mark(order[i])
            return
        cols = self._tile_dims()[0]
        if cur == HISTORY:                       # «Історія» — окремий рядок над плитками
            if k == "s" and cats:
                self._nav_mark(cats[0])
            elif k == "d":
                self._nav_folders_right()
            return
        j = cats.index(cur)
        if k == "w":
            self._nav_mark(cats[j - cols] if j - cols >= 0 else HISTORY)
        elif k == "s":
            if j + cols < len(cats):
                self._nav_mark(cats[j + cols])
        elif k == "a":
            if j % cols:
                self._nav_mark(cats[j - 1])
        elif k == "d":
            if j % cols < cols - 1 and j + 1 < len(cats):
                self._nav_mark(cats[j + 1])
            else:
                self._nav_folders_right()

    def _nav_move_cards(self, k: str) -> None:
        if k == "a" and self.folder_first:
            self.back_to_folders()                 # Alt+A у відкритій папці — крок назад (до вибору папки);
            return                                 # ліворуч по плитках — стрілка ←
        if self._cells_on() and self._cell_of:
            self._nav_cells(k)
            return
        ids = [i["id"] for i in self.shown]
        cols = self._rec_cols if self.rec_tiles else 1
        idx = ids.index(self.sel_id) if self.sel_id in ids else -1
        if k == "a" and (cols == 1 or idx <= 0 or idx % cols == 0):
            if self.folder_first:
                self.back_to_folders()             # лівий край записів → до вибору папки
            else:
                self._nav_set_zone("folders")      # лівий край записів → до папок
            return
        if k == "d" and (cols == 1 or idx < 0 or idx % cols == cols - 1 or idx + 1 >= len(ids)):
            self._nav_enter_right()                # правий край записів → форматування й швидкі фрази
            return
        if not ids:
            return
        if idx < 0:
            self._move_sel(1)
            return
        if k == "w":
            if idx - cols >= 0:
                self._move_sel(-cols)
        elif k == "s":
            if idx + cols < len(ids):
                self._move_sel(cols)
        elif k == "a":
            self._move_sel(-1)
        elif k == "d":
            self._move_sel(1)

    def nav_activate(self, hide: bool | None) -> None:
        """Space: у папках — відкрити папку (і перейти до її записів); у записах — скопіювати.
        Alt+Space — те саме, але після копіювання вікно ховається (як Alt + клік)."""
        if self.nav_zone == "right":
            self._nav_activate_right()
            return
        if self.nav_zone == "folders":
            key = self.nav_cat or self.view
            self._nav_mark(None)
            self.nav_zone = "cards"
            self.select_category(key)
            self.flush_render()
            return
        if not self.sel_id or self._text_of(self.sel_id) is None:
            return
        card = self._card_objs.get(self.sel_id)
        if card is not None and card.folder is None:
            item = next((i for i in self.shown if i["id"] == self.sel_id), {})
            if not ((item.get("v2") or item.get("ctor")) and not hide and not self.append_armed):
                self._flash_card(self.sel_id)
        self.copy_item(self.sel_id, hide=True if hide else None)

    def _move_sel(self, delta: int) -> str:
        if not self.shown:
            return "break"
        ids = [i["id"] for i in self.shown]
        idx = ids.index(self.sel_id) if self.sel_id in ids else -1
        idx = max(0, min(len(ids) - 1, idx + delta))
        self.sel_id = ids[idx]
        if idx >= self.limit:
            self.limit = idx + 1 + PAGE // 2
            self.render_list()
        if self.sel_id not in self._card_objs:        # картка ще не домальована порціями — доробляємо
            self.flush_render()
        self._highlight_selection()
        self._ensure_visible(self._cards.get(self.sel_id))
        return "break"

    def _ensure_visible(self, card) -> None:
        if card is None:
            return
        self.cards.update_idletasks()
        canvas = self.cards._parent_canvas
        top, bottom = card.winfo_y(), card.winfo_y() + card.winfo_height()
        total, view = max(1, self.cards.winfo_height()), canvas.winfo_height()
        y0 = canvas.canvasy(0)
        if top < y0:
            canvas.yview_moveto(max(0, (top - 6) / total))
        elif bottom > y0 + view:
            canvas.yview_moveto(min(1, (bottom + 6 - view) / total))

    def set_search(self, text: str) -> None:
        """Внутрішній фільтр записів (поля пошуку в інтерфейсі більше немає; лишився для тестів і скидання)."""
        self._search_text = text or ""
        self._on_search()

    def _on_search(self) -> None:
        if self._search_job is not None:
            self.root.after_cancel(self._search_job)
            self._search_job = None
        q = self._query()
        if q == self._last_query:
            return
        self._last_query = q
        self.log(f"search len={len(q)}")
        self.sel_id = None
        self.limit = PAGE
        self.render_list(scroll_top=True)

    def _on_escape(self, event: tk.Event) -> None:
        if self._query():
            self.set_search("")
        elif self.append_armed:
            self._set_armed(False)
            self.set_status("Режим Append скасовано")
        elif self.checked and not self._picking():     # на сторінці вибору папки галочок історії не видно
            self.clear_checked()
        else:
            if self.nav_zone == "right":
                self._nav_leave_right()
            if self.folder_first and self.page == "records":
                self.back_to_folders()             # Esc: із записів — до вибору папки; ще раз — сховати
            else:
                self._hide_or_iconify("escape")

    def _on_delete_key(self, event: tk.Event):
        # на сторінці вибору папки sel_id — запис щойно закритої (невидимої) папки: Delete видаляв його без сліду
        if isinstance(event.widget, (tk.Entry, tk.Text)) or not self.sel_id or self._picking():
            return None
        self.on_delete(self.sel_id)

    # -- перетягування: запис → категорія (перенос/копія) або у списку (перестановка) -----------------
    def _make_ghost(self, text: str) -> tk.Toplevel:
        ghost = tk.Toplevel(self.root)
        ghost.overrideredirect(True)
        try:
            ghost.attributes("-topmost", True)
        except tk.TclError:
            pass
        tk.Label(ghost, text=text, bg=ACCENT, fg="#ffffff", justify="left", padx=12, pady=6,
                 font=(FONT, 10)).pack()
        return ghost

    def _show_indicator(self, container, y: int, x: int = 6) -> None:
        """Індикатор місця вставки — тонка акцентна лінія між рядками списку."""
        ind = self._indicators.get(container)
        if ind is None or not ind.winfo_exists():
            ind = self._indicators[container] = tk.Frame(container, bg=ACCENT)
        h = max(3, int(3 * self.scaling()))
        ind.place(x=x, y=max(0, y), width=max(20, container.winfo_width() - 2 * x), height=h)
        ind.lift()

    def _hide_indicators(self) -> None:
        for ind in self._indicators.values():
            try:
                ind.place_forget()
            except tk.TclError:
                pass

    @staticmethod
    def _insert_point(frames: list, y_root: int) -> tuple[int, int]:
        """(k, y у контейнері): скільки рядків (без перетягуваного) лежить вище за курсор і де малювати лінію."""
        k = 0
        for f in frames:
            if f.winfo_rooty() + f.winfo_height() / 2 < y_root:
                k += 1
            else:
                break
        if not frames:
            return 0, 0
        if k < len(frames):
            return k, frames[k].winfo_y() - 3
        last = frames[-1]
        return k, last.winfo_y() + last.winfo_height() + 1

    @staticmethod
    def _inside(widget, x: int, y: int, slack: int = 0) -> bool:
        try:
            return (widget.winfo_rootx() - slack <= x < widget.winfo_rootx() + widget.winfo_width() + slack
                    and widget.winfo_rooty() - slack <= y < widget.winfo_rooty() + widget.winfo_height() + slack)
        except tk.TclError:
            return False

    def _can_reorder_records(self) -> bool:
        return not self._is_history() and not self._query().strip()

    def _cards_insert(self, dragged: str, x: int, y: int) -> int | None:
        """Куди вставити перетягуваний запис у відкритій папці: індекс у списку (або None поза списком)."""
        canvas = self.cards._parent_canvas
        if not self._inside(canvas, x, y):
            return None
        if y < canvas.winfo_rooty() + 28:                      # біля краю списку — прокручуємо
            canvas.yview_scroll(-1, "units")
        elif y > canvas.winfo_rooty() + canvas.winfo_height() - 28:
            canvas.yview_scroll(1, "units")
        frames = [self._card_objs[i].frame for i in self._order if i != dragged and i in self._card_objs]
        k, iy = self._insert_point(frames, y)
        self._show_indicator(self.cards, iy, self._card_pad)
        return k

    def _drag_press(self, e: tk.Event, iid: str) -> None:
        if self._busy_input(e):
            self._drag = None
            return
        self._nav_focus(e)
        card = self._card_for(e.widget, iid)          # збільшена копія — своя геометрія службової зони
        try:
            if card is not None and card.inert(e.x_root, e.y_root):
                self._drag = None               # права зона картки: клік нічого не робить
                return
        except tk.TclError:
            pass
        self._drag = {"id": iid, "x": e.x_root, "y": e.y_root, "active": False, "ghost": None, "hover": None,
                      "reorder": None, "alt": bool(getattr(e, "state", 0) & ALT_MASK), "tile": None}
        self.sel_id = iid
        self._highlight_selection()

    def _drag_motion(self, e: tk.Event) -> None:
        d = self._drag
        if not d:
            return
        if not d["active"]:
            if abs(e.x_root - d["x"]) + abs(e.y_root - d["y"]) < 8:
                return
            d["active"] = True
            item = next((i for i in self.shown if i["id"] == d["id"]), None)
            d["ghost"] = self._make_ghost(preview(item["text"] if item else "", 2, 60))
        d["ghost"].geometry(f"+{e.x_root + 14}+{e.y_root + 14}")
        target = self._target_at(e.x_root, e.y_root)
        if target != d["hover"]:
            self._mark_target(d["hover"], False)
            self._mark_target(target, True)
            d["hover"] = target
        d["reorder"] = None
        tile_hover = None
        if target is None and self._cells_on():
            rc = self._cell_at(e.x_root, e.y_root)
            canvas = self.cards._parent_canvas
            if rc is not None:                     # біля краю — прокручуємо (можна тягнути вниз за межі видимого)
                if e.y_root < canvas.winfo_rooty() + 40:
                    canvas.yview_scroll(-1, "units")
                elif e.y_root > canvas.winfo_rooty() + canvas.winfo_height() - 40:
                    canvas.yview_scroll(1, "units")
            if rc != d.get("cell"):
                self._mark_cell(d.get("cell"), False)
                self._mark_cell(rc, True)
                d["cell"] = rc
            other = self._cell_taken.get(rc) if rc else None
            tile_hover = self._order.index(other) if other and other != d["id"] and other in self._order else None
        elif target is None and not self._is_history():
            if self._can_reorder_records():
                if self.rec_tiles:                 # плитки: запис стає на місце плитки, над якою відпустили
                    tile_hover = self._tile_index_at(self._order, lambda i: self._card_objs[i].frame, e.x_root, e.y_root,
                                                     self.cards._parent_canvas)
                    d["reorder"] = tile_hover
                else:
                    d["reorder"] = self._cards_insert(d["id"], e.x_root, e.y_root)
            elif self._inside(self.cards._parent_canvas, e.x_root, e.y_root):
                self.set_status("Щоб міняти порядок, скасуйте пошук (Esc)", 2500)
        hover_id = self._order[tile_hover] if tile_hover is not None and tile_hover < len(self._order) else None
        if hover_id != d.get("tile"):
            for iid, on in ((d.get("tile"), False), (hover_id, True)):
                card = self._card_objs.get(iid) if iid else None
                if card is not None:
                    card.set_drop(on)
            d["tile"] = hover_id
        if d["reorder"] is None:
            self._hide_indicators()

    def _drag_release(self, e: tk.Event) -> None:
        d, self._drag = self._drag, None
        if not d:
            return
        if not d["active"]:
            card = self._card_objs.get(d["id"])
            alt = d.get("alt") or bool(getattr(e, "state", 0) & ALT_MASK)
            if card is not None and card.folder is None and not (card.v2 and not alt and not self.append_armed):
                self._flash_card(d["id"])       # видно, що скопійовано (для v.2 без Alt відкривається вікно аппендів)
            self.copy_item(d["id"], hide=True if alt else None)      # Alt + клік: скопіювати й згорнути вікно
            return
        d["ghost"].destroy()
        self._hide_indicators()
        self._mark_target(d["hover"], False)
        card = self._card_objs.get(d.get("tile")) if d.get("tile") else None
        if card is not None:
            card.set_drop(False)
        self._mark_cell(d.get("cell"), False)
        target = self._target_at(e.x_root, e.y_root)
        if target is not None:
            self.put_in_category(d["id"], target)
        elif d.get("cell") is not None and self._cells_on():
            if self._move_to_cell(d["id"], d["cell"]):
                self.render()
                self.set_status("✓ Плитку переміщено", 2500)
        elif d.get("reorder") is not None and self.preset.place_in_folder(self.view, d["id"], d["reorder"]):
            self.render()
            self.set_status("✓ Порядок змінено")

    # перестановка рядків категорій (ліва колонка) і форматів (права): клік — вибір, перетягування — порядок
    _REORDER = {
        "cat": {"region": lambda a: a.cat_list._parent_canvas, "container": lambda a: a.cat_list,
                "order": lambda a: a._row_order, "widget": lambda a, k: a._row_objs[k].row, "x": 6},
        "fmt": {"region": lambda a: a.right, "container": lambda a: a.formats_slot,
                "order": lambda a: a._fmt_order, "widget": lambda a, k: a._fmt_rows[k].row, "x": 6},
    }

    def _reorder_press(self, kind: str, key: str, e: tk.Event) -> None:
        if self._busy_input(e):
            self._rd = None
            return
        self._nav_focus(e)
        self._rd = {"kind": kind, "key": key, "x": e.x_root, "y": e.y_root, "active": False, "ghost": None,
                    "k": None}

    def _reorder_motion(self, e: tk.Event) -> None:
        d = self._rd
        if not d:
            return
        cfg = self._REORDER[d["kind"]]
        if not d["active"]:
            if abs(e.x_root - d["x"]) + abs(e.y_root - d["y"]) < 8:
                return
            d["active"] = True
            name = (self.preset.category(d["key"]) or self.preset.format(d["key"]) or {"name": ""})["name"]
            d["ghost"] = self._make_ghost(clip(name, 40))
        d["ghost"].geometry(f"+{e.x_root + 14}+{e.y_root + 14}")
        if d["kind"] == "cat" and self.cat_tiles:       # плитки папок: перетягнута папка стає на місце плитки під курсором
            order = self._row_order
            idx = self._tile_index_at(order, lambda k: self._row_objs[k].row, e.x_root, e.y_root, self.cat_list._parent_canvas)
            hover = order[idx] if idx is not None else None
            if hover != d.get("hover"):
                self._mark_target(d.get("hover"), False)
                if hover is not None and hover != d["key"]:
                    self._mark_target(hover, True)
                d["hover"] = hover
            d["k"] = idx
            return
        if self._inside(cfg["region"](self), e.x_root, e.y_root):
            frames = [cfg["widget"](self, k) for k in cfg["order"](self) if k != d["key"]]
            d["k"], iy = self._insert_point(frames, e.y_root)
            self._show_indicator(cfg["container"](self), iy, cfg["x"])
        else:
            d["k"] = None
            self._hide_indicators()

    def _reorder_release(self, e: tk.Event) -> None:
        d, self._rd = self._rd, None
        if not d:
            return
        if not d["active"]:                                   # просто клік
            if d["kind"] == "cat":
                self.select_category(d["key"])
            else:
                self.select_format(d["key"])
            return
        d["ghost"].destroy()
        self._hide_indicators()
        if d.get("hover"):
            self._mark_target(d["hover"], False)
        if d["k"] is None:
            return
        if d["kind"] == "cat":
            if self._place_home(d["key"], d["k"]):
                self.render()
                self.set_status("✓ Порядок категорій змінено")
        else:
            self._move_format_among_visible(d["key"], d["k"])

    def _move_format_among_visible(self, fid: str, k: int) -> None:
        """Переставляє формат на місце k серед ВИДИМИХ у цій папці (приховані формати лишаються на своїх місцях)."""
        others = [i for i in self._fmt_order if i != fid]
        full = [f["id"] for f in self.preset.formats if f["id"] != fid]
        if not others:
            return
        if k < len(others):
            at = full.index(others[k])
        else:
            at = full.index(others[-1]) + 1
        if self.preset.move_format_to(fid, at):
            self.render()
            self.set_status("✓ Порядок форматів змінено")

    @staticmethod
    def _tile_index_at(order: list, frame_of, x: int, y: int, region=None) -> int | None:
        """Номер плитки (за порядком ``order``), над якою зараз курсор; None — поза плитками/областю."""
        try:
            if region is not None and not (region.winfo_rootx() <= x < region.winfo_rootx() + region.winfo_width()
                                           and region.winfo_rooty() <= y < region.winfo_rooty() + region.winfo_height()):
                return None
            for i, key in enumerate(order):
                f = frame_of(key)
                if (f.winfo_rootx() <= x < f.winfo_rootx() + f.winfo_width()
                        and f.winfo_rooty() <= y < f.winfo_rooty() + f.winfo_height()):
                    return i
        except (tk.TclError, KeyError):
            pass
        return None

    def _target_at(self, x: int, y: int) -> str | None:
        w = self.root.winfo_containing(x, y)
        while w is not None:
            if w in self._row_keys:
                return self._row_keys[w]
            iid = getattr(w, "_cm_iid", None)
            if iid is not None:                        # картка підпапки серед записів — теж ціль (але не сама для себе)
                return iid if self._is_folder_card(iid) and not (self._drag and self._drag["id"] == iid) else None
            w = getattr(w, "master", None)
        return None

    def _mark_target(self, key: str | None, on: bool) -> None:
        obj = self._row_objs.get(key) if key else None
        if obj:
            obj.mark(on)
        card = self._card_objs.get(key) if key and key not in self._row_objs else None
        if card is not None:
            card.set_drop(on)

    # -- дії над записами -----------------------------------------------------
    def copy_to_clipboard(self, text: str, html: str | None = None) -> None:
        """У буфер: текст; ``html`` — той самий текст з оформленням (Windows: ще й формат «HTML Format» —
        у Word / пошту вставиться з жирним і кольорами, у звичайні поля — простий текст)."""
        self._last_seen = text      # ДО update(): інакше опитування буфера, що спрацює всередині update(), запише це в історію
        self.note_recent(text)
        self._last_html = None
        if os.name == "nt":                       # напряму, з повторами: буфер часто на мить займає інша програма
            try:
                hwnd = int(self.root.wm_frame(), 16)
            except (tk.TclError, ValueError):
                hwnd = 0
            if set_clipboard_rich(text, cf_html(html) if html else None, hwnd):
                self._last_html = html
                self.root.update()
                return
        if html:
            self._last_html = html  # (не Windows / не вдалося) — простий текст; для тестів запам'ятовуємо HTML
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update()  # щоб Windows одразу отримала дані
        if os.name == "nt":
            try:
                ok = self.root.clipboard_get().replace("\r\n", "\n") == text.replace("\r\n", "\n")
            except tk.TclError:
                ok = False
            if not ok:
                self.root.after(60, lambda: self.set_status("⚠ Не скопійовано: буфер обміну зайняла інша програма — "
                                                            "спробуйте ще раз", 8000))

    def _styled_html(self, item: dict | None, out: str) -> str | None:
        """HTML для скопійованого тексту запису з оформленням (оформлення переноситься на підставлений текст)."""
        st = card_style(item) if item else None
        if not st:
            return None
        return style_html(out, remap_style(item["text"], out, st))

    def _text_of(self, item_id: str | None) -> str | None:
        it = next((i for i in self.shown if i["id"] == item_id), None)
        return it["text"] if it else None

    def _is_folder_card(self, item_id: str | None) -> bool:
        """Елемент списку — картка підпапки (а не запис)."""
        return any(i["id"] == item_id and "folder" in i for i in self.shown)

    def copy_item(self, item_id: str | None, hide: bool | None = None) -> None:
        """hide=True — після копіювання одразу сховати вікно (Alt + клік); None — за налаштуванням «автохов»."""
        text = self._text_of(item_id)
        if text is None:
            return
        if self._is_folder_card(item_id):      # картка підпапки: клік / Space / Enter — відкрити її
            self.select_category(item_id)
            return
        if self.append_armed:                  # режим Append: клік по запису = «текст запису + результат форматування»
            self._append_to(text, True if hide else None)
            return
        item = next((i for i in self.shown if i["id"] == item_id), None)
        if item and item.get("ctor") and not self._is_history() and not hide:
            self._open_ctor(item)              # конструктор: клік відкриває вибір продовжень (Alt+клік — лише стовбур і згорнути)
            return
        if item and item.get("v2") and not self._is_history() and not hide:
            self._open_v2(item)                # копіпаста v.2: клік відкриває вікно вибору аппендів (Alt+клік — лише основний текст і згорнути)
            return
        self._fill_warn = ""
        if item and not self._is_history():
            text = self._fill_snippet(text, card_user_link(item), count=item.get("user_count", 0), flags=item)
        warn, self._fill_warn = self._fill_warn, ""
        self.copy_to_clipboard(text, self._styled_html(item, text))

        def after() -> None:      # піднімаємо запис в історії вже ПІСЛЯ ховання вікна
            if self._is_history():
                self.history.bump(item_id)
                self.render(scroll_top=True)

        self._finish_pick("✓ Скопійовано: " + clip(preview(text, 1, 60).replace("\n", " "), 50) +
                          ("  ·  " + warn if warn else ""), after, hide=hide)

    def _open_v2(self, item: dict) -> None:
        """Вікно вибору аппендів для копіпасти v.2. Результат копіюється; вікно програми ховається лише при Alt + клік."""
        cnt = clean_count(item.get("user_count", 0))
        res = V2Dialog(self, item["text"], item["v2"], uid=take(recent_numbers(self._history_texts()), cnt) or None,
                       link_on=card_user_link(item),
                       on_edit=lambda: self._edit_appends_inline(item["id"]),
                       filler=lambda txt, on: self._fill_snippet(txt, on, warn=False, count=cnt, flags=item),
                       display=default_view(item),
                       on_view=lambda v: (self.preset.set_snippet_view(item["id"], v), item.__setitem__("view", v))).run()
        if not res or not res["text"].strip():
            return
        self.copy_to_clipboard(res["text"], self._styled_html(item, res["text"]))
        self._finish_pick("✓ Скопійовано: " + clip(res["text"].replace("\n", " "), 60), hide=bool(res["hide"]))

    def _open_ctor(self, item: dict) -> None:
        """Вікно вибору конструкта; обраний текст (з тегами й користувачами з буфера) копіюється, програма ховається."""
        link_on = card_user_link(item)

        def finalize(text: str) -> tuple[str, str]:
            out, missing = self._resolve_tags(text)
            out = self._fill_snippet(out, link_on, warn=False, tags=False, count=item.get("user_count", 0), flags=item)
            warn = ("У буфері немає номерів для: " + ", ".join(tag_ref(m) for m in missing)) if missing else ""
            return out, warn
        dlg = self._ctor_dlg = CtorDialog(self, item["text"], item["ctor"], finalize,
                                          on_edit=lambda: self._edit_ctor_inline(item["id"]),
                                          display=default_view(item),
                                          on_view=lambda v: (self.preset.set_snippet_view(item["id"], v), item.__setitem__("view", v)))
        try:
            res = dlg.run()
        finally:
            self._ctor_dlg = None
        if res is None and self._back_on_show and self.folder_first and not self._hidden:
            self._back_on_show = False
            self.back_to_folders()
        if not res or not res["text"].strip():
            return
        self.copy_to_clipboard(res["text"], self._styled_html(item, res["text"]))
        msg = "✓ Скопійовано: " + clip(res["text"].replace("\n", " "), 60)
        if res.get("hide"):                         # Alt + клік — скопіювати й згорнути програму
            self._finish_pick(msg, hide=True)
            return
        self.back_to_folders()                      # інакше — повідомлення і назад до вибору папки (програма лишається)
        self._finish_pick(msg, hide=False)
        self.show_toast(msg)

    def _edit_ctor_inline(self, item_id: str) -> dict | None:
        found = self.preset.find_snippet(item_id)
        if not found:
            return None
        dlg = CtorEditDialog(self, found[1]["text"], found[1].get("ctor"), fill_plan=found[1].get("fill_plan"),
                             view=default_view(found[1]), record_id=item_id)
        res = dlg.run()
        if dlg.plan_changed:
            self.preset.set_snippet_plan(item_id, dlg.fill_plan)
        if res is None:
            return None
        self.preset.update_snippet(item_id, found[1]["text"], found[0]["id"], ctor=res or None)
        self._after_variants_edit(item_id, dlg, "ctor")
        self.render()
        return res

    def on_edit_ctor(self, item_id: str) -> None:
        """«⋯» → «Конструктор…»: існуючий запис стає копіпастою-конструктором (аппенди v.2, якщо були, прибираються)."""
        found = self.preset.find_snippet(item_id)
        if not found:
            return
        cat, snip = found
        dlg = CtorEditDialog(self, snip["text"], snip.get("ctor"), fill_plan=snip.get("fill_plan"),
                             view=default_view(dict(snip, v2=None)), record_id=item_id)
        res = dlg.run()
        if dlg.plan_changed and self.preset.set_snippet_plan(item_id, dlg.fill_plan):
            self.render()
        if res is None:
            return
        v2 = None if res else "keep"
        if self.preset.update_snippet(item_id, snip["text"], cat["id"], v2=v2, ctor=res or None):
            self._after_variants_edit(item_id, dlg, "ctor")
            self.render()
            self.set_status("✓ Конструктор збережено — клік по запису відкриє вибір продовжень" if res
                            else "Конструктів немає — запис знову звичайний")

    def _clip_has_ctor(self) -> bool:
        try:
            return self.root.clipboard_get().lstrip().startswith(CTOR_CLIP_MARK)
        except tk.TclError:
            return False

    def on_copy_ctor_variants(self, item_id: str) -> None:
        """«⋯» → «Копіювати варіанти конструкта / аппендів»: усе дерево варіантів → буфер (вставляється в інший
        конструктор або в аппенди — формат спільний)."""
        found = self.preset.find_snippet(item_id)
        if not found:
            return
        ctor = found[1].get("ctor") or v2_to_ctor(found[1]["text"], found[1].get("v2"))
        data = ctor_to_clip(ctor, found[1]["text"])
        if not data:
            return
        self.copy_to_clipboard(data)
        self.set_status(f"✓ Скопійовано варіантів: {ctor_count(ctor)}. «⋯» іншого запису → "
                        "«Вставити варіанти…» (або кнопка «⎘ Вставити варіанти» у редакторі)", 6000)

    def on_paste_ctor_variants(self, item_id: str) -> None:
        """«⋯» → «Вставити варіанти конструкта»: варіанти з буфера дописуються до конструктора запису (запис без
        конструктора стає конструктором); початок варіантів замінюється на текст цього запису."""
        found = self.preset.find_snippet(item_id)
        if not found:
            return
        cat, snip = found
        try:
            got = ctor_from_clip(self.root.clipboard_get(), snip["text"])
        except tk.TclError:
            got = None
        if not got:
            self.set_status("У буфері немає скопійованих варіантів конструкта", 4000)
            return
        if snip.get("v2") and not snip.get("ctor"):      # аппенди: вставлені варіанти стають аппендами (без втрат)
            add = (ctor_to_v2(snip["text"], got) or {}).get("options", [])
            ok = self.preset.update_snippet(item_id, snip["text"], cat["id"],
                                            v2={"options": snip["v2"]["options"] + add})
        else:
            ok = self.preset.update_snippet(item_id, snip["text"], cat["id"], ctor=ctor_merge(snip.get("ctor"), got))
        if ok:
            self.render()
            self.set_status(f"✓ Вставлено варіантів: {ctor_count(got)}", 4000)

    # -- єдина модель варіантів: вигляд вибору, аппенди ⇄ конструктор, спільні варіанти --------------------
    def _after_variants_edit(self, item_id: str, dlg, kind: str) -> None:
        """Після редактора варіантів: змінений вигляд вибору і записи для спільних варіантів."""
        if getattr(dlg, "view_changed", False):
            self.preset.set_snippet_view(item_id, dlg.view)
        self._apply_share_links(item_id, getattr(dlg, "share_links", None), kind)

    def _apply_share_links(self, item_id: str, links, kind: str = "ctor") -> None:
        for sid, ids in (links or {}).items():
            if self.preset.shared(sid):
                self.preset.link_shared(sid, set(ids) | {item_id}, kind)

    def on_variants_view(self, item_id: str, view: str) -> None:
        """«⋯» → «Вигляд вибору» → «Плитки» / «Список (як аппенди)»."""
        if self.preset.set_snippet_view(item_id, view):
            self.render()
            self.set_status("Вибір варіантів цього запису — " + ("список (як аппенди)" if view == "list" else "плитки"))

    def on_convert_variants(self, item_id: str, to: str) -> None:
        """«⋯» → «Перетворити на конструктор / на аппенди»: ті самі варіанти в іншій системі (без втрат)."""
        if self.preset.convert_snippet_variants(item_id, to):
            self.render()
            self.set_status("✓ Аппенди перетворено на конструктор" if to == "ctor" else
                            "✓ Конструктор перетворено на аппенди")

    def on_add_shared(self, item_id: str, sid: str) -> None:
        """«⋯» → «Спільні варіанти» → додати варіант з бібліотеки в цей запис (далі змінюється разом з усіма)."""
        found = self.preset.find_snippet(item_id)
        if not found:
            return
        kind = "v2" if found[1].get("v2") and not found[1].get("ctor") else "ctor"
        if self.preset.link_shared(sid, set(self.preset.shared_usage(sid)) | {item_id}, kind):
            self.render()
            self.set_status("✓ Спільний варіант додано — змінюйте його в будь-якому записі, зміниться всюди")

    def on_shared_library(self) -> None:
        if SharedLibraryDialog(self).run():
            self.render()

    def _variants_menu(self, m, item_id: str) -> None:
        """Пункти «⋯» запису для єдиної моделі варіантів (лише якщо є що показати)."""
        snip = (self.preset.find_snippet(item_id) or (None, {}))[1]
        has = bool(snip.get("v2") or snip.get("ctor"))
        if has:
            cur = default_view(snip)
            vm = self._new_menu()
            for v in VARIANT_VIEWS:
                vm.add_command(VIEW_LABELS[v], lambda v=v: self.on_variants_view(item_id, v), checked=cur == v)
            m.add_cascade("Вигляд вибору", vm, icon="▦")
            if snip.get("v2"):
                m.add_command("Перетворити на конструктор", lambda: self.on_convert_variants(item_id, "ctor"), icon="⇅")
                if not snip.get("ctor"):
                    m.add_command("Копіювати варіанти аппендів", lambda: self.on_copy_ctor_variants(item_id), icon="⧉")
            elif snip.get("ctor"):
                m.add_command("Перетворити на аппенди", lambda: self.on_convert_variants(item_id, "v2"), icon="⇅")
        if has or self.preset.shared_variants:
            sm = self._new_menu()
            present = self.preset_sids(snip)
            for e in self.preset.shared_variants:
                if e["id"] not in present:
                    sm.add_command("＋ " + clip(variant_title(e["node"]), 50),
                                   lambda e=e: self.on_add_shared(item_id, e["id"]), icon="⇄")
            if sm.items:
                sm.add_separator()
            sm.add_command("Бібліотека спільних варіантів…", self.on_shared_library, icon="⇄")
            m.add_cascade("Спільні варіанти", sm, icon="⇄")

    @staticmethod
    def preset_sids(snip: dict) -> set:
        return _tree_sids((snip.get("v2") or {}).get("options")) | _tree_sids((snip.get("ctor") or {}).get("options"))

    def on_remove_ctor(self, item_id: str) -> None:
        found = self.preset.find_snippet(item_id)
        if found and self.preset.update_snippet(item_id, found[1]["text"], found[0]["id"], ctor=None):
            self.render()
            self.set_status("Конструктор прибрано — запис знову звичайний")

    def _resolve_tags(self, text: str) -> tuple[str, list[str]]:
        """Теги {{user}} і власні {{назва}} → значення з останніх номерів у буфері."""
        return resolve_tags(text, self.preset.tags, self._history_texts())

    def _history_texts(self) -> list[str]:
        return [i["text"] for i in self.history.items]

    def _fill_snippet(self, text: str, link_on: bool, warn: bool = True, tags: bool = True, count: int = 0,
                      flags: dict | None = None) -> str:
        """Заповнення тексту з історії буфера: теги {{user}} / {{назва}} → номери з останніх записів; «Email ___» →
        останній email; опції запису (flags): будь-яка «___» → email-и, «___» → картки (4-цифрові значення);
        решта «___» → користувачі ПО ЧЕРЗІ; без заглушки й з увімкненою підстановкою — « in {LINK:USER:…:E}, …»
        (користувачі з останніх записів буфера; count — скільки, < 0 — лише N-й) у кінці."""
        texts = self._history_texts()
        if tags:
            text, missing = self._resolve_tags(text)
            if warn and missing:
                self.set_status("У буфері немає номерів для: " + ", ".join(tag_ref(m) for m in missing), 6000)
        fl = fill_flags(flags)
        out, info = fill_from_history(text, texts, users=link_on, count=count, split=self.settings["split_numbers"],
                                      email_word=fl["email_word"], email_any=fl["email_any"], cards=fl["cards"],
                                      plan=self._plan_for(flags))
        if warn:
            msgs = []
            if info["emails"]:
                msgs.append("в історії буфера немає email")
            if info["cards"]:
                msgs.append("в історії немає карток (останні записи — не 4-цифрові значення)")
            if info["users"]:
                msgs.append("в історії буфера немає користувача — без {LINK:USER:…:E}")
            if info["left"] and not msgs:
                msgs.append("значень в історії менше, ніж заглушок «___» — решта лишилась порожньою")
            self._fill_warn = ("Увага: " + "; ".join(msgs)) if msgs else ""
            if msgs:
                self.set_status(self._fill_warn, 6000)
        return out

    def _plan_for(self, item: dict | None) -> dict | None:
        """Черга / одне для всіх ______: власний план запису, інакше загальний (⚙); None — як в опціях (галочки)."""
        plan = clean_fill_plan((item or {}).get("fill_plan")) or clean_fill_plan(self.settings["fill_plan"])
        return plan if plan and plan["mode"] != "auto" else None

    def on_snippet_plan(self, item_id: str) -> None:
        """«⋯» → «Підстановка замість ______» → «Черга / одне для всіх…» для цього запису."""
        found = self.preset.find_snippet(item_id)
        if not found:
            return
        res = FillPlanDialog(self, found[1].get("fill_plan"), sample=found[1]["text"], own=True).run()
        if res is None:
            return
        plan = None if res == "inherit" else res
        if self.preset.set_snippet_plan(item_id, plan):
            self.render()
            self.set_status("Підстановка замість ______: " + (fill_plan_label(plan) if plan else
                            "як у загальних налаштуваннях (⚙)"), 5000)

    def on_global_plan(self) -> None:
        """⚙ → «Підстановка замість ______…»: черга / одне для всіх — для всіх записів і фраз без власного плану."""
        res = FillPlanDialog(self, self.settings["fill_plan"]).run()
        if res is None or res == "inherit":
            return
        self.set_global_plan(res)

    def on_category_random_color(self, cat_id: str) -> None:
        cat = self.preset.category(cat_id)
        if cat and self.preset.set_category_color(cat_id, random_color(cat["color"])):
            self.settings.note_color(self.preset.category(cat_id)["color"])
            self.render()
            self.set_status("⚄ Папка отримала випадковий колір (насиченість — як була)", 3000)

    def on_snippet_random_color(self, item_id: str) -> None:
        found = self.preset.find_snippet(item_id)
        if found and self.preset.set_snippet_color(item_id, random_color(found[1].get("color") or found[0]["color"])):
            self.render()
            self.set_status("⚄ Запис отримав випадковий колір (насиченість — як була)", 3000)

    def on_category_sat(self, cat_id: str) -> None:
        cat = self.preset.category(cat_id)
        if not cat:
            return

        def apply(v):
            self.preset.set_category_sat(cat_id, v)
            obj = self._row_objs.get(cat_id)
            if obj is not None:
                obj.sig = None
            self.render()
        SatDialog(self, f"Насиченість папки «{clip(cat['name'], 20)}»", cat.get("sat"), sat_of(1), apply).run()

    def on_snippet_sat(self, item_id: str) -> None:
        found = self.preset.find_snippet(item_id)
        if not found:
            return

        def apply(v):
            self.preset.set_snippet_sat(item_id, v)
            self.render()
            self.flush_render()
        SatDialog(self, "Насиченість запису", found[1].get("sat"), sat_of(0), apply).run()

    def set_folder_hide_right(self, cat_id: str, on: bool) -> None:
        """Галочка «Ховати форматування й фрази»: у цій папці права колонка згорнута — записи на всю ширину."""
        if cat_id == HISTORY:
            self.settings["hide_right_history"] = bool(on)
        elif not self.preset.set_category_hide_right(cat_id, on):
            return
        self._apply_page()
        self._sync_hide_checks()
        self.root.after_idle(self._relayout_now)
        self.set_status("У цій папці форматування й фрази згорнуті вправо" if on else
                        "У цій папці форматування й фрази знову праворуч", 4000)

    def set_home_hide_right(self, on: bool) -> None:
        self.settings["hide_right_home"] = bool(on)
        self._apply_page()
        self._sync_hide_checks()
        self.root.after_idle(self._relayout_now)
        self.set_status("Головний екран: форматування й фрази згорнуті вправо" if on else
                        "Головний екран: форматування й фрази праворуч", 4000)

    def _sync_right_hidden(self) -> bool:
        """Права колонка (форматування + фрази) згорнута для цієї папки / головного екрана — прибираємо її, а
        записи (чи плитки папок) займають усю ширину й стають по центру. Повертає, чи щось змінилось."""
        hide = self._right_hidden()
        shown = bool(self.right.winfo_manager())
        changed = hide == shown
        if hide and shown:
            if self.nav_zone == "right":
                self._nav_leave_right()
            self.right.grid_forget()
        elif not hide and not shown:
            self.right.grid(row=0, column=3, sticky="nsew")
        extra = 1 if hide else 0
        pad = (0, 0) if hide else (0, 7)
        try:
            if not self.folder_first:
                self.mid.grid_configure(columnspan=1 + extra, padx=pad)
            elif self.page == "folders":
                self.left.grid_configure(columnspan=3 + extra, padx=pad)
            else:
                self.mid.grid_configure(columnspan=3 + extra, padx=pad)
        except tk.TclError:
            pass
        self._sync_hide_checks()
        return changed

    def _right_hidden(self) -> bool:
        """Чи згорнута зараз права колонка (форматування + швидкі фрази)."""
        if self.folder_first and self.page == "folders":
            return bool(self.settings["hide_right_home"])
        if self.view == HISTORY:
            return bool(self.settings["hide_right_history"])
        cat = self.preset.category(self.view)
        return bool(cat and cat.get("hide_right"))

    def _sync_hide_checks(self) -> None:
        """Галочки «Сховати форматування й фрази» (головний екран і шапка записів) — за поточним станом."""
        for var, val in ((getattr(self, "v_hide_home", None), self.settings["hide_right_home"]),
                         (getattr(self, "v_hide_folder", None), self._folder_hidden_flag())):
            if var is not None and bool(var.get()) != bool(val):
                var.set(bool(val))

    def _folder_hidden_flag(self) -> bool:
        if self.view == HISTORY:
            return bool(self.settings["hide_right_history"])
        cat = self.preset.category(self.view)
        return bool(cat and cat.get("hide_right"))

    def _last_user(self) -> str | None:
        """Останній користувач з історії буфера: {LINK:USER:1236:E}, «User #1236» або просто число."""
        return last_user_id(i["text"] for i in self.history.items)

    def _edit_appends_inline(self, item_id: str) -> dict | None:
        """Редактор пунктів з вікна вибору; зберігає в запис. Повертає нові аппенди ({} — прибрано) або None (скасовано)."""
        found = self.preset.find_snippet(item_id)
        if not found:
            return None
        dlg = V2OptionsDialog(self, found[1].get("v2"), main=found[1]["text"], view=default_view(found[1]),
                              record_id=item_id)
        res = dlg.run()
        if res is None:
            return None
        self.preset.update_snippet(item_id, found[1]["text"], found[0]["id"], res or None)
        self._after_variants_edit(item_id, dlg, "v2")
        self.render()
        return res

    def _append_to(self, base: str, close: bool | None = None) -> None:
        """Append: у буфер потрапляє «запис + результат форматування»; сам запис у пресеті НЕ змінюється.
        close: True — сховати вікно, False — лишити, None — за налаштуванням «автохов»."""
        src = self.armed_src or "format"
        result = self._armed_result()
        if not result:
            self.set_status("Поле введення порожнє — нічого дописувати (Esc — вийти з режиму Append)"
                            if self.armed_src != "refund" else "Позначте фразу — нічого дописувати (Esc — вийти з режиму Append)")
            return
        fmt = self.preset.format(self.sel_format) if (self.sel_format and self.armed_src not in ("refund", "clip")) else None
        join = APPENDERS.get(fmt["type"], append_result) if fmt else append_result
        out = join(base, result)
        self.copy_to_clipboard(out)
        self.append_armed = False
        self._finish_pick("✓ Дописано і скопійовано: " + clip(out.replace("\n", " "), 70),
                          lambda: self._after_format_pick(src),
                          hide=close)

    def show_toast(self, text: str, ms: int = 2200) -> None:
        """Помітне повідомлення поверх вікна (зелена плашка внизу посередині), зникає саме."""
        old = getattr(self, "_toast", None)
        if old is not None:
            try:
                old.destroy()
            except tk.TclError:
                pass
        try:
            self._toast = lbl = tk.Label(self.root, text=clip(text, 90), font=self.pf.bold, fg="#ffffff",
                                         bg=self.col(COPIED), padx=18, pady=10)
            lbl.place(relx=0.5, rely=1.0, y=-int(48 * self.scaling()), anchor="s")
            lbl.lift()
            lbl.bind("<Button-1>", lambda e: lbl.destroy())
            lbl.after(ms, lambda: lbl.winfo_exists() and lbl.destroy())
        except tk.TclError:
            self._toast = None

    def _finish_pick(self, status: str, work=None, hide: bool | None = None) -> None:
        """Завершення вибору: якщо ввімкнено автохов (або hide=True) — вікно зникає ОДРАЗУ, а вся решта роботи
        (запис на диск, перебудова карток) робиться вже у фоні, коли вікна не видно."""
        hide = bool(self.settings["autohide"]) if hide is None else hide
        if hide and not self._hide_or_iconify("pick"):
            status += "  ·  " + self._no_way_back_text()       # вікно лише згорнуте — пояснюємо чому
        self.set_status(status, 9000 if "·" in status else 4000)
        if work:
            if hide:
                self.root.after(15, work)
            else:
                work()

    def _hide_or_iconify(self, why: str = "pick") -> bool:
        """Ховає вікно (withdraw), якщо є шлях назад (гаряча клавіша, трей або повторний запуск exe) → True;
        інакше — згортає в панель завдань, пояснює чому, → False."""
        if self._can_hide():
            self.log(f"hide[{why}] withdraw hotkey_ok={self.hotkey_ok} tray={bool(self.tray)} "
                     f"relaunch={self.relaunch_ok}")
            self.hide_window()
            return True
        self.log(f"hide[{why}] NO way back (hotkey_ok={self.hotkey_ok}, tray={bool(self.tray)}) -> iconify")
        self.root.iconify()
        self.set_status(self._no_way_back_text(), 9000)
        return False

    def put_in_category(self, item_id: str, cat_id: str) -> None:
        """З історії — копіює запис у категорію; запис пресета — переміщує між категоріями."""
        cat = self.preset.category(cat_id)
        if not cat:
            return
        if self._is_folder_card(item_id):              # підпапку перетягнули на іншу папку — стає її підпапкою
            self.on_nest_category(item_id, cat_id)
            return
        if self._is_history():
            text = self._text_of(item_id) or (self.history.find(item_id) or {}).get("text")
            if not text:
                return
            before = self.preset.count(cat_id)
            self.preset.add_snippet(cat_id, text)
            added = self.preset.count(cat_id) > before
            self.render()
            self.set_status(f"✓ Збережено в «{cat['name']}»" if added else f"Такий запис уже є в «{cat['name']}»")
        else:
            found = self.preset.find_snippet(item_id)
            if found and found[0]["id"] != cat_id and self.preset.move_snippet(item_id, cat_id):
                self.render()
                self.set_status(f"✓ Переміщено в «{cat['name']}»")

    def on_delete(self, item_id: str) -> None:
        self.log(f"delete {str(item_id)[:8]} view={self.view[:8]}")
        if self._is_folder_card(item_id):
            self.on_delete_category(item_id)       # папка — лише з підтвердженням
            return
        ids = [i["id"] for i in self.shown]
        if item_id in ids and item_id == self.sel_id:   # після видалення виділення переходить на сусіда
            nxt = ids[ids.index(item_id) + 1:] or ids[: ids.index(item_id)][::-1]
            self.sel_id = nxt[0] if nxt else None
        if self._is_history():
            gone = self.history.find(item_id)
            if gone:
                self.forget_recent(gone["text"])
            self.history.remove(item_id)
        else:
            self.preset.remove_snippet(item_id)
        self.render()

    def on_add_button(self) -> None:
        """«＋ Додати»: у відкритій папці — вибір: нова копіпаста або нова підпапка цієї папки."""
        cat = self.preset.category(self.view)
        if cat is None or self.view == PHRASES_ID or self._picking():
            self.on_add()
            return
        m = self._new_menu()
        m.add_command("Нова копіпаста…", self.on_add, icon="✎")
        m.add_command(f"Створити як підпапку в «{clip(cat['name'], 24)}»…", lambda: self.on_new_subfolder(self.view),
                      icon="▸")
        b = self.add_btn
        self._popup(m, b.winfo_rootx(), b.winfo_rooty() + b.winfo_height() + 4)

    def on_add(self) -> None:
        if not self.preset.categories and not self.preset.category(self.view) \
                and not self.on_new_category(select=False):       # у «Швидкі фрази» можна додавати й без жодної папки
            return
        cat = self.view if self.preset.category(self.view) else (
            self._last_cat if self.preset.category(self._last_cat) else self.preset.categories[0]["id"])
        dlg = SnippetDialog(self, "Новий запис", "", cat)
        result = dlg.run()
        if not result:
            return
        text, cat_id, *rest = result
        snip = self.preset.add_snippet(cat_id, text, rest[0] if rest else None, rest[1] if len(rest) > 1 else None,
                                       rest[2] if len(rest) > 2 else None)
        if snip and getattr(dlg, "plan_changed", False):
            self.preset.set_snippet_plan(snip["id"], dlg.fill_plan)
        if snip:
            self._after_snippet_dialog(snip["id"], dlg, None)
            self.view, self._last_cat, self.sel_id = cat_id, cat_id, snip["id"]
            if self._query():
                self.set_search("")
            self.limit = PAGE
            self.render(scroll_top=True)
            if self.folder_first:
                self._set_page("records")
            self.set_status("✓ Додано")

    def _after_snippet_dialog(self, item_id: str, dlg, old_view) -> None:
        """Діалог запису: вигляд вибору (якщо змінено) і спільні варіанти з вкладених редакторів."""
        view = getattr(dlg, "view", None)
        if view and view != old_view:
            self.preset.set_snippet_view(item_id, view)
        snip = (self.preset.find_snippet(item_id) or (None, {}))[1]
        self._apply_share_links(item_id, getattr(dlg, "share_links", None),
                                "v2" if snip.get("v2") and not snip.get("ctor") else "ctor")

    def on_edit(self, item_id: str) -> None:
        found = self.preset.find_snippet(item_id)
        if not found:
            return
        dlg = SnippetDialog(self, "Редагування", found[1]["text"], found[0]["id"], found[1].get("v2"),
                            found[1].get("ctor"), found[1].get("style"), fill_plan=found[1].get("fill_plan"),
                            view=found[1].get("view"), record_id=item_id)
        result = dlg.run()
        if result and getattr(dlg, "plan_changed", False):
            self.preset.set_snippet_plan(item_id, dlg.fill_plan)
        if result and self.preset.update_snippet(item_id, result[0], result[1], result[2] if len(result) > 2 else "keep",
                                                 result[3] if len(result) > 3 else "keep",
                                                 result[4] if len(result) > 4 else "keep"):
            self._after_snippet_dialog(item_id, dlg, found[1].get("view"))
            self.render()
            self.set_status("✓ Запис оновлено")

    def on_edit_appends(self, item_id: str) -> None:
        """«⋯» → «Додати / Редагувати аппенди…»: існуючий запис стає копіпастою v.2 (текст і папка не змінюються)."""
        found = self.preset.find_snippet(item_id)
        if not found:
            return
        cat, snip = found
        dlg = V2OptionsDialog(self, snip.get("v2"), main=snip["text"], view=default_view(dict(snip, ctor=None, v2=1)),
                              record_id=item_id)
        res = dlg.run()
        if res is None:                                  # «Скасувати»
            return
        if self.preset.update_snippet(item_id, snip["text"], cat["id"], res or None):
            self._after_variants_edit(item_id, dlg, "v2")
            self.render()
            self.set_status("✓ Аппенди збережено — клік по запису відкриє вибір" if res
                            else "Аппендів немає — запис знову звичайний")

    def on_toggle_user_link(self, item_id: str, on: bool) -> None:
        if self.preset.set_snippet_user_link(item_id, on):
            self.render()
            self.set_status("Користувач з історії підставлятиметься: … in {LINK:USER:…:E}" if on
                            else "Користувача з історії більше не підставляємо")

    def on_remove_appends(self, item_id: str) -> None:
        found = self.preset.find_snippet(item_id)
        if found and self.preset.update_snippet(item_id, found[1]["text"], found[0]["id"], None):
            self.render()
            self.set_status("Аппенди прибрано — запис знову звичайний")

    def on_clear(self) -> None:
        """Без підтвердження: історія — тимчасова, а записи пресета ця дія не зачіпає."""
        self.history.clear()
        self.forget_recent()
        self.render(scroll_top=True)
        self.set_status("✓ Історію очищено")

    # -- категорії ----------------------------------------------------------
    @smooth
    def select_category(self, key: str) -> None:
        self.log(f"select_category {key[:8]}")
        if self.nav_zone == "right":                   # клік мишею по папці з правої колонки — «курсор» там гасне
            self._right_mark(None)
            self.nav_zone = "cards"
        if self.nav_zone == "folders":                 # клік мишею по папці — «курсор» повертається до записів
            self._nav_mark(None)
            self.nav_zone = "cards"
        if key != self.view:
            keep_clip = self.append_armed and self.armed_src == "clip"   # Append з «Буфер обміну» — до вибору запису
            self._collapse_format()            # формати при переході між папками згорнуті, Append скасовано
            self.clear_checked()
            if keep_clip and self._clip_text():
                self._set_armed(True, "clip")
                self._refresh_banner(self._clip_text())
                self._sync_clip_buttons()
        self.view = key
        if key != HISTORY:
            self._last_cat = key
        self.sel_id = None
        self.limit = PAGE
        self._apply_rec_tiles(self._effective_tiles(), render=False)    # у кожної папки може бути свій вигляд
        self.render(scroll_top=True)
        if self.folder_first and self.page != "records":
            self._set_page("records")
        elif self._sync_right_hidden():
            self.root.after_idle(self._relayout_now)

    def on_new_category(self, for_item: str | None = None, select: bool = True) -> dict | None:
        name = TextDialog(self, "Нова категорія", "Назва категорії:").run()
        if name is None:
            return None
        cat = self.preset.add_category(name)
        if not cat:
            messagebox.showinfo(APP_NAME, "Порожня назва або така категорія вже існує.", parent=self.root)
            return None
        if for_item:
            self.put_in_category(for_item, cat["id"])
        elif select:
            self.view, self.sel_id, self._last_cat = cat["id"], None, cat["id"]
        self.render(scroll_top=True)
        return cat

    def on_rename_category(self, cat_id: str) -> None:
        cat = self.preset.category(cat_id)
        if not cat:
            return
        name = TextDialog(self, "Перейменування", "Нова назва:", cat["name"]).run()
        if name is not None and not self.preset.rename_category(cat_id, name):
            messagebox.showinfo(APP_NAME, "Порожня назва або така категорія вже існує.", parent=self.root)
        self.render()

    def on_delete_category(self, cat_id: str) -> None:
        cat = self.preset.category(cat_id)
        if not cat:
            return
        parent = self.preset.parent_of(cat_id)
        n = len(cat["snippets"])
        extra = f" і {n} {'запис' if n == 1 else 'записів'}" if n else ""
        if messagebox.askyesno(APP_NAME, f"Видалити категорію «{cat['name']}»{extra}?\nЦю дію не можна скасувати.",
                               parent=self.root):
            self.preset.delete_category(cat_id)
            if self.view == cat_id:
                self.view = parent["id"] if parent else HISTORY
            self.render(scroll_top=True)

    def on_move_category(self, cat_id: str, delta: int) -> None:
        home = [c["id"] for c in self.home_cats()]
        if cat_id in home or cat_id == PHRASES_ID:
            if cat_id in home and self._place_home(cat_id, home.index(cat_id) + delta):
                self.render()
            return
        parent = self.preset.parent_of(cat_id)     # підпапка — серед записів своєї папки
        if parent is not None:
            ids = [i["id"] for i in self.preset.folder_items(parent["id"])]
            self.preset.place_in_folder(parent["id"], cat_id, max(0, ids.index(cat_id) + delta))
            self.render()

    def _popup(self, model: MenuModel, x: int, y: int) -> None:
        self.menu = model
        PopupMenu(self, model).show(x, y)

    # -- кольори --------------------------------------------------------------
    def on_category_color(self, cat_id: str) -> None:
        cat = self.preset.category(cat_id)
        if not cat:
            return
        res = ColorDialog(self, f"Колір категорії «{clip(cat['name'], 20)}»", cat["color"]).run()
        if res and res[0] == "set" and self.preset.set_category_color(cat_id, res[1]):
            self.render()           # колір одразу підхоплюють крапка в списку й усі записи категорії
            self.set_status("✓ Колір категорії змінено — записи без власного кольору підхопили його")

    def on_snippet_color(self, item_id: str) -> None:
        found = self.preset.find_snippet(item_id)
        if not found:
            return
        cat, snip = found
        res = ColorDialog(self, "Колір запису", snip.get("color") or cat["color"], allow_reset=True,
                          reset_label="Як у папки").run()
        if not res:
            return
        ok = self.preset.set_snippet_color(item_id, None if res[0] == "reset" else res[1])
        if ok:
            self.render()
            self.set_status("✓ Запис знову має колір папки" if res[0] == "reset" else "✓ Власний колір запису збережено")

    def on_snippet_border(self, item_id: str) -> None:
        """Власний колір рамки запису (товщина — ⚙ → «Рамки»)."""
        found = self.preset.find_snippet(item_id)
        if not found:
            return
        cat, snip = found
        res = ColorDialog(self, "Колір рамки запису", snip.get("border") or cat.get("border"), allow_reset=True,
                          reset_label="Як у папки").run()
        if res and self.preset.set_snippet_border(item_id, None if res[0] == "reset" else res[1]):
            self.render()
            self.set_status("✓ Рамка запису — як у папки" if res[0] == "reset" else
                            "✓ Колір рамки запису збережено (товщина — ⚙ → «Рамки»)")

    def on_category_border(self, cat_id: str) -> None:
        """Колір рамки папки — і всіх її записів, що не мають власної рамки."""
        cat = self.preset.category(cat_id)
        if not cat:
            return
        res = ColorDialog(self, f"Колір рамки папки «{clip(cat['name'], 20)}»", cat.get("border"), allow_reset=True,
                          reset_label="Від кольору").run()
        if res and self.preset.set_category_border(cat_id, None if res[0] == "reset" else res[1]):
            self.render()
            self.set_status("✓ Рамка папки — від її кольору" if res[0] == "reset" else
                            "✓ Колір рамки папки збережено (товщина — ⚙ → «Рамки»)")

    def on_format_color(self, fid: str) -> None:
        fmt = self.preset.format(fid)
        if not fmt:
            return
        res = ColorDialog(self, f"Колір формату «{clip(fmt['name'], 20)}»", fmt["color"]).run()
        if res and res[0] == "set" and self.preset.set_format_color(fid, res[1]):
            self.render()
            self.set_status("✓ Колір формату змінено")

    def on_move_format(self, fid: str, delta: int) -> None:
        """Вгору/вниз серед формату, видимих у цій папці."""
        order = list(self._fmt_order)
        if fid not in order:
            return
        k = max(0, min(len(order) - 1, order.index(fid) + delta))
        if k != order.index(fid):
            self._move_format_among_visible(fid, k)

    def show_format_menu(self, x: int, y: int, fid: str) -> None:
        m = self._new_menu()
        m.add_command("Колір…", lambda: self.on_format_color(fid), icon="●")
        m.add_command("Перемістити вгору", lambda: self.on_move_format(fid, -1), icon="↑")
        m.add_command("Перемістити вниз", lambda: self.on_move_format(fid, 1), icon="↓")
        self._popup(m, x, y)

    def show_category_menu(self, x: int, y: int, cat_id: str) -> None:
        m = self._new_menu()
        if cat_id == PHRASES_ID:
            on = bool(self.settings["phrases_tile"])
            m.add_command("Показувати серед папок", lambda: self.set_phrases_tile(not on), icon="▦", checked=on)
        else:
            m.add_command("Перейменувати…", lambda: self.on_rename_category(cat_id), icon="✎")
        cat = self.preset.category(cat_id) or {}
        m.add_command("Колір…", lambda: self.on_category_color(cat_id), icon="●")
        m.add_command("Випадковий колір", lambda: self.on_category_random_color(cat_id), icon="⚄")
        m.add_command("Насиченість…" + (f"  ({cat['sat']} %)" if cat.get("sat") is not None else ""),
                      lambda: self.on_category_sat(cat_id), icon="◐")
        m.add_command("Ховати форматування й фрази в цій папці", lambda: self.set_folder_hide_right(
            cat_id, not cat.get("hide_right")), icon="⇥", checked=bool(cat.get("hide_right")))
        m.add_command("Фігура…", lambda: self.on_category_shape(cat_id),
                      icon=(self.preset.category(cat_id) or {}).get("shape") or "★")
        m.add_command("Колір рамки…", lambda: self.on_category_border(cat_id), icon="▢")
        m.add_command("Перемістити вгору", lambda: self.on_move_category(cat_id, -1), icon="↑")
        m.add_command("Перемістити вниз", lambda: self.on_move_category(cat_id, 1), icon="↓")
        if cat_id != PHRASES_ID:
            m.add_separator()
            m.add_command("Нова підпапка…", lambda: self.on_new_subfolder(cat_id), icon="＋")
            m.add_cascade("Об'єднати з папкою / перенести", self._merge_menu(cat_id), icon="⇢")
            if cat.get("parent"):
                m.add_command("Винести на головний екран (не підпапка)", lambda: self.on_nest_category(cat_id, None),
                              icon="⇱")
        m.add_separator()
        if cat_id != PHRASES_ID:
            m.add_command("Видалити категорію…", lambda: self.on_delete_category(cat_id), danger=True, icon="✕")
        self._popup(m, x, y)

    def _folder_targets(self, exclude: str | None = None) -> list[dict]:
        """Папки для «Перемістити в…» / «Об'єднати з…»: усі (крім ``exclude`` і її підпапок), повним шляхом."""
        bad = {exclude} | {d["id"] for d in self.preset.descendants(exclude)} if exclude else set()
        return [c for c in self.preset.categories if c["id"] not in bad]

    def _merge_menu(self, cat_id: str) -> MenuModel:
        """Підменю папки: для кожної іншої папки — «як підпапку» (папка зі всіма записами стає підпапкою цілі) або
        «лише записи» (записи й підпапки переходять у ціль, сама папка зникає)."""
        sub = self._new_menu()
        cat = self.preset.category(cat_id) or {"name": ""}
        targets = self._folder_targets(cat_id)
        for t in targets:
            one = self._new_menu()
            one.add_command(f"Як підпапку: «{t['name']}» / «{cat['name']}»", lambda tid=t["id"]: self.on_nest_category(
                cat_id, tid), icon="▸", checked=cat.get("parent") == t["id"])
            one.add_command(f"Лише записи — перенести в «{t['name']}» (без підпапки)",
                            lambda tid=t["id"]: self.on_merge_category(cat_id, tid), icon="⇢")
            sub.add_cascade(self.preset.category_path(t["id"]), one, icon=t.get("shape") or "●")
        if not targets:
            sub.add_command("Інших папок немає", lambda: None)
        sub.add_separator()
        sub.add_command(f"Лише записи — у «{PHRASES_NAME}»", lambda: self.on_merge_category(cat_id, PHRASES_ID),
                        icon="★")
        return sub

    def on_nest_category(self, cat_id: str, target_id: str | None) -> None:
        cat = self.preset.category(cat_id)
        if not cat or not self.preset.nest_category(cat_id, target_id):
            self.set_status("Так перемістити папку не можна", 3000)
            return
        self.render()
        where = f"підпапка «{self.preset.category_path(cat_id)}»" if target_id else "на головному екрані"
        self.set_status(f"✓ «{cat['name']}» — тепер {where}", 5000)

    def on_merge_category(self, cat_id: str, target_id: str) -> None:
        cat, dest = self.preset.category(cat_id), self.preset.category(target_id)
        if not cat or not dest:
            return
        n = len(cat["snippets"])
        if not messagebox.askyesno(APP_NAME, f"Перенести всі записи ({n}) і підпапки з «{cat['name']}» у "
                                             f"«{dest['name']}»?\nПапка «{cat['name']}» після цього зникне.",
                                   parent=self.root):
            return
        moved = self.preset.merge_category(cat_id, target_id)
        if moved < 0:
            self.set_status("Так об'єднати папки не можна", 3000)
            return
        if self.view == cat_id:
            self.view = target_id
        self.render(scroll_top=True)
        self.set_status(f"✓ Перенесено в «{dest['name']}»: {moved} записів" + (
            f" (однакових не дублювали: {n - moved})" if n - moved else ""), 5000)

    def show_menu(self, x: int, y: int, item_id: str) -> None:
        text = self._text_of(item_id)
        if text is None:
            return
        self.sel_id = item_id
        self._highlight_selection()
        if self._is_folder_card(item_id):
            self.show_category_menu(x, y, item_id)
            return
        hist = self._is_history()
        m = self._new_menu()
        m.add_command("Копіювати", lambda: self.copy_item(item_id), icon="❐")
        if not hist:
            m.add_command("Редагувати…", lambda: self.on_edit(item_id), icon="✎")
            has_v2 = bool((self.preset.find_snippet(item_id) or (None, {}))[1].get("v2"))
            m.add_command("Редагувати аппенди…" if has_v2 else "Додати аппенди…", lambda: self.on_edit_appends(item_id),
                          icon="▶")
            if has_v2:
                m.add_command("Прибрати аппенди", lambda: self.on_remove_appends(item_id), icon="○")
            has_ctor = bool((self.preset.find_snippet(item_id) or (None, {}))[1].get("ctor"))
            m.add_command("Редагувати конструктор…" if has_ctor else "Конструктор…", lambda: self.on_edit_ctor(item_id),
                          icon="⧉")
            if has_ctor:
                m.add_command("Копіювати варіанти конструкта", lambda: self.on_copy_ctor_variants(item_id), icon="⧉")
            if self._clip_has_ctor():
                m.add_command("Вставити варіанти конструкта", lambda: self.on_paste_ctor_variants(item_id), icon="⎘")
            if has_ctor:
                m.add_command("Прибрати конструктор", lambda: self.on_remove_ctor(item_id), icon="○")
            self._variants_menu(m, item_id)
            item = next((i for i in self.shown if i["id"] == item_id), {})
            snip = (self.preset.find_snippet(item_id) or (None, {}))[1]
            on = card_user_link(item)
            fill = self._new_menu()                     # усе «додавати … замість ______» — в одному підменю
            fill.add_command(("✓ " if on else "") + "Додавати користувача з історії (in {LINK:USER:…:E})",
                             lambda: self.on_toggle_user_link(item_id, not on), icon="@")
            if on:
                fill.add_cascade("Скільки користувачів брати", self._count_menu(
                    snip.get("user_count", 0), lambda n: self._set_snippet_count(item_id, n)), icon="#")
            self._fill_flag_items(fill, fill_flags(snip), lambda key, val: self.on_snippet_flag(item_id, key, val))
            fill.add_separator()
            fill.add_command("Черга / одне для всіх ______…  (" + (
                fill_plan_label(snip["fill_plan"]) if snip.get("fill_plan") else "як у ⚙: " +
                fill_plan_label(self.settings["fill_plan"])) + ")", lambda: self.on_snippet_plan(item_id), icon="⇢")
            m.add_cascade("Підстановка замість ______", fill, icon="@")
            m.add_command("Колір запису…", lambda: self.on_snippet_color(item_id), icon="●")
            m.add_command("Випадковий колір", lambda: self.on_snippet_random_color(item_id), icon="⚄")
            m.add_command("Насиченість…" + (f"  ({snip['sat']} %)" if snip.get("sat") is not None else ""),
                          lambda: self.on_snippet_sat(item_id), icon="◐")
            m.add_command("Колір рамки…", lambda: self.on_snippet_border(item_id), icon="▢")
        sub = self._new_menu()
        cur = None if hist else (self.preset.find_snippet(item_id) or ({"id": None},))[0]["id"]
        if cur == PHRASES_ID:
            starred = bool((self.preset.find_snippet(item_id) or (None, {}))[1].get("star"))
            m.add_command("★ У швидкому доступі (права колонка)", lambda: self.on_star(item_id, not starred),
                          icon="★", checked=starred)
        for c in self.preset.categories:
            sub.add_command(self.preset.category_path(c["id"]), lambda cid=c["id"]: self.put_in_category(item_id, cid),
                            dot=c["color"], checked=cur == c["id"])
        sub.add_command(PHRASES_NAME, lambda: self.put_in_category(item_id, PHRASES_ID),
                        dot=self.preset.phrases_cat.get("color"), checked=cur == PHRASES_ID)
        if self.preset.categories:
            sub.add_separator()
        sub.add_command("＋ Нова категорія…", lambda: self.on_new_category(for_item=item_id))
        m.add_cascade("Зберегти в категорію" if hist else "Перемістити в категорію", sub, icon="➜")
        if not hist and not self._cells_on():          # у сітці клітинок місце задає перетягування
            m.add_command("Вгору", lambda: (self.preset.reorder_snippet(item_id, -1), self.render()), icon="↑")
            m.add_command("Вниз", lambda: (self.preset.reorder_snippet(item_id, 1), self.render()), icon="↓")
        m.add_separator()
        m.add_command("Видалити", lambda: self.on_delete(item_id), danger=True, icon="✕")
        self._popup(m, x, y)

    # -- пресети --------------------------------------------------------------
    def _popup_preset_menu(self, x: int | None = None, y: int | None = None) -> None:
        if x is None:
            x, y = self.gear.winfo_rootx() - int(180 * self.scaling()), self.gear.winfo_rooty() + self.gear.winfo_height()
        self._popup(self._build_preset_menu(self._new_menu()), x, y)

    def _build_preset_menu(self, m: MenuModel) -> MenuModel:
        m.add_command("Новий пресет…", self.on_new_preset, icon="＋")
        m.add_command("Відкрити пресет…", self.on_open_preset, icon="▤")
        m.add_command("Зберегти як…", self.on_save_preset_as, icon="⇩")
        m.add_command("Перейменувати пресет…", self.on_rename_preset, icon="✎")
        m.add_command("Імпортувати з файлу (додати до поточного)…", self.on_import_preset, icon="⇧")
        m.add_separator()
        m.add_command("Показати файл у теці", self.on_reveal_preset, icon="▤")
        recent = [p for p in self.settings["recent_presets"]
                  if os.path.exists(p) and os.path.abspath(p) != os.path.abspath(self.preset.path)]
        if recent:
            sub = self._new_menu()
            for p in recent:
                sub.add_command(clip(os.path.basename(p), 50), lambda path=p: self.open_preset_path(path))
            m.add_cascade("Останні", sub, icon="◷")
        return m

    _FILETYPES = [("Пресет", "*" + PRESET_SUFFIX), ("JSON", "*.json"), ("Усі файли", "*.*")]

    def switch_preset(self, preset: Preset, message: str) -> None:
        self._collapse_format()
        self.clear_checked()
        self.preset = preset
        self.settings.remember_preset(preset.path)
        self.view = preset.categories[0]["id"] if preset.categories else HISTORY
        self._last_cat = self.view if preset.categories else None
        self.sel_id = None
        self.limit = PAGE
        self._update_title()
        self.render(scroll_top=True)
        self.set_status(message)

    def on_new_preset(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Новий пресет — назва і місце збереження", initialfile="Мій пресет" + PRESET_SUFFIX,
            defaultextension=PRESET_SUFFIX, filetypes=self._FILETYPES)
        if not path:
            return
        path = normalize_preset_path(path)
        try:
            fresh = Preset(path)
            fresh.save()
        except OSError as e:
            messagebox.showerror(APP_NAME, f"Не вдалося створити файл:\n{e}", parent=self.root)
            return
        self.switch_preset(fresh, f"✓ Створено пресет «{fresh.name}»")

    def on_open_preset(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, title="Відкрити пресет", filetypes=self._FILETYPES)
        if path:
            self.open_preset_path(path)

    def open_preset_path(self, path: str) -> None:
        try:
            opened = Preset.open(path)
        except PresetError as e:
            messagebox.showerror(APP_NAME, f"Пресет не відкрито.\n{e}", parent=self.root)
            return
        self.switch_preset(opened, f"✓ Відкрито пресет «{opened.name}»")

    def on_save_preset_as(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Зберегти пресет як…", initialfile=os.path.basename(self.preset.path),
            defaultextension=PRESET_SUFFIX, filetypes=self._FILETYPES)
        if not path:
            return
        path = normalize_preset_path(path)
        try:
            self.preset.save_as(path, preset_stem(path))
        except OSError as e:
            messagebox.showerror(APP_NAME, f"Не вдалося зберегти:\n{e}", parent=self.root)
            return
        self.settings.remember_preset(path)
        self._update_title()
        self.render()
        self.set_status(f"✓ Збережено як «{self.preset.name}» — тепер працюємо з цим файлом")

    def on_rename_preset(self) -> None:
        old_path = self.preset.path
        name = TextDialog(self, "Перейменувати пресет", "Нова назва (файл теж буде перейменовано):",
                          self.preset.name).run()
        if name is None:
            return
        try:
            self.preset.rename(name)
        except PresetError as e:
            messagebox.showerror(APP_NAME, f"Не вдалося перейменувати пресет.\n{e}", parent=self.root)
            return
        if self.preset.path != old_path:
            self.settings.replace_preset_path(old_path, self.preset.path)
        self._update_title()
        self.set_status("✓ Пресет перейменовано")

    def on_import_preset(self) -> None:
        path = filedialog.askopenfilename(parent=self.root, title="Імпортувати пресет", filetypes=self._FILETYPES)
        if not path:
            return
        try:
            cats, snips = self.preset.import_from(path)
        except PresetError as e:
            messagebox.showerror(APP_NAME, f"Імпорт не вдався.\n{e}", parent=self.root)
            return
        self.render()
        self.set_status(f"✓ Імпортовано: нових категорій — {cats}, нових записів — {snips}")

    def on_reveal_preset(self) -> None:
        import subprocess
        path = self.preset.path
        try:
            if os.name == "nt":
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R", path])
            else:
                subprocess.Popen(["xdg-open", os.path.dirname(os.path.abspath(path))])
        except (OSError, ValueError):
            self.set_status(f"Файл пресета: {path}", 9000)

    def show_program_file(self) -> None:
        """⚙ → «Версія N»: яка версія і з якої теки зараз працює (щоб не переплутати зі старою копією)."""
        path = sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__)
        self.set_status(f"Версія {APP_VERSION}: {path}", 15000)
        if os.name == "nt":
            import subprocess
            try:
                subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
            except OSError:
                pass

    # -- налаштування ---------------------------------------------------------
    def _popup_settings(self) -> None:
        m = self._new_menu()
        problem = self._hotkey_problem()
        if problem:
            m.add_command(problem, lambda: self.set_status(problem, 9000))
            m.add_separator()
        # пресет — окремим кольоровим блоком угорі (раніше — картка над папками на головному екрані)
        m.add_cascade(f"Пресет: {clip(self.preset.name, 26)}  ·  {clip(os.path.basename(self.preset.path), 30)}",
                      self._build_preset_menu(self._new_menu()), icon="▤", fill=ACCENT_SOFT)
        m.add_separator()
        m.add_command(f"Версія {APP_VERSION}  ·  показати файл програми", self.show_program_file, icon="ⓘ")
        m.add_separator()
        m.add_check("Запускати разом з Windows (у фоні)", self.v_autostart,
                    lambda: self.set_autostart(self.v_autostart.get()))
        m.add_cascade("Вікно «Останні копіпасти» поверх усіх програм", self._overlay_menu(self._new_menu()), icon="▣")
        m.add_check("Віконце «Буфер обміну» на головному екрані", self.v_clip_box,
                    lambda: self.set_clip_box(self.v_clip_box.get()))
        m.add_check("Пауза запису буфера", self.v_paused, self._on_pause)
        m.add_check("Завжди зверху", self.v_topmost, self._on_topmost)
        m.add_check("Ховати вікно після вибору запису", self.v_autohide, self._on_autohide)
        m.add_check("Відкривати на весь екран", self.v_fullscreen, self._on_fullscreen)
        m.add_check("Очищати історію при закритті (✕) і виході", self.v_clear_exit, self._on_clear_exit)
        m.add_cascade("Підстановка замість ______", self._build_fill_menu(self._new_menu()), icon="@")
        m.add_check("Клік поза форматуванням — закрити його (фрази розгортаються назад)", self.v_auto_close,
                    lambda: self.set_auto_close_format(self.v_auto_close.get()))
        m.add_check("Правий клік по запису, формату, фразі — скопіювати й згорнути (меню — «⋯» або Shift + правий клік)",
                    self.v_right_copy, lambda: self.set_right_click_copy(self.v_right_copy.get()))
        m.add_check("Режим «спочатку папка» (вибір папки → записи)", self.v_folder_first,
                    lambda: self.set_folder_first(self.v_folder_first.get()))
        sizes = self._new_menu()
        for v in PICK_FONT_SIZES:
            sizes.add_radio(f"{v:g}" + ("  (типовий)" if v == 16.5 else ""), self.v_pick_font, f"{v:g}",
                            lambda v=v: self.set_pick_font(v))
        m.add_cascade("Розмір назв папок (режим папок)", sizes, icon="A")
        lv = self._new_menu()
        same = all(v is None for v in _SAT[2:]) and abs(_SAT[0] - _SAT[1]) < 0.005
        for v in SAT_QUICK:
            lv.add_command(f"{v} %" + ("  (типова)" if v == 40 else ""), lambda v=v: self.set_saturation_pct(v),
                           checked=same and abs(_SAT[0] * 100 - v) < 0.5)
        lv.add_separator()
        lv.add_command("Окремо для записів, папок, фраз, форматування…", self.on_colors_dialog)
        m.add_cascade("Насиченість кольорів (усе разом)", lv, icon="◐")
        bl = self._new_menu()
        for n, name in enumerate(BORDER_LEVEL_NAMES):
            bl.add_command(name + ("  (типова)" if n == 1 else ""), lambda n=n: self.set_border_level(n),
                           checked=n == _BORDER_LEVEL[0])
        m.add_cascade("Рамки (записи й папки)", bl, icon="▢")
        m.add_command("Кольори й рамки — точно…", self.on_colors_dialog, icon="◑")
        m.add_command("Фігури папок…", self.on_folder_shapes, icon="★")
        hot = self._new_menu()
        for spec, label in HOTKEY_PRESETS:
            hot.add_radio(label, self.v_hotkey, spec, self._on_hotkey_choice)
        hot.add_separator()
        now = " / ".join(hotkey_label(s) for s in self.hotkey_specs())
        hot.add_command("Записати свої: до 3 клавіш, комбінацій або кнопок миші…" + (f"  (зараз: {now})" if now else ""),
                        self.on_hotkeys_dialog, icon="✎")
        m.add_cascade("Гаряча клавіша", hot, icon="⌨")
        theme = self._new_menu()
        for value, label in THEMES:
            theme.add_radio(label, self.v_theme, value, self._on_theme)
        m.add_cascade("Тема", theme, icon="◐")
        m.add_separator()
        m.add_command("Показати теку з логами", self.on_reveal_logs, icon="▤")
        m.add_command("Очистити історію буфера", self.on_clear, icon="✕")
        m.add_command("Вийти з програми", self.quit, danger=True, icon="⏻")
        self._popup(m, self.gear.winfo_rootx() - int(180 * self.scaling()),
                    self.gear.winfo_rooty() + self.gear.winfo_height() + 4)

    def _build_fill_menu(self, m):
        """⚙ → «Підстановка замість ______»: усе про те, що вставляється замість ______ (для записів і фраз без
        власного плану; власний — «⋯» запису → «Підстановка замість ______»)."""
        plan = clean_fill_plan(self.settings["fill_plan"]) or {"mode": "auto"}
        m.add_command("Як в опціях запису (галочки email / картки / користувач)",
                      lambda: self.set_global_plan({"mode": "auto"}), checked=plan["mode"] == "auto")
        for src, name in FILL_SOURCES.items():
            if src == "skip":
                continue
            m.add_command(f"В усі ______ — {name.split(' {')[0].lower()}",
                          lambda src=src: self.set_global_plan({"mode": "same", "same": src}),
                          checked=plan["mode"] == "same" and plan.get("same") == src)
        for src in ("num", "clip"):
            m.add_command(f"Усі ______ по черзі — {FILL_SOURCES[src].lower()} (останні значення)",
                          lambda src=src: self.set_global_plan({"mode": "seq", "seq": src}),
                          checked=plan["mode"] == "seq" and plan.get("seq") == src)
        m.add_command("Черга: 1-й ______ — …, 2-й — …" + ("  ✓ " + fill_plan_label(plan) if plan["mode"] == "queue"
                                                         else "…"), self.on_global_plan,
                      checked=plan["mode"] == "queue")
        m.add_command("Налаштувати чергу / одне для всіх…", self.on_global_plan, icon="≡")
        m.add_separator()
        m.add_check("Кілька чисел в одному записі буфера — окремі користувачі", self.v_split_numbers,
                    lambda: self.set_split_numbers(self.v_split_numbers.get()))
        return m

    def set_global_plan(self, plan) -> None:
        plan = clean_fill_plan(plan) or {"mode": "auto"}
        self.settings["fill_plan"] = plan
        self.set_status("Підстановка замість ______ (усі записи й фрази): " + fill_plan_label(plan), 5000)

    def set_auto_close_format(self, on: bool) -> None:
        self.v_auto_close.set(bool(on))
        self.settings["auto_close_format"] = bool(on)
        self.set_status("Клік поза форматуванням закриває його" if on else
                        "Форматування закривається лише кнопкою / повторним кліком", 4000)

    def _on_pause(self) -> None:
        self.settings["paused"] = self.v_paused.get()
        self.set_status("Запис буфера призупинено" if self.v_paused.get() else "Запис буфера відновлено")

    def _on_autohide(self) -> None:
        self.settings["autohide"] = self.v_autohide.get()
        self._sync_submit_label()

    def set_right_click_copy(self, on: bool) -> None:
        on = bool(on)
        self.v_right_copy.set(on)
        self.settings["right_click_copy"] = on
        self.set_status("Правий клік по запису, формату, фразі — скопіювати й згорнути (меню — «⋯» або Shift + правий клік)" if on else
                        "Правий клік по запису — меню запису", 5000)

    def card_right_click(self, e, iid: str) -> None:
        """Правий клік по запису: скопіювати й згорнути програму (як Alt+Space / Alt + клік) — або, якщо це вимкнено
        в ⚙ (чи затиснуто Shift), меню запису."""
        if self._is_folder_card(iid):
            self.show_menu(e.x_root, e.y_root, iid)
            return
        if not self.settings["right_click_copy"] or (getattr(e, "state", 0) & 0x0001):
            self.show_menu(e.x_root, e.y_root, iid)
            return
        if self._text_of(iid) is None:
            return
        self.sel_id = iid
        self._highlight_selection()
        item = next((i for i in self.shown if i["id"] == iid), {})
        if not self.append_armed and not item.get("v2") and not item.get("ctor"):
            self._flash_card(iid)
        self.copy_item(iid, hide=True)

    def set_split_numbers(self, on: bool) -> None:
        """⚙ → «Кілька чисел в одному записі буфера — окремі користувачі»: «1245, 235636 135» → 1245, 235636, 135
        і для заглушок «___» (по черзі), а не лише для « in …» і {{user}}."""
        on = bool(on)
        self.v_split_numbers.set(on)
        self.settings["split_numbers"] = on
        self.set_status("Кілька чисел в одному записі — окремі користувачі: «1245, 235636 135» → три" if on else
                        "Для заглушок «___» береться лише запис з одним користувачем", 5000)

    def _on_clear_exit(self) -> None:
        self.settings["clear_on_exit"] = self.v_clear_exit.get()
        self.set_status("Історія буде очищатись при виході з програми" if self.v_clear_exit.get()
                        else "Історія зберігатиметься між запусками")

    def _on_fullscreen(self) -> None:
        self.settings["fullscreen"] = self.v_fullscreen.get()
        self.set_status("Вікно відкриватиметься на весь екран" if self.v_fullscreen.get()
                        else "Вікно відкриватиметься звичайного розміру біля курсора")

    def _on_topmost(self) -> None:
        self.settings["topmost"] = self.v_topmost.get()
        self.root.attributes("-topmost", self.v_topmost.get())

    def _on_theme(self) -> None:
        self.settings["theme"] = self.v_theme.get()
        ctk.set_appearance_mode(self.v_theme.get())
        self._set_dark(ctk.get_appearance_mode() == "Dark")     # прості tk-віджети перефарбовуємо самі

    def _on_hotkey_choice(self) -> None:
        self.settings["hotkey"] = self.v_hotkey.get()
        self.settings["hotkeys"] = [s for s in self.settings["hotkeys"] if s != self.v_hotkey.get()]
        self.apply_hotkey()

    # -- кілька способів виклику: клавіші й кнопки миші --------------------------------------------------
    def hotkey_specs(self) -> list[str]:
        """Усі призначені способи виклику (перший — головний)."""
        extra = [s for s in self.settings["hotkeys"] if isinstance(s, str) and valid_trigger(s)]
        first = [self.settings["hotkey"]] if valid_trigger(self.settings["hotkey"]) else []
        return list(dict.fromkeys(first + extra))[:MAX_HOTKEYS]

    def set_hotkey_specs(self, specs: list[str]) -> None:
        specs = list(dict.fromkeys(s for s in specs if valid_trigger(s)))[:MAX_HOTKEYS]
        self.settings["hotkey"] = specs[0] if specs else "off"
        self.settings["hotkeys"] = specs[1:]
        self.v_hotkey.set(self.settings["hotkey"])
        self._hotkey_tries = 0
        self.apply_hotkey()

    def on_hotkeys_dialog(self) -> None:
        self._stop_hotkeys()                       # поки записуємо — нинішні клавіші не спрацьовують
        res = None
        try:
            res = HotkeysDialog(self, self.hotkey_specs()).run()
        finally:
            if res is None and self._use_hotkey:
                self.apply_hotkey(announce=False)
        if res is not None:
            self.set_hotkey_specs(res)

    def _stop_hotkeys(self) -> None:
        self.hotkeys.stop()
        for h in self.extra_hotkeys:
            h.stop()
        self.extra_hotkeys = []

    # -- автозапуск разом з Windows ------------------------------------------------------------------------
    def set_autostart(self, on: bool) -> None:
        ok = autostart_set(bool(on))
        self.settings["autostart"] = bool(on) and ok
        self.v_autostart.set(self.settings["autostart"])
        if not ok:
            self.set_status("Автозапуск доступний лише у Windows" if os.name != "nt"
                            else "Не вдалося змінити автозапуск (реєстр недоступний)", 6000)
        else:
            self.set_status("✓ Програма запускатиметься разом з Windows — одразу у фоні" if on
                            else "Автозапуск вимкнено", 5000)

    def _sync_autostart(self) -> None:
        """При старті: ввімкнений автозапуск указує на НИНІШНЄ місце програми (exe могли перенести)."""
        if self.settings["autostart"]:
            autostart_set(True)
        elif autostart_get():
            autostart_set(True)
            self.settings["autostart"] = True
            self.v_autostart.set(True)

    # -- вікно «Останні копіпасти» поверх усіх вікон ---------------------------------------------------------
    def _app_active(self) -> bool:
        """Користувач зараз у вікні програми (воно видиме й має фокус)?"""
        try:
            if self._hidden or self.root.state() in ("withdrawn", "iconic"):
                return False
            w = self.root.focus_displayof()
            if w is None:
                return False
            return ((self.overlay is None or not str(w).startswith(str(self.overlay.top)))
                    and foreground_is_ours())      # Tk міг не помітити, що активною стала інша програма
        except (tk.TclError, KeyError):
            return True

    def _sync_overlay(self) -> None:
        """Вікно видно завжди («overlay_stay») або лише тоді, коли активна будь-яка інша програма."""
        if not self.settings["overlay_on"]:
            if self.overlay is not None:
                self.overlay.destroy()
                self.overlay = None
            return
        if self.settings["overlay_stay"]:          # не ховається й не з'являється разом із програмою — жодної роботи
            if self._modal:
                return                             # над вікном вибору не піднімаємо
        elif self._app_active() or self._modal:
            if self.overlay is not None:
                self.overlay.hide()
            return
        if self.overlay is None:
            self.overlay = ClipOverlay(self)
        if not self._popups:
            self.overlay.show()
            self.overlay.refresh()

    def set_overlay(self, on: bool) -> None:
        self.settings["overlay_on"] = bool(on)
        self.v_overlay.set(bool(on))
        self._sync_overlay()
        self.set_status("Вікно «Останні копіпасти» вимкнено" if not on else
                        "Вікно «Останні копіпасти» ввімкнено" if self.settings["overlay_stay"] else
                        "Вікно «Останні копіпасти» з'явиться, щойно ви перейдете в іншу програму", 6000)

    def set_overlay_stay(self, on: bool) -> None:
        self.settings["overlay_stay"] = bool(on)
        self._sync_overlay()
        if self.overlay is not None and self.overlay.tools is not None:
            self.overlay.refresh(force=True)

    def set_overlay_count(self, n: int) -> None:
        self.settings["overlay_count"] = max(1, min(3, int(n)))
        if self.overlay is not None and self.overlay.visible:
            self.overlay.refresh()

    def set_overlay_horizontal(self, on: bool) -> None:
        self.settings["overlay_horizontal"] = bool(on)
        if self.overlay is not None and self.overlay.visible:
            self.overlay.refresh()

    def _overlay_menu(self, m: MenuModel) -> MenuModel:
        on, n = bool(self.settings["overlay_on"]), self.settings["overlay_count"]
        m.add_command("Показувати поверх усіх вікон", lambda: self.set_overlay(not on), checked=on)
        stay = bool(self.settings["overlay_stay"])
        m.add_command("Не ховати, коли відкрита програма", lambda: self.set_overlay_stay(not stay), checked=stay)
        m.add_separator()
        for k in (1, 2, 3):
            m.add_command("Лише останню" if k == 1 else f"{k} останні", lambda k=k: self.set_overlay_count(k),
                          checked=n == k)
        m.add_separator()
        h = bool(self.settings["overlay_horizontal"])
        m.add_command("Елементи стовпчиком", lambda: self.set_overlay_horizontal(False), checked=not h)
        m.add_command("Елементи в ряд", lambda: self.set_overlay_horizontal(True), checked=h)
        return m

    def apply_hotkey(self, announce: bool = True) -> None:
        spec = self.settings["hotkey"]
        for h in self.extra_hotkeys:               # спершу звільняємо всі свої — інакше конфлікт із самими собою
            h.stop()
        first = bool(self.hotkeys.start(spec))
        self.extra_hotkeys, busy = [], [] if first or spec == "off" else [spec]
        for s in self.hotkey_specs():
            if s == spec:
                continue
            h = HotkeyListener(self.events)
            if h.start(s):
                self.extra_hotkeys.append(h)
            else:
                busy.append(s)
        self.hotkey_busy = busy                    # призначені, але зайняті іншою програмою
        self.hotkey_ok = first or bool(self.extra_hotkeys)
        self.log(f"hotkey {spec!r} + {self.settings['hotkeys']!r}: ok={self.hotkey_ok} busy={busy} "
                 f"(try {self._hotkey_tries}) tray={bool(self.tray)} relaunch={self.relaunch_ok}")
        if not busy:
            self._hotkey_tries = 0
        elif os.name == "nt" and self._hotkey_tries < 6:
            # типова причина: стара копія програми ще не встигла звільнити Ctrl+X (заміна версії) — пробуємо знову
            self._hotkey_tries += 1
            self.root.after(500 * self._hotkey_tries, lambda sp=spec: self._retry_hotkey(sp))
        elif not self.hotkey_ok and os.name == "nt":
            self.set_status(self._no_way_back_text(), 12000)
        if announce:
            if busy and os.name == "nt":
                self.set_status("Не вдалося зайняти " + ", ".join(hotkey_label(s) for s in busy)
                                + " — уже використовує інша програма", 8000)
            elif self.hotkey_ok:
                self._announce_hotkey()
            elif self.hotkey_specs():
                self.set_status("Гарячі клавіші працюють лише у Windows")
            else:
                self.set_status("Гарячу клавішу вимкнено")

    def _retry_hotkey(self, spec: str) -> None:
        if (not self.hotkey_ok or self.hotkey_busy) and self.settings["hotkey"] == spec and not self._modal:
            self.apply_hotkey(announce=False)

    def _announce_hotkey(self) -> None:
        if self.hotkey_ok:
            names = [hotkey_label(s) for s in self.hotkey_specs() if s not in self.hotkey_busy]
            self.set_status(" / ".join(names) + (" відкривають і ховають це вікно" if len(names) > 1
                                                 else " відкриває і ховає це вікно"), 6000)

    def set_status(self, text: str, ms: int = 4000) -> None:
        self.status.configure(text=text)
        if self._status_job:
            self.root.after_cancel(self._status_job)
        self._status_job = self.root.after(ms, lambda: self.status.configure(text=""))

    # -- вікно: показ / ховання / вихід --------------------------------------
    def _can_hide(self) -> bool:
        """Вікно можна сховати (withdraw), лише якщо є шлях назад: гаряча клавіша, трей або повторний запуск exe
        (той показує вікно вже запущеної копії). Інакше сховане вікно було б не повернути — тоді згортаємо."""
        return bool(self.hotkey_ok or self.tray or self.relaunch_ok)

    def _has_ui_way_back(self) -> bool:
        return bool(self.hotkey_ok or self.tray)

    def _no_way_back_text(self) -> str:
        if self.settings["hotkey"] == "off":
            return "Гарячу клавішу вимкнено — вікно згортається в панель завдань"
        return "Гаряча клавіша недоступна — вікно згортається в панель завдань"

    def _hotkey_problem(self) -> str | None:
        """Текст застереження для ⚙, якщо гарячу клавішу просили, але її не вдалося зайняти."""
        if self._use_hotkey and self.hotkey_specs() and not self.hotkey_ok:
            return "⚠ " + self._no_way_back_text()
        return None

    # -- журнали: app.log (стани вікна) і error.log (винятки) — обидва обмежені за розміром --------------
    def log(self, msg: str) -> None:
        """Коротка діагностика (show/hide/iconify, hotkey, tray). Пишеться з відкладенням, щоб не гальмувати вікно."""
        t = time.time()
        self._log_buf.append(f"{time.strftime('%H:%M:%S', time.localtime(t))}.{int(t % 1 * 1000):03d} {msg}")
        if self._log_job is None:
            try:
                self._log_job = self.root.after(60, self.flush_logs)
            except tk.TclError:
                self.flush_logs()

    def flush_logs(self) -> None:
        self._log_job = None
        if self._log_buf:
            lines, self._log_buf = self._log_buf, []
            _append_log(self.log_dir, "app.log", "\n".join(lines))

    def _report_exception(self, exc, val, tb) -> None:
        """root.report_callback_exception: усі винятки в обробниках Tk потрапляють у error.log (а не губляться
        в exe без консолі). Сам обробник нічого не кидає."""
        try:
            text = "".join(traceback.format_exception(exc, val, tb))
            _append_log(self.log_dir, "error.log", f"=== {time.strftime('%Y-%m-%d %H:%M:%S')}\n{text}")
            self.log("EXCEPTION " + clip(repr(val), 200))
            try:
                self.set_status("Сталася помилка — подробиці в error.log (⚙ → Показати теку з логами)", 9000)
            except Exception:
                pass
        except Exception:
            pass

    def on_reveal_logs(self) -> None:
        self.flush_logs()
        self._open_folder(self.log_dir, os.path.join(self.log_dir, "app.log"))

    def _open_folder(self, folder: str, select: str | None = None) -> None:
        import subprocess
        try:
            os.makedirs(folder, exist_ok=True)
            if os.name == "nt":
                if select and os.path.exists(select):
                    subprocess.Popen(["explorer", "/select,", os.path.normpath(select)])
                else:
                    os.startfile(folder)             # noqa: S606 — відкриваємо теку користувача
            elif sys.platform == "darwin":
                subprocess.Popen(["open", folder])
            else:
                subprocess.Popen(["xdg-open", folder])
        except (OSError, ValueError, AttributeError):
            self.set_status(f"Тека з логами: {folder}", 9000)

    def _maximize(self) -> None:
        """Розгортає вікно ДО показу (Windows: state("zoomed")), тож воно з'являється одразу на весь екран."""
        self.maximize_count += 1
        self._maximized = True
        self._max_ts = time.monotonic()
        try:
            if os.name == "nt" or sys.platform == "darwin":
                self.root.state("zoomed")
            else:
                self.root.attributes("-zoomed", True)
        except tk.TclError:
            pass

    def _restore_normal(self) -> None:
        if not self._maximized:
            return
        self._maximized = False
        try:
            if os.name == "nt" or sys.platform == "darwin":
                self.root.state("normal")
            else:
                self.root.attributes("-zoomed", False)
        except tk.TclError:
            pass

    def show_window(self, near_cursor: bool = False) -> None:
        """Показ — це розгортання (якщо ввімкнено) + deiconify: усе вже підготовлено при хованні
        (див. _reset_when_hidden), тож жодної перебудови карток тут немає."""
        self._hidden = False
        self._back_on_show = False
        self.close_popups()
        if self.nav_zone == "right":
            self._nav_leave_right()
        if self.folder_first and self.page != "folders":
            # вікно могло лишитись відкритим позаду (без автоховання) — гаряча клавіша однаково веде до вибору папки
            self._set_page("folders")
        self.flush_render()                    # запас: фонова перебудова ще не встигла — завершуємо її тут
        self._check_scaling()                  # екран міг змінити масштаб, поки вікно було сховане
        full = bool(self.settings["fullscreen"])
        # на Windows: невидимо → розгорнули → домалювали ВСЕ → видимо (одним кроком, без «збирання» на очах).
        # Уже видиме вікно без зміни розміру не блимає прозорістю.
        try:
            viewable = bool(self.root.winfo_viewable())
        except tk.TclError:
            viewable = False
        fade = self.FADE_REVEAL and (self._warm or not viewable or full != self._is_zoomed())

        def show() -> None:
            if full:
                self._maximize()
            else:
                self._restore_normal()
                if near_cursor:
                    self._place_near_cursor()
            self.root.deiconify()
            self.root.lift()
            self.root.attributes("-topmost", True)

        self._reveal(show, fade=fade, prepare=self._relayout_now if fade else None)
        self.root.after(150, self._restore_topmost)
        self.root.focus_force()
        self.root.focus_set()                  # фокус на вікні — працюють Alt+W/A/S/D, Space, Alt+Space
        self.log(f"show full={full} maximized={self._maximized} state={self.root.state()}")

    def _restore_topmost(self) -> None:
        try:
            self.root.attributes("-topmost", self.settings["topmost"])
        except tk.TclError:
            pass

    def close_popups(self) -> None:
        for p in list(self._popups):
            p.close()
        self._popups.clear()

    # Меню стежить за курсором: grab у відкритому підменю не пускає події <Enter> до батьківського меню, тож без
    # цього підменю не закривалось, коли курсор переходив на інший пункт. Тепер: курсор на іншому пункті — підменю
    # закривається (на пункті-підменю — відкривається); курсор пішов за межі всіх меню (після того, як побував у
    # них) — меню закриваються. Реагуємо лише на РУХ миші.
    POPUP_LEAVE_S = 0.35

    def _popup_track_start(self) -> None:
        self._popup_entered = False
        self._popup_out_since = None
        self._popup_last_xy = None
        if getattr(self, "_popup_poll_job", None) is None:
            self._popup_poll_job = self.root.after(60, self._popup_poll)

    def _popup_poll(self) -> None:
        self._popup_poll_job = None
        pops = [p for p in self._popups if not p.closed and p.top is not None]
        if not pops:
            return
        try:
            xy = self.root.winfo_pointerxy()
        except (tk.TclError, KeyError):
            xy = None
        moved = xy is not None and xy != self._popup_last_xy
        if moved:
            self._popup_last_xy = xy
            x, y = xy
            inside = next((p for p in reversed(pops) if p.contains(x, y)), None)
            if inside is not None:
                self._popup_out_since = None
                anc = inside.parent
                while anc is not None:
                    # курсор дійшов до підменю навскіс, зачепивши сусідній пункт батьківського меню, — заплановане
                    # закриття підменю скасовуємо (інакше підменю зникало просто з-під курсора)
                    if anc._sub_job is not None and anc.child is not None:
                        anc._cancel_sub_job()
                        anc._poll_row = -1
                        own = next((k for k, (it, _, _) in enumerate(anc.rows) if it.sub is anc.child.model), -1)
                        if own >= 0:
                            anc._select(own)           # підсвітка — знову на пункті, чиє це підменю
                    anc = anc.parent
                i = inside.row_at(x, y)
                if i >= 0:
                    # «побував у меню» — лише над пунктом: «⋯» і правий клік відкривають меню кутом просто під
                    # курсором, і без цього тремтіння руки на 1–2 px уліво/вгору закривало щойно відкрите меню
                    self._popup_entered = True
                if i >= 0 and i != inside._poll_row:
                    inside._hover(i)
            elif self._popup_entered and self._popup_out_since is None:
                self._popup_out_since = time.monotonic()
        if (self._popup_entered and self._popup_out_since is not None
                and time.monotonic() - self._popup_out_since >= self.POPUP_LEAVE_S):
            self.close_popups()
            return
        self._popup_poll_job = self.root.after(60, self._popup_poll)

    def _check_popup_focus(self) -> None:
        """Фокус пішов з меню в іншу програму — закриваємо меню."""
        if self._popups:
            try:
                if self.root.focus_displayof() is None:
                    self.close_popups()
            except (tk.TclError, KeyError):
                self.close_popups()

    def hide_window(self) -> None:
        self.close_popups()
        self._save_size()
        self.root.withdraw()
        self._hidden = True
        self._cooled = 0
        self.log("hidden (withdraw)")
        self.root.after_idle(self._reset_when_hidden)
        self.root.after(80, self._sync_overlay)
        self._warm_later()

    def _reset_when_hidden(self) -> None:
        """Робота «за кулісами» після ховання: чистимо пошук і поле форматування і, якщо щось змінилось,
        готуємо список до наступного показу — тоді показ не потребує жодної перебудови."""
        if not self._hidden:
            return
        if self.nav_zone == "right":
            self._nav_leave_right()
        if self.folder_first and self.page != "folders":
            self._set_page("folders")               # гаряча клавіша відкриває вибір папки
        needs = bool(self._query()) or self.limit != PAGE
        if self._query():
            self._search_text = ""
            self._last_query = ""
        self._collapse_format()                  # наступного разу формати згорнуті, Append скасовано, поле порожнє
        if self.checked:
            self.clear_checked()
        first = self.shown[0]["id"] if self.shown else None
        if self.sel_id != first:
            needs = True
        if self.cards._parent_canvas.yview()[0] > 0.001:
            needs = True
        if needs:
            self.sel_id, self.limit = None, PAGE
            self._defer(True)

    def _ctor_open(self) -> bool:
        try:
            return self._ctor_dlg is not None and bool(self._ctor_dlg.winfo_exists())
        except tk.TclError:
            return False

    def _abort_ctor_pick(self) -> None:
        """Програму згорнули під час вибору конструкта: вибір скасовується, а наступне розгортання веде до папок."""
        if self._ctor_open():
            self._back_on_show = True
            try:
                self._ctor_dlg.cancel()
            except tk.TclError:
                pass

    def _fade_iconic(self, e=None) -> None:
        """Згорнули в панель завдань → вікно прозоре: при розгортанні Windows показує його сама, ще не намальованим."""
        if not self.SMOOTH or getattr(e, "widget", self.root) is not self.root:
            return
        try:
            if self.root.state() == "iconic":
                self._icon_fade = True
                self.root.attributes("-alpha", 0.0)
        except tk.TclError:
            pass

    def _unfade_iconic(self, e=None) -> None:
        if self._icon_fade and getattr(e, "widget", self.root) is self.root:
            self.root.after_idle(self._finish_restore)

    def _finish_restore(self) -> None:
        if not self._icon_fade:
            return
        try:
            if self.root.state() in ("iconic", "withdrawn"):
                return
            self._icon_fade = False
            self._revealing = True
            self._settle(render=False)
        except tk.TclError:
            pass
        finally:
            self._revealing = False
            if not self._icon_fade:
                try:
                    self.root.attributes("-alpha", 1.0)
                except tk.TclError:
                    pass

    def _on_root_unmap(self, e=None) -> None:
        if getattr(e, "widget", self.root) is not self.root or not self._ctor_open():
            return
        try:
            iconic = self.root.state() in ("iconic", "withdrawn")
        except tk.TclError:
            return
        if iconic:
            self.root.after_idle(self._abort_ctor_pick)

    def _on_root_map_back(self, e=None) -> None:
        if getattr(e, "widget", self.root) is not self.root or not self._back_on_show:
            return
        self._back_on_show = False
        if self.folder_first and self.page != "folders":
            self.root.after_idle(self.back_to_folders)

    def _in_front(self) -> bool:
        """Вікно справді перед людиною? Сховане вікно під «плащем» для Tk теж «normal» і може «мати фокус» — тоді гаряча
        клавіша ховала вже сховане, і вікно відкривалось лише з другого натискання."""
        return (not self._hidden and self.root.state() in ("normal", "zoomed")
                and self.root.focus_displayof() is not None and foreground_is_ours())

    def toggle_window(self) -> None:
        if self._modal and self._ctor_open() and self._modal == 1:
            # гаряча клавіша під час вибору конструкта: вибір закривається, далі — звичайне показ/ховання
            self._abort_ctor_pick()
            self.root.after_idle(self.toggle_window)
            return
        if self._modal:
            return
        now = time.monotonic()
        if now - self._last_toggle < TOGGLE_DEBOUNCE:     # подвійне натискання / дребезг — ігноруємо
            return
        self._last_toggle = now
        if self._in_front():
            self.hide_window()
        else:
            self.show_window(near_cursor=True)
            try:                              # після кнопки миші Windows не завжди віддає нам передній план сама
                ensure_foreground(int(self.root.wm_frame(), 16))
            except (tk.TclError, ValueError):
                pass
            self._sync_overlay()

    def _place_near_cursor(self) -> None:
        s = self.scaling()
        w, h = self._size or (int(self.settings["width"] * s), int(self.settings["height"] * s))
        px, py = self.root.winfo_pointerxy()
        area = work_area_at(px, py)             # вікно відкривається на тому моніторі, де зараз курсор
        ax0, ay0, ax1, ay1 = area if area else (0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight() - 50)
        x = max(ax0, min(px - w // 2, ax1 - w))
        y = max(ay0, min(py - 40, ay1 - h))
        self.root.geometry(f"{int(w / s)}x{int(h / s)}+{x}+{y}")

    def _on_root_configure(self, event: tk.Event) -> None:
        if event.widget is not self.root:
            return
        # розмір «звичайного» вікна: розгорнутий не запам'ятовуємо (на X11 Configure приходить ще до зміни стану)
        if (self.root.state() == "normal" and not self._is_zoomed()
                and not (self._maximized and time.monotonic() - self._max_ts < 0.8)):
            self._size = (event.width, event.height)
        self._apply_layout(event.width)
        if self._fit_job is not None:
            self.root.after_cancel(self._fit_job)
        self._fit_job = self.root.after(80, self._fit_after_resize)

    def _is_zoomed(self) -> bool:
        """Вікно справді розгорнуте (на X11 state() лишається "normal", тому питаємо атрибут -zoomed)."""
        try:
            if os.name == "nt" or sys.platform == "darwin":
                return self.root.state() == "zoomed"
            return bool(self.root.attributes("-zoomed"))
        except tk.TclError:
            return False

    def _fit_after_resize(self) -> None:
        self._fit_job = None
        self._fit_format_box()

    def _save_size(self) -> None:
        if self._size and self._size[0] > 200 and self._size[1] > 200:
            s = self.scaling()
            size = (int(self._size[0] / s), int(self._size[1] / s))
            size = (min(size[0], int(self.root.winfo_screenwidth() / s)),     # не більше за екран
                    min(size[1], int(self.root.winfo_screenheight() / s)))
            if size != (self.settings["width"], self.settings["height"]):     # без зайвого запису на диск
                self.settings.data["width"], self.settings.data["height"] = size
                self.settings.save()

    def on_close(self) -> None:
        """✕ вікна: закриття (не згортання) — з увімкненим налаштуванням історія буфера очищується."""
        if self._has_ui_way_back():
            if self.settings["clear_on_exit"] and self.history.items:
                self.history.clear()
                self.forget_recent()
                self.history.flush()
                self.render()
            self.hide_window()
        else:
            self.quit()

    def quit(self) -> None:
        """Вихід. Кожен крок — окремо: збій одного не повинен лишити стару копію жити без замка (і з гарячою клавішею)."""
        self.quitting = True

        def save_history() -> None:
            if self.settings["clear_on_exit"]:        # справжній вихід (не згортання): історія буфера очищується
                self.history.clear()
            self.history.flush()

        def drop_overlay() -> None:
            if self.overlay is not None:
                self.overlay.destroy()
                self.overlay = None

        for step in (self._stop_hotkeys, self.close_popups, lambda: self.log("quit"), self.flush_logs, self._save_size,
                     save_history, self.settings.save, drop_overlay, self.local_keys.stop,
                     lambda: self.tray and self.tray.stop()):
            try:
                step()
            except Exception:
                self._report_exception(*sys.exc_info())
        self.root.destroy()

    # -- фоновий цикл -----------------------------------------------------------
    def _poll_events(self) -> None:
        """З WakeQueue події приходять миттєво (пробудження циклу Tk), а цей таймер лише підстраховує (≈5 разів
        на секунду). Зі звичайною чергою (тести) опитуємо кожні ~20 мс, як і раніше."""
        self._beat = time.monotonic()
        self._drain_events()
        wake = isinstance(self.events, WakeQueue)
        self.root.after(EVENT_FALLBACK_MS if wake else EVENT_POLL_MS, self._poll_events)

    def _drain_events(self) -> None:
        """Опрацьовує все, що накопичилось у черзі: гаряча клавіша, трей, друга копія програми.
        Кілька «toggle» зводяться до одного (парні скасовують одне одного)."""
        if self._revealing:
            return                  # іде показ вікна: події лишаються в черзі, _reveal опрацює їх одразу після
        batch: list[str] = []
        try:
            while True:
                batch.append(self.events.get_nowait())
        except queue.Empty:
            pass
        if not batch:
            return
        if "quit" in batch:
            self.quit()
            return
        if "show" in batch:
            self.show_window()
        elif batch.count("toggle") % 2:
            self.toggle_window()
        if "alt_space" in batch:
            self.on_alt_space()

    def on_alt_space(self) -> None:
        """Alt+Space (на Windows — через LocalKeys, бо інакше відкривається системне меню вікна): у вікні вибору
        конструкта / аппендів — обрати підсвічений пункт, скопіювати й сховати; у головному вікні — скопіювати
        вибраний запис і сховати вікно (на сторінці папок — відкрити папку)."""
        self.log(f"alt+space picker={self._picker is not None} zone={self.nav_zone}")
        picker = self._picker
        if picker is not None:
            try:
                if picker.winfo_exists():
                    picker.alt_space()
                    return
            except tk.TclError:
                pass
            self._picker = None
        if self._modal:
            return
        self.nav_activate(hide=True)

    def _tick(self) -> None:
        try:
            self._tick_work()
        except Exception:
            self._report_exception(*sys.exc_info())     # помилка в одному такті не зупиняє опитування буфера
        finally:
            self.root.after(POLL_MS, self._tick)

    def _check_scaling(self) -> None:
        """Вікно перетягли на монітор з іншим масштабом (DPI): ctk масштабує свої віджети сам, а прості tk-віджети,
        шрифти, переноси тексту й розмір вікна — лише тут. Раніше картки при цьому дублювались і розходились у розмірі."""
        s = self.scaling()
        if abs(s - self._pf_scale) <= 0.01:
            return
        self.log(f"scaling {self._pf_scale:.2f} -> {s:.2f}")
        self._make_pfonts()
        self._reset_cards()                                  # картки створюються заново вже з новим масштабом
        if self._cat_hint is not None:
            self._cat_hint.destroy()
            self._cat_hint = None
        self._rebuild_cat_rows(self.cat_tiles)               # фігури плиток мають розмір у пікселях
        self._clip_sig = None
        self._left_w = self._right_w = -999                  # примусово перерахувати ширини колонок і переноси
        try:
            self.root.update_idletasks()
            self._apply_layout(self.root.winfo_width())
            if self._fmt_built:
                self._fmt_armed_hint.configure(wraplength=int((self._right_w - 40) * s))
        except tk.TclError:
            pass
        self._render_now(True)
        self.flush_render()
        self._refit_window()
        if self._relayout_job is not None:
            self.root.after_cancel(self._relayout_job)
        self._relayout_job = self.root.after(300, self._relayout_now)      # на показі — одразу (див. _settle)

    def _refit_window(self) -> None:
        """Після зміни масштабу вікно не повинне виходити за межі екрана: розгорнуте — розгортаємо наново на
        поточному моніторі, звичайне — повертаємо збережений розмір, обмежений розміром екрана."""
        try:
            s = self.scaling()
            if self._is_zoomed():
                if os.name == "nt":
                    self.root.state("normal")
                    self.root.update_idletasks()
                    self.root.state("zoomed")
                return
            sw, sh = self.root.winfo_screenwidth() / s, self.root.winfo_screenheight() / s
            w = int(min(self.settings["width"], max(1040, sw - 40)))
            h = int(min(self.settings["height"], max(520, sh - 100)))
            self.root.geometry(f"{w}x{h}")
        except tk.TclError:
            pass

    def _release_stale_grab(self) -> None:
        """Захоплення миші (grab), що лишилось від закритого меню/діалогу, «глушить» усі кліки в програмі.
        Якщо жодного меню/діалогу немає, а захоплення є — знімаємо його."""
        if self._popups or self._modal:
            return
        try:
            g = self.root.grab_current()
            if g is not None:
                self.log(f"stale grab released: {g}")
                g.grab_release()
        except (tk.TclError, KeyError):
            pass

    def _tick_work(self) -> None:
        self._release_stale_grab()
        self._finish_restore()                       # запас: вікно ніколи не лишається прозорим
        self._check_scaling()
        if self.preset.reload():                     # файл пресета змінили ззовні (редактор, синхронізація)
            self._update_title()
            self.render()
            self.set_status("Пресет оновлено з файлу")

        if not self.settings["paused"]:
            seq = clipboard_sequence()               # Windows: номер змінюється лише коли щось скопіювали
            if seq is None or seq != self._clip_seq:
                try:
                    text = self.root.clipboard_get()
                    self._clip_seq, self._clip_fails = seq, 0
                except tk.TclError:
                    text = None  # порожній буфер, не текст (картинка, файли) — або буфер на мить зайняла інша програма
                    self._clip_fails += 1
                    if self._clip_fails >= 5:                 # кілька спроб — і лише тоді вважаємо, що тексту нема
                        self._clip_seq, self._clip_fails = seq, 0
                if text and text != self._last_seen:
                    self._last_seen = text
                    self.note_recent(text)
                    if self.history.add(text):
                        self.sel_id = None
                        if self.sel_format and self._fmt_built:
                            self._update_format_preview()          # автозначення з історії оновлюються
                        if self._is_history() and not self._picking():      # на головному екрані список не видно
                            self.render(scroll_top=True)
                        else:
                            self.render_sidebar()
        try:
            self.history.flush_soon()                # запис історії на диск — тут, а не на кожне копіювання
        except OSError:
            pass                                     # файл зайнятий (антивірус, хмара) — запишеться наступного разу
        self._sync_overlay()
        if not self._tick_marked:
            self._tick_marked = True
            _mark("first_tick_done")


def _tune_ctk() -> None:
    """customtkinter сам будить цикл подій постійно: перевірка теми ОС кожні 30 мс і масштабу екрана кожні
    100 мс. Для програми, що більшу частину часу сховано в треї, це зайва робота — рідшаємо перевірки
    (системна тема й масштаб підхоплюються не за 30 мс, а за ~1 с / ~0,5 с)."""
    try:
        from customtkinter.windows.widgets.appearance_mode import AppearanceModeTracker
        AppearanceModeTracker.update_loop_interval = 1000
    except Exception:
        pass
    try:
        from customtkinter.windows.widgets.scaling import ScalingTracker
        ScalingTracker.update_loop_interval = 500
        ScalingTracker.check_dpi_scaling = classmethod(_debounced_dpi_check)
    except Exception:
        pass


# Зміна масштабу (DPI), коли вікно перетягують на інший монітор. Штатно ctk перемасштабовує ВСІ віджети одразу —
# ще посеред перетягування, а на межі двох моніторів з різним масштабом — знову й знову (вікно «замерзало»).
# Тут: новий масштаб застосовується, лише коли він тримається ≥ 0,6 с і кнопку миші відпущено (перетягування
# завершено); перед цим програма прибирає картки (їх однаково буде створено заново), щоб не масштабувати їх даремно.
_DPI_PENDING: dict = {}
DPI_HOOKS: dict = {}          # вікно → (до_масштабування, після_масштабування)


def _mouse_down() -> bool:
    if os.name != "nt":
        return False
    try:
        import ctypes
        return bool(ctypes.windll.user32.GetAsyncKeyState(0x01) & 0x8000)
    except Exception:
        return False


def _debounced_dpi_check(cls) -> None:
    now = time.monotonic()
    for window in list(cls.window_widgets_dict):
        try:
            if not window.winfo_exists() or window.state() == "iconic":
                continue
            val = cls.get_window_dpi_scaling(window)
        except Exception:
            continue
        if val == cls.window_dpi_scaling_dict.get(window):
            _DPI_PENDING.pop(window, None)
            continue
        pend = _DPI_PENDING.get(window)
        if pend is None or pend[0] != val:
            _DPI_PENDING[window] = (val, now)
            continue
        if now - pend[1] < 0.6 or _mouse_down():
            continue
        _DPI_PENDING.pop(window, None)
        hooks = DPI_HOOKS.get(window)
        try:
            if hooks:
                hooks[0]()
            cls.window_dpi_scaling_dict[window] = val
            window.block_update_dimensions_event()
            cls.update_scaling_callbacks_for_window(window)
            window.unblock_update_dimensions_event()
            if hooks:
                hooks[1]()
        except Exception:
            pass
    delay = 150 if _DPI_PENDING else cls.update_loop_interval
    for app in list(cls.window_widgets_dict):
        try:
            app.after(delay, cls.check_dpi_scaling)
            return
        except Exception:
            continue
    cls.update_loop_running = False


def _widget_count(w) -> int:
    return 1 + sum(_widget_count(c) for c in w.winfo_children())


def _write_timing(path: str, app: "App | None", root) -> None:
    """Дописує стадії запуску в startup-timing.log (лише при --timing)."""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        lines = [f"=== запуск pid={os.getpid()} t0_epoch={_T0_EPOCH:.3f} {time.strftime('%Y-%m-%d %H:%M:%S')}"]
        marks = [("imports_done", _IMPORTS_DONE_MS, _IMPORTS_DONE_EPOCH)] + _MARKS
        for name, ms, epoch in marks:
            lines.append(f"{name:<18} t_ms={ms:8.1f} epoch={epoch:.3f}")
        if app is not None:
            try:
                lines.append(f"render_list_calls={app.render_count} sidebar_renders={app.sidebar_render_count} "
                             f"cards={len(app._card_objs)} widgets={_widget_count(root)}")
            except Exception:
                pass
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
    except OSError:
        pass


_T0_EPOCH = time.time()


def main(argv: list[str] | None = None) -> int:
    global _TIMING
    parser = argparse.ArgumentParser(description=APP_NAME)
    parser.add_argument("--data-dir", default=default_data_dir(), help="тека з історією й налаштуваннями")
    parser.add_argument("--preset", help="файл пресета (.preset.json), з яким працювати")
    parser.add_argument("--no-hotkey", action="store_true", help="не реєструвати глобальну гарячу клавішу")
    parser.add_argument("--no-tray", action="store_true", help="не показувати іконку в треї")
    parser.add_argument("--minimized", action="store_true", help="запуститись одразу у фоні (без вікна)")
    parser.add_argument("--timing", action="store_true",
                        help="записати стадії запуску в <data-dir>/startup-timing.log (для діагностики швидкості)")
    args = parser.parse_args(argv)
    if args.timing:
        _TIMING = True
    _mark("args_parsed")

    events = WakeQueue()
    lock, status = acquire_single_instance(lambda: events.put("show"), lambda: events.put("quit"))
    if lock is None:
        if status == "outdated":
            notify(APP_NAME, "Уже працює стара версія програми, яка не вміє оновлюватись автоматично.\n\n"
                             "Закрийте її (у її вікні: ⚙ → «Вийти з програми», або іконка в треї → «Вийти») "
                             "і запустіть програму ще раз.")
        elif status == "stuck":
            notify(APP_NAME, "Не вдалося закрити попередню копію програми. Закрийте її вручну "
                             "(іконка в треї → «Вийти» або Диспетчер завдань) і запустіть знову.")
        return 0  # інша копія вже працює (і, якщо можна, показала своє вікно)
    _mark("single_instance_ok")

    data_dir = os.path.abspath(args.data_dir)

    def _crash_hook(exc, val, tb) -> None:            # помилки поза обробниками Tk (старт, потоки) — теж у error.log
        _append_log(data_dir, "error.log", f"=== {time.strftime('%Y-%m-%d %H:%M:%S')} (main)\n"
                    + "".join(traceback.format_exception(exc, val, tb)))

    sys.excepthook = _crash_hook
    threading.excepthook = lambda a: _crash_hook(a.exc_type, a.exc_value, a.exc_traceback)
    settings = Settings(os.path.join(data_dir, "settings.json"))
    preset, warning = open_startup_preset(settings, data_dir, args.preset)
    history = History(history_path(data_dir))
    if settings["clear_on_exit"] and history.items:
        # попередній запуск міг завершитись без quit() (вимкнення ПК, диспетчер завдань, збій) — історія однаково порожня
        history.clear()
    _mark("data_loaded")

    _tune_ctk()
    ctk.set_appearance_mode(settings["theme"])
    root = ctk.CTk()
    root.withdraw()                         # будуємо вікно схованим; App покаже його, коли воно готове
    _mark("root_created")
    app = App(root, preset, history, settings, events,
              use_hotkey=not args.no_hotkey, use_tray=not args.no_tray, start_hidden=args.minimized,
              relaunch_ok=hasattr(lock, "accept"))      # справжній замок-сокет: повторний запуск exe показує вікно
    try:                                    # системна тема змінилась на льоту — перефарбовуємо прості tk-віджети
        from customtkinter.windows.widgets.appearance_mode import AppearanceModeTracker
        AppearanceModeTracker.add(lambda mode: root.after_idle(app._set_dark, mode == "Dark"))
    except Exception:
        pass
    if warning:
        app.set_status(warning, 12000)
        if not args.minimized:
            root.after(400, lambda: messagebox.showwarning(APP_NAME, warning, parent=root))
    if _TIMING:
        log = os.path.join(data_dir, "startup-timing.log")
        root.after(1500, lambda: _write_timing(log, app, root))    # після повного малювання й першого тіку
    root.mainloop()
    return 0


if __name__ == "__main__":
    code = main()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except Exception:
            pass
    os._exit(code)                          # жоден фоновий потік (іконка трея) не тримає закриту програму в пам'яті
