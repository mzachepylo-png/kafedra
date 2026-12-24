"""Windows: скільки минає від справжнього натискання гарячої клавіші до видимого й активного вікна.

    python tools/hotkey_latency.py [тека програми]

Активна інша програма (окремий процес), у ній копіюють; вікно «Останні копіпасти» вимкнене / ввімкнене. Рядки LAT —
мілісекунди кожного відкриття; «—» — вікно не з'явилось за 2 с (натискання пропало). Друкує й те, на що пішов час."""
import ctypes
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes

OTHER = """
import sys, tkinter as tk, threading
r = tk.Tk(); r.geometry("420x200+30+40"); r.title("other"); e = tk.Text(r); e.pack(); e.focus_force()
def rd():
    for line in sys.stdin:
        t = line.rstrip("\\n")
        r.after(0, lambda t=t: (r.clipboard_clear(), r.clipboard_append(t), r.update()))
threading.Thread(target=rd, daemon=True).start()
print(int(r.wm_frame(), 16), flush=True)
r.mainloop()
"""

SRC = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, SRC)
import customtkinter as ctk  # noqa: E402
import clipboard_manager as cm  # noqa: E402
from store import History, Settings, open_startup_preset  # noqa: E402

u, dwm = ctypes.windll.user32, ctypes.windll.dwmapi
u.GetForegroundWindow.restype = wintypes.HWND
u.IsWindowVisible.argtypes = [wintypes.HWND]
u.SetForegroundWindow.argtypes = [wintypes.HWND]
d = tempfile.mkdtemp()
st = Settings(os.path.join(d, "s.json"))
st["hotkey"], st["autohide"] = "f9", False
preset, _ = open_startup_preset(st, d)
for n in ("Suspicious login", "Suspicious cards", "Chargebacks", "Refunds", "KYC", "Appeals", "Payouts", "Content"):
    c = preset.add_category(n)
    for i in range(12):
        preset.add_snippet(c["id"], f"{n} запис {i}: account was reviewed and the request was closed. " * 2)
hist = History(os.path.join(d, "h.json"))
for i in range(40):
    hist.add(f"запис історії {i}")
root = ctk.CTk()
root.withdraw()
events = cm.WakeQueue()
app = cm.App(root, preset, hist, st, events, use_hotkey=True, use_tray=False)
app.relaunch_ok = True
spent = []


def timed(obj, name):
    real = getattr(obj, name)

    def run(*a, **k):
        t = time.perf_counter()
        try:
            return real(*a, **k)
        finally:
            ms = (time.perf_counter() - t) * 1000
            if ms >= 2:
                spent.append(f"{name}={ms:.0f}")
    setattr(obj, name, run)


for nm in ("toggle_window", "show_window", "hide_window", "_reveal", "_settle", "flush_render", "_relayout_now", "_warm_up",
           "_sync_overlay", "_tick_work", "_render_clip_box", "_refresh_recent", "_cool_down", "_reset_when_hidden",
           "_check_scaling", "close_popups", "_pump_window_events", "_run_layout_jobs", "_maximize", "_drain_events"):
    timed(app, nm)
timed(cm.ClipOverlay, "refresh")
timed(cm.ClipOverlay, "show")
timed(cm.ClipOverlay, "hide")
timed(cm, "ensure_foreground")


def on_ui(fn):
    done = threading.Event()
    root.after(0, lambda: (fn(), done.set()))
    done.wait(5)


def key():
    u.keybd_event(0x78, 0, 0, 0)
    u.keybd_event(0x78, 0, 2, 0)


def click(x, y):
    u.SetCursorPos(x, y)
    time.sleep(0.05)
    u.mouse_event(2, 0, 0, 0, 0)
    time.sleep(0.05)
    u.mouse_event(4, 0, 0, 0, 0)


def shown(top):
    if not u.IsWindowVisible(top):
        return False
    val = ctypes.c_int(0)
    dwm.DwmGetWindowAttribute(wintypes.HWND(top), 14, ctypes.byref(val), 4)
    if val.value:
        return False
    a, f, k = ctypes.c_ubyte(255), wintypes.DWORD(), wintypes.DWORD()
    if u.GetLayeredWindowAttributes(wintypes.HWND(top), ctypes.byref(k), ctypes.byref(a), ctypes.byref(f)) and f.value & 2:
        return a.value > 0
    return True


def drive():
    try:
        time.sleep(3)
        other = subprocess.Popen([sys.executable, "-c", OTHER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                                 encoding="utf-8")
        ohwnd = int(other.stdout.readline())
        top = []
        on_ui(lambda: top.append(int(root.wm_frame(), 16)))
        top = top[0]
        n = 0

        def to_other():
            u.keybd_event(0x12, 0, 0, 0)
            u.SetForegroundWindow(ohwnd)
            u.keybd_event(0x12, 0, 2, 0)

        modes = [("вікна копіпаст нема", False, None), ("вікно копіпаст ховається", True, False)]
        if hasattr(app, "set_overlay_stay"):
            modes.append(("вікно копіпаст лишається", True, True))
        for title, on, stay in modes:
            on_ui(lambda: (app.set_overlay_count(3), app.set_overlay(on)))
            if stay is not None and hasattr(app, "set_overlay_stay"):
                on_ui(lambda: app.set_overlay_stay(stay))
            for case, copies, wait in (("спокій", 0, 1.2), ("після копіювань", 3, 1.2), ("одразу після копіювання", 1, 0.02),
                                       ("щойно сховали", 0, 0.1), ("сховали клавішею", 0, 1.2),
                                       ("клік по запису", 0, 1.2), ("клік по вікну копіпаст", 0, 1.2)):
                if case == "клік по вікну копіпаст" and not on:
                    continue
                got, front, why = [], [], ""
                for _ in range(4):
                    if case == "клік по запису":       # як людина: папка → клік по запису → копія, вікно ховається само
                        if not shown(top):
                            key()
                            time.sleep(1)
                        on_ui(lambda: (st.__setitem__("autohide", True), app.select_category(preset.categories[1]["id"])))
                        time.sleep(0.6)
                        at = []
                        on_ui(lambda: at.append((lambda f: (f.winfo_rootx() + 60, f.winfo_rooty() + f.winfo_height() // 2))(
                            app._card_objs[app.shown[1]["id"]].frame)))
                        click(*at[0])
                        time.sleep(0.6)
                        if shown(top):
                            print("УВАГА: клік по запису не сховав вікно", at, flush=True)
                        on_ui(lambda: st.__setitem__("autohide", False))
                    elif shown(top):
                        key()
                        time.sleep(0.05)
                    if case == "клік по вікну копіпаст":
                        time.sleep(0.9)
                        at = []
                        on_ui(lambda: at.append((lambda b: (b.winfo_rootx() + 20, b.winfo_rooty() + 8))(
                            app.overlay.panes[1]["text"])))
                        click(*at[0])
                    elif case not in ("сховали клавішею", "клік по запису"):
                        to_other()
                    time.sleep(0.1 if case == "щойно сховали" else 0.9)
                    for _i in range(copies):
                        n += 1
                        other.stdin.write(f"скопійований текст {n} — " + "account closed " * (n % 7) + "\n")
                        other.stdin.flush()
                        time.sleep(0.45 if copies > 1 else 0.05)
                    time.sleep(wait)
                    warm = app._warm
                    del spent[:]
                    t = time.perf_counter()
                    key()
                    while not shown(top) and time.perf_counter() - t < 2:
                        time.sleep(0.001)
                    ms = (time.perf_counter() - t) * 1000
                    while u.GetForegroundWindow() != top and time.perf_counter() - t < 2:
                        time.sleep(0.001)
                    fr = (time.perf_counter() - t) * 1000
                    time.sleep(0.5)
                    if not got or ms > max(got):
                        why = f"готове={warm} " + " ".join(spent)
                    got.append(ms)
                    front.append(fr)
                show = lambda v: " ".join("—" if x > 1990 else f"{x:.0f}" for x in v)  # noqa: E731
                print(f"LAT {title:<26} {case:<24} видно: {show(got):<24} медіана {statistics.median(got):4.0f} | активне: "
                      f"{show(front)} | найдовше: {why}", flush=True)
        other.kill()
    except Exception:
        import traceback
        traceback.print_exc()
    finally:
        os._exit(0)


threading.Thread(target=drive, daemon=True).start()
root.mainloop()
