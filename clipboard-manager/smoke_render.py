"""Headless-смоук безшовного показу вікна (потрібен дисплей і customtkinter).

    xvfb-run -a -s "-screen 0 1920x1080x24" python smoke_render.py

Перевіряє, що вікно з'являється «одним кроком»: на момент, коли воно стає видимим (Windows: -alpha 0 → 1),
жодної відкладеної роботи з малювання й розкладки вже немає, а після показу нічого не домальовується й не
перекладається. Шлях з прозорістю (Windows) вмикається і тут (App.FADE_REVEAL = True): на X11 -alpha нешкідливий.
Не підхоплюється unittest discovery (ім'я не починається з test). Наприкінці друкує «RENDER CHECKS OK».
"""
import os
import queue
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import customtkinter as ctk  # noqa: E402
import tkinter as tk  # noqa: E402

import clipboard_manager as cm  # noqa: E402
from store import HISTORY, History, Settings, open_startup_preset  # noqa: E402

# ---- 0. типово прозорість — лише на Windows; на Linux показ її не чіпає -------------------------------------------
assert cm.App.FADE_REVEAL == (os.name == "nt"), cm.App.FADE_REVEAL
print("0 fade reveal is Windows-only by default OK")

tmp = tempfile.mkdtemp()
data_dir = os.path.join(tmp, "data")
os.makedirs(data_dir)
settings = Settings(os.path.join(data_dir, "settings.json"))
settings["folder_first"] = False          # класичний вигляд: на старті одразу видно картки історії
settings["fullscreen"] = False
settings["autohide"] = False
settings["width"], settings["height"] = 1180, 1000      # високе вікно: перший екран вміщує більше за FIRST_CHUNK
preset, _warn = open_startup_preset(settings, data_dir)
history = History(os.path.join(data_dir, "clipboard_history.json"))
for n in range(120):
    history.items.append({"id": f"h{n}", "text": f"Запис №{n}: коротко" + (" і довше" * (n % 3)),
                          "ts": time.time() - n})
events = queue.Queue()

REAL_CLOAK = cm.cloak
cm.cloak = lambda hwnd, on: False           # спершу — запасний шлях (показ через прозорість); «плащ» — у п. 10
cm.App.FADE_REVEAL = True                 # шлях Windows (прозорість) — перевіряємо й тут
H: dict = {}
alpha_log: list[float] = []               # усі зміни -alpha (по порядку)
snaps: list[dict] = []                    # стан у момент, коли вікно стає видимим
order: list[str] = []                     # послідовність alpha0 / deiconify / alpha1


def snapshot(app) -> dict:
    canvas = app.cards._parent_canvas
    app.root.update_idletasks()
    last = app._card_objs.get(app._packed[-1]) if app._packed else None
    bottom = (last.frame.winfo_y() + last.frame.winfo_height()) if last is not None else 0
    return dict(state=app.root.state(), pending=app.pending_render(), layout=app.pending_layout(),
                todo=len(app._todo), flush=app._flush_job, dirty=app._dirty, cards=len(app._card_objs),
                shown=len(app.shown[: app.limit]), bottom=bottom, view_h=canvas.winfo_height(),
                revealing=app._revealing, ts=time.perf_counter())


root = ctk.CTk()
root.withdraw()                           # як main(): будуємо схованим, App показує вже готовим
# Expose (на Windows — WM_PAINT): віджет перемальовує відкриту ділянку. Після показу таких подій не має бути —
# інакше вікно домальовується на очах, шматками
expose: dict = {"n": 0, "who": [], "log": []}
DIAG = bool(os.environ.get("RENDER_DIAG"))       # CI Windows: лише друкувати, хто й коли домальовувався, без зупинки


def _on_expose(e):
    expose["n"] += 1
    if DIAG and len(expose["log"]) < 400:
        expose["log"].append((time.perf_counter(), str(e.widget), e.x, e.y, e.width, e.height))
    if str(e.widget) not in expose["who"] and len(expose["who"]) < 40:
        expose["who"].append(str(e.widget))


root.bind_all("<Expose>", _on_expose, add="+")
_real_attributes = root.attributes
_real_deiconify = root.deiconify


def spy_attributes(*args):
    if len(args) >= 2 and args[0] == "-alpha":
        v = float(args[1])
        alpha_log.append(v)
        order.append("alpha0" if v < 0.5 else "alpha1")
        if v >= 0.99 and "app" in H:
            snaps.append(snapshot(H["app"]))
            expose["n"] = 0               # далі рахуємо, що домальовується вже на ВИДИМОМУ вікні
            del expose["who"][:]
            del expose["log"][:]
    return _real_attributes(*args)


def spy_deiconify():
    order.append("deiconify")
    return _real_deiconify()


root.attributes = spy_attributes
root.deiconify = spy_deiconify
_orig_reveal = cm.App._reveal


def spy_reveal(self, *a, **k):
    H["app"] = self                       # App ще в __init__ — посилання для знімка стану
    return _orig_reveal(self, *a, **k)


cm.App._reveal = spy_reveal

t0 = time.perf_counter()
app = cm.App(root, preset, history, settings, events, use_hotkey=False, use_tray=False)
t_start = time.perf_counter() - t0
canvas = app.cards._parent_canvas


def report_expose(label):
    """Діагностика: домальовування після показу — хто, через скільки мс, яка ділянка і де на екрані."""
    print(f"  DIAG {label}: {expose['n']} Expose, вказівник {root.winfo_pointerxy()}, вікно {root.winfo_geometry()}, "
          f"екран {root.winfo_screenwidth()}x{root.winfo_screenheight()}, лінза {app._lens is not None}", flush=True)
    t = snaps[-1]["ts"] if snaps else 0
    for ts, w, x, y, ew, eh in expose["log"][:45]:
        try:
            wd = root.nametowidget(w)
            where = f"root=({wd.winfo_rootx()},{wd.winfo_rooty()}) {wd.winfo_width()}x{wd.winfo_height()}"
        except (tk.TclError, KeyError):
            where = "знищено"
        print(f"    +{(ts - t) * 1000:.0f} мс {w[-45:]} ділянка {x},{y} {ew}x{eh} {where}", flush=True)


def pump(ms=400):
    end = time.time() + ms / 1000
    while time.time() < end:
        root.update()
        time.sleep(0.01)


def park_pointer():
    """Курсор — за межі вікна (інакше ховер над карткою законно перемальовує її)."""
    try:
        root.event_generate("<Motion>", warp=True, x=root.winfo_width() + 300, y=10)
    except tk.TclError:
        pass


# ---- 1. старт: вікно з'являється одним кроком, перший екран уже повний ------------------------------------------
assert order == ["alpha0", "deiconify", "alpha1"], order
assert len(snaps) == 1, snaps
s = snaps[0]
assert s["state"] == "normal" and s["revealing"], s
assert s["layout"] == [], f"на момент показу не має бути відкладених кроків розкладки: {s['layout']}"
assert s["flush"] is None and not s["dirty"], s
assert s["view_h"] > 300, s
assert s["bottom"] >= s["view_h"], f"перший екран має бути заповнений картками ще до показу: {s}"
assert s["cards"] > cm.FIRST_CHUNK, f"високе вікно вміщує більше за FIRST_CHUNK карток: {s}"
assert s["cards"] < s["shown"], "решта карток — порціями вже після показу (старт лишається швидким)"
assert app.reveal_count == 1
first_screen = {iid: (c.frame.winfo_y(), c.frame.winfo_height(), c.frame.winfo_width())
                for iid, c in app._card_objs.items()}
wrap0, pad0 = app._wrap, app._card_pad
pump(900)                                 # решта карток порціями
assert not app.pending_render() and len(app._card_objs) == min(len(app.shown), app.limit)
later = [c for iid, c in app._card_objs.items() if iid not in first_screen]
assert later and all(c.frame.winfo_y() >= s["view_h"] for c in later), \
    "картки, створені після показу, — лише нижче першого екрана"
moved = {iid: (app._card_objs[iid].frame.winfo_y(), app._card_objs[iid].frame.winfo_height(),
               app._card_objs[iid].frame.winfo_width())
         for iid in first_screen if iid in app._card_objs}
assert moved == first_screen, "картки першого екрана після показу не зсуваються й не змінюють розміру"
assert (app._wrap, app._card_pad) == (wrap0, pad0), "переноси тексту після показу не змінюються"
# Windows: коли нижче екрана додаються решта карток, система ще раз надсилає WM_PAINT самому контейнеру списку й
# крайній нижній картці (вміст той самий). Решта вікна — жодного домальовування
edge = {str(canvas), str(app.cards)} | {str(c.frame) for iid, c in app._card_objs.items()
                                        if iid in first_screen and c.frame.winfo_y() + c.frame.winfo_height()
                                        >= s["view_h"] - 2}
extra = [w for w in expose["who"] if not any(w == e or (e != str(app.cards) and e != str(canvas)
                                                       and w.startswith(e + ".")) for e in edge)]
print(f"  Expose після старту: {expose['n']}, поза нижнім краєм списку: {extra}", flush=True)
if DIAG:
    report_expose("старт")
assert DIAG or not extra and (os.name == "nt" or expose["n"] == 0), \
    f"після показу вікно домальовувалось (Expose): {expose['n']} {expose['who']}"
print(f"1 startup reveal in one step OK: {s['cards']} cards before reveal (FIRST_CHUNK={cm.FIRST_CHUNK}), "
      f"startup {t_start * 1000:.0f} ms")

# ---- лічильник перемальовувань ctk-віджетів (для «після показу нічого не домальовується») ---------------------------
draws: list = []


def _wrap_draw(cls):
    orig = cls.__dict__["_draw"]

    def spy(self, *a, **k):
        draws.append(type(self).__name__)
        return orig(self, *a, **k)

    spy._cm_spy = True
    cls._draw = spy


def _instrument(w, seen):
    for cls in type(w).__mro__:
        if cls not in seen and "_draw" in cls.__dict__ and not getattr(cls.__dict__["_draw"], "_cm_spy", False):
            seen.add(cls)
            _wrap_draw(cls)
    for ch in w.winfo_children():
        _instrument(ch, seen)


_instrument(root, set())

# стеж за перебудовою/розкладкою, що могли б статися вже на видимому вікні
after_reveal = {"render": 0, "wrap_change": 0, "arrange": 0}
_orig_render_list = app._render_list_now
_orig_wrap_values = app._apply_wrap_values
_orig_arrange = app._arrange_cats


def spy_render_list(*a, **k):
    if root.state() != "withdrawn" and not app._revealing:
        after_reveal["render"] += 1
    return _orig_render_list(*a, **k)


def spy_wrap_values(pad, wrap):
    if root.state() != "withdrawn" and not app._revealing and (pad, wrap) != (app._card_pad, app._wrap):
        after_reveal["wrap_change"] += 1
    return _orig_wrap_values(pad, wrap)


def spy_arrange():
    if root.state() != "withdrawn" and not app._revealing:
        after_reveal["arrange"] += 1
    return _orig_arrange()


app._render_list_now = spy_render_list
app._apply_wrap_values = spy_wrap_values
app._arrange_cats = spy_arrange


def show_and_check(label, near_cursor=False, settle_ms=500):
    """Показ: рівно один перехід прозорості; у момент показу — нуль відкладеної роботи; після — тиша."""
    del order[:]
    del snaps[:]
    n0 = app.reveal_count
    t0_ = time.perf_counter()
    app.show_window(near_cursor=near_cursor)
    dt = time.perf_counter() - t0_
    assert order == ["alpha0", "deiconify", "alpha1"], (label, order)
    assert len(snaps) == 1 and app.reveal_count == n0 + 1, (label, snaps)
    sn = snaps[0]
    assert sn["state"] == "normal", (label, sn)
    assert not sn["pending"] and sn["todo"] == 0 and sn["flush"] is None and not sn["dirty"], \
        f"{label}: на момент показу відкладене малювання вже завершено: {sn}"
    assert sn["layout"] == [], f"{label}: відкладені кроки розкладки на момент показу: {sn['layout']}"
    assert sn["cards"] == sn["shown"] or app._cells_on() or app.page == "folders", (label, sn)
    park_pointer()
    geo = root.winfo_geometry()
    del draws[:]
    for k in after_reveal:
        after_reveal[k] = 0
    pump(settle_ms)
    assert not draws, f"{label}: після показу ctk-віджети домальовувались: {draws[:12]} (усього {len(draws)})"
    if DIAG:
        report_expose(label)
    assert expose["n"] == 0, f"{label}: після показу вікно домальовувалось (Expose): {expose['n']} {expose['who']}"
    assert after_reveal == {"render": 0, "wrap_change": 0, "arrange": 0}, (label, after_reveal)
    assert root.winfo_geometry() == geo, (label, geo, root.winfo_geometry())
    assert not app.pending_layout() and not app.pending_render(), (label, app.pending_layout())
    return dt


# ---- 2. сховали → показали (без змін): один крок, після — тиша -----------------------------------------------------
park_pointer()
pump(300)
app.hide_window()
pump(300)
dt = show_and_check("2 plain")
print(f"2 hide/show (no changes) in one step OK ({dt * 1000:.0f} ms)")

# ---- 3. зміни, поки сховано, а показ — ДО фонової перебудови: усе домальовується до зняття прозорості ---------------
app.hide_window()
root.update()                            # лише ховання (idle), фонова перебудова (after 30 мс) ще не встигла
for n in range(5):
    app.history.add(f"нове поки сховано {n}")
app.render(scroll_top=True)              # сховане вікно: перебудова відкладається у фон
assert app._dirty and app._flush_job is not None
dt = show_and_check("3 changed while hidden")
assert app.shown[0]["text"] == "нове поки сховано 4"
print(f"3 pending background render finished before reveal OK ({dt * 1000:.0f} ms)")

# ---- 4. відкладені таймером кроки розкладки (переноси, поле формату, …) — до показу, а не після ----------------------
app.hide_window()
pump(300)
app._wrap_job = root.after(60, app._apply_wrap)
app._fit_job = root.after(80, app._fit_after_resize)
app._relayout_job = root.after(300, app._relayout_now)
assert set(app.pending_layout()) >= {"_wrap_job", "_fit_job", "_relayout_job"}
dt = show_and_check("4 timers")
print(f"4 timer-deferred layout steps run before reveal OK ({dt * 1000:.0f} ms)")

# ---- 5. режим «спочатку папка»: ховання з папки → показ сторінки вибору (плитки, «Історія» над ними) ------------------
for name in ("Папка А", "Папка Б", "Папка В"):
    c = app.preset.add_category(name)
    for n in range(4):
        app.preset.add_snippet(c["id"], f"{name}: копіпаст {n}")
app.set_folder_first(True)
app.render()
app.flush_render()
pump(400)
app.select_category(app.preset.categories[0]["id"])
app.flush_render()
pump(300)
assert app.page == "records"
app.hide_window()
pump(300)
dt = show_and_check("5 folder-first", near_cursor=True)
assert app.page == "folders"
app.select_category(app.preset.categories[1]["id"])        # одразу після показу — і назад через ховання
app.flush_render()
app.hide_window()
root.update()
dt5 = show_and_check("5b folder-first quick re-show")
print(f"5 folder-first page reveal in one step OK ({dt * 1000:.0f} / {dt5 * 1000:.0f} ms)")
app.set_folder_first(False)
app.select_category(HISTORY)
app.flush_render()
pump(400)

# ---- 6. гаряча клавіша / трей під час показу: подія чекає кінця показу (без вкладеного show/hide) --------------------
depth = {"now": 0, "max": 0, "calls": 0}
_orig_show = app.show_window


def spy_show(*a, **k):
    depth["now"] += 1
    depth["calls"] += 1
    depth["max"] = max(depth["max"], depth["now"])
    try:
        return _orig_show(*a, **k)
    finally:
        depth["now"] -= 1


app.show_window = spy_show
_orig_jobs = app._run_layout_jobs
injected = []


def spy_jobs():
    if not injected:
        injected.append(1)
        events.put("show")                 # «друга копія програми» просить показати вікно посеред показу
        app._drain_events()                # навіть якщо черга опитується зараз — подія не обробляється всередині
        assert not events.empty(), "подія має дочекатися кінця показу"
    return _orig_jobs()


app._run_layout_jobs = spy_jobs
app.hide_window()
pump(300)
app.show_window()
app._run_layout_jobs = _orig_jobs
assert injected and depth["max"] == 1, depth
pump(200)
assert events.empty() and depth["calls"] == 2 and depth["max"] == 1, depth      # опрацьовано вже після показу
app.show_window = _orig_show
print("6 events during reveal are deferred (no nested show) OK")

# ---- 7. швидкодія: показ з прозорістю й без неї не повільніший за бюджет smoke_ui (21d: < 250 мс) --------------------
times = {}
for fade in (True, False):
    cm.App.FADE_REVEAL = fade
    ts = []
    for n in range(8):
        app.hide_window()
        pump(150)
        if n % 2:
            app.history.add(f"швидкодія {fade} {n}")
            app.render(scroll_top=True)
        t0_ = time.perf_counter()
        app.show_window(near_cursor=True)
        ts.append(time.perf_counter() - t0_)
        assert root.state() == "normal" and not app.pending_render() and not app.pending_layout()
        pump(120)
    times[fade] = ts
    assert max(ts) < 0.25, (fade, [round(t * 1000) for t in ts])
print("7 show timing OK: " + ", ".join(f"{'fade' if f else 'plain'} avg {sum(t) / len(t) * 1000:.0f} ms "
                                       f"max {max(t) * 1000:.0f} ms" for f, t in times.items()))

# ---- 8. без прозорості (Linux) show_window не чіпає -alpha і однаково нічого не лишає на потім -----------------------
cm.App.FADE_REVEAL = False
app.hide_window()
pump(200)
app.history.add("без прозорості")
app.render(scroll_top=True)
del alpha_log[:]
del order[:]
app.show_window()
assert alpha_log == [] and order == ["deiconify"], (alpha_log, order)
assert not app.pending_render() and not app.pending_layout()
print("8 no-fade path leaves -alpha alone OK")

# ---- 9. уже видиме вікно без зміни розміру — без блимання прозорістю ----------------------------------------------
cm.App.FADE_REVEAL = True
pump(200)
del order[:]
app.show_window()
assert "alpha0" not in order, order
print("9 visible window is not faded again OK")

# ---- 10. сховане вікно тримаємо намальованим під «плащем»: показ — без перебудови й без прозорості -------------------
cloaks = []


def fake_cloak(hwnd, on):
    cloaks.append(on)
    return REAL_CLOAK(hwnd, on) if os.name == "nt" else True


cm.cloak = fake_cloak
if os.name != "nt":
    cm.show_quietly = lambda hwnd: (root.deiconify(), True)[1]
    real_cool, app._cool_down = app._cool_down, lambda e=None: None     # на X11 «тихого» показу нема — фокус приходить
cm.App.FADE_REVEAL = True
app.hide_window()
pump(100)
app.history.add("скопійовано, поки вікно сховане")
app.render(scroll_top=True)
pump(900)
assert app._warm and app._hidden and cloaks == [True], (app._warm, app._hidden, cloaks)
assert not app.pending_render() and not app.pending_layout()
relaid = []
real_relayout, app._relayout_now = app._relayout_now, lambda: relaid.append(1)
del order[:]
app.show_window()
app._relayout_now = real_relayout
assert not app._warm and not app._hidden and cloaks == [True, False], cloaks
assert "alpha0" not in order and not relaid, (order, relaid)
assert app.history.items[0]["text"] == app.shown[0]["text"] or app.page == "folders"
# фокус у невидимому вікні неможливий: воно одразу ховається по-справжньому
app.hide_window()
pump(900)
assert app._warm
if os.name != "nt":
    app._cool_down = real_cool
app._cool_down()
assert not app._warm and root.state() == "withdrawn" and cloaks[-1] is False
app.show_window()
pump(100)
assert root.state() in ("normal", "zoomed") and cloaks[-1] is False
# гаряча клавіша по схованому «готовому» вікну відкриває його з ПЕРШОГО натискання, навіть якщо Tk вважає, що фокус наш
if os.name != "nt":
    app._cool_down = lambda e=None: None
app.hide_window()
pump(900)
assert app._warm and root.state() in ("normal", "zoomed")
root.focus_displayof = lambda: root
app._last_toggle = 0
app.toggle_window()
assert not app._hidden and not app._warm, "перше натискання пропало"
del root.focus_displayof
# фокус прийшов у невидиме вікно: ховаємо, але за мить готуємо знову
app.hide_window()
pump(900)
if os.name != "nt":
    app._cool_down = real_cool
app._cool_down()
assert not app._warm
if os.name != "nt":
    app._cool_down = lambda e=None: None
pump(900)
assert app._warm, "після цього вікно знову готове"
app.show_window()
pump(100)
print("10 warm hidden window OK")

# ---- кінець: жодних осиротілих таймерів розкладки -----------------------------------------------------------------
pump(300)
assert not app.pending_layout() and not app.pending_render()
app.quit()
print("RENDER CHECKS OK")
