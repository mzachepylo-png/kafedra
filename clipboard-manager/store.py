"""Дані програми (без GUI — легко тестуються).

* ``Preset``  — файл-пресет: категорії + записи (копіпасти) в них + резерв під форматування.
  Програма працює з цим файлом НАПРЯМУ: кожна зміна одразу пишеться в нього,
  а якщо файл змінили ззовні (редактор, синхронізація) — програма це підхоплює.
* ``History`` — автоматична історія буфера обміну (окремий файл, не входить у пресет).
* ``Settings`` — налаштування програми (гаряча клавіша, тема, шлях до пресета тощо).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import threading
import time
import uuid

import random

from formats import (MAX_TAG_EXAMPLE, SHAPES, USER_TAG, clean_count, clean_ctor, clean_fill_plan, clean_style,
                     clean_tags, clean_v2, infer_tag, tag_name_ok)
from formats import (VARIANT_VIEWS, ctor_merge, ctor_node_to_variant, ctor_to_v2, default_view, strip_ids,
                     strip_shared, v2_to_ctor, variant_node_to_ctor)

# Прапорці підстановки з історії для записів і фраз (немає ключа — значення за замовчуванням):
#   email_any  — будь-яка «___» → email з історії (типово ні);
#   email_word — «Email ___» → останній email (типово ТАК, тому зберігається лише False);
#   cards      — «___» → картки (4-цифрові значення) з останніх записів (типово ні).
FILL_FLAGS = {"email_any": False, "email_word": True, "cards": False}


def clean_sat(v) -> int | None:
    """Власна насиченість кольору папки / запису: 0…100 % (None — як у загальних налаштуваннях)."""
    return v if type(v) is int and 0 <= v <= 100 else None


def _copy_flags(src: dict, dst: dict) -> None:
    for key, default in FILL_FLAGS.items():
        if isinstance(src.get(key), bool) and src[key] != default:
            dst[key] = src[key]

MAX_CHARS = 100_000          # довші тексти пропускаємо
MAX_HISTORY = 15             # скільки останніх копіювань тримає історія; старіші видаляються автоматично
MAX_CATEGORY_NAME = 30
PRESET_FORMAT = "clipboard-memory-preset"
PRESET_VERSION = 1
PRESET_SUFFIX = ".preset.json"
HISTORY = "__history__"      # «Історія буфера» — віртуальна вкладка (не категорія пресета)
MAX_PRESET_NAME = 60
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
BUILTIN_FORMATS = [
    {"id": "builtin-user", "name": "USER", "type": "link_user", "color": "#0f6cbd"},
    # видно лише в папці з такою назвою (без урахування регістру); без "folders" формат видно скрізь
    {"id": "builtin-user2", "name": "USER 2", "type": "link_user_text", "color": "#038387"},
    {"id": "builtin-added-cards", "name": "Added cards", "type": "cards_added", "color": "#c239b3",
     "folders": ["Suspicious login"]},
    {"id": "builtin-suspicious-cards", "name": "Suspicious cards", "type": "suspicious_cards", "color": "#e81123",
     "folders": ["Suspicious cards"]},
]
# Типові швидкі фрази (у новому пресеті — записи з ★ папки «Швидкі фрази»). Копіюються саме так, як написані.
DEFAULT_PHRASES = [
    {"id": "ph-active", "text": "Active subscriptions were refunded."},
    {"id": "ph-internal", "text": "Internal charges were refunded."},
    {"id": "ph-ignore", "text": "Ignore billing check flag was set."},
    {"id": "ph-noactive", "text": "No active subscriptions."},
]
MAX_PHRASE = 1000
# Швидкі фрази — окрема папка пресета (не входить у список категорій головного екрана): відкривається кліком по
# заголовку «ШВИДКІ ФРАЗИ» праворуч; записи з ★ видно ще й у правій колонці (швидкий доступ).
PHRASES_ID = "__phrases__"
PHRASES_NAME = "Швидкі фрази"
PHRASES_COLOR = "#e3a21a"
PHRASES_MIGRATION = "phrases-folder-v1"
CAT_VIEWS = ("list", "tiles")
MAX_CELL_ROW = 400        # межі сітки плиток папки (рядок, колонка)
MAX_CELL_COL = 12
TOS_MIGRATION = "tos-reasons-v1"
_TOS_TAIL = re.compile(r"due to TOS Violation\s*,\s*$", re.IGNORECASE)
REMOVED_BUILTIN_FORMATS = {"builtin-test-cards"}     # перенесено в меню «Об'єднати і копіювати» (з історії)
PALETTE = ["#0f6cbd", "#107c10", "#c239b3", "#d83b01", "#8764b8", "#038387", "#986f0b", "#e3008c"]


def _old_phrases(raw) -> list[dict]:
    """Швидкі фрази старого формату ("phrases" у пресеті); без ключа — типові."""
    if not isinstance(raw, list):
        return [dict(p) for p in DEFAULT_PHRASES]
    out = []
    for p in raw:
        if isinstance(p, dict) and isinstance(p.get("text"), str) and p["text"].strip():
            out.append(p)
    return out


def _new_phrases_cat(phrases) -> dict:
    """Папка «Швидкі фрази» з фраз старого формату: кожна фраза — запис із ★ (текст копіюється саме такий, як
    написано; колишнє «part» більше не склеюється в інше речення)."""
    snippets, seen = [], set()
    for p in phrases:
        text = (p.get("text") or "").strip()[:MAX_PHRASE]
        if not text or text in seen:
            continue
        seen.add(text)
        snip = {"id": str(p.get("id") or uuid.uuid4().hex), "text": text, "ts": time.time(), "star": True}
        if _color_ok(p.get("color")):
            snip["color"] = p["color"]
        if p.get("user_link") is True:
            snip["user_link"] = True
        if clean_count(p.get("user_count")):
            snip["user_count"] = clean_count(p.get("user_count"))
        _copy_flags(p, snip)
        snippets.append(snip)
    return {"id": PHRASES_ID, "name": PHRASES_NAME, "color": PHRASES_COLOR, "shape": "★", "phrases": True,
            "snippets": snippets}


class PresetError(Exception):
    """Файл пресета не вдалося відкрити (повідомлення призначене для користувача)."""


class PresetBusy(PresetError):
    """Файл є, але зараз не читається (зайнятий антивірусом, хмарою…): нічого не видаляти, спробувати ще раз."""


# --------------------------------------------------------------------------- #
#  Шляхи
# --------------------------------------------------------------------------- #

def default_data_dir() -> str:
    override = os.environ.get("CLIPBOARD_MEMORY_DIR")
    if override:
        return override
    if os.name == "nt":
        return os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "ClipboardMemory")
    return os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "clipboard-memory")


def default_preset_path(data_dir: str) -> str:
    return os.path.join(data_dir, "default" + PRESET_SUFFIX)


def history_path(data_dir: str) -> str:
    return os.path.join(data_dir, "clipboard_history.json")


def _write_json(path: str, payload, sync: bool = False) -> None:
    """Запис через тимчасовий файл. sync — дочекатись диска (пресети: втрата живлення не лишає порожній файл)."""
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
        if sync:
            f.flush()
            os.fsync(f.fileno())
    if os.name != "nt":
        os.chmod(tmp, 0o600)  # усередині може бути щось приватне
    for left in range(5, -1, -1):             # антивірус чи хмара тримають файл частку секунди — пробуємо ще
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if not left:
                raise
            time.sleep(0.03)


def _clean_text(text: str) -> str | None:
    return text if text and text.strip() and len(text) <= MAX_CHARS else None


# --------------------------------------------------------------------------- #
#  Пресет
# --------------------------------------------------------------------------- #

class Preset:
    """Категорії {id, name, color, snippets:[{id, text, ts}]}; ``formats`` — резерв під форматування."""

    def __init__(self, path: str, name: str | None = None):
        self.path = path
        self.name = name or _stem(path)
        self.categories: list[dict] = []
        self.formats: list[dict] = []
        self.phrases_cat: dict = _new_phrases_cat(DEFAULT_PHRASES)
        self.tags: list[dict] = []
        self.shared_variants: list[dict] = []          # спільні (крос-копіпастні) варіанти: [{id, node}]
        self.migrations: list[str] = [TOS_MIGRATION, PHRASES_MIGRATION]   # новому пресету — не потрібні
        self._mtime: int | None = None
        self._ensure_builtin_formats()

    def _ensure_builtin_formats(self) -> None:
        """Вбудовані формати (зараз USER) є в кожному пресеті; свій колір формату зберігається."""
        have = {f["id"] for f in self.formats}
        for f in BUILTIN_FORMATS:
            if f["id"] not in have:
                self.formats.append(dict(f))

    # -- відкриття / створення ----------------------------------------------
    @classmethod
    def open(cls, path: str) -> "Preset":
        """Відкриває існуючий файл. Кидає PresetError, якщо файл не схожий на пресет."""
        p = cls(path)
        p.load()
        return p

    @classmethod
    def open_or_create(cls, path: str, name: str | None = None) -> "Preset":
        if os.path.exists(path):
            return cls.open(path)
        p = cls(path, name)
        p.save()
        return p

    def load(self) -> None:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            raise PresetError(f"Файл не знайдено: {self.path}") from None
        except OSError as e:
            raise PresetBusy(f"Файл зайнятий або недоступний ({e.__class__.__name__}).") from None
        except ValueError as e:
            raise PresetError(f"Не вдалося прочитати файл пресета ({e.__class__.__name__}).") from None
        if not isinstance(data, dict) or not isinstance(data.get("categories"), list):
            raise PresetError("Це не файл пресета (немає списку категорій).")
        if data.get("format", PRESET_FORMAT) != PRESET_FORMAT:
            raise PresetError("Файл має чужий формат.")
        cats, seen = [], set()
        raw_cats = list(data["categories"])
        if isinstance(data.get("phrases_folder"), dict):          # папка швидких фраз — тим самим розбором записів
            raw_cats.append(dict(data["phrases_folder"], id=PHRASES_ID, name=PHRASES_NAME))
        for n, c in enumerate(raw_cats):
            if not isinstance(c, dict) or not c.get("name"):
                continue
            cid = str(c.get("id") or uuid.uuid4().hex)
            if cid in seen:
                continue
            seen.add(cid)
            snippets = []
            for s in c.get("snippets", []):
                if isinstance(s, dict) and isinstance(s.get("text"), str):
                    snip = {"id": str(s.get("id") or uuid.uuid4().hex), "text": s["text"],
                            "ts": float(s.get("ts", time.time()))}
                    if _color_ok(s.get("color")):
                        snip["color"] = s["color"]       # власний колір запису (має пріоритет над кольором папки)
                    if _color_ok(s.get("border")):
                        snip["border"] = s["border"]     # власний колір рамки запису
                    v2 = clean_v2(s.get("v2"))
                    if v2:
                        snip["v2"] = v2                  # копіпаста v.2: основний текст + дерево аппендів
                    ctor = clean_ctor(s.get("ctor"))
                    if ctor:
                        snip["ctor"] = ctor              # копіпаста-конструктор: стовбур + дерево повних продовжень
                    if s.get("view") in VARIANT_VIEWS:
                        snip["view"] = s["view"]         # вигляд вибору варіантів: плитки / список (як аппенди)
                    if isinstance(s.get("user_link"), bool):
                        snip["user_link"] = s["user_link"]   # підставляти користувача з історії (in {LINK:USER:…:E})
                    if clean_count(s.get("user_count")):
                        snip["user_count"] = clean_count(s.get("user_count"))   # скільки користувачів дописувати
                    _copy_flags(s, snip)                     # email / картки з історії замість «___»
                    if clean_fill_plan(s.get("fill_plan")):
                        snip["fill_plan"] = clean_fill_plan(s["fill_plan"])   # черга / одне для всіх ______
                    if clean_sat(s.get("sat")) is not None:
                        snip["sat"] = s["sat"]                # власна насиченість кольору запису
                    style = clean_style(s.get("style"), s["text"])
                    if style:
                        snip["style"] = style                # жирний / колір: увесь текст і окремі фрагменти
                    cell = s.get("cell")
                    if (isinstance(cell, list) and len(cell) == 2 and all(type(v) is int for v in cell)
                            and 0 <= cell[0] < MAX_CELL_ROW and 0 <= cell[1] < MAX_CELL_COL):
                        snip["cell"] = list(cell)            # місце плитки в сітці папки (режим «спочатку папка»)
                    if s.get("star") is True:
                        snip["star"] = True                  # ★ — у швидкому доступі (права колонка)
                    snippets.append(snip)
            cat = {"id": cid, "name": str(c["name"])[:MAX_CATEGORY_NAME],
                   "color": c["color"] if _color_ok(c.get("color")) else PALETTE[n % len(PALETTE)],
                   "shape": c.get("shape") if c.get("shape") in SHAPES else None,
                   "snippets": snippets}
            if _color_ok(c.get("border")):
                cat["border"] = c["border"]               # колір рамки папки (і її записів без власної рамки)
            if clean_sat(c.get("sat")) is not None:
                cat["sat"] = c["sat"]                     # власна насиченість кольору папки
            if c.get("hide_right") is True:
                cat["hide_right"] = True                  # у цій папці форматування й фрази згорнуті вправо
            if isinstance(c.get("parent"), str) and c["parent"]:
                cat["parent"] = c["parent"]               # підпапка: id батьківської папки
            cell = c.get("cell")
            if (isinstance(cell, list) and len(cell) == 2 and all(type(v) is int for v in cell)
                    and 0 <= cell[0] < MAX_CELL_ROW and 0 <= cell[1] < MAX_CELL_COL):
                cat["cell"] = list(cell)                  # місце картки підпапки в сітці батьківської папки
            if type(c.get("pos")) is int and c["pos"] >= 0:
                cat["pos"] = c["pos"]                     # її номер серед записів (список); без нього — в кінці
            if c.get("view") in CAT_VIEWS:
                cat["view"] = c["view"]                   # власний вигляд записів папки: список / плитки
            if c.get("no_colors") is True:
                cat["no_colors"] = True                   # кольори записів у цій папці вимкнено (лише показ)
            cats.append(cat)
        phr = next((c for c in cats if c["id"] == PHRASES_ID), None)
        if phr is not None:
            cats.remove(phr)
            phr.pop("parent", None)
            phr["name"], phr["phrases"] = PHRASES_NAME, True
        ids = {c["id"] for c in cats}
        for c in cats:                                    # батько зник або цикл — папка стає кореневою
            if c.get("parent") not in ids or c.get("parent") == c["id"]:
                c.pop("parent", None)
        self.categories = cats
        self._break_cycles()
        shaped = self._assign_shapes()
        self.formats = [dict(f, color=f["color"] if _color_ok(f.get("color")) else PALETTE[0])
                        for f in data.get("formats", [])
                        if isinstance(f, dict) and f.get("id") and f.get("name")
                        and f.get("id") not in REMOVED_BUILTIN_FORMATS]   # невідомі типи не губимо
        self._ensure_builtin_formats()
        for f in self.formats:                         # «User2» перейменовано на «USER 2»
            if f.get("id") == "builtin-user2" and f.get("name") == "User2":
                f["name"] = "USER 2"
        self.migrations = [m for m in data.get("migrations", []) if isinstance(m, str)]
        self.tags = clean_tags(data.get("tags"))      # власні теги {{назва}}: приклад входу → приклад виходу
        self.shared_variants = clean_shared(data.get("shared_variants"))   # без ключа (старі пресети) — порожньо
        migrated = False
        if phr is not None:
            self.phrases_cat = phr
        else:
            self.phrases_cat = _new_phrases_cat(_old_phrases(data.get("phrases")))
        if PHRASES_MIGRATION not in self.migrations:
            self.migrations.append(PHRASES_MIGRATION)
            if phr is None:
                self._absorb_generic()                 # записи папок «Generic» — у «Швидкі фрази»
            migrated = True
        self.name = str(data.get("name") or _stem(self.path))[:MAX_PRESET_NAME]
        if self._migrate_tos() or shaped or migrated:
            self.save()
        self._mtime = self._disk_mtime()

    def _assign_shapes(self) -> bool:
        """Папкам без фігури — випадкова фігура (по можливості — ще не зайнята іншими папками)."""
        changed = False
        for c in self.categories:
            if c.get("shape") not in SHAPES:
                used = {x.get("shape") for x in self.categories}
                free = [sh for sh in SHAPES if sh not in used] or SHAPES
                c["shape"] = random.choice(free)
                changed = True
        return changed

    def set_category_shape(self, cat_id: str, shape: str) -> bool:
        cat = self.category(cat_id)
        if not cat or shape not in SHAPES or cat.get("shape") == shape:
            return False
        cat["shape"] = shape
        self.save()
        return True

    def set_snippet_user_count(self, snippet_id: str, count: int) -> bool:
        """Скільки користувачів з буфера дописувати (in …); 0 — усіх з останньої серії."""
        found = self.find_snippet(snippet_id)
        if not found:
            return False
        if clean_count(count):
            found[1]["user_count"] = clean_count(count)
        else:
            found[1].pop("user_count", None)
        self.save()
        return True

    def set_phrase_user_count(self, phrase_id: str, count: int) -> bool:
        ph = self._phrase(phrase_id)
        if not ph:
            return False
        if clean_count(count):
            ph["user_count"] = clean_count(count)
        else:
            ph.pop("user_count", None)
        self.save()
        return True

    def save(self) -> None:
        _write_json(self.path, {"format": PRESET_FORMAT, "version": PRESET_VERSION, "name": self.name,
                                "categories": self.categories, "formats": self.formats,
                                "phrases_folder": self.phrases_cat, "tags": self.tags,
                                "migrations": self.migrations,
                                **({"shared_variants": self.shared_variants} if self.shared_variants else {})}, sync=True)
        self._mtime = self._disk_mtime()

    # -- одноразові налаштування даних -------------------------------------------
    def _migrate_tos(self) -> bool:
        """Одноразово: у папці «TOS Violation» записи, що закінчуються «… due to TOS Violation,», отримують вікно
        вибору причини (аппенди v.2, перший пункт «Third-party payments») і підстановку користувача з історії."""
        if TOS_MIGRATION in self.migrations:
            return False
        self.migrations.append(TOS_MIGRATION)     # без змін у записах — позначка збережеться з наступним save()
        changed = False
        for c in self.categories:
            if c["name"].strip().casefold() != "tos violation":
                continue
            for s in c["snippets"]:
                if _TOS_TAIL.search(s["text"]):
                    if not s.get("v2"):
                        s["v2"] = clean_v2({"options": [{"text": "Third-party payments", "kind": "end"}]})
                    s["user_link"] = True
                    changed = True
        return changed

    def set_snippet_plan(self, snippet_id: str, plan) -> bool:
        """Черга / одне для всіх ______ для запису (None — як у загальних налаштуваннях)."""
        found = self.find_snippet(snippet_id)
        if not found:
            return False
        plan = clean_fill_plan(plan)
        if plan:
            found[1]["fill_plan"] = plan
        else:
            found[1].pop("fill_plan", None)
        self.save()
        return True

    def set_snippet_sat(self, snippet_id: str, sat) -> bool:
        found = self.find_snippet(snippet_id)
        if not found:
            return False
        if clean_sat(sat) is None:
            found[1].pop("sat", None)
        else:
            found[1]["sat"] = sat
        self.save()
        return True

    def set_category_sat(self, cat_id: str, sat) -> bool:
        cat = self.category(cat_id)
        if not cat:
            return False
        if clean_sat(sat) is None:
            cat.pop("sat", None)
        else:
            cat["sat"] = sat
        self.save()
        return True

    def set_category_hide_right(self, cat_id: str, on: bool) -> bool:
        cat = self.category(cat_id)
        if not cat:
            return False
        if on:
            cat["hide_right"] = True
        else:
            cat.pop("hide_right", None)
        self.save()
        return True

    def set_snippet_flag(self, snippet_id: str, key: str, on: bool) -> bool:
        """Прапорець підстановки з історії (FILL_FLAGS) для запису."""
        found = self.find_snippet(snippet_id)
        if not found or key not in FILL_FLAGS:
            return False
        if bool(on) == FILL_FLAGS[key]:
            found[1].pop(key, None)
        else:
            found[1][key] = bool(on)
        self.save()
        return True

    def set_phrase_flag(self, phrase_id: str, key: str, on: bool) -> bool:
        ph = self._phrase(phrase_id)
        if not ph or key not in FILL_FLAGS:
            return False
        if bool(on) == FILL_FLAGS[key]:
            ph.pop(key, None)
        else:
            ph[key] = bool(on)
        self.save()
        return True

    def set_snippet_user_link(self, snippet_id: str, on: bool) -> bool:
        found = self.find_snippet(snippet_id)
        if not found:
            return False
        found[1]["user_link"] = bool(on)
        self.save()
        return True

    # -- швидкі фрази (папка «Швидкі фрази»; у правій колонці — записи з ★) ----------------------------
    @property
    def phrases(self) -> list[dict]:
        """Записи швидкого доступу (★) з папки «Швидкі фрази» — у порядку папки."""
        return [s for s in self.phrases_cat["snippets"] if s.get("star")]

    def _absorb_generic(self) -> int:
        """Одноразово: записи папок, у назві яких є «Generic» / «Дженерик», переїжджають у «Швидкі фрази» (без ★),
        самі папки видаляються (їхні підпапки стають кореневими). Повертає, скільки записів перенесено."""
        moved = 0
        have = {s["text"] for s in self.phrases_cat["snippets"]}
        for c in [c for c in self.categories if re.search(r"generic|дженерик", c["name"], re.IGNORECASE)]:
            for snip in c["snippets"]:
                if snip["text"] in have:
                    continue
                snip.pop("cell", None)
                self.phrases_cat["snippets"].append(snip)
                have.add(snip["text"])
                moved += 1
            for ch in self.categories:
                if ch.get("parent") == c["id"]:
                    ch.pop("parent", None)
            self.categories.remove(c)
        return moved

    def add_phrase(self, text: str) -> dict | None:
        """Додає фразу (запис із ★ у папці «Швидкі фрази»). Порожній текст і дублікат ігноруються."""
        text = (text or "").strip()[:MAX_PHRASE]
        if not text or any(p["text"] == text for p in self.phrases_cat["snippets"]):
            return None
        ph = {"id": uuid.uuid4().hex, "text": text, "ts": time.time(), "star": True}
        self.phrases_cat["snippets"].append(ph)
        self.save()
        return ph

    def edit_phrase(self, phrase_id: str, text: str) -> bool:
        """Змінює текст фрази. Порожній текст і збіг з іншою фразою відхиляються."""
        text = (text or "").strip()[:MAX_PHRASE]
        ph = self._phrase(phrase_id)
        if not ph or not text or any(p["text"] == text and p is not ph for p in self.phrases_cat["snippets"]):
            return False
        if ph["text"] != text:
            ph["text"] = text
            ph.pop("style", None)
            self.save()
        return True

    def move_phrase_to(self, phrase_id: str, index: int) -> bool:
        """Переставляє фразу на позицію ``index`` серед фраз ★ (перетягування у правій колонці)."""
        ph, starred = self._phrase(phrase_id), self.phrases
        if not ph or ph not in starred:
            return False
        index = max(0, min(len(starred) - 1, index))
        if starred.index(ph) == index:
            return False
        lst = self.phrases_cat["snippets"]
        others = [p for p in starred if p is not ph]
        lst.remove(ph)
        if index < len(others):
            lst.insert(lst.index(others[index]), ph)
        else:
            lst.insert(lst.index(others[-1]) + 1, ph)
        self.save()
        return True

    def _phrase(self, phrase_id: str) -> dict | None:
        return next((p for p in self.phrases_cat["snippets"] if p["id"] == phrase_id), None)

    def set_snippet_star(self, snippet_id: str, on: bool) -> bool:
        """★ — запис папки «Швидкі фрази» видно й у правій колонці. Запис з іншої папки при ★ переїжджає сюди."""
        found = self.find_snippet(snippet_id)
        if not found:
            return False
        cat, snip = found
        if on and cat is not self.phrases_cat:
            cat["snippets"].remove(snip)
            snip.pop("cell", None)
            self.phrases_cat["snippets"].append(snip)
        if on:
            snip["star"] = True
        else:
            snip.pop("star", None)
        self.save()
        return True

    def set_phrase_color(self, phrase_id: str, color: str | None) -> bool:
        """Власний колір фрази; None — прибрати."""
        ph = self._phrase(phrase_id)
        if not ph or (color is not None and not _color_ok(color)):
            return False
        if color is None:
            ph.pop("color", None)
        else:
            ph["color"] = color.lower()
        self.save()
        return True

    def set_phrase_user_link(self, phrase_id: str, on: bool) -> bool:
        """Дописувати до фрази користувача з історії ({LINK:USER:…:E}) або заповнювати ним «___»."""
        ph = self._phrase(phrase_id)
        if not ph:
            return False
        if on:
            ph["user_link"] = True
        else:
            ph.pop("user_link", None)
        self.save()
        return True

    def set_snippet_cells(self, cells: dict) -> bool:
        """Місця плиток у сітці папки: {snippet_id: (рядок, колонка) | None}. Один запис на диск."""
        changed = False
        for sid, cell in cells.items():
            found = self.find_snippet(sid)
            snip = found[1] if found else self.category(sid)          # картка підпапки стоїть у сітці, як запис
            if not snip:
                continue
            if cell is None:
                changed |= snip.pop("cell", None) is not None
                continue
            r, c = int(cell[0]), int(cell[1])
            if not (0 <= r < MAX_CELL_ROW and 0 <= c < MAX_CELL_COL):
                continue
            if snip.get("cell") != [r, c]:
                snip["cell"] = [r, c]
                changed = True
        if changed:
            self.save()
        return changed

    # -- власні теги {{назва}} -------------------------------------------------------
    def tag(self, tag_id: str | None) -> dict | None:
        return next((t for t in self.tags if t["id"] == tag_id), None)

    def tag_problem(self, name: str, ex_in: str, ex_out: str, ignore_id: str | None = None) -> str | None:
        """Чому тег не можна зберегти (текст для користувача) або None."""
        name = (name or "").strip()
        if not tag_name_ok(name):
            return "Назва: 1–30 символів, без фігурних дужок"
        if name.casefold() == USER_TAG:
            return "Назва «user» зайнята вбудованим тегом користувачів"
        if any(t["name"].casefold() == name.casefold() and t["id"] != ignore_id for t in self.tags):
            return "Тег з такою назвою вже є"
        if not infer_tag(ex_in, ex_out):
            return "У прикладі входу немає номерів або їх немає в прикладі виходу"
        return None

    def save_tag(self, name: str, ex_in: str, ex_out: str, tag_id: str | None = None, count: int = 0) -> dict | None:
        """Новий тег (tag_id=None) або зміна наявного. None — якщо дані невалідні (див. tag_problem)."""
        if self.tag_problem(name, ex_in, ex_out, tag_id):
            return None
        vals = {"name": name.strip(), "ex_in": ex_in[:MAX_TAG_EXAMPLE], "ex_out": ex_out[:MAX_TAG_EXAMPLE]}
        tag = self.tag(tag_id) if tag_id else None
        if clean_count(count):
            vals["count"] = clean_count(count)
        elif tag:
            tag.pop("count", None)
        if tag:
            tag.update(vals)
        else:
            tag = dict(vals, id=uuid.uuid4().hex)
            self.tags.append(tag)
        self.save()
        return tag

    def remove_tag(self, tag_id: str) -> bool:
        tag = self.tag(tag_id)
        if not tag:
            return False
        self.tags.remove(tag)
        self.save()
        return True

    def remove_phrase(self, phrase_id: str) -> bool:
        ph = self._phrase(phrase_id)
        if not ph:
            return False
        self.phrases_cat["snippets"].remove(ph)
        self.save()
        return True

    def save_as(self, path: str, name: str | None = None) -> None:
        """«Зберегти як…»: пише копію у новий файл і далі працює вже з ним."""
        self.path = path
        if name:
            self.name = name
        self.save()

    # -- зміни ззовні ---------------------------------------------------------
    def _disk_mtime(self) -> int | None:
        try:
            return os.stat(self.path).st_mtime_ns
        except OSError:
            return None

    def changed_on_disk(self) -> bool:
        m = self._disk_mtime()
        return m is not None and m != self._mtime

    def reload(self) -> bool:
        """Перечитує файл, якщо його змінили ззовні. False — якщо нічого не змінилось або файл пошкоджений."""
        if not self.changed_on_disk():
            return False
        try:
            self.load()
        except PresetError:
            return False
        return True

    # -- категорії ------------------------------------------------------------
    def category(self, cat_id: str | None) -> dict | None:
        if cat_id == PHRASES_ID:
            return self.phrases_cat
        return next((c for c in self.categories if c["id"] == cat_id), None)

    # -- підпапки ---------------------------------------------------------------
    def roots(self) -> list[dict]:
        """Кореневі папки (головний екран) — без підпапок."""
        return [c for c in self.categories if not c.get("parent")]

    def order_roots(self, ids: list[str]) -> None:
        """Порядок кореневих папок — як у ``ids``; підпапки лишаються на своїх місцях у списку."""
        by_id = {c["id"]: c for c in self.roots()}
        if sorted(ids) != sorted(by_id):
            return
        queue = iter(ids)
        self.categories[:] = [c if c.get("parent") else by_id[next(queue)] for c in self.categories]
        self.save()

    def children(self, cat_id: str | None) -> list[dict]:
        """Підпапки папки ``cat_id`` (у порядку списку категорій)."""
        return [c for c in self.categories if cat_id and c.get("parent") == cat_id]

    def descendants(self, cat_id: str) -> list[dict]:
        out, todo = [], [cat_id]
        while todo:
            kids = self.children(todo.pop())
            out += kids
            todo += [k["id"] for k in kids]
        return out

    def parent_of(self, cat_id: str | None) -> dict | None:
        cat = self.category(cat_id)
        return self.category(cat.get("parent")) if cat and cat.get("parent") else None

    def category_path(self, cat_id: str | None, sep: str = " / ") -> str:
        """«Chargebacks / Suspicious cards» — шлях папки від кореня."""
        names, cat, guard = [], self.category(cat_id), 0
        while cat is not None and guard < 64:
            names.append(cat["name"])
            cat, guard = self.parent_of(cat["id"]), guard + 1
        return sep.join(reversed(names))

    def _break_cycles(self) -> None:
        for c in self.categories:
            seen, cur = {c["id"]}, c
            while cur is not None and cur.get("parent"):
                if cur["parent"] in seen:
                    c.pop("parent", None)
                    break
                seen.add(cur["parent"])
                cur = self.category(cur["parent"])

    def _can_nest(self, cat_id: str, target_id: str | None) -> bool:
        if target_id is None:
            return True
        if cat_id == PHRASES_ID or target_id == PHRASES_ID or cat_id == target_id:
            return False
        return self.category(target_id) is not None and target_id not in {d["id"] for d in self.descendants(cat_id)}

    def nest_category(self, cat_id: str, target_id: str | None) -> bool:
        """Переносить папку в ``target_id`` як підпапку (разом з її записами й підпапками); None — у корінь."""
        cat = self.category(cat_id)
        if not cat or cat_id == PHRASES_ID or not self._can_nest(cat_id, target_id):
            return False
        if (cat.get("parent") or None) == target_id:
            return False
        cat.pop("cell", None)
        cat.pop("pos", None)
        if target_id:
            cat["parent"] = target_id
        else:
            cat.pop("parent", None)
        self.save()
        return True

    def merge_category(self, cat_id: str, target_id: str) -> int:
        """Переносить УСІ записи папки ``cat_id`` у ``target_id`` (без підпапки), її підпапки — теж у ``target_id``;
        сама папка зникає. Однаковий текст не дублюється. Повертає, скільки записів перенесено (-1 — не можна)."""
        cat, dest = self.category(cat_id), self.category(target_id)
        if not cat or not dest or cat is dest or cat_id == PHRASES_ID \
                or target_id in {d["id"] for d in self.descendants(cat_id)}:
            return -1
        def same(s: dict) -> str:                         # текст разом з аппендами й конструктором (колір — не зміст)
            return json.dumps({k: v for k, v in s.items() if k not in ("id", "ts", "cell", "star", "color")}, sort_keys=True)

        have, moved = {same(s) for s in dest["snippets"]}, 0
        for snip in list(cat["snippets"]):
            if same(snip) in have:                        # точна копія; той самий текст з іншими аппендами лишається
                continue
            snip.pop("cell", None)
            dest["snippets"].append(snip)
            have.add(same(snip))
            moved += 1
        for ch in self.children(cat_id):
            if target_id == PHRASES_ID:
                ch.pop("parent", None)
            else:
                ch["parent"] = target_id
            ch.pop("cell", None)
            ch.pop("pos", None)
        self.categories.remove(cat)
        self.save()
        return moved

    def set_category_view(self, cat_id: str, view: str | None) -> bool:
        """Власний вигляд записів папки: "list" / "tiles"; None — як загальний перемикач."""
        cat = self.category(cat_id)
        if not cat or (view is not None and view not in CAT_VIEWS) or cat.get("view") == view:
            return False
        if view is None:
            cat.pop("view", None)
        else:
            cat["view"] = view
        self.save()
        return True

    def set_category_no_colors(self, cat_id: str, on: bool) -> bool:
        cat = self.category(cat_id)
        if not cat or bool(cat.get("no_colors")) == bool(on):
            return False
        if on:
            cat["no_colors"] = True
        else:
            cat.pop("no_colors", None)
        self.save()
        return True

    def clear_colors(self, cat_id: str, color: str = "#ffffff") -> int:
        """«Очистити кольори»: усім записам папки — білий колір. Повертає кількість записів."""
        cat = self.category(cat_id)
        if not cat:
            return 0
        for snip in cat["snippets"]:
            snip["color"] = color
        self.save()
        return len(cat["snippets"])

    def _name_ok(self, name: str, ignore_id: str | None = None) -> str | None:
        name = " ".join(name.split())[:MAX_CATEGORY_NAME]
        if not name or name == HISTORY:
            return None
        low = name.casefold()
        if any(c["name"].casefold() == low and c["id"] != ignore_id for c in self.categories):
            return None
        return name

    def add_category(self, name: str, parent: str | None = None) -> dict | None:
        name = self._name_ok(name)
        if not name or (parent and (parent == PHRASES_ID or not self.category(parent))):
            return None
        used = [c["color"] for c in self.categories]
        cat = {"id": uuid.uuid4().hex, "name": name,
               "color": min(PALETTE, key=lambda col: used.count(col)), "shape": None, "snippets": []}
        if parent:
            cat["parent"] = parent
        self.categories.append(cat)
        self._assign_shapes()
        self.save()
        return cat

    def rename_category(self, cat_id: str, name: str) -> bool:
        cat, name = self.category(cat_id), self._name_ok(name, ignore_id=cat_id)
        if not cat or not name:
            return False
        cat["name"] = name
        self.save()
        return True

    def delete_category(self, cat_id: str) -> int:
        """Видаляє категорію разом із записами. Повертає, скільки записів видалено."""
        cat = self.category(cat_id)
        if not cat or cat_id == PHRASES_ID:
            return 0
        for ch in self.children(cat_id):              # підпапки — на рівень вище (не зникають разом із папкою)
            if cat.get("parent"):
                ch["parent"] = cat["parent"]
            else:
                ch.pop("parent", None)
        self.categories.remove(cat)
        self.save()
        return len(cat["snippets"])

    def move_category(self, cat_id: str, delta: int) -> None:
        cat = self.category(cat_id)
        if not cat:
            return
        i = self.categories.index(cat)
        j = max(0, min(len(self.categories) - 1, i + delta))
        self.categories.insert(j, self.categories.pop(i))
        self.save()

    # -- записи (копіпасти) ---------------------------------------------------
    def find_snippet(self, snippet_id: str | None) -> tuple[dict, dict] | None:
        for c in self.categories + [self.phrases_cat]:
            for s in c["snippets"]:
                if s["id"] == snippet_id:
                    return c, s
        return None

    def add_snippet(self, cat_id: str, text: str, v2: dict | None = None, ctor: dict | None = None,
                    style: dict | None = None) -> dict | None:
        """Додає запис у категорію. Однаковий текст у тій самій категорії не дублюється.
        v2 — аппенди копіпасти v.2 ({"options": [...]}), або None для звичайної."""
        cat = self.category(cat_id)
        if not cat or not _clean_text(text):
            return None
        existing = next((s for s in cat["snippets"] if s["text"] == text), None)
        if existing:
            return existing
        snip = {"id": uuid.uuid4().hex, "text": text, "ts": time.time()}
        v2 = clean_v2(v2)
        if v2:
            snip["v2"] = v2
        ctor = clean_ctor(ctor)
        if ctor:
            snip["ctor"] = ctor
        style = clean_style(style, text)
        if style:
            snip["style"] = style
        cat["snippets"].append(snip)
        self._sync_shared(snip)
        self.save()
        return snip

    def update_snippet(self, snippet_id: str, text: str, cat_id: str | None = None, v2="keep", ctor="keep",
                       style="keep") -> bool:
        """v2 / ctor / style: "keep" — не чіпати аппенди / конструктор / оформлення; None — прибрати; dict — нові.
        Змінений текст без нового style — старе оформлення обрізається до довжини тексту."""
        found = self.find_snippet(snippet_id)
        if not found or not _clean_text(text):
            return False
        cat, snip = found
        snip["text"] = text
        if style != "keep" or snip.get("style"):
            new = clean_style(snip.get("style") if style == "keep" else style, text)
            if new:
                snip["style"] = new
            else:
                snip.pop("style", None)
        if v2 != "keep":
            new = clean_v2(v2)
            if new:
                snip["v2"] = new
            else:
                snip.pop("v2", None)
        if ctor != "keep":
            new = clean_ctor(ctor)
            if new:
                snip["ctor"] = new
            else:
                snip.pop("ctor", None)
        self._sync_shared(snip)              # спільні варіанти: зміни звідси — в усі пов'язані записи
        if cat_id and cat_id != cat["id"] and self.category(cat_id):
            cat["snippets"].remove(snip)
            snip.pop("cell", None)            # місце в сітці — від старої папки; у новій — перша вільна клітинка
            self.category(cat_id)["snippets"].append(snip)
        self.save()
        return True

    def move_snippet(self, snippet_id: str, cat_id: str) -> bool:
        found, dest = self.find_snippet(snippet_id), self.category(cat_id)
        if not found or not dest:
            return False
        cat, snip = found
        if cat is not dest:
            cat["snippets"].remove(snip)
            snip.pop("cell", None)            # місце в сітці — від старої папки; у новій — перша вільна клітинка
            dest["snippets"].append(snip)
            self.save()
        return True

    def reorder_snippet(self, snippet_id: str, delta: int) -> None:
        found = self.find_snippet(snippet_id)
        if not found:
            return
        lst = found[0]["snippets"]
        i = lst.index(found[1])
        j = max(0, min(len(lst) - 1, i + delta))
        lst.insert(j, lst.pop(i))
        self.save()

    def remove_snippet(self, snippet_id: str) -> None:
        found = self.find_snippet(snippet_id)
        if found:
            found[0]["snippets"].remove(found[1])
            self.save()

    def snippets(self, cat_id: str | None = None, query: str = "") -> list[dict]:
        """Записи категорії (або всіх, якщо cat_id=None) з фільтром пошуку; у кожному є поле 'category'."""
        q = query.strip().lower()
        out = []
        for c in self.categories + ([self.phrases_cat] if cat_id == PHRASES_ID else []):
            if cat_id is None or c["id"] == cat_id:
                out += [dict(s, category=c["id"], own_color=s.get("color"), color=s.get("color") or c["color"],
                             own_border=s.get("border"), border=s.get("border") or c.get("border"))
                        for s in c["snippets"] if not q or q in s["text"].lower()]
        return out

    def folder_items(self, cat_id: str) -> list[dict]:
        """Вміст відкритої папки: записи і картки підпапок упереміш (підпапка — такий самий елемент списку;
        нова, як і новий запис, — у кінці)."""
        out = self.snippets(cat_id)
        kids = self.children(cat_id)
        for k in sorted((k for k in kids if "pos" in k), key=lambda k: k["pos"]) + [k for k in kids if "pos" not in k]:
            it = {"id": k["id"], "text": k["name"], "ts": 0.0, "category": cat_id, "color": k["color"],
                  "border": k.get("border"), "sat": k.get("sat"), "user_link": False, "shape": k.get("shape"),
                  "folder": self.count(k["id"]) + len(self.children(k["id"]))}
            if k.get("cell"):
                it["cell"] = k["cell"]
            out.insert(min(k["pos"], len(out)) if "pos" in k else len(out), it)
        return out

    def place_in_folder(self, cat_id: str, item_id: str, index: int) -> bool:
        """Ставить запис або картку підпапки на місце ``index`` серед усього вмісту папки."""
        old = [i["id"] for i in self.folder_items(cat_id)]
        if item_id not in old:
            return False
        new = [i for i in old if i != item_id]
        new.insert(max(0, min(len(new), index)), item_id)
        if new == old:
            return False
        rank = {i: n for n, i in enumerate(new)}
        self.category(cat_id)["snippets"].sort(key=lambda s: rank[s["id"]])
        for k in self.children(cat_id):
            k["pos"] = rank[k["id"]]
        self.save()
        return True

    def count(self, cat_id: str) -> int:
        cat = self.category(cat_id)
        return len(cat["snippets"]) if cat else 0

    # -- варіанти продовження: вигляд вибору, аппенди ⇄ конструктор ----------------------------------------
    def set_snippet_view(self, snippet_id: str, view: str | None) -> bool:
        """Вигляд вікна вибору варіантів запису: "tiles" (плитки) / "list" (список, як аппенди); None — типовий."""
        found = self.find_snippet(snippet_id)
        if not found:
            return False
        if view in VARIANT_VIEWS:
            found[1]["view"] = view
        else:
            found[1].pop("view", None)
        self.save()
        return True

    def convert_snippet_variants(self, snippet_id: str, to: str) -> bool:
        """Аппенди → конструктор (to="ctor") або конструктор → аппенди (to="v2") без втрат; наявні варіанти цільової
        системи лишаються (нові — після них). Вигляд вибору не змінюється (плитки лишаються плитками, список —
        списком), спільні варіанти лишаються спільними."""
        found = self.find_snippet(snippet_id)
        if not found:
            return False
        snip = found[1]
        view = default_view(snip)
        if to == "ctor" and snip.get("v2"):
            snip["ctor"] = ctor_merge(snip.get("ctor"), v2_to_ctor(snip["text"], snip["v2"]))
            snip.pop("v2", None)
        elif to == "v2" and snip.get("ctor"):
            old = (clean_v2(snip.get("v2")) or {}).get("options", [])
            new = (ctor_to_v2(snip["text"], snip["ctor"]) or {}).get("options", [])
            snip["v2"] = clean_v2({"options": old + new})
            snip.pop("ctor", None)
        else:
            return False
        if not snip.get("v2"):
            snip.pop("v2", None)
        if not snip.get("ctor"):
            snip.pop("ctor", None)
        snip["view"] = view
        self.save()
        return True

    # -- спільні (крос-копіпастні) варіанти ---------------------------------------------------------------
    #  Бібліотека пресета: shared_variants = [{"id", "node"}], node — вузол у вигляді аппенду (ШМАТКИ, від стовбура
    #  не залежить) разом із піддеревом. У записах — звичайні копії з позначкою "shared": id (у конструкторі —
    #  перераховані на стовбур запису), тож вибір працює як завжди. Зміна копії в одному записі (текст, підпис,
    #  колір, нові/прибрані продовження) переноситься в бібліотеку й у копії всіх інших записів.
    def shared(self, sid: str | None) -> dict | None:
        return next((e for e in self.shared_variants if e["id"] == sid), None)

    def _iter_snippets(self):
        for c in self.categories + [self.phrases_cat]:
            yield from c["snippets"]

    @staticmethod
    def _walk_shared(snip: dict) -> list[tuple]:
        """Спільні вузли запису: (система, список-рівень, індекс, стовбур, глибина). Усередину спільного не йдемо."""
        out: list[tuple] = []

        def walk_v2(items, depth):
            for i, n in enumerate(items):
                if n.get("shared"):
                    out.append(("v2", items, i, "", depth))
                elif n.get("children"):
                    walk_v2(n["children"], depth + 1)

        def walk_ctor(items, stem, depth):
            for i, n in enumerate(items):
                if n.get("shared"):
                    out.append(("ctor", items, i, stem, depth))
                elif n.get("children"):
                    walk_ctor(n["children"], "" if n.get("folder") else stem if n.get("pass") else n["text"], depth + 1)
        if snip.get("v2"):
            walk_v2(snip["v2"]["options"], 0)
        if snip.get("ctor"):
            walk_ctor(snip["ctor"]["options"], (snip.get("text") or "").strip(), 0)
        return out

    @staticmethod
    def _piece(node: dict | None) -> dict | None:
        """Нормалізований вузол-аппенд для бібліотеки (без вкладених позначок «спільний»)."""
        if not node:
            return None
        got = clean_v2({"options": [strip_shared(node, False)]})
        return got["options"][0] if got else None

    @staticmethod
    def _materialize(piece: dict, sid: str, fmt: str, stem: str, depth: int, keep_id: str | None = None) -> dict:
        import copy
        node = copy.deepcopy(piece) if fmt == "v2" else variant_node_to_ctor(piece, stem, depth)
        node["shared"] = sid
        if keep_id:
            node["id"] = keep_id
        return node

    @staticmethod
    def _reclean(snip: dict) -> None:
        for key, fn in (("v2", clean_v2), ("ctor", clean_ctor)):
            if key in snip:
                new = fn(snip[key])
                if new:
                    snip[key] = new
                else:
                    snip.pop(key)

    def _sync_shared(self, snip: dict) -> list[str]:
        """Після зміни запису: нові спільні — у бібліотеку; змінені — у бібліотеку й у всі інші записи. Копія в
        конструкторі, що вже не починається зі стовбура (змінили текст запису), оновлюється з бібліотеки."""
        changed: list[str] = []
        stale = False
        for fmt, items, i, stem, depth in self._walk_shared(snip):
            n = items[i]
            sid = n["shared"]
            piece = self._piece(n if fmt == "v2" else ctor_node_to_variant(n, stem, depth))
            if piece is None:
                continue
            lib = self.shared(sid)
            if lib is None:
                self.shared_variants.append({"id": sid, "node": piece})
                continue
            if strip_ids(piece) == strip_ids(lib["node"]):
                continue
            if fmt == "ctor" and piece.get("full") and not lib["node"].get("full"):
                items[i] = self._materialize(lib["node"], sid, fmt, stem, depth, n.get("id"))
                stale = True
                continue
            lib["node"] = piece
            if sid not in changed:
                changed.append(sid)
        if stale:
            self._reclean(snip)
        for sid in changed:
            self._propagate(sid, skip=snip)
        return changed

    def _propagate(self, sid: str, skip: dict | None = None) -> None:
        lib = self.shared(sid)
        if not lib:
            return
        for s in self._iter_snippets():
            if s is skip:
                continue
            hit = False
            for fmt, items, i, stem, depth in self._walk_shared(s):
                if items[i].get("shared") == sid:
                    items[i] = self._materialize(lib["node"], sid, fmt, stem, depth, items[i].get("id"))
                    hit = True
            if hit:
                self._reclean(s)

    def shared_usage(self, sid: str) -> list[str]:
        """id записів, у яких є цей спільний варіант."""
        return [s["id"] for s in self._iter_snippets()
                if any(items[i].get("shared") == sid for _f, items, i, _s, _d in self._walk_shared(s))]

    def add_shared(self, node: dict) -> str | None:
        """Новий спільний варіант у бібліотеці (вузол — у вигляді аппенду). Повертає id."""
        piece = self._piece(node)
        if not piece:
            return None
        sid = uuid.uuid4().hex
        self.shared_variants.append({"id": sid, "node": piece})
        self.save()
        return sid

    def _drop_shared(self, snip: dict, sid: str) -> bool:
        lists = {id(items): items for _f, items, i, _s, _d in self._walk_shared(snip) if items[i].get("shared") == sid}
        for items in lists.values():
            items[:] = [n for n in items if n.get("shared") != sid]
        if lists:
            self._reclean(snip)
        return bool(lists)

    def link_shared(self, sid: str, snippet_ids, kind: str = "ctor") -> bool:
        """Спільний варіант буде саме в цих записах: де його немає — додається в кінець першого рівня (у аппенди,
        якщо запис — аппенди, інакше в конструктор; запис без варіантів отримує систему ``kind``), з решти —
        прибирається. Бібліотека не змінюється."""
        lib = self.shared(sid)
        if not lib:
            return False
        want = set(snippet_ids)
        for s in self._iter_snippets():
            has = any(items[i].get("shared") == sid for _f, items, i, _st, _d in self._walk_shared(s))
            if s["id"] in want and not has:
                fmt = "v2" if s.get("v2") and not s.get("ctor") else "ctor" if s.get("ctor") else \
                    ("v2" if kind == "v2" else "ctor")
                node = self._materialize(lib["node"], sid, fmt, (s.get("text") or "").strip(), 0)
                s.setdefault(fmt, {"options": []})["options"].append(node)
                self._reclean(s)
            elif s["id"] not in want and has:
                self._drop_shared(s, sid)
        self.save()
        return True

    def unlink_shared(self, snippet_id: str, sid: str) -> bool:
        found = self.find_snippet(snippet_id)
        if found and self._drop_shared(found[1], sid):
            self.save()
            return True
        return False

    def delete_shared(self, sid: str) -> bool:
        """Прибирає спільний варіант з усіх записів і з бібліотеки."""
        lib = self.shared(sid)
        if not lib:
            return False
        for s in self._iter_snippets():
            self._drop_shared(s, sid)
        self.shared_variants.remove(lib)
        self.save()
        return True

    # -- порядок (перестановка місцями) -----------------------------------------
    @staticmethod
    def _move_to(lst: list, item, index: int) -> bool:
        if item not in lst:
            return False
        index = max(0, min(len(lst) - 1, index))
        if lst.index(item) == index:
            return False
        lst.remove(item)
        lst.insert(index, item)
        return True

    def move_category_to(self, cat_id: str, index: int) -> bool:
        cat = self.category(cat_id)
        if cat and self._move_to(self.categories, cat, index):
            self.save()
            return True
        return False

    def move_snippet_to(self, snippet_id: str, index: int) -> bool:
        """Переставляє запис на позицію ``index`` у межах його категорії."""
        found = self.find_snippet(snippet_id)
        if found and self._move_to(found[0]["snippets"], found[1], index):
            self.save()
            return True
        return False

    def move_format_to(self, format_id: str, index: int) -> bool:
        fmt = self.format(format_id)
        if fmt and self._move_to(self.formats, fmt, index):
            self.save()
            return True
        return False

    def move_format(self, format_id: str, delta: int) -> bool:
        fmt = self.format(format_id)
        return bool(fmt) and self.move_format_to(format_id, self.formats.index(fmt) + delta)

    def formats_for(self, cat_id: str | None) -> list[dict]:
        """Формати, які треба показувати у відкритій папці (cat_id=None — історія буфера):
        ті, що без обмеження "folders", і ті, чия папка має таку назву."""
        cat = self.category(cat_id)
        name = cat["name"].casefold() if cat else None
        return [f for f in self.formats
                if not f.get("folders") or (name and name in {str(x).casefold() for x in f["folders"]})]

    # -- кольори --------------------------------------------------------------
    def set_category_color(self, cat_id: str, color: str) -> bool:
        """Колір папки одразу діє на всі її записи, які не мають власного кольору."""
        cat = self.category(cat_id)
        if not cat or not _color_ok(color):
            return False
        cat["color"] = color.lower()
        self.save()
        return True

    def set_snippet_color(self, snippet_id: str, color: str | None) -> bool:
        """Власний колір запису (зберігається у файлі й не змінюється з кольором папки). None — скинути."""
        found = self.find_snippet(snippet_id)
        if not found or (color is not None and not _color_ok(color)):
            return False
        if color is None:
            found[1].pop("color", None)
        else:
            found[1]["color"] = color.lower()
        self.save()
        return True

    def set_snippet_border(self, snippet_id: str, color: str | None) -> bool:
        """Власний колір рамки запису. None — як у папки (або від кольору запису)."""
        found = self.find_snippet(snippet_id)
        if not found or (color is not None and not _color_ok(color)):
            return False
        if color is None:
            found[1].pop("border", None)
        else:
            found[1]["border"] = color.lower()
        self.save()
        return True

    def set_category_border(self, cat_id: str, color: str | None) -> bool:
        """Колір рамки папки (і її записів без власної рамки). None — від кольору папки."""
        cat = self.category(cat_id)
        if not cat or (color is not None and not _color_ok(color)):
            return False
        if color is None:
            cat.pop("border", None)
        else:
            cat["border"] = color.lower()
        self.save()
        return True

    def format(self, format_id: str | None) -> dict | None:
        return next((f for f in self.formats if f["id"] == format_id), None)

    def set_format_color(self, format_id: str, color: str) -> bool:
        fmt = self.format(format_id)
        if not fmt or not _color_ok(color):
            return False
        fmt["color"] = color.lower()
        self.save()
        return True

    # -- назва пресета --------------------------------------------------------
    def rename(self, new_name: str, rename_file: bool = True) -> str:
        """Змінює назву пресета (і за потреби — ім'я файлу). Повертає нову назву.
        Кидає PresetError, якщо назва порожня, зайнята або файл не вдалося перейменувати."""
        name = " ".join(new_name.split())[:MAX_PRESET_NAME]
        safe = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "", name).strip(" .")
        if not name or not safe:
            raise PresetError("Назва не може бути порожньою або складатись лише зі службових символів.")
        old_path, old_name = self.path, self.name
        new_path = os.path.join(os.path.dirname(old_path), safe + PRESET_SUFFIX)
        same_file = os.path.normcase(os.path.abspath(new_path)) == os.path.normcase(os.path.abspath(old_path))
        if rename_file and not same_file and os.path.exists(new_path):
            raise PresetError(f"Файл «{os.path.basename(new_path)}» уже існує в цій теці.")
        self.name = name
        self.save()
        if rename_file and not same_file:
            try:
                os.replace(old_path, new_path)
            except OSError as e:
                self.name = old_name
                self.save()
                raise PresetError(f"Не вдалося перейменувати файл ({e.__class__.__name__}).") from None
            self.path = new_path
            self._mtime = self._disk_mtime()
        return name

    # -- імпорт ---------------------------------------------------------------
    def import_from(self, path: str) -> tuple[int, int]:
        """Додає вміст іншого пресета до поточного (категорії зливаються за назвою).
        Повертає (нових категорій, нових записів)."""
        other = Preset.open(path)
        new_cats = new_snips = 0
        for oc in other.categories:
            mine = next((c for c in self.categories if c["name"].casefold() == oc["name"].casefold()), None)
            if not mine:
                mine = {"id": uuid.uuid4().hex, "name": oc["name"], "color": oc["color"], "snippets": []}
                self.categories.append(mine)
                new_cats += 1
            have = {s["text"] for s in mine["snippets"]}
            for s in oc["snippets"]:
                if s["text"] not in have:
                    mine["snippets"].append(dict(s, id=uuid.uuid4().hex))
                    have.add(s["text"])
                    new_snips += 1
        for e in other.shared_variants:                  # спільні варіанти імпортованих записів
            if not self.shared(e["id"]):
                self.shared_variants.append(e)
        if new_cats or new_snips:
            self.save()
        return new_cats, new_snips


def clean_shared(raw) -> list[dict]:
    """Бібліотека спільних варіантів з файлу: [{id, node}] (node — вузол-аппенд); зіпсоване відкидається."""
    out, seen = [], set()
    for e in raw if isinstance(raw, list) else []:
        if not isinstance(e, dict) or not isinstance(e.get("id"), str) or not e["id"].strip() or e["id"] in seen:
            continue
        got = clean_v2({"options": [strip_shared(e["node"], False)]}) if isinstance(e.get("node"), dict) else None
        if got:
            seen.add(e["id"])
            out.append({"id": e["id"], "node": got["options"][0]})
    return out


def _color_ok(color) -> bool:
    return isinstance(color, str) and bool(COLOR_RE.match(color))


def _stem(path: str) -> str:
    base = os.path.basename(path)
    return base[: -len(PRESET_SUFFIX)] if base.endswith(PRESET_SUFFIX) else os.path.splitext(base)[0]


# --------------------------------------------------------------------------- #
#  Історія буфера
# --------------------------------------------------------------------------- #

class History:
    """Автоматично захоплені копіювання; найновіші — на початку. Не входить у пресет."""

    def __init__(self, path: str, max_items: int = MAX_HISTORY):
        self.path, self.max_items = path, max_items
        self._writer: threading.Thread | None = None  # фоновий запис (flush_soon)
        self.items: list[dict] = []
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.items = [{"id": str(i.get("id") or uuid.uuid4().hex), "text": i["text"],
                           "ts": float(i.get("ts", time.time()))}
                          for i in data["items"] if isinstance(i, dict) and isinstance(i.get("text"), str)]
        except FileNotFoundError:
            pass
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            try:
                os.replace(path, path + ".bak")
            except OSError:
                pass
        del self.items[self.max_items:]          # стара довша історія обрізається до ліміту

    # lazy=True (його вмикає програма): save() лише позначає зміну, а запис на диск робить flush()
    # з фонового таймера — копіювання/кліки не чекають на файловий ввід-вивід.
    lazy = False
    _dirty = False

    def save(self) -> None:
        if self.lazy:
            self._dirty = True
            return
        _write_json(self.path, {"version": 1, "items": self.items})

    def flush_soon(self) -> None:
        """Те саме у фоновому потоці: повільний диск чи антивірус не затримують вікно й гарячу клавішу."""
        if not self._dirty or (self._writer is not None and self._writer.is_alive()):
            return
        payload = {"version": 1, "items": [dict(i) for i in self.items]}
        self._dirty = False

        def write() -> None:
            try:
                _write_json(self.path, payload)
            except OSError:
                self._dirty = True                    # файл зайнятий — запишеться наступного разу

        self._writer = threading.Thread(target=write, daemon=True)
        self._writer.start()

    def flush(self) -> None:
        """Записує історію на диск, якщо є незбережені зміни (і чекає на фоновий запис)."""
        if self._writer is not None:
            self._writer.join()
            self._writer = None
        if self._dirty:
            _write_json(self.path, {"version": 1, "items": self.items})
            self._dirty = False                       # лише після вдалого запису

    def find(self, item_id: str | None) -> dict | None:
        return next((i for i in self.items if i["id"] == item_id), None)

    def add(self, text: str) -> dict | None:
        if not _clean_text(text):
            return None
        item = next((i for i in self.items if i["text"] == text), None)
        if item:
            self.items.remove(item)
            item["ts"] = time.time()
        else:
            item = {"id": uuid.uuid4().hex, "text": text, "ts": time.time()}
        self.items.insert(0, item)
        del self.items[self.max_items:]
        self.save()
        return item

    def bump(self, item_id: str) -> None:
        item = self.find(item_id)
        if item:
            self.items.remove(item)
            item["ts"] = time.time()
            self.items.insert(0, item)
            self.save()

    def remove(self, item_id: str) -> None:
        self.items = [i for i in self.items if i["id"] != item_id]
        self.save()

    def clear(self) -> None:
        self.items = []
        self.save()

    def view(self, query: str = "") -> list[dict]:
        q = query.strip().lower()
        return [i for i in self.items if not q or q in i["text"].lower()]


# --------------------------------------------------------------------------- #
#  Налаштування
# --------------------------------------------------------------------------- #

DEFAULT_SETTINGS = {
    "hotkey": "ctrl+x",     # ctrl+x | ctrl+shift+x | ctrl+alt+v | off
    "autohide": True,       # ховати вікно після копіювання, якщо його відкрито гарячою клавішею
    "topmost": False,
    "paused": False,
    "theme": "system",      # system | light | dark
    "fullscreen": True,     # відкривати вікно розгорнутим на весь екран (гаряча клавіша / трей)
    "preset_path": "",      # поточний файл-пресет ("" — типовий)
    "recent_presets": [],   # останні відкриті пресети
    "width": 1180,
    "height": 660,
    "cat_view": "list",     # вигляд папок: list | tiles
    "rec_view": "list",     # вигляд копіпастів: list | tiles
    "left_w": 0,            # ширина лівої колонки, яку виставив користувач (0 — автоматично)
    "phrases_collapsed": False,  # швидкі фрази згорнуто
    "clear_on_exit": True,  # очищати історію буфера при закритті (виході) програми; згортання історію не чіпає
    "pick_font": 16.5,      # розмір назв папок на сторінці вибору папки (режим «спочатку папка»)
    "folder_first": True,   # режим «спочатку папка»: при відкритті — лише вибір папки, записи після вибору (Esc — назад)
    "colors_saved": [],     # власні збережені кольори (вікно вибору кольору)
    "colors_recent": [],    # історія кольорів: останні обрані, найновіший першим
    "sat_cards": 40,        # насиченість кольорів записів (і фраз), 0…100 %
    "sat_folders": 40,      # насиченість кольорів папок, 0…100 %
    "border_w": 2,          # товщина рамок записів і папок, 1…6 px
    "border_glow": 100,     # яскравість рамок: 0 — блідий відтінок, 100 — соковитий колір
    "split_numbers": True,  # «1245, 235636 135» в одному записі буфера — три окремі користувачі (і для заглушок «___»)
    "fill_plan": {"mode": "auto"},   # підстановка замість ______ за замовчуванням: auto (галочки) / черга / одне для всіх
    "hide_right_home": False,   # головний екран (вибір папки): форматування й фрази згорнуті вправо
    "hide_right_history": False,  # те саме для «Історії буфера»
    "auto_close_format": True,  # клік поза форматуванням закриває його (і повертає швидкі фрази)
    "sat_phrases": -1,      # насиченість фраз, форматів і плиток конструктора, 0…100 % (-1 — як у записів)
    "sat_formats": -1,
    "sat_ctor": -1,
    "right_click_copy": True,   # правий клік по запису — скопіювати й згорнути (як Alt+Space); меню — «⋯» / Shift+ПКМ
    "clip_box_on": True,        # головний екран: віконце «Буфер обміну» (3 останні значення)
    "phrases_tile": True,       # посилання на папку «Швидкі фрази» серед папок головного екрана
    "phrases_tile_at": -1,      # його місце серед плиток (-1 — останнє)
    "clip_box_tint": "",        # колір «Буфера обміну» й вікна поверх ("" — білий фон)
    "clip_box_sat": -1,         # насиченість віконця, 0…100 % (-1 — як у папок)
    "autostart": False,         # запускати разом з Windows (у фоні)
    "hotkeys": [],              # додаткові способи виклику (до 2, окрім «hotkey»): «ctrl+alt+c», «mouse4», «ctrl+mouse5»…
    "overlay_on": False,        # окреме вікно «Останні копіпасти» поверх усіх вікон (поки програма схована)
    "overlay_stay": True,       # не ховати його, коли відкрита сама програма
    "overlay_count": 2,         # скільки останніх значень показувати в ньому (1…3)
    "overlay_geom": "",         # розмір і місце вікна (WxH+X+Y)
    "overlay_order": [],        # порядок елементів (номери 0…2: 0 — найновіше значення)
    "overlay_sizes": [],        # частки висоти / ширини елементів
    "overlay_tint": "",         # колір цього вікна ("" — білий фон) і його насиченість (-1 — загальна)
    "overlay_sat": -1,
    "overlay_frame": "",        # колір рамки ("" — сіра; у кольоровому вікні — за кольором фону)
    "overlay_ink": "",          # колір тексту ("" — чорний / білий за фоном)
    "overlay_bold": True,       # жирний текст
    "overlay_font": 14,         # розмір тексту, px
    "overlay_horizontal": False,  # елементи в ряд (інакше — стовпчиком)
}
MAX_SAVED_COLORS = 24
MAX_RECENT_COLORS = 12


class Settings:
    def __init__(self, path: str):
        self.path = path
        self.data = {k: (list(v) if isinstance(v, list) else v) for k, v in DEFAULT_SETTINGS.items()}
        try:
            with open(path, encoding="utf-8") as f:
                loaded = json.load(f)
            for key, default in DEFAULT_SETTINGS.items():
                if key in loaded and type(loaded[key]) is type(default):
                    self.data[key] = loaded[key]
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError, TypeError):
            try:                                      # зіпсований файл — копію поруч, а не мовчки втратити налаштування
                shutil.copy2(path, path + ".bak")
            except OSError:
                pass

    def __getitem__(self, key: str):
        return self.data[key]

    def __setitem__(self, key: str, value) -> None:
        if key in self.data and self.data[key] == value:      # без зайвого запису на диск
            return
        self.data[key] = value
        self.save()

    def colors(self, key: str) -> list[str]:
        """Збережені (colors_saved) або останні (colors_recent) кольори — лише коректні #rrggbb, без повторів."""
        return list(dict.fromkeys(c.lower() for c in self.data.get(key, []) if _color_ok(c)))

    def save_color(self, color: str) -> None:
        saved = self.colors("colors_saved")
        if _color_ok(color) and color.lower() not in saved:
            self["colors_saved"] = (saved + [color.lower()])[-MAX_SAVED_COLORS:]

    def forget_color(self, color: str) -> None:
        self["colors_saved"] = [c for c in self.colors("colors_saved") if c != (color or "").lower()]

    def note_color(self, color: str) -> None:
        """Обраний колір — на початок історії кольорів."""
        if _color_ok(color):
            c = color.lower()
            self["colors_recent"] = ([c] + [x for x in self.colors("colors_recent") if x != c])[:MAX_RECENT_COLORS]

    def remember_preset(self, path: str) -> None:
        recent = [p for p in self.data["recent_presets"] if p != path]
        self.data["recent_presets"] = ([path] + recent)[:8]
        self.data["preset_path"] = path
        self.save()

    def replace_preset_path(self, old: str, new: str) -> None:
        """Після перейменування файлу пресета: оновлює поточний шлях і список останніх."""
        recent = [new if p == old else p for p in self.data["recent_presets"]]
        self.data["recent_presets"] = list(dict.fromkeys(recent))[:8]
        self.data["preset_path"] = new if self.data["preset_path"] == old else self.data["preset_path"]
        self.save()

    def save(self) -> None:
        try:
            _write_json(self.path, self.data)
        except OSError:
            pass


# --------------------------------------------------------------------------- #
#  Старт: вибір пресета і міграція зі старої версії
# --------------------------------------------------------------------------- #

def migrate_legacy(legacy_file: str, preset: Preset, history: History) -> bool:
    """Старий формат (v2: один файл, записи мали поле category) → пресет + історія.
    Записи з категоріями йдуть у пресет, закріплені без категорії — у категорію «Закріплені»,
    решта — в історію. Старий файл не видаляється, а перейменовується в .migrated."""
    try:
        with open(legacy_file, encoding="utf-8") as f:
            data = json.load(f)
        items = [i for i in data["items"] if isinstance(i, dict) and isinstance(i.get("text"), str)]
        old_cats = [c for c in data.get("categories", []) if isinstance(c, dict) and c.get("name")]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    id_map = {}
    for c in old_cats:
        new = preset.add_category(str(c["name"]))
        if new:
            if c.get("color"):
                new["color"] = str(c["color"])
            id_map[c.get("id")] = new["id"]
    pinned_cat = None
    for i in reversed(items):  # у старому файлі найновіші були першими
        cid = id_map.get(i.get("category"))
        if cid:
            preset.add_snippet(cid, i["text"])
        elif i.get("pinned"):
            if pinned_cat is None:
                pinned_cat = next((c for c in preset.categories if c["name"] == "Закріплені"), None) \
                    or preset.add_category("Закріплені")
            if pinned_cat:
                preset.add_snippet(pinned_cat["id"], i["text"])
        else:
            history.add(i["text"])
    preset.save()
    try:
        os.replace(legacy_file, legacy_file + ".migrated")
    except OSError:
        pass
    return True


def open_startup_preset(settings: Settings, data_dir: str, preset_arg: str | None = None) -> tuple[Preset, str | None]:
    """Обирає й відкриває пресет при старті: аргумент командного рядка → останній з налаштувань → типовий.
    Повертає (пресет, попередження для користувача або None)."""
    default = default_preset_path(data_dir)
    wanted = preset_arg or settings["preset_path"] or default
    warning = None

    def patient(path: str) -> Preset:
        """Файл на мить зайняли антивірус чи хмара (часто — одразу після входу в Windows): чекаємо до ~3 с."""
        for _ in range(12):
            try:
                return Preset.open_or_create(path)
            except PresetBusy:
                time.sleep(0.25)
        return Preset.open_or_create(path)

    remember = True
    try:
        preset = patient(wanted)
    except PresetError as e:
        remember = not isinstance(e, PresetBusy)          # тимчасова біда — наступного разу знову пробуємо його
        warning = f"Пресет «{os.path.basename(wanted)}» не відкрито: {e} Використано типовий пресет."
        wanted = default
        try:
            preset = patient(default)
        except PresetBusy:                                # не читається — НЕ чіпаємо: працюємо з тимчасовим поруч
            remember = False
            preset = Preset.open_or_create(os.path.join(os.path.dirname(default), "temporary.preset.json"))
            wanted = preset.path
        except PresetError:                               # зіпсований — копія з датою, щоб нічого не перезаписати
            shutil.copy2(default, default + ".bak")
            shutil.copy2(default, default + time.strftime(".%Y%m%d-%H%M%S.bak"))
            os.remove(default)
            preset = Preset.open_or_create(default)
    if os.path.normcase(os.path.abspath(wanted)) == os.path.normcase(os.path.abspath(default)) \
            and not preset.categories:
        legacy = os.path.join(data_dir, "history.json")
        if os.path.exists(legacy):
            migrate_legacy(legacy, preset, History(history_path(data_dir)))
    if remember:
        settings.remember_preset(preset.path)
    return preset, warning
