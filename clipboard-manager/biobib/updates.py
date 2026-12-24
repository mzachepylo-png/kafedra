"""Автооновлення наборів джерел з GitHub: нові або змінені файли ``clipboard-manager/biobib/seed/*.json``,
закомічені в репозиторій, самі потрапляють у встановлену BioBib — без нової збірки BioBib.exe.

Як працює: під час запуску програми (у фоні, не затримуючи старт), далі кожні 30 хв і за кнопкою «Оновити
джерела» BioBib питає GitHub, які набори лежать у теці seed/ гілки, з якої зібрано програму (якщо такої гілки вже
немає, наприклад після злиття PR, — у ``main``). Нові й змінені файли (порівнюються за git-sha) завантажуються в
``<дані BioBib>/seed-updates/`` і імпортуються як звичайні вбудовані набори: додаються лише нові джерела, ваші
правки й видалені джерела не чіпаються. Без інтернету все працює як раніше — з уже завантаженими наборами.

Читаються лише JSON-дані (жодного коду) і лише з github.com / raw.githubusercontent.com цього репозиторію.
Змінні середовища: ``BIOBIB_SEED_REPO`` (owner/repo), ``BIOBIB_SEED_BRANCH``, ``BIOBIB_NO_UPDATE=1`` — вимкнути."""

from __future__ import annotations

import json
import os
import re
import threading
import urllib.error
import urllib.parse
import urllib.request
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from . import config

REPO = "mzachepylo-png/kafedra"
SEED_PATH = "clipboard-manager/biobib/seed"
DEFAULT_BRANCH = "main"
INTERVAL = 30 * 60                                     # секунд між автоматичними перевірками
MAX_SIZE = 8 * 1024 * 1024                             # більший файл — не набір джерел
_NAME = re.compile(r"^[\w.-]{1,120}\.json$")
_RAW_HOSTS = {"raw.githubusercontent.com"}
STATUS_KEY = "seed_sync"

_lock = threading.Lock()
_state: dict[str, Any] = {"thread": None, "stop": None, "running": False}

Fetch = Callable[[str], bytes]                         # url → тіло відповіді (тести підставляють свою)


class UpdateError(Exception):
    pass


def build_branch() -> Optional[str]:
    """Гілка, з якої зібрано BioBib.exe (CI записує її в biobib/_build.py); з вихідного коду — None."""
    try:
        from . import _build                           # type: ignore[attr-defined]
        return getattr(_build, "BRANCH", None) or None
    except ImportError:
        return None


def branches() -> list[str]:
    out = []
    for b in (os.environ.get("BIOBIB_SEED_BRANCH"), build_branch(), DEFAULT_BRANCH):
        if b and b not in out:
            out.append(b)
    return out


def enabled() -> bool:
    return os.environ.get("BIOBIB_NO_UPDATE", "") not in ("1", "true", "yes")


def _http_get(url: str, timeout: float = 20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "BioBib-updater",
                                               "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:     # noqa: S310 — лише https-адреси нижче
        data = resp.read(MAX_SIZE + 1)
    if len(data) > MAX_SIZE:
        raise UpdateError("завеликий файл")
    return data


def _listing(fetch: Fetch, repo: str, branch: str) -> Optional[list[dict]]:
    """Вміст теки seed/ у гілці; None — гілки (або теки) немає."""
    url = (f"https://api.github.com/repos/{repo}/contents/{SEED_PATH}?ref="
           + urllib.parse.quote(branch, safe=""))
    try:
        data = json.loads(fetch(url))
    except urllib.error.HTTPError as ex:
        if ex.code == 404:
            return None
        raise UpdateError(f"GitHub відповів {ex.code}") from ex
    if not isinstance(data, list):
        return None
    return [x for x in data if isinstance(x, dict) and x.get("type") == "file"]


def _valid_seed(raw: bytes) -> Optional[dict]:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("sources"), list) or \
            not isinstance(data.get("id", "seed"), str):
        return None
    if not all(isinstance(it, dict) and isinstance(it.get("source"), dict) and it["source"].get("title")
               for it in data["sources"]):
        return None
    return data


def _index_path(d: Path) -> Path:
    return d / "index.state"                           # не *.json — щоб не читався як набір джерел


def _read_index(d: Path) -> dict[str, str]:
    try:
        data = json.loads(_index_path(d).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def download(fetch: Optional[Fetch] = None, repo: Optional[str] = None) -> dict[str, Any]:
    """Завантажує нові/змінені набори з GitHub у seed-updates/. Повертає {"branch", "downloaded", "unchanged",
    "rejected"}; без мережі — UpdateError."""
    from .library import updates_dir

    fetch = fetch or _http_get
    repo = repo or os.environ.get("BIOBIB_SEED_REPO") or REPO
    listing, branch = None, None
    try:
        for b in branches():
            listing = _listing(fetch, repo, b)
            if listing is not None:
                branch = b
                break
    except (urllib.error.URLError, OSError, ValueError) as ex:
        raise UpdateError(f"немає зв'язку з GitHub ({getattr(ex, 'reason', ex)})") from ex
    rep: dict[str, Any] = {"branch": branch, "downloaded": [], "unchanged": [], "rejected": []}
    if listing is None:
        return rep
    d = updates_dir()
    d.mkdir(parents=True, exist_ok=True)
    index = _read_index(d)
    for item in listing:
        name, sha, url = item.get("name", ""), item.get("sha", ""), item.get("download_url") or ""
        if not _NAME.match(name):
            continue
        if index.get(name) == sha and (d / name).is_file():
            rep["unchanged"].append(name)
            continue
        if urllib.parse.urlparse(url).scheme != "https" or urllib.parse.urlparse(url).hostname not in _RAW_HOSTS \
                or int(item.get("size") or 0) > MAX_SIZE:
            rep["rejected"].append(name)
            continue
        try:
            raw = fetch(url)
        except (urllib.error.URLError, OSError, UpdateError):
            rep["rejected"].append(name)
            continue
        if _valid_seed(raw) is None:
            rep["rejected"].append(name)
            continue
        tmp = d / (name + ".part")
        tmp.write_bytes(raw)
        os.replace(tmp, d / name)
        index[name] = sha
        rep["downloaded"].append(name)
    _index_path(d).write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    return rep


def sync(fetch: Optional[Fetch] = None, repo: Optional[str] = None) -> dict[str, Any]:
    """Завантажити оновлення й імпортувати всі набори. Стан (коли, скільки додано, помилка) — у налаштуваннях."""
    from .database import get_connection
    from .library import import_all_seeds

    with _lock:
        _state["running"] = True
        try:
            status: dict[str, Any] = {"at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
                                      "ok": True, "error": "", "branch": None, "downloaded": [], "added": 0,
                                      "added_titles": [], "sets": {}}
            try:
                dl = download(fetch, repo)
                status.update(branch=dl["branch"], downloaded=dl["downloaded"], rejected=dl["rejected"])
            except UpdateError as ex:
                status.update(ok=False, error=str(ex))
            with closing(get_connection()) as conn:
                res = import_all_seeds(conn)
                for sid, r in res.items():
                    if not r.get("skipped"):
                        status["sets"][sid] = len(r.get("added", []))
                        status["added"] += len(r.get("added", []))
                        for src_id in r.get("added", [])[:50]:
                            row = conn.execute("SELECT title FROM sources WHERE id = ?", (src_id,)).fetchone()
                            if row:
                                status["added_titles"].append(row[0])
                conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                             (STATUS_KEY, json.dumps(status, ensure_ascii=False)))
                conn.commit()
            return status
        finally:
            _state["running"] = False


def last_status(conn) -> dict[str, Any]:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (STATUS_KEY,)).fetchone()
    try:
        st = json.loads(row[0]) if row else {}
    except ValueError:
        st = {}
    st = st if isinstance(st, dict) else {}
    st["running"] = _state["running"]
    st["enabled"] = enabled()
    st["branches"] = branches()
    return st


def start_background(interval: float = INTERVAL, delay: float = 2.0) -> bool:
    """Фонова перевірка: перший раз за ``delay`` с після старту, далі кожні ``interval`` с."""
    if not enabled() or (_state["thread"] and _state["thread"].is_alive()):
        return False
    stop = threading.Event()

    def loop() -> None:
        wait = delay
        while not stop.wait(wait):
            try:
                sync()
            except Exception:                          # noqa: BLE001 — оновлення ніколи не валить програму
                pass
            wait = interval

    th = threading.Thread(target=loop, name="biobib-updates", daemon=True)
    _state.update(thread=th, stop=stop)
    th.start()
    return True


def stop_background() -> None:
    if _state["stop"]:
        _state["stop"].set()
