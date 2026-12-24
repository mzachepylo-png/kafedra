"""Системні можливості: глобальна гаряча клавіша (Windows), іконка в треї,
запуск лише однієї копії, DPI. Не імпортує tkinter."""

from __future__ import annotations

import functools
import os
import queue
import socket
import sys
import threading
import time

APP_ID = "ClipboardMemory"
SINGLE_PORT = int(os.environ.get("CLIPBOARD_MEMORY_PORT", "47653"))
# Номер версії для заміни старої копії новою (збільшувати при кожному релізі; v2 і раніше цього не вміють)
APP_VERSION = os.environ.get("CLIPBOARD_MEMORY_VERSION", "42")        # більшати має в КОЖНІЙ збірці для людини

HOTKEY_PRESETS = [
    ("ctrl+x", "Ctrl+X  (перехоплює «Вирізати» в усіх програмах)"),
    ("ctrl+shift+x", "Ctrl+Shift+X"),
    ("ctrl+alt+v", "Ctrl+Alt+V"),
    ("off", "Вимкнено"),
]

_MODS = {"ctrl": 0x2, "alt": 0x1, "shift": 0x4, "win": 0x8}


# Клавіші з іменем: ім'я у налаштуваннях → віртуальний код Windows (F1…F24 — окремо)
VK_NAMES = {"space": 0x20, "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24, "left": 0x25, "up": 0x26,
            "right": 0x27, "down": 0x28, "insert": 0x2D, "delete": 0x2E, "pause": 0x13, "scrolllock": 0x91,
            "tab": 0x09, "enter": 0x0D, "backspace": 0x08, "num0": 0x60, "num1": 0x61, "num2": 0x62, "num3": 0x63,
            "num4": 0x64, "num5": 0x65, "num6": 0x66, "num7": 0x67, "num8": 0x68, "num9": 0x69, "nummul": 0x6A,
            "numplus": 0x6B, "numminus": 0x6D, "numdot": 0x6E, "numdiv": 0x6F, "semicolon": 0xBA, "equal": 0xBB,
            "comma": 0xBC, "minus": 0xBD, "period": 0xBE, "slash": 0xBF, "backquote": 0xC0, "bracketleft": 0xDB,
            "backslash": 0xDC, "bracketright": 0xDD, "quote": 0xDE}
VK_NAMES.update({f"f{n}": 0x6F + n for n in range(1, 25)})
# ці клавіші нічого не друкують — їх можна призначити й без Ctrl / Alt / Win
_ALONE_OK = {f"f{n}" for n in range(1, 25)} | {"pause", "scrolllock", "insert"}
MOUSE_BUTTONS = {"mouse3": 3, "mouse4": 4, "mouse5": 5}      # середня (коліщатко), бічні «Назад» і «Вперед»
MAX_HOTKEYS = 3                                             # скільки способів виклику діють одночасно


def _split_spec(spec: str) -> tuple[int, str] | None:
    parts = [p.strip().lower() for p in (spec or "").split("+") if p.strip()]
    if not parts:
        return None
    mods = 0
    for m in parts[:-1]:
        if m not in _MODS:
            return None
        mods |= _MODS[m]
    return mods, parts[-1]


def parse_hotkey(spec: str) -> tuple[int, int] | None:
    """'ctrl+shift+x' -> (модифікатори, віртуальний код клавіші). Для 'off', кнопок миші чи сміття — None.
    Друковані клавіші — лише з Ctrl / Alt / Win (інакше програма забрала б у всіх звичайний набір тексту)."""
    got = _split_spec(spec)
    if got is None:
        return None
    mods, key = got
    if len(key) == 1 and key.isalnum() and key.isascii():
        vk = ord(key.upper())          # VK_A..VK_Z і VK_0..VK_9 збігаються з ASCII
    else:
        vk = VK_NAMES.get(key)
    if vk is None or not (mods & ~_MODS["shift"] or key in _ALONE_OK):
        return None
    return mods, vk


def parse_mouse(spec: str) -> tuple[int, int] | None:
    """'mouse4', 'ctrl+mouse5' -> (модифікатори, номер кнопки 3…5); інакше None. Середня кнопка (коліщатко) — лише з
    модифікатором: без нього вона потрібна для вкладок і прокрутки в усіх програмах."""
    got = _split_spec(spec)
    if got is None or got[1] not in MOUSE_BUTTONS or (got[1] == "mouse3" and not got[0]):
        return None
    return got[0], MOUSE_BUTTONS[got[1]]


def valid_trigger(spec: str) -> bool:
    return bool(parse_hotkey(spec) or parse_mouse(spec))


def make_spec(mods: int, vk: int | None = None, mouse: int | None = None) -> str:
    """Записане натискання → текст для налаштувань ('' — таке призначити не можна)."""
    if mouse is not None:
        key = next((k for k, n in MOUSE_BUTTONS.items() if n == mouse), "")
    elif vk is not None and (0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A):
        key = chr(vk).lower()
    else:
        key = next((k for k, v in VK_NAMES.items() if v == vk), "")
    spec = "+".join([m for m in ("ctrl", "alt", "shift", "win") if mods & _MODS[m]] + [key]) if key else ""
    return spec if valid_trigger(spec) else ""


def hotkey_label(spec: str) -> str:
    if parse_mouse(spec):
        names = {"mouse3": "Mouse3 (коліщатко)", "mouse4": "Mouse4 (бічна «Назад»)", "mouse5": "Mouse5 (бічна «Вперед»)"}
        *mods, key = [p.strip().lower() for p in spec.split("+")]
        return "+".join([m.capitalize() for m in mods] + [names[key]])
    return "+".join(p.capitalize() for p in spec.split("+")) if parse_hotkey(spec) else ""


def enable_dpi_awareness() -> None:
    """Щоб текст у вікні на Windows не був розмитий на екранах з масштабом."""
    if os.name != "nt":
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def mouse_match(wparam: int, mouse_data: int) -> tuple[int, bool] | None:
    """Повідомлення хука миші → (кнопка 3…5, натиснута?) або None (рух, ліва / права кнопка, прокрутка)."""
    if wparam in (0x020B, 0x020C):                       # WM_XBUTTONDOWN / WM_XBUTTONUP
        n = (mouse_data >> 16) & 0xFFFF
        return (3 + n, wparam == 0x020B) if n in (1, 2) else None
    if wparam in (0x0207, 0x0208):                       # WM_MBUTTONDOWN / WM_MBUTTONUP
        return 3, wparam == 0x0207
    return None


class MouseHook:
    """Глобальна кнопка миші (Mouse4 / Mouse5 / Ctrl+коліщатко…) через низькорівневий хук. Призначене натискання
    «поглинається»: інші програми його не бачать (браузер не йде «Назад»). wanted = None — режим запису: будь-яка
    з цих кнопок іде в on_press(модифікатори, кнопка)."""

    def __init__(self, on_press, wanted: tuple[int, int] | None = None):
        self.on_press, self.wanted = on_press, wanted
        self._thread: threading.Thread | None = None
        self._tid = 0

    def start(self) -> bool:
        if os.name != "nt" or self._thread is not None:
            return False
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)      # власна копія: argtypes не зачіпають решту коду
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class MSLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_void_p)]

        lresult = ctypes.c_ssize_t
        proc_type = ctypes.WINFUNCTYPE(lresult, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.restype = wintypes.HANDLE
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, proc_type, wintypes.HINSTANCE, wintypes.DWORD]
        user32.CallNextHookEx.restype = lresult
        user32.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HANDLE]
        user32.GetAsyncKeyState.restype = ctypes.c_short
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        ready, state = threading.Event(), {"ok": False}
        swallowed: set[int] = set()

        def mods_now() -> int:
            down = lambda vk: bool(user32.GetAsyncKeyState(vk) & 0x8000)      # noqa: E731
            return ((_MODS["ctrl"] if down(0x11) else 0) | (_MODS["alt"] if down(0x12) else 0)
                    | (_MODS["shift"] if down(0x10) else 0) | (_MODS["win"] if down(0x5B) or down(0x5C) else 0))

        def proc(code, wparam, lparam):
            # викликається і на кожен рух миші — рух відсікаємо першим рядком
            if code == 0 and 0x0207 <= wparam <= 0x020C and wparam != 0x020A:
                try:
                    data = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents.mouseData
                    hit = mouse_match(wparam, data)
                    if hit is not None:
                        btn, pressed = hit
                        if pressed:
                            mods = mods_now()
                            if self.wanted is None or (mods, btn) == self.wanted:
                                swallowed.add(btn)
                                self.on_press(mods, btn)
                                return 1
                        elif btn in swallowed:            # відпускання — теж наше
                            swallowed.discard(btn)
                            return 1
                except Exception:
                    pass
            return user32.CallNextHookEx(None, code, wparam, lparam)

        def worker() -> None:
            msg = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
            self._tid = kernel32.GetCurrentThreadId()
            cb = proc_type(proc)
            hook = user32.SetWindowsHookExW(14, cb, kernel32.GetModuleHandleW(None), 0)      # WH_MOUSE_LL
            state["ok"] = bool(hook)
            ready.set()
            if not hook:
                return
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                pass
            user32.UnhookWindowsHookEx(hook)

        self._thread = threading.Thread(target=worker, name="mouse-hook", daemon=True)
        self._thread.start()
        ready.wait(2)
        return state["ok"]

    def stop(self) -> None:
        if self._thread and self._tid and os.name == "nt":
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)   # WM_QUIT
            self._thread.join(1)
        self._thread, self._tid = None, 0


def _aside(fn):
    """Виклик, який надсилає повідомлення вікну Tk, — з окремого потоку. З головного потоку Windows викликала б
    обробник Tk просто посеред виклику ctypes, а це здатне «впустити» Python; так повідомлення спокійно чекають у
    черзі головного потоку. Результату не чекаємо (інакше потоки чекали б один на одного)."""
    @functools.wraps(fn)
    def run(hwnd: int) -> bool:
        if os.name != "nt" or not hwnd:
            return False
        threading.Thread(target=fn, args=(hwnd,), daemon=True).start()
        return True
    return run


@_aside
def ensure_foreground(hwnd: int) -> bool:
    """Показане вікно — справді на передній план. Після кнопки миші (на відміну від RegisterHotKey) Windows може
    лише блимнути кнопкою в панелі завдань; тоді на мить приєднуємось до потоку активного вікна."""
    if os.name != "nt" or not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        top = user32.GetAncestor(hwnd, 2) or hwnd            # GA_ROOT: обгортка вікна Tk
        fg = user32.GetForegroundWindow()
        pid = wintypes.DWORD(0)
        fg_tid = user32.GetWindowThreadProcessId(fg, ctypes.byref(pid)) if fg else 0
        if pid.value == os.getpid():
            return True
        me = kernel32.GetCurrentThreadId()
        joined = bool(fg_tid) and bool(user32.AttachThreadInput(me, fg_tid, True))
        try:
            return bool(user32.SetForegroundWindow(top))
        finally:
            if joined:
                user32.AttachThreadInput(me, fg_tid, False)
    except Exception:
        return False


@_aside
def make_no_activate(hwnd: int) -> bool:
    """Вікно, яке ніколи не забирає фокус (кліки по ньому не переривають набір тексту в іншій програмі) і якого
    немає в Alt+Tab та панелі завдань."""
    if os.name != "nt" or not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        get = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
        put = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
        get.restype = put.restype = ctypes.c_ssize_t
        get.argtypes = [wintypes.HWND, ctypes.c_int]
        put.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
        put(hwnd, -20, get(hwnd, -20) | 0x08000000 | 0x00000080)      # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
        return True
    except Exception:
        return False


def cloak(hwnd: int, on: bool) -> bool:
    """«Плащ» DWM: вікно показане й намальоване, але його не видно й мишею не дістати. False — не вийшло (не Windows)."""
    if os.name != "nt" or not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        u.GetAncestor.restype, u.GetAncestor.argtypes = wintypes.HWND, [wintypes.HWND, wintypes.UINT]
        val = ctypes.c_int(1 if on else 0)
        return ctypes.windll.dwmapi.DwmSetWindowAttribute(wintypes.HWND(u.GetAncestor(hwnd, 2) or hwnd), 13,
                                                          ctypes.byref(val), 4) == 0            # DWMWA_CLOAK
    except Exception:
        return False


def show_quietly(hwnd: int) -> bool:
    """Показує вікно, не активуючи його, під усіма іншими (для вікна під «плащем»)."""
    if os.name != "nt" or not hwnd:
        return False
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        u.GetAncestor.restype, u.GetAncestor.argtypes = wintypes.HWND, [wintypes.HWND, wintypes.UINT]
        # HWND_BOTTOM; NOSIZE | NOMOVE | NOACTIVATE | SHOWWINDOW
        return bool(u.SetWindowPos(wintypes.HWND(u.GetAncestor(hwnd, 2) or hwnd), wintypes.HWND(1), 0, 0, 0, 0, 0x0053))
    except Exception:
        return False


def foreground_is_ours() -> bool:
    """Активне вікно належить цій програмі? (Не Windows — вважаємо, що так.)"""
    if os.name != "nt":
        return True
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        u.GetForegroundWindow.restype = wintypes.HWND
        pid = wintypes.DWORD()
        u.GetWindowThreadProcessId(wintypes.HWND(u.GetForegroundWindow()), ctypes.byref(pid))
        return pid.value == os.getpid()
    except Exception:
        return True


class Curtain:
    """«Завіса»: миттєвий знімок ділянки екрана, покладений поверх вікна, поки під ним усе перебудовується.

    Tk малює сотні окремих вікон-віджетів, і Windows показує їх по одному. Під завісою цього не видно: up() кладе
    знімок нинішнього вигляду (одним кадром, UpdateLayeredWindow), down() прибирає його, коли все вже намальовано, —
    теж одним кадром. Завіса не бере фокус і пропускає кліки."""

    LIMIT_S = 2.0              # довше завіса не висить за жодних обставин

    def __init__(self):
        self.hwnd = 0
        self._api = None
        self._gen = 0
        self._shown = None                                # подія «завіса на екрані» (None — чекати нема чого)

    def _expire(self, gen: int) -> None:
        """Запобіжник (окремий потік): головний потік завис чи чекає — знімок усе одно зникає."""
        if gen == self._gen and self.hwnd:
            try:
                import ctypes
                from ctypes import wintypes
                ctypes.windll.user32.ShowWindowAsync(wintypes.HWND(self.hwnd), 0)
            except Exception:
                pass

    def _load(self):
        if self._api is None:
            import ctypes
            from ctypes import wintypes as wt
            u = ctypes.WinDLL("user32", use_last_error=True)
            g = ctypes.WinDLL("gdi32", use_last_error=True)
            d = ctypes.WinDLL("dwmapi")
            H, I = wt.HANDLE, ctypes.c_int
            for fn, res, args in (
                    (u.CreateWindowExW, H, [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, I, I, I, I, H, H, H, H]),
                    (u.GetDC, H, [H]), (u.GetDCEx, H, [H, H, wt.DWORD]), (u.ReleaseDC, I, [H, H]), (u.ShowWindow, wt.BOOL, [H, I]),
                    (u.SetWindowPos, wt.BOOL, [H, H, I, I, I, I, wt.UINT]),
                    (u.UpdateLayeredWindow, wt.BOOL, [H, H, ctypes.POINTER(wt.POINT), ctypes.POINTER(wt.SIZE), H,
                                                      ctypes.POINTER(wt.POINT), wt.DWORD, ctypes.c_void_p, wt.DWORD]),
                    (g.CreateCompatibleDC, H, [H]), (g.CreateCompatibleBitmap, H, [H, I, I]),
                    (g.SelectObject, H, [H, H]), (g.DeleteObject, wt.BOOL, [H]), (g.DeleteDC, wt.BOOL, [H]),
                    (g.BitBlt, wt.BOOL, [H, I, I, I, I, H, I, I, wt.DWORD])):
                fn.restype, fn.argtypes = res, args
            self._api = (ctypes, wt, u, g, d)
        return self._api

    def up(self, x: int, y: int, width: int, height: int, source: int = 0) -> bool:
        """source — вікно, вміст якого займає цю ділянку: картинку беремо прямо з нього (в рази швидше за екран)."""
        if os.name != "nt" or width < 2 or height < 2:
            return False
        try:
            ctypes, wt, u, g, d = self._load()
            if not self.hwnd:                 # WS_EX_LAYERED | TRANSPARENT | TOOLWINDOW | TOPMOST | NOACTIVATE; WS_POPUP
                self.hwnd = u.CreateWindowExW(0x080800A8, "Static", None, 0x80000000, x, y, width, height,
                                              None, None, None, None) or 0
                if not self.hwnd:
                    return False
            t0 = time.perf_counter()
            screen = u.GetDC(None)
            src = u.GetDCEx(source, None, 0x2) if source else None            # DCX_CACHE: разом з дочірніми вікнами
            mem = g.CreateCompatibleDC(screen)
            bmp = g.CreateCompatibleBitmap(screen, width, height)
            old = g.SelectObject(mem, bmp)
            ok = bool(g.BitBlt(mem, 0, 0, width, height, src or screen, 0 if src else x, 0 if src else y, 0x00CC0020))
            if src:
                u.ReleaseDC(source, src)
            t1 = time.perf_counter()
            pos, size, zero = wt.POINT(x, y), wt.SIZE(width, height), wt.POINT(0, 0)
            ok = ok and bool(u.UpdateLayeredWindow(self.hwnd, screen, ctypes.byref(pos), ctypes.byref(size), mem,
                                                   ctypes.byref(zero), 0, None, 4))                      # ULW_OPAQUE
            g.SelectObject(mem, old)
            g.DeleteObject(bmp)
            g.DeleteDC(mem)
            u.ReleaseDC(None, screen)
            if ok:
                self._gen += 1
                guard = threading.Timer(self.LIMIT_S, self._expire, (self._gen,))
                guard.daemon = True
                guard.start()
                self._guard = guard
                u.SetWindowPos(self.hwnd, wt.HANDLE(-1), 0, 0, 0, 0, 0x0053)     # нагорі, без фокуса, показати
                t2 = time.perf_counter()
                # Windows показує завісу за 1–3 кадри (≈45 мс). Чекаємо в окремому потоці, а тут тим часом іде робота,
                # яка ще нічого не малює; перед першим малюванням програма викличе wait() — див. App.still
                self._shown = threading.Event()
                threading.Thread(target=self._flush, args=(d, self._shown), daemon=True).start()
                self.cost = tuple(round((b - a) * 1000) for a, b in ((t0, t1), (t1, t2)))
            return ok
        except Exception:
            self.down()
            return False

    @staticmethod
    def _flush(dwm, shown) -> None:
        try:
            dwm.DwmFlush()
        finally:
            shown.set()

    def wait(self) -> None:
        """Завіса вже на екрані — лише тепер можна міняти вікно під нею."""
        shown, self._shown = self._shown, None
        if shown is not None:
            t = time.perf_counter()
            shown.wait(0.25)
            self.waited = round((time.perf_counter() - t) * 1000)

    def down(self) -> None:
        self.wait()
        self._gen += 1
        guard, self._guard = getattr(self, "_guard", None), None
        if guard is not None:
            guard.cancel()
        if not self.hwnd:
            return
        try:
            _ctypes, _wt, u, g, _d = self._load()
            g.GdiFlush()                      # намальоване під завісою — вже у вікні: наступний кадр покаже все разом
            u.ShowWindow(self.hwnd, 0)
        except Exception:
            pass


# -- автозапуск разом з Windows (реєстр поточного користувача — прав адміністратора не треба) ----------------
AUTOSTART_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_NAME = "ClipboardMemory"


def autostart_command() -> str:
    """Команда автозапуску: програма стартує одразу у фоні (--minimized), чекає гарячу клавішу / трей."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "clipboard_manager.py")
    return f'"{pyw if os.path.exists(pyw) else exe}" "{script}" --minimized'


def _winreg():
    if os.name != "nt":
        return None
    import winreg
    return winreg


def autostart_get(reg=None) -> str | None:
    """Поточний запис автозапуску (команда) або None."""
    reg = reg or _winreg()
    if reg is None:
        return None
    try:
        with reg.OpenKey(reg.HKEY_CURRENT_USER, AUTOSTART_KEY) as k:
            return reg.QueryValueEx(k, AUTOSTART_NAME)[0]
    except OSError:
        return None


def autostart_set(on: bool, reg=None) -> bool:
    """Вмикає / вимикає автозапуск. True — у реєстрі тепер саме те, що просили."""
    reg = reg or _winreg()
    if reg is None:
        return False
    try:
        with reg.CreateKey(reg.HKEY_CURRENT_USER, AUTOSTART_KEY) as k:
            if on:
                reg.SetValueEx(k, AUTOSTART_NAME, 0, reg.REG_SZ, autostart_command())
            else:
                try:
                    reg.DeleteValue(k, AUTOSTART_NAME)
                except FileNotFoundError:
                    pass
        return (autostart_get(reg) is not None) == bool(on)
    except OSError:
        return False


class HotkeyListener:
    """Один спосіб виклику програми: гаряча клавіша через RegisterHotKey або кнопка миші (MouseHook).
    Події кладе в чергу як "toggle"."""

    def __init__(self, events: "queue.Queue[str]"):
        self.events = events
        self._mouse: MouseHook | None = None
        self._thread: threading.Thread | None = None
        self._tid = 0

    def start(self, spec: str) -> bool:
        """(Пере)реєструє клавішу. False — якщо вимкнено, не Windows або клавішу вже зайнято."""
        self.stop()
        mouse = parse_mouse(spec)
        if mouse:
            hook = MouseHook(lambda _m, _b: self.events.put("toggle"), mouse)
            if hook.start():
                self._mouse = hook
                return True
            return False
        parsed = parse_hotkey(spec)
        if os.name != "nt" or not parsed:
            return False
        import ctypes
        from ctypes import wintypes

        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        mods, vk = parsed
        ready = threading.Event()
        state = {"ok": False, "tid": 0}

        def worker() -> None:
            MOD_NOREPEAT, WM_HOTKEY = 0x4000, 0x0312
            msg = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # створюємо чергу повідомлень потоку
            state["tid"] = kernel32.GetCurrentThreadId()
            state["ok"] = bool(user32.RegisterHotKey(None, 1, mods | MOD_NOREPEAT, vk))
            ready.set()
            if not state["ok"]:
                return
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    self.events.put("toggle")
            user32.UnregisterHotKey(None, 1)

        self._thread = threading.Thread(target=worker, daemon=True)
        self._thread.start()
        ready.wait(2)
        self._tid = state["tid"]
        return state["ok"]

    def stop(self) -> None:
        if self._mouse is not None:
            self._mouse.stop()
            self._mouse = None
        if self._thread and self._tid and os.name == "nt":
            import ctypes
            WM_QUIT = 0x0012
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
            self._thread.join(1)
        self._thread, self._tid = None, 0


class LocalKeys:
    """Клавіші, які Windows забирає раніше за вікно: Alt+Space відкриває системне меню вікна (Згорнути / Закрити…),
    і Tk його навіть не бачить. Поки на передньому плані вікно ЦІЄЇ програми, такі клавіші реєструються через
    RegisterHotKey і приходять у чергу подіями ("alt_space"); щойно активним стає інше вікно — знімаються
    (в інших програмах Alt+Space працює як завжди). Без опитування: зміну активного вікна повідомляє система."""

    KEYS = ((0xC11, 0x0001, 0x20, "alt_space"),)      # (id, MOD_ALT, VK_SPACE, подія)

    def __init__(self, events: "queue.Queue[str]"):
        self.events = events
        self._thread: threading.Thread | None = None
        self._tid = 0
        self.registered = False

    def start(self) -> bool:
        if os.name != "nt" or self._thread is not None:
            return False
        import ctypes
        from ctypes import wintypes

        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        user32.GetForegroundWindow.restype = wintypes.HWND
        user32.SetWinEventHook.restype = wintypes.HANDLE
        user32.SetWinEventHook.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, ctypes.c_void_p,
                                           wintypes.DWORD, wintypes.DWORD, wintypes.DWORD]
        user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
        user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        proc_type = ctypes.WINFUNCTYPE(None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND, wintypes.LONG,
                                       wintypes.LONG, wintypes.DWORD, wintypes.DWORD)
        pid = os.getpid()
        ready = threading.Event()

        def worker() -> None:
            MOD_NOREPEAT, WM_HOTKEY, EVENT_SYSTEM_FOREGROUND = 0x4000, 0x0312, 3
            msg = wintypes.MSG()
            user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # черга повідомлень потоку
            self._tid = kernel32.GetCurrentThreadId()

            def update(hwnd) -> None:
                owner = wintypes.DWORD(0)
                if hwnd:
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
                mine = owner.value == pid
                if mine and not self.registered:
                    self.registered = all([bool(user32.RegisterHotKey(None, kid, mods | MOD_NOREPEAT, vk))
                                           for kid, mods, vk, _ev in self.KEYS])
                elif not mine and self.registered:
                    for kid, *_rest in self.KEYS:
                        user32.UnregisterHotKey(None, kid)
                    self.registered = False

            cb = proc_type(lambda _h, _e, hwnd, _o, _c, _t, _ms: update(hwnd))
            hook = user32.SetWinEventHook(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, None,
                                          ctypes.cast(cb, ctypes.c_void_p), 0, 0, 0)   # WINEVENT_OUTOFCONTEXT
            update(user32.GetForegroundWindow())
            ready.set()
            events = {kid: ev for kid, _m, _v, ev in self.KEYS}
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY and msg.wParam in events:
                    self.events.put(events[msg.wParam])
                else:
                    user32.TranslateMessage(ctypes.byref(msg))
                    user32.DispatchMessageW(ctypes.byref(msg))
            if hook:
                user32.UnhookWinEvent(hook)
            update(None)

        self._thread = threading.Thread(target=worker, name="local-keys", daemon=True)
        self._thread.start()
        ready.wait(2)
        return True

    def stop(self) -> None:
        if self._thread and self._tid and os.name == "nt":
            import ctypes
            ctypes.windll.user32.PostThreadMessageW(self._tid, 0x0012, 0, 0)   # WM_QUIT
            self._thread.join(1)
        self._thread, self._tid = None, 0


def _ask(port: int, request: bytes, timeout: float = 0.7) -> bytes:
    """Надсилає команду вже запущеній копії й повертає відповідь (порожню, якщо не відповіла)."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout) as c:
            c.sendall(request)
            return c.recv(32)
    except OSError:
        return b""


def _bind(port: int):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if os.name == "nt":
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        else:
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(("127.0.0.1", port))
        srv.listen(5)
        return srv
    except OSError:
        srv.close()
        return None


def _serve(srv, version: str, on_show, on_quit) -> None:
    """Приймає команди від наступних запусків: show (як у старих версіях), ver?, quit."""
    while True:
        try:
            conn, _ = srv.accept()
        except OSError:
            return
        try:
            with conn:
                conn.settimeout(0.5)
                cmd = conn.recv(8)
                if cmd == b"show":
                    conn.sendall(b"ok")
                    on_show()
                elif cmd == b"ver?":
                    conn.sendall(b"ok " + version.encode())
                elif cmd == b"quit" and on_quit:
                    conn.sendall(b"ok")
                    srv.close()           # одразу звільняємо порт для нової копії
                    on_quit()
                    return
        except OSError:
            pass


def _is_older(mine: str, theirs: str) -> bool:
    try:
        return int(theirs) < int(mine)
    except ValueError:
        return False


def acquire_single_instance(on_show, on_quit=None, version: str = APP_VERSION, port: int = SINGLE_PORT):
    """Запускає «замок» єдиної копії. Повертає (замок, статус):

    * ``primary``  — ми перша копія (замок — сокет, його тримати до кінця роботи);
    * ``replaced`` — працювала СТАРША версія: вона закрита, ми зайняли її місце;
    * ``existing`` — вже працює така сама (або новіша) версія, їй надіслано «показати вікно»; замка нема;
    * ``outdated`` — працює старша версія без підтримки заміни; її вікно показано, але закрити
      її може лише користувач; замка нема;
    * ``stuck``    — старша версія не закрилась за кілька секунд; замка нема;
    * ``foreign``  — порт зайняла стороння програма; працюємо без замка.
    """
    srv = _bind(port)
    status = "primary"
    if srv is None:
        reply = _ask(port, b"ver?") or _ask(port, b"ver?", 5.0)      # стара копія може бути зайнята — чекаємо довше
        if reply.startswith(b"ok "):
            theirs = reply[3:].decode(errors="replace")
            if not _is_older(version, theirs):
                _ask(port, b"show")
                return None, "existing"
            _ask(port, b"quit")                       # просимо стару копію закритись
            for _ in range(25):                       # до ~5 секунд чекаємо, поки вона звільнить порт
                time.sleep(0.2)
                srv = _bind(port)
                if srv:
                    status = "replaced"
                    break
            else:
                return None, "stuck"
        elif _ask(port, b"show") == b"ok":
            return None, "outdated"                   # стара версія без обміну версіями
        else:
            return _NoLock(), "foreign"
    threading.Thread(target=_serve, args=(srv, version, on_show, on_quit), daemon=True).start()
    return srv, status


class _NoLock:
    """Заглушка: замок не вдалося взяти, але чужа копія також не відповіла."""

    def close(self) -> None:
        pass


def notify(title: str, text: str) -> None:
    """Просте повідомлення користувачу (до створення головного вікна)."""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(0, text, title, 0x40)  # MB_ICONINFORMATION
            return
        except Exception:
            pass
    print(f"{title}: {text}", file=sys.stderr)


def work_area_at(x: int, y: int) -> tuple[int, int, int, int] | None:
    """Робоча область (без панелі завдань) монітора, на якому лежить точка (x, y), у фізичних пікселях:
    (ліво, верх, право, низ). Це потрібно для кількох моніторів: winfo_screenwidth() віддає лише ПЕРВИЙ екран,
    тож меню на другому моніторі «притискалось» до першого. Поза Windows або при помилці — None."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class MONITORINFO(ctypes.Structure):
            _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD)]

        user32 = ctypes.windll.user32
        user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
        user32.MonitorFromPoint.restype = wintypes.HANDLE
        user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)]
        mon = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)      # MONITOR_DEFAULTTONEAREST
        info = MONITORINFO()
        info.cbSize = ctypes.sizeof(MONITORINFO)
        if not mon or not user32.GetMonitorInfoW(mon, ctypes.byref(info)):
            return None
        r = info.rcWork
        return r.left, r.top, r.right, r.bottom
    except Exception:
        return None


def clipboard_sequence() -> int | None:
    """Порядковий номер вмісту буфера обміну (Windows): змінюється, коли хтось щось скопіював.
    Дозволяє опитування без відкриття буфера (OpenClipboard) щоразу. На інших системах — None."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        return int(ctypes.windll.user32.GetClipboardSequenceNumber())
    except Exception:
        return None


def set_clipboard_rich(text: str, html: bytes | None, hwnd: int = 0) -> bool:
    """Windows: кладе в буфер ОДНОЧАСНО звичайний текст (CF_UNICODETEXT) і текст з оформленням («HTML Format»):
    у Блокнот / поля вводу вставиться звичайний текст, у Word / пошту / месенджери — з жирним і кольорами.
    ``hwnd`` — вікно-власник (з NULL Windows може відмовити в SetClipboardData). False — не вдалося (або не Windows)."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
        k32.GlobalAlloc.argtypes, k32.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL
        k32.GlobalLock.argtypes, k32.GlobalLock.restype = [wintypes.HGLOBAL], ctypes.c_void_p
        k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        k32.GlobalFree.argtypes = [wintypes.HGLOBAL]
        u32.OpenClipboard.argtypes = [wintypes.HWND]
        u32.SetClipboardData.argtypes, u32.SetClipboardData.restype = [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE
        u32.RegisterClipboardFormatW.argtypes, u32.RegisterClipboardFormatW.restype = [wintypes.LPCWSTR], wintypes.UINT

        def put(fmt: int, data: bytes) -> bool:
            h = k32.GlobalAlloc(0x0002, len(data))          # GMEM_MOVEABLE
            if not h:
                return False
            p = k32.GlobalLock(h)
            if not p:
                k32.GlobalFree(h)
                return False
            ctypes.memmove(p, data, len(data))
            k32.GlobalUnlock(h)
            if not u32.SetClipboardData(fmt, h):
                k32.GlobalFree(h)                           # власником буфера пам'ять не стала — звільняємо самі
                return False
            return True

        fmt_html = u32.RegisterClipboardFormatW("HTML Format")
        for _ in range(10):                                 # буфер може бути ненадовго зайнятий іншою програмою
            if u32.OpenClipboard(hwnd or None):
                break
            time.sleep(0.02)
        else:
            return False
        try:
            u32.EmptyClipboard()
            ok = put(13, (text.replace("\r\n", "\n").replace("\n", "\r\n") + "\0").encode("utf-16-le"))  # CF_UNICODETEXT
            if ok and html and fmt_html:
                put(fmt_html, html + b"\0")
            return ok
        finally:
            u32.CloseClipboard()
    except Exception:
        return False


ICON_VERSION = 1


def icon_ico_path() -> str | None:
    """Шлях до .ico іконки програми; файл створюється один раз і кешується в тимчасовій теці
    (раніше PIL малював і зберігав його при кожному запуску й при кожному діалозі)."""
    folder = os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp"
    path = os.path.join(folder, f"clipboard_memory_icon_v{ICON_VERSION}.ico")
    try:
        if os.path.getsize(path) > 0:
            return path
    except OSError:
        pass
    img = make_icon_image(256)
    if img is None:
        return None
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        img.save(tmp, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
        os.replace(tmp, path)
    except OSError:
        return None
    return path


_icon_png_cache: dict[int, bytes] = {}


def icon_png_base64(size: int = 64) -> bytes | None:
    """PNG іконки у base64 для tk.PhotoImage (Linux/macOS); обчислюється один раз."""
    if size not in _icon_png_cache:
        img = make_icon_image(size)
        if img is None:
            return None
        import base64
        import io
        buf = io.BytesIO()
        img.save(buf, "PNG")
        _icon_png_cache[size] = base64.b64encode(buf.getvalue())
    return _icon_png_cache[size]


def make_icon_image(size: int = 64):
    """Іконка програми (дошка з аркушем). Потрібен Pillow; без нього — None."""
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None
    s = 256
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, s - 8, s - 8), radius=52, fill="#0f6cbd")
    d.rounded_rectangle((52, 44, 204, 220), radius=18, fill="#ffffff")           # дошка
    d.rounded_rectangle((88, 28, 168, 68), radius=12, fill="#cfe4f7", outline="#0f6cbd", width=6)  # затискач
    for n, w in enumerate((120, 96, 112, 70)):                                    # рядки тексту
        y = 94 + n * 28
        d.rounded_rectangle((68, y, 68 + w, y + 12), radius=6, fill="#0f6cbd" if n != 3 else "#8fb8e0")
    return img.resize((size, size), Image.LANCZOS) if size != s else img


def start_tray(events: "queue.Queue[str]", title: str):
    """Іконка в треї (Windows, потрібні pystray і Pillow). Повертає іконку або None."""
    if os.name != "nt":
        return None
    try:
        import pystray
        image = make_icon_image(64)
        if image is None:
            return None
        icon = pystray.Icon(APP_ID, image, title, menu=pystray.Menu(
            pystray.MenuItem("Відкрити історію", lambda *_: events.put("show"), default=True),
            pystray.MenuItem("Вийти", lambda *_: events.put("quit")),
        ))
        icon.run_detached()
        return icon
    except Exception:
        return None
