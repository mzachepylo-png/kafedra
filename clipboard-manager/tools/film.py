"""«Відеокамера» для Windows: що СПРАВДІ видно на екрані під час розгортання вікна й натискань.

    python tools/film.py <тека програми> <мітка> <тека для кадрів>

Окремий процес безперервно знімає екран; програма виконує дії. Для кожної дії друкується, скільки різних проміжних
кадрів (не схожих ні на початковий, ні на остаточний вигляд) було видно і як довго. Добре — 0–1.
"""
import multiprocessing as mp
import os
import queue
import sys
import tempfile
import time


def camera(stop, box, out):
    import mss
    frames = []
    with mss.mss() as cam:
        while not stop.is_set():
            t = time.perf_counter_ns()
            shot = cam.grab(box)
            frames.append((t, bytes(shot.raw), shot.size))
            if len(frames) > 260:
                break
    out.put(frames)


def main():
    src, label, outdir = os.path.abspath(sys.argv[1]), sys.argv[2], os.path.abspath(sys.argv[3])
    os.makedirs(outdir, exist_ok=True)
    os.chdir(src)
    sys.path.insert(0, src)
    import ctypes
    import customtkinter as ctk
    from PIL import Image, ImageChops
    import clipboard_manager as cm
    from store import History, Settings, open_startup_preset
    d = tempfile.mkdtemp()
    st = Settings(os.path.join(d, "settings.json"))
    preset, _ = open_startup_preset(st, d)
    cats = [preset.add_category(n) for n in ("Suspicious login", "Suspicious cards", "Chargebacks", "Refunds", "KYC",
                                             "Appeals", "Payouts", "Content", "Spam")]
    for c in cats:
        for i in range(12):
            preset.add_snippet(c["id"], f"{c['name']} запис {i}: account was reviewed and the request was closed. " * 2)
    hist = History(os.path.join(d, "h.json"))
    for i in range(40):
        hist.add(f"запис історії {i}")
    st["autohide"] = False
    root = ctk.CTk()
    root.withdraw()
    app = cm.App(root, preset, hist, st, queue.Queue(), use_hotkey=False, use_tray=False)
    app.relaunch_ok = True

    def pump(ms):
        end = time.time() + ms / 1000
        while time.time() < end:
            root.update()
            time.sleep(0.004)

    pump(2500)
    ctypes.windll.user32.SetCursorPos(2, 2)
    W, H = root.winfo_screenwidth(), root.winfo_screenheight()
    box = {"left": 0, "top": 0, "width": W, "height": H - 60}
    ctx = mp.get_context("spawn")

    def film(name, action, before=None, settle=900):
        if before:
            before()
            pump(1200)
        stop, out = ctx.Event(), ctx.Queue()
        p = ctx.Process(target=camera, args=(stop, box, out), daemon=True)
        p.start()
        pump(900)
        del spent[:]
        t0 = time.perf_counter_ns()
        action()
        t1 = time.perf_counter_ns()
        if spent and any(x.startswith("up=") for x in spent):
            spent.append(f"завіса: знімок/показ {getattr(app.curtain, 'cost', None)}, чекали {getattr(app.curtain, 'waited', None)}")
        if spent:
            print(f"SPENT {name}: " + " ".join(spent), flush=True)
        pump(settle)
        stop.set()
        while True:
            try:
                frames = out.get_nowait()
                break
            except queue.Empty:
                pump(20)
        p.join(2)
        frames = [(t, Image.frombytes("RGB", s, b, "raw", "BGRX").resize((W // 2, (H - 60) // 2)))
                  for t, b, s in frames if t >= t0 - 60_000_000]
        first, last = frames[0][1], frames[-1][1]

        def diff(a, b):
            h = ImageChops.difference(a, b).convert("L").histogram()
            return sum(h[24:]) / (a.width * a.height)

        mids, prev = [], None
        for t, im in frames:
            if diff(im, first) > 0.002 and diff(im, last) > 0.002 and (prev is None or diff(im, prev) > 0.0005):
                mids.append((t, im))
            prev = im
        moved = next((t for t, im in frames if diff(im, first) > 0.002), None)
        done = next((t for t, im in reversed(frames) if diff(im, last) > 0.002), None)
        span = (done - moved) / 1e6 if moved and done and done > moved else 0
        rate = len(frames) / max(1e-9, (frames[-1][0] - frames[0][0]) / 1e9)
        print(f"FILM {label:<10} {name:<16} проміжних кадрів {len(mids):>2}, на екрані {span:5.0f} мс, "
              f"дія {(t1 - t0) / 1e6:5.0f} мс, камера {rate:.0f} к/с; "
              + " ".join(f"+{(t - t0) / 1e6:.0f}:{diff(im, last) * 100:.1f}%/від початку {diff(im, first) * 100:.1f}%"
                         f"{ImageChops.difference(im, first).getbbox()}" for t, im in mids[:14]), flush=True)
        for i, (t, im) in enumerate(mids[:8]):
            im.save(os.path.join(outdir, f"{label}_{name}_{i}_{(t - t0) // 1_000_000}ms.png"))
        last.save(os.path.join(outdir, f"{label}_{name}_end.png"))

    spent = []
    if hasattr(app, "curtain"):                 # куди йде час: завіса (up/down), події вікон, розкладка

        def timed(obj, name):
            real = getattr(obj, name)

            def run(*a, **k):
                t = time.perf_counter()
                res = real(*a, **k)
                spent.append(f"{name}={(time.perf_counter() - t) * 1000:.0f}" + (f"({res})" if type(res) is int else ""))
                return res
            setattr(obj, name, run)
        for o, names in ((app.curtain, ("up", "down")),
                         (app, ("_pump_window_events", "_run_layout_jobs", "_fill_viewport", "_settle", "settle_window"))):
            for nm in names:
                timed(o, nm)
        dwm = ctypes.WinDLL("dwmapi")
        t = time.perf_counter()
        for _ in range(10):
            dwm.DwmFlush()
        print(f"DwmFlush: {(time.perf_counter() - t) * 100:.1f} мс", flush=True)
    film("show", app.show_window, app.hide_window)
    film("show2", app.show_window, app.hide_window)
    if hasattr(app, "_warm"):                   # сховане вікно «під плащем»: не видно, не заважає миші й клавіатурі
        from ctypes import wintypes
        u = ctypes.windll.user32
        u.WindowFromPoint.argtypes, u.WindowFromPoint.restype = [wintypes.POINT], wintypes.HWND
        top = int(root.wm_frame(), 16)

        def under():
            h = u.WindowFromPoint(wintypes.POINT(root.winfo_rootx() + 200, root.winfo_rooty() + 200))
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(wintypes.HWND(h), ctypes.byref(pid))
            return pid.value == os.getpid()
        seen = under(), cm.foreground_is_ours()
        app.hide_window()
        pump(800)
        print(f"WARM {app._warm} стан {root.state()}; видиме вікно: миша/фокус наші {seen}; "
              f"сховане: миша {under()}, фокус {cm.foreground_is_ours()}, visible {u.IsWindowVisible(top)}", flush=True)
        for _ in range(5):
            app.hide_window()
            pump(700)
            warm = app._warm
            t = time.perf_counter()
            app.show_window(near_cursor=True)
            print(f"WARM show {(time.perf_counter() - t) * 1000:.0f} мс (готове: {warm}), фокус {cm.foreground_is_ours()}, "
                  f"миша {under()}", flush=True)
            pump(300)
    film("open_folder", lambda: app.select_category(cats[2]["id"]))
    film("copy_record", lambda: app.copy_item(app.shown[1]["id"]))
    film("back", app.back_to_folders)
    film("open_other", lambda: app.select_category(cats[4]["id"]))
    film("back2", app.back_to_folders)
    film("reopen", lambda: app.select_category(cats[2]["id"]))
    film("back3", app.back_to_folders)
    film("phrase", lambda: next(iter(app._phrase_rows.values()))["cb"].toggle())
    film("tick", lambda: app._tick_work())
    hwnd = int(root.wm_frame(), 16)
    film("taskbar_restore", lambda: ctypes.windll.user32.ShowWindowAsync(hwnd, 9),
         lambda: ctypes.windll.user32.ShowWindowAsync(hwnd, 6))
    app.hide_window()
    pump(60)
    film("show3", app.show_window)
    film("format", lambda: app.select_format(preset.formats[0]["id"] if hasattr(preset, "formats")
                                             else preset.formats[0]["id"]))
    film("open_third", lambda: app.select_category(cats[6]["id"]))
    film("tiles", lambda: app.toggle_rec_view() if hasattr(app, "toggle_rec_view") else app.set_rec_view("tiles"))
    ct = {"options": [{"id": str(i), "text": f"S variant {i}", "children": [
        {"id": f"{i}{k}", "text": f"S variant {i} step {k}"} for k in range(5)]} for i in range(6)]}
    dlg = []
    film("dialog", lambda: dlg.append(cm.CtorDialog(app, "S", ct, lambda t: (t, ""))))
    film("dialog_step", lambda: dlg[0]._activate(0))
    film("dialog_back", lambda: dlg[0].back())
    dlg[0].destroy()
    root.destroy()


if __name__ == "__main__":
    main()
