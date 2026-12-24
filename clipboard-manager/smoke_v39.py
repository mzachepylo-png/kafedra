"""Headless-смоук раунду 36 (v39): папка «Швидкі фрази» й номери вибору, «Буфер обміну» на головному екрані, вікно
«Останні копіпасти», кілька способів виклику, автозапуск, підпапки, злиття папок, вигляд і кольори окремої папки.

    xvfb-run -a -s "-screen 0 1920x1080x24" python smoke_v39.py        (SMOKE_SHOTS=<тека> — ще й скріншоти)

Незалежний від smoke_ui.py (своя тека даних), тож обидва можна запускати одночасно.
"""
import os
import queue
import sys
import tempfile
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import customtkinter as ctk  # noqa: E402
import tkinter as tk  # noqa: E402

import clipboard_manager as cm  # noqa: E402
import winsys  # noqa: E402
from store import HISTORY, PHRASES_ID, History, Settings, open_startup_preset  # noqa: E402

data_dir = tempfile.mkdtemp()
settings = Settings(os.path.join(data_dir, "settings.json"))
settings["autohide"] = False
preset, _warn = open_startup_preset(settings, data_dir)
for name, texts in (("Suspicious login", ["Login confirmed.", "Login denied."]),
                    ("Suspicious cards", ["Cards added.", "Same text"]), ("Chargebacks", ["CB one", "Same text"])):
    c = preset.add_category(name)
    for t in texts:
        preset.add_snippet(c["id"], t)
login, cards, cb = preset.categories
history = History(os.path.join(data_dir, "clipboard_history.json"))
root = ctk.CTk()
app = cm.App(root, preset, history, settings, queue.Queue(), use_hotkey=False, use_tray=False)
app.relaunch_ok = True                             # є шлях назад — вікно справді ховається
root.geometry("1700x950+0+0")
SHOTS = os.environ.get("SMOKE_SHOTS")

answers, asked, popups = [], [], []
cm.TextDialog.run = lambda self: (self.destroy(), answers.pop(0))[1]
cm.messagebox.askyesno = lambda *a, **k: (asked.append(a), True)[1]
cm.messagebox.showinfo = lambda *a, **k: None
REAL_SHOW = cm.PopupMenu.show
cm.PopupMenu.show = lambda self, *a, **k: popups.append(self.model)


def pump(ms=250):
    end = time.time() + ms / 1000
    while time.time() < end:
        root.update()
        time.sleep(0.01)


def ev(x=0, y=0, **k):
    return SimpleNamespace(x_root=x, y_root=y, widget=root, state=0, **k)


def clipboard():
    return root.clipboard_get()


def shot(name):
    if SHOTS:
        from PIL import ImageGrab
        pump(500)
        ImageGrab.grab(xdisplay=os.environ["DISPLAY"]).save(os.path.join(SHOTS, name + ".png"))


def center(w):
    root.update_idletasks()
    return w.winfo_rootx() + w.winfo_width() // 2, w.winfo_rooty() + w.winfo_height() // 2


pump(900)

# ---- 1. праворуч: фрази копіюються саме такими, як написані; номери — порядок вибору ------------------------
rows = app._phrase_rows
ph = {p["id"]: p["text"] for p in preset.phrases}
assert list(ph) == ["ph-active", "ph-internal", "ph-ignore", "ph-noactive"]
preset.edit_phrase("ph-internal", "Internal charges from disputed wallet top-ups were refunded")
app._render_phrases()
rows = app._phrase_rows
rows["ph-internal"]["cb"].toggle()
app.submit_refund()
assert clipboard() == "Internal charges from disputed wallet top-ups were refunded", clipboard()
assert not app._refund_selected()                  # після копіювання вибір скинуто
for pid in ("ph-noactive", "ph-internal", "ph-active"):
    app._phrase_click(pid)
assert [rows[k]["badge"].cget("text") for k in ("ph-active", "ph-internal", "ph-ignore", "ph-noactive")] == ["3", "2", "", "1"]
shot("cm39_phrases_numbers")
app._phrase_click("ph-internal")                   # зняли другу — номери зсунулись
assert (rows["ph-active"]["badge"].cget("text"), rows["ph-internal"]["badge"].cget("text")) == ("2", "")
app.submit_refund()
assert clipboard() == "No active subscriptions. Active subscriptions were refunded.", clipboard()
app._phrase_click("ph-ignore")
hidden = []
real_hide = app._hide_or_iconify
app._hide_or_iconify = lambda why="pick": hidden.append(why) or True
app.refund_copy._canvas.event_generate("<Button-3>")
pump(120)
assert clipboard() == "Ignore billing check flag was set." and hidden, "ПКМ по Copy — у буфер і згорнути"
app._hide_or_iconify = real_hide
app.select_category(cb["id"])
pump()
app._phrase_click("ph-active")
app._phrase_click("ph-ignore")
app.arm_refund_append()
app.copy_item(app.shown[0]["id"])
assert clipboard() == "CB one Active subscriptions were refunded. Ignore billing check flag was set.", clipboard()
print("1 numbered phrases OK")

# ---- 2. папка «Швидкі фрази» --------------------------------------------------------------------------------
app.phrase_open_btn.invoke()
pump()
assert app.view == PHRASES_ID and len(app.shown) == 4 and app.page == "records"
assert app.title_lbl.cget("text") == "Швидкі фрази"
sid = preset.add_snippet(PHRASES_ID, "Лише в папці")["id"]
app.render()
app._render_phrases()
pump()
assert sid in [i["id"] for i in app.shown] and sid not in app._phrase_rows
app.show_menu(10, 10, sid)
star = next(x for x in popups[-1].labels() if x.startswith("★"))
popups[-1].invoke(star)
pump()
assert sid in app._phrase_rows, "★ — фраза з'явилась праворуч"
app._build_phrase_menu(sid).invoke("☆ Прибрати зі швидкого доступу (лишиться в папці)")
assert sid not in app._phrase_rows and preset.find_snippet(sid)
preset.update_snippet("ph-ignore", "Змінено в папці")
app.render()
pump()
assert app._phrase_rows["ph-ignore"]["label"].cget("text") == "Змінено в папці", "зміна в папці видна й праворуч"
app.copy_item("ph-ignore")
assert clipboard() == "Змінено в папці"
shot("cm39_phrases_folder")
app.back_to_folders()
assert app.page == "folders" and PHRASES_ID in app._row_objs
# «Очистити» знімає всі номери; посилання на «Швидкі фрази» — плитка серед папок (переноситься, ховається)
app.back_to_folders()
pump()
ids_ = [p["id"] for p in preset.phrases][:2]
for i_ in ids_:
    app._phrase_click(i_)
pump()
assert [app._phrase_rows[i_]["badge"].cget("text") for i_ in ids_] == ["1", "2"]
n_ = len(preset.phrases)
app.refund_clear.invoke()
pump()
assert [app._phrase_rows[i_]["badge"].cget("text") for i_ in ids_] == ["", ""] and len(preset.phrases) == n_
assert app.refund_clear.cget("state") == "disabled" and app.refund_copy.cget("state") == "disabled"
assert app._row_order[-1] == cm.PHRASES_ID and app._row_objs[cm.PHRASES_ID].row.winfo_ismapped()
shot("cm39_phrases_tile")
roots_ = [c["id"] for c in preset.roots()]
app.on_move_category(cm.PHRASES_ID, -1)
pump()
assert app._row_order.index(cm.PHRASES_ID) == len(roots_) - 1 and [c["id"] for c in preset.roots()] == roots_
if len(roots_) > 1:
    app._place_home(roots_[0], len(roots_))
    app.render()
    pump()
    assert app._row_order[-1] == roots_[0], app._row_order
    app._place_home(roots_[0], 0)
app.on_move_category(cm.PHRASES_ID, 1)
pump()
assert app._row_order == roots_ + [cm.PHRASES_ID]
app.set_phrases_tile(False)
pump()
assert app._row_order == roots_
app.set_phrases_tile(True)
pump()
app.select_category(cm.PHRASES_ID)
pump()
assert app.view == cm.PHRASES_ID and app.page == "records"
app.back_to_folders()
pump()
print("2 phrases folder OK")

# ---- 3. головний екран: «Буфер обміну» ----------------------------------------------------------------------
assert not app.preset_chip.winfo_manager(), "пресет — тепер у ⚙"
app._popup_settings()
assert popups[-1].labels()[0].startswith("Пресет: default") and popups[-1].items[0].fill == cm.ACCENT_SOFT
app.forget_recent()
for t in ("111", "222", "333", "444"):
    app.note_recent(t)
pump()
assert [r["text"] for r in app.recent] == ["444", "333", "222"]
assert [r["label"].cget("text") for r in app._clip_rows] == ["444", "333", "222"]
assert app.clip_copy.cget("state") == "disabled"
r0, r1, r2 = app._clip_rows
app.clip_toggle(r2["id"])
app.clip_toggle(r0["id"])
assert app.clip_copy.cget("state") == app.clip_append.cget("state") == "normal"
assert [r["badge"].cget("text") for r in app._clip_rows] == ["2", "", "1"]
pump()
h_box = app.clip_box.winfo_height()
one_line = app._clip_width() >= 620              # вузьке вікно (малий екран): підпис і кнопки — над значеннями
assert h_box <= (64 if one_line else 104) * app.scaling(), ("смуга в один рядок", h_box, app._clip_width())
xs = [r["frame"].winfo_rootx() for r in app._clip_rows]
assert xs == sorted(xs) and len(set(xs)) == 3 and len({r["frame"].winfo_rooty() for r in app._clip_rows}) == 1, \
    "нове значення додається вправо, а не вниз"
geo_ = [app._row_objs[c["id"]].row.winfo_height() for c in (login, cards, cb)]
keep_ = [r["text"] for r in app.recent]
app.forget_recent()
pump()
assert app.clip_box.winfo_height() == h_box, "висота смуги не залежить від кількості значень"
assert geo_ == [app._row_objs[c["id"]].row.winfo_height() for c in (login, cards, cb)]
for t in reversed(keep_):
    app.note_recent(t)
pump()
r0, r1, r2 = app._clip_rows
app.clip_toggle(r2["id"])
app.clip_toggle(r0["id"])
shot("cm39_home")
app.submit_clip()
assert clipboard() == "222, 444", clipboard()
pump()
assert app._clip_order == [] and app.recent[0]["text"] == "222, 444", "використане теж серед останніх"
app.clip_toggle(app._clip_rows[1]["id"])
app.arm_clip_append()
app.select_category(login["id"])
assert app.append_armed and app.armed_src == "clip", "Append із «Буфер обміну» переживає вхід у папку"
app.copy_item(app.shown[0]["id"])
assert clipboard() == "Login confirmed. 444", clipboard()
app.back_to_folders()
pump()
hidden = []
app._hide_or_iconify = lambda why="pick": hidden.append(why) or True
third = app._clip_rows[2]
app.clip_right_click(ev(), third["id"])
assert clipboard() == third["label"].cget("text") and hidden, "ПКМ — одразу скопіювати"
app._hide_or_iconify = real_hide
assert app.clip_box.cget("bg") == app.col(cm.CARD), "типово — білий фон"
assert app._clip_rows[0]["label"].cget("font") == str(app.pf.bold)
settings["clip_box_tint"], settings["clip_box_sat"] = "#c239b3", 90
app._paint_clip_box()
assert app.clip_box.cget("bg") == app.col(cm.card_colors("#c239b3", sat=90, which=1)[0])
app.set_clip_box(False)
assert not app.clip_box.winfo_manager()
app.set_clip_box(True)
assert app.clip_box.winfo_manager()
app.on_clear()
assert app.recent == [] and "3 останні" in app._clip_rows[0]["frame"].winfo_children()[-1].cget("text")
print("3 clipboard box OK")

# ---- 4. вигляд і кольори окремої папки ----------------------------------------------------------------------
app.select_category(cards["id"])
pump()
assert not app.rec_tiles
app.toggle_rec_view()
assert app.rec_tiles and preset.category(cards["id"])["view"] == "tiles" and settings["rec_view"] == "list"
app.select_category(login["id"])
assert not app.rec_tiles, "інша папка — свій вигляд"
app.select_category(cards["id"])
assert app.rec_tiles
app.toggle_rec_view()
s0 = preset.category(cards["id"])["snippets"][0]
preset.set_snippet_color(s0["id"], "#ff0000")
app.render()
pump()
assert app.shown[0]["color"] == "#ff0000"
app.toggle_folder_colors()
pump()
assert app.shown[0]["color"] is None and s0["color"] == "#ff0000"
assert app.colors_off_btn.cget("text") in ("Увімкнути кольори", "Увімк. кольори")      # коротко — у вузькій панелі
app.toggle_folder_colors()
app.on_clear_colors()
assert asked and {s["color"] for s in preset.category(cards["id"])["snippets"]} == {"#ffffff"}
app.select_category(HISTORY)
pump()
assert not app.colors_off_btn.winfo_manager()
print("4 per-folder view and colours OK")

# ---- 5. підпапки --------------------------------------------------------------------------------------------
app.select_category(cb["id"])
pump()
app.on_add_button()
assert popups[-1].labels()[1].startswith("Створити як підпапку")
answers.append("Refunds")
popups[-1].invoke(popups[-1].labels()[1])
pump()
sub = preset.children(cb["id"])[0]
assert sub["name"] == "Refunds" and app._card_objs[sub["id"]].folder == 0 and sub["id"] not in app._row_objs
moved = next(i for i in app.shown if i["text"] == "CB one")
card = app._cards[moved["id"]]
root.update_idletasks()
sx, sy = card.winfo_rootx() + 40, card.winfo_rooty() + 14
assert app.shown[-1]["id"] == sub["id"], "нова підпапка — картка в кінці, як нова копіпаста"
assert "ПАПКА" in app._card_objs[sub["id"]].badge.cget("text")
shot("cm39_subfolder_card")
tx, ty = center(app._cards[sub["id"]])
app._drag_press(ev(sx, sy), moved["id"])
app._drag_motion(ev(sx + 30, sy + 20))
app._drag_motion(ev(tx, ty))
pump(60)
assert app._drag["hover"] == sub["id"], "підпапка — ціль перетягування"
shot("cm39_subfolder_drag")
app._drag_release(ev(tx, ty))
pump()
assert preset.find_snippet(moved["id"])[0]["id"] == sub["id"], "ЛКМ: перетягнули запис у підпапку"
assert app._card_objs[sub["id"]].folder == 1, "лічильник на картці"
# підпапку можна переставити серед записів; порядок зберігається
if len(app.shown) > 1:
    assert preset.place_in_folder(cb["id"], sub["id"], 0)
app.render()
pump()
assert app.shown[0]["id"] == sub["id"]
app.sel_id = sub["id"]
app._highlight_selection()
pump()
shot("cm39_subfolder_first")
n_pop = len(popups)
app.card_right_click(ev(tx, ty), sub["id"])
assert len(popups) == n_pop + 1 and "Нова підпапка…" in popups[-1].labels()
tx, ty = app._cards[sub["id"]].winfo_rootx() + 40, app._cards[sub["id"]].winfo_rooty() + 40
app._drag_press(ev(tx, ty), sub["id"])
app._drag_release(ev(tx, ty))              # звичайний клік по картці — відкрити
pump()
assert app.view == sub["id"] and app.title_lbl.cget("text") == "Chargebacks / Refunds"
app.back_to_folders()
assert app.view == cb["id"] and app.page == "records", "«Назад» з підпапки — до батьківської"
app.back_to_folders()
assert app.page == "folders"
# злиття: як підпапку
app.show_category_menu(5, 5, cards["id"])
merge = popups[-1].sub("Об'єднати з папкою / перенести")
one = merge.sub("Chargebacks")
one.invoke(one.labels()[0])
pump()
assert preset.category(cards["id"])["parent"] == cb["id"] and cards["id"] not in app._row_objs
app.select_category(cb["id"])
pump()
shot("cm39_subfolders")
# злиття: лише записи
asked.clear()
app._merge_menu(cards["id"]).sub("Chargebacks").invoke("Лише записи — перенести в «Chargebacks» (без підпапки)")
pump()
assert asked and preset.category(cards["id"]) is None
assert sorted(s["text"] for s in preset.category(cb["id"])["snippets"]) == ["Cards added.", "Same text"], \
    preset.category(cb["id"])["snippets"]
app.back_to_folders()
print("5 subfolders OK")

# ---- 6. способи виклику й автозапуск ------------------------------------------------------------------------
app.set_hotkey_specs(["ctrl+alt+c", "mouse4", "ctrl+mouse5", "f9"])
assert settings["hotkey"] == "ctrl+alt+c" and settings["hotkeys"] == ["mouse4", "ctrl+mouse5"]
assert app.hotkey_specs() == ["ctrl+alt+c", "mouse4", "ctrl+mouse5"]
dlg = cm.HotkeysDialog(app, app.hotkey_specs())
pump(400)
shot("cm39_hotkeys")
dlg.record(1)
assert not dlg.take(0, vk=ord("A")), "звичайна літера без Ctrl/Alt/Win — не можна"
assert dlg.rec == 1
dlg._key_press(SimpleNamespace(keysym="Control_L", state=0, keycode=17))
dlg._key_press(SimpleNamespace(keysym="q", state=0x4 | 0x1, keycode=ord("Q")))
assert dlg.specs[1] == "ctrl+shift+q" and dlg.rec is None, dlg.specs
dlg.record(0)
dlg._mouse_q.put((0, 5))
pump(150)
assert dlg.specs == ["mouse5", "ctrl+shift+q", "ctrl+mouse5"], dlg.specs
dlg.record(2)
dlg._on_esc()
assert dlg.rec is None and dlg.winfo_exists(), "Esc скасовує лише запис"
dlg.set_spec(2, "")
dlg.ok()
assert dlg.result == ["mouse5", "ctrl+shift+q"]
started, stopped = [], []


class FakeListener:
    def __init__(self, events=None):
        self.spec = None

    def start(self, spec):
        self.spec = spec
        started.append(spec)
        return spec != "ctrl+alt+c"                 # «зайнята іншою програмою»

    def stop(self):
        stopped.append(self.spec)


real_listener, real_main = cm.HotkeyListener, app.hotkeys
cm.HotkeyListener, app.hotkeys = FakeListener, FakeListener()
app.set_hotkey_specs(["ctrl+alt+c", "mouse4"])
assert started == ["ctrl+alt+c", "mouse4"] and app.hotkey_ok and app.hotkey_busy == ["ctrl+alt+c"]
app._stop_hotkeys()
assert "mouse4" in stopped and app.extra_hotkeys == []
cm.HotkeyListener, app.hotkeys = real_listener, real_main
calls = []
cm.autostart_set = lambda on: (calls.append(on), True)[1]
app.set_autostart(True)
assert calls == [True] and settings["autostart"] and app.v_autostart.get()
app.set_autostart(False)
assert not settings["autostart"]
print("6 triggers and autostart OK")

# ---- 7. вікно «Останні копіпасти» ---------------------------------------------------------------------------
app.forget_recent()
for t in ("третя", "друга копіпаста", "найновіша"):
    app.note_recent(t)
app._app_active = lambda: True
app.set_overlay_stay(True)                         # типово: лишається й тоді, коли відкрита програма
app.set_overlay(True)
pump()
top_ = app.overlay.top
app._sync_overlay()
assert app.overlay.visible and app.overlay.top is top_ and top_.winfo_viewable()
app.set_overlay(False)
app.set_overlay_stay(False)
app.set_overlay(True)
assert app.overlay is None or not app.overlay.visible, "поки ви в програмі — вікна немає"
app._app_active = lambda: False
app._sync_overlay()
pump(300)
ov = app.overlay
texts = lambda: [p["text"].get("1.0", "end-1c") for p in ov.panes]  # noqa: E731
assert ov.visible and ov.top.winfo_viewable() and texts() == ["найновіша", "друга копіпаста"], texts()
assert ov.top.overrideredirect(), "без кнопок Windows — згорнути не можна"
app.set_overlay_count(3)
pump()
assert texts() == ["найновіша", "друга копіпаста", "третя"]
app.copy_to_clipboard("щойно використана")
pump(200)
assert texts()[0] == "щойно використана", texts()
ov.swap(0, 2)
pump()
assert ov.order() == [2, 1, 0] and texts()[2] == "щойно використана"
t = ov.top
ov._drag = None
x0, y0, w0, h0 = t.winfo_x(), t.winfo_y(), t.winfo_width(), t.winfo_height()
ov._move_press(ev(x0 + 20, y0 + 10))
ov._move_motion(ev(x0 - 280, y0 - 190))
ov._save_geometry()
assert (t.winfo_x(), t.winfo_y()) == (x0 - 300, y0 - 200), (t.winfo_x(), t.winfo_y(), x0, y0)
ov._size_press(SimpleNamespace(x=w0 - 2, y=h0 - 2, x_root=500, y_root=500))
ov._size_motion(ev(600, 590))
ov._save_geometry()
assert (t.winfo_width(), t.winfo_height()) == (w0 + 100, h0 + 90)
assert settings["overlay_geom"] == f"{w0 + 100}x{h0 + 90}+{x0 - 300}+{y0 - 200}", settings["overlay_geom"]
pump()
ov.body.sash_place(0, 1, 160)
pump(80)
ov._save_sizes()
sizes = settings["overlay_sizes"]
assert len(sizes) == 3 and abs(sum(sizes) - 1) < 0.01 and sizes[0] > sizes[1]
shot("cm39_overlay")
app._app_active = lambda: True
app._sync_overlay()
assert not ov.visible, "перейшли в програму — вікно сховалось"
app._app_active = lambda: False
app._sync_overlay()
pump(200)
assert ov.visible and t.winfo_width() == w0 + 100, "розмір і місце збережено"
now = [p["frame"].winfo_height() for p in ov.panes]
assert abs(now[0] / sum(now) - sizes[0]) < 0.05, (now, sizes, ov.body.winfo_height())
# жодних підписів: лише тексти, «Copy», ⚙ і куток; синього немає; рядок тексту видно в кожній комірці
def labels(w):
    out = [w.cget("text")] if w.winfo_class() == "Label" else []
    return out + [t_ for c_ in w.winfo_children() for t_ in labels(c_)]
def line_seen(p_):
    p_["text"].update_idletasks()
    x_, y_, w_, h_ = p_["text"].bbox("1.0")
    return y_ + h_ <= p_["text"].winfo_height() and p_["text"].winfo_height() >= ov.font.metrics("linespace")
assert set(labels(ov.top)) <= {"", "⚙", "◢", "Copy"}, labels(ov.top)
assert ov.outer.cget("bg") == ov.GRAY and ov.panes[0]["btn"].cget("bg") != app.col(cm.ACCENT)
for horiz_ in (False, True):
    app.set_overlay_horizontal(horiz_)
    for px_ in (14, 32):
        ov._set("overlay_font", px_)
        settings["overlay_sizes"] = []
        ov._size_press(SimpleNamespace(x=1, y=1, x_root=500, y_root=500), "s")
        ov._size_motion(ev(500, -900))             # стиснути до краю
        ov._drag = None
        pump()
        assert all(line_seen(p_) for p_ in ov.panes), (horiz_, px_, t.geometry())
ov._set("overlay_font", 14)
app.set_overlay_horizontal(False)
ov._size_press(SimpleNamespace(x=1, y=1, x_root=500, y_root=500), "s")
ov._size_motion(ev(500, 500 + 120))
ov._drag = None
pump()
shot("cm42_overlay_gray")
# клік по полю комірки під кнопкою й по самій кнопці — копіює; «✓» на мить
for w_, k_ in (("frame", 1), ("btn", 2)):
    p_ = next(p_ for p_ in ov.panes if p_["n"] == k_)
    f_ = p_[w_]
    want_ = p_["value"]
    at_ = dict(x=f_.winfo_width() - 4, y=f_.winfo_height() - 4, rootx=f_.winfo_rootx() + f_.winfo_width() - 4,
               rooty=f_.winfo_rooty() + f_.winfo_height() - 4)
    f_.event_generate("<ButtonPress-1>", **at_)
    f_.event_generate("<ButtonRelease-1>", **at_)
    assert clipboard() == want_ and p_["btn"].cget("text") == "✓", (w_, clipboard(), want_)
    ov._frozen = None
    pump()
b_ = ov.panes[0]["text"]
want_ = ov.panes[0]["value"][:6]
end_ = b_.bbox("1.6")
b_.event_generate("<ButtonPress-1>", x=b_.bbox("1.0")[0] + 1, y=end_[1] + 5)      # рухів миші не було зовсім — лише відпускання
b_.event_generate("<ButtonRelease-1>", x=end_[0] + 1, y=end_[1] + 5)
assert clipboard() == want_, (clipboard(), want_)
ov._frozen = None
pump()
ov._set("overlay_frame", "#ffffff")
pump()
assert ov.outer.cget("bg") == "#ffffff" and ov.panes[0]["frame"].cget("highlightbackground") != "#ffffff"
shot("cm42_overlay_white")
ov._set("overlay_frame", "")
app.set_overlay_horizontal(True)
pump()
assert ov.panes[0]["frame"].winfo_rooty() == ov.panes[1]["frame"].winfo_rooty()
assert ov.panes[0]["text"].cget("bg") == app.col(cm.CARD), "типово — білий фон"
ov.toggle_tools()
pump()
ov._set("overlay_tint", cm.PALETTE[2])
pump()
assert ov.panes[0]["text"].cget("bg") != app.col(cm.CARD) and ov.tools is not None
ov._set("overlay_bold", False)
ov._set("overlay_ink", cm.PALETTE[3])
ov._set("overlay_font", 20)
pump()
assert ov.font.actual("weight") == "normal" and ov.panes[0]["text"].cget("fg") == cm.PALETTE[3]
ov._set("overlay_bold", True)
ov._set("overlay_ink", "")
pump()
assert ov.font.actual("weight") == "bold" and all(b.winfo_ismapped() for b in ov.inks + ov.swatches + ov.frames + [ov.bold_btn])
assert max(b.winfo_rootx() + b.winfo_width() for b in ov.inks + ov.swatches + ov.frames) <= ov.top.winfo_rootx() + ov.top.winfo_width()
shot("cm39_overlay_tools")
ov.copy(1)
assert clipboard() == app.recent[0]["text"]
ov.copy(0, "шматок")
assert clipboard() == "шматок"
# швидкий рух: до відпускання кнопки подій руху не було зовсім — вікно однаково там, де курсор
p0 = ov.top.winfo_x(), ov.top.winfo_y()
ov.bar.event_generate("<ButtonPress-1>", x=5, y=5)
ov.bar.event_generate("<ButtonRelease-1>", x=-35, y=-25)
pump()
assert (ov.top.winfo_x(), ov.top.winfo_y()) == (p0[0] - 40, p0[1] - 30), (p0, ov.top.geometry())
# подвійний клік копіює ТЕ САМЕ (порядок «останніх» уже змінився, але комірка — та сама)
ov.top.event_generate("<Motion>", warp=True, x=40, y=60)
pump()
ov.refresh()
second = ov.panes[[p_["n"] for p_ in ov.panes].index(1)]["value"]
ov.copy(1)
ov.copy(1)
ov.refresh()
ov.copy(1)
assert clipboard() == second and app.recent[0]["text"] == second, (clipboard(), second)
ov._frozen = None
app.set_overlay(False)
assert app.overlay is None
del app._app_active
print("7 overlay OK")

# ---- 8. пам'ять про все — у файлі пресета й налаштувань ------------------------------------------------------
s2 = Settings(settings.path)
assert s2["overlay_count"] == 3 and s2["hotkeys"] == ["mouse4"] and s2["overlay_horizontal"] is True
assert winsys.autostart_command().endswith("--minimized") or winsys.autostart_command().endswith('--minimized"')
errors = os.path.join(app.log_dir, "error.log")
assert not os.path.exists(errors), open(errors, encoding="utf-8").read()[-3000:]

# ---- 8. завіса не лишається, поки відкрите вікно вибору; кліки під завісою пропускаються ---------------------
class FakeCurtain:
    log = []
    def up(self, *a):
        self.log.append("up")
        return True
    def down(self):
        self.log.append("down")
    def wait(self):
        pass
fc, app.curtain, app.SMOOTH = app.curtain, FakeCurtain(), True
seen = []
def in_dialog():
    seen.append((list(FakeCurtain.log), app._still))
    for w_ in root.winfo_children():
        if isinstance(w_, cm._Dialog):
            w_.cancel()
root.focus_force()
pump()
with app.still():
    assert app._still and FakeCurtain.log == ["up"]
    before_ = app._drag
    app._drag_press(ev(5, 5), "нема")
    assert app._drag is None, "клік під завісою пропущено"
    root.after(300, in_dialog)
    cm._Dialog.run(cm.TextDialog(app, "Перевірка", "Текст:"))       # справжній run, а не підміна вище
assert seen and seen[0] == (["up", "down"], False), seen
assert FakeCurtain.log == ["up", "down"] and not app._still
app.curtain, app.SMOOTH = fc, os.name == "nt"
print("8 curtain and dialogs OK")

# ---- 9. вихід: збій одного кроку не лишає програму жити ---------------------------------------------------------
app.hotkeys.stop = lambda: 1 / 0
app._report_exception = lambda *a: None
app.quit()
try:
    root.winfo_exists()
    raise SystemExit("вікно лишилось після виходу")
except tk.TclError:
    pass
print("9 quit OK")
print("V39 CHECKS OK")
