"""Headless-смоук єдиної моделі варіантів (аппенди ⇄ конструктор), вигляду «Список (як аппенди)» і спільних
(крос-копіпастних) варіантів. Потрібен дисплей і customtkinter:

    xvfb-run -a -s "-screen 0 1920x1080x24" python smoke_variants.py

Керує справжнім App з тимчасовою текою даних (як smoke_ui.py). Наприкінці друкує «VARIANTS CHECKS OK».
Не підхоплюється unittest discovery (ім'я не починається з test).
"""
import os
import queue
import sys
import tempfile
import time
import traceback
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import customtkinter as ctk  # noqa: E402
import tkinter as tk  # noqa: E402

import clipboard_manager as cm  # noqa: E402
from formats import clean_v2, strip_ids  # noqa: E402
from store import History, Preset, Settings, open_startup_preset  # noqa: E402

tmp = tempfile.mkdtemp()
data_dir = os.path.join(tmp, "data")
os.makedirs(data_dir)
settings = Settings(os.path.join(data_dir, "settings.json"))
settings["folder_first"] = False
settings["autohide"] = False
preset, _warn = open_startup_preset(settings, data_dir)
history = History(os.path.join(data_dir, "clipboard_history.json"))
root = ctk.CTk()
app = cm.App(root, preset, history, settings, queue.Queue(), use_hotkey=False, use_tray=False)
root.geometry("1180x660+0+0")
app.hotkey_ok = True
popups = []
cm.PopupMenu.show = lambda self, *a, **k: popups.append(self.model)
errors = []


def pump(ms=300):
    end = time.time() + ms / 1000
    while time.time() < end:
        root.update()
        time.sleep(0.02)


def guard(fn):
    """Помилка всередині модального вікна не повинна його «повісити»: записуємо й закриваємо вікно."""
    def run():
        try:
            fn()
        except Exception:                          # noqa: BLE001
            errors.append(traceback.format_exc())
            print(errors[-1], flush=True)
            for w in root.winfo_children():
                if isinstance(w, cm._Dialog):
                    w.destroy()
    return run


def open_dlg(cls):
    return [w for w in root.winfo_children() if isinstance(w, cls) and w.winfo_exists()][-1]


def show(cat_id):
    app.render()
    app.flush_render()
    app.select_category(cat_id)
    app.flush_render()
    pump(150)


def snip(sid):
    return app.preset.find_snippet(sid)[1]


def menu_labels(model):
    return model.labels()


def check():
    assert not errors, "\n".join(errors)


app.show_window()
pump(300)
cat = app.preset.add_category("Варіанти")

# ---- 1. конструктор у вигляді «Список (як аппенди)»: «⋯» → «Вигляд вибору» --------------------------------------------
ROOT = "Blacklisted due to TOS Violation,"
c1 = app.preset.add_snippet(cat["id"], ROOT, ctor={"options": [
    {"text": ROOT + " Third-party payments"},
    {"text": ROOT + " Creator Match", "children": [{"text": ROOT + " Creator Match (second)"}]},
    {"text": ROOT + " Falsifying IV Data", "color": "#107c10"},
    {"text": ROOT + " Massive amount of chargebacks"}]})
show(cat["id"])
app.show_menu(3, 3, c1["id"])
labs = menu_labels(popups[-1])
assert "Вигляд вибору" in labs and "Перетворити на аппенди" in labs and "Спільні варіанти" in labs, labs
assert popups[-1].sub("Вигляд вибору").item("Плитки").checked, "конструктор — типово плитки"
popups[-1].sub("Вигляд вибору").invoke("Список (як аппенди)")
pump(100)
assert snip(c1["id"])["view"] == "list"
assert Preset.open(app.preset.path).find_snippet(c1["id"])[1]["view"] == "list", "вигляд зберігається у файлі"
log = {}


def list_flow():
    d = open_dlg(cm.CtorDialog)
    d.update()
    assert d.display == "list" and d.COLS == 1
    labels = [lbl.cget("text") for _f, lbl, _b, _h in d.rows]
    assert labels == ["●  Third-party payments", "▶  Creator Match", "●  Falsifying IV Data",
                      "●  Massive amount of chargebacks"], labels
    assert len(d.rows) == 4, "у списку немає плитки None — замість неї «Копіювати зараз»"
    fr0 = d.rows[0][0]
    assert fr0.winfo_width() > d.list.winfo_width() * 0.8, "рядки — на всю ширину"
    assert d.rows[0][2] == cm.tint(cm.V2_COLORS["end"], 0.22, 0.34), "світло-зелений рядок, як аппенди"
    assert d.rows[2][2] == cm.tint("#107c10", 0.22, 0.34), "власний колір конструкта — і в списку"
    # підсвічений рядок — темніший (як на знімку)
    assert fr0.cget("fg_color") == d.rows[0][3]
    d._hl(d.COLS)                                    # ↓ — наступний рядок
    assert d.hl == 1 and d.rows[1][0].cget("fg_color") == d.rows[1][3] and d.rows[0][0].cget("fg_color") == d.rows[0][2]
    d._activate(d.hl)                                # ▶ — наступний крок
    assert len(d.stack) == 2
    log["step2"] = [lbl.cget("text") for _f, lbl, _b, _h in d.rows]
    d.back()
    d.toggle_view()                                  # кнопка у вікні: список → плитки (і запам'ятовується)
    assert d.display == "tiles" and d.COLS == 3 and len(d.rows) == 5
    assert [lbl.cget("text") for _f, lbl, _b, _h in d.rows][0] == "Third-party payments"
    d.toggle_view()
    d.update()
    d.rows[3][1].event_generate("<Button-1>", x=5, y=5)


root.after(400, guard(list_flow))
app.copy_item(c1["id"])
pump(200)
check()
assert log["step2"] == ["●  (second)"], log
assert root.clipboard_get() == ROOT + " Massive amount of chargebacks", root.clipboard_get()
assert snip(c1["id"])["view"] == "list"


# правий клік у списку — скопіювати й згорнути
def right_flow():
    d = open_dlg(cm.CtorDialog)
    d.update()
    d.rows[0][1].event_generate("<Button-3>", x=5, y=5)


root.after(400, guard(right_flow))
app.copy_item(c1["id"])
pump(300)
check()
assert root.clipboard_get() == ROOT + " Third-party payments" and app._hidden, "ПКМ — скопіювати й згорнути"
app.show_window()
pump(300)
print("1 constructor as list (like appends), keyboard, right click, view toggle OK")

# ---- 2. аппенди ⇄ конструктор через «⋯» — без втрат, вибір дає той самий текст ----------------------------------------
V2 = {"options": [
    {"text": "оранжевий", "kind": "group", "join": True, "children": [
        {"text": "рожевий", "kind": "group", "children": [{"text": "глибокий"}]}, {"text": "синій"}]},
    {"text": "червоний", "kind": "addon", "on": True},
    {"text": "лише відкриває", "kind": "group", "join": False, "children": [{"text": "кінець"}]},
    {"text": "зелений", "color": "#0f6cbd", "label": "Зел."}]}
a2 = app.preset.add_snippet(cat["id"], "Основний текст", V2)
orig = strip_ids(snip(a2["id"])["v2"])
show(cat["id"])


def pick_flow(texts):
    def run():
        d = open_dlg(cm.CtorDialog)
        for t in texts:
            d.update()
            i = next(k for k, (_f, lbl, _b, _h) in enumerate(d.rows) if lbl.cget("text").endswith(t))
            d._activate(i)
    return run


root.after(400, guard(pick_flow(["оранжевий", "рожевий", "глибокий"])))
app.copy_item(a2["id"])
pump(200)
check()
before = root.clipboard_get()
assert before == "Основний текст оранжевий рожевий глибокий червоний", before
app.show_menu(3, 3, a2["id"])
assert "Перетворити на конструктор" in menu_labels(popups[-1]), menu_labels(popups[-1])
popups[-1].invoke("Перетворити на конструктор")
pump(100)
s2 = snip(a2["id"])
assert "v2" not in s2 and s2["ctor"]["options"][0]["text"] == "Основний текст оранжевий", s2
assert s2["view"] == "list", "вигляд не змінюється: аппенди лишаються списком"
assert s2["ctor"]["options"][1].get("addon") and s2["ctor"]["options"][2].get("pass")
root.after(400, guard(pick_flow(["оранжевий", "рожевий", "глибокий"])))
app.copy_item(a2["id"])
pump(200)
check()
assert root.clipboard_get() == before, ("той самий результат після перетворення", root.clipboard_get())
# прохідна група й ◆ галочка в плитках
app.preset.set_snippet_view(a2["id"], "tiles")
show(cat["id"])


def tiles_flow():
    d = open_dlg(cm.CtorDialog)
    d.update()
    labels = [lbl.cget("text") for _f, lbl, _b, _h in d.rows]
    assert labels == ["оранжевий", "✓ червоний", "лише відкриває", "Зел.", "None — залишити як є і скопіювати"], labels
    d._activate(1)                                   # ◆ галочку знято
    assert d.rows[1][1].cget("text") == "◆ червоний" and d.preview.get("1.0", "end-1c") == "Основний текст"
    d._activate(2)                                   # прохідна група — без власного тексту
    assert d.preview.get("1.0", "end-1c") == "Основний текст" and len(d.stack) == 2
    d._activate(0)


root.after(400, guard(tiles_flow))
app.copy_item(a2["id"])
pump(200)
check()
assert root.clipboard_get() == "Основний текст кінець", root.clipboard_get()
app.show_menu(3, 3, a2["id"])
popups[-1].invoke("Перетворити на аппенди")
pump(100)
s2 = snip(a2["id"])
assert "ctor" not in s2 and strip_ids(s2["v2"]) == orig, ("назад без втрат", strip_ids(s2["v2"]), orig)
print("2 appends <-> constructor via ⋯ menu (lossless, same output, addons/pass in tiles) OK")

# ---- 3. спільні (крос-копіпастні) варіанти: позначити в редакторі → з'являються в іншому записі → зміни всюди -----------
A = app.preset.add_snippet(cat["id"], "Card blocked.", ctor={"options": [
    {"text": "Card blocked. Reason fraud", "children": [{"text": "Card blocked. Reason fraud by user"}]},
    {"text": "Card blocked. Other"}]})
B = app.preset.add_snippet(cat["id"], "User banned.", {"options": [{"text": "Spam", "kind": "end"}]})
show(cat["id"])
saved_link_run = cm.SharedLinkDialog.run
cm.SharedLinkDialog.run = lambda self: (self.destroy(), self.chosen() | {B["id"]})[1]


def share_flow():
    d = open_dlg(cm.CtorEditDialog)
    d.update()
    node = d.current()[0]
    m = cm._share_menu(d, node, False, d.rebuild)
    assert m.entrycget(0, "label").startswith("Зробити спільним"), m.entrycget(0, "label")
    m.invoke(0)
    assert node.get("shared") and d.share_links[node["shared"]] == {A["id"], B["id"]}, d.share_links
    d.accept()


root.after(400, guard(share_flow))
app.on_edit_ctor(A["id"])
pump(100)
check()
cm.SharedLinkDialog.run = saved_link_run
sid = snip(A["id"])["ctor"]["options"][0]["shared"]
assert app.preset.shared(sid)["node"]["text"] == "Reason fraud"
vb = snip(B["id"])["v2"]["options"]
assert [n["text"] for n in vb] == ["Spam", "Reason fraud"] and vb[1]["shared"] == sid, vb
assert vb[1]["children"][0]["text"] == "by user", "у аппендах — шматки від стовбура"
assert sorted(app.preset.shared_usage(sid)) == sorted([A["id"], B["id"]])


# редагуємо спільний варіант у записі B (аппенди) → змінюється й у A (конструктор)
def edit_b():
    d = open_dlg(cm.V2OptionsDialog)
    d.update()
    node = next(n for n in d.current() if n.get("shared"))
    node["text"] = "Reason FRAUD"
    d.open_group(node)
    d.add()
    d.current()[-1]["text"] = "twice"
    d.up()
    d.accept()


root.after(400, guard(edit_b))
app.on_edit_appends(B["id"])
pump(100)
check()
oa = snip(A["id"])["ctor"]["options"][0]
assert oa["text"] == "Card blocked. Reason FRAUD" and oa["shared"] == sid, oa
assert [c["text"] for c in oa["children"]] == ["Card blocked. Reason FRAUD by user", "Card blocked. Reason FRAUD twice"], oa
# у виборі A — нові продовження
root.after(400, guard(pick_flow(["Reason FRAUD", "twice"])))
app.copy_item(A["id"])
pump(200)
check()
assert root.clipboard_get() == "Card blocked. Reason FRAUD twice", root.clipboard_get()
# «⋯» → «Спільні варіанти»: додати до третього запису; бібліотека в пресеті зберігається
C = app.preset.add_snippet(cat["id"], "Plain record")
show(cat["id"])
app.show_menu(3, 3, C["id"])
sm = popups[-1].sub("Спільні варіанти")
lab = next(x for x in sm.labels() if "Reason FRAUD" in x)
sm.invoke(lab)
pump(100)
sc = snip(C["id"])
assert sc["ctor"]["options"][0]["text"] == "Plain record Reason FRAUD" and sc["ctor"]["options"][0]["shared"] == sid, sc
disk = Preset.open(app.preset.path)
assert strip_ids(disk.shared_variants) == strip_ids(app.preset.shared_variants) and len(disk.shared_usage(sid)) == 3
# відв'язати в одному записі — в інших лишається
app.preset.unlink_shared(C["id"], sid)
assert "ctor" not in snip(C["id"]) and len(app.preset.shared_usage(sid)) == 2
# бібліотека: «Видалити» прибирає з усіх записів
lib = cm.SharedLibraryDialog(app)
lib.update()
assert len(lib.list.winfo_children()) == 1
lib.delete(sid)
lib.ok()
assert not app.preset.shared_variants and [n["text"] for n in snip(B["id"])["v2"]["options"]] == ["Spam"]
assert [n["text"] for n in snip(A["id"])["ctor"]["options"]] == ["Card blocked. Other"]
print("3 shared variants: mark in editor, link records, edit in one -> all, ⋯ add, library delete OK")

# ---- 4. діалог запису: «⇅» переносить варіанти між системами, вигляд вибору ---------------------------------------------
sd = cm.SnippetDialog(app, "Ред", "Основний текст", cat["id"], clean_v2(V2), None)
assert sd.view_btn.cget("text") == "Вибір: список" and sd.conv_btn.cget("state") == "normal"
sd.convert()
assert sd.ctor_var.get() and not sd.v2_var.get() and sd.ctor and not sd.v2 and sd.view == "list"
sd.toggle_view()
assert sd.view == "tiles" and sd.view_btn.cget("text") == "Вибір: плитки"
sd.convert()
assert strip_ids(clean_v2(sd.v2)) == strip_ids(clean_v2(V2))
sd.destroy()
# редактор аппендів: варіанти через буфер — сумісні з конструктором
ed = cm.V2OptionsDialog(app, clean_v2(V2), main="Основний текст")
ed.copy_variants()
assert root.clipboard_get().startswith(cm.CTOR_CLIP_MARK) and "Скопійовано" in ed.note.cget("text")
ce = cm.CtorEditDialog(app, "Інший стовбур.", None)
ce.paste_variants()
assert ce.current()[0]["text"] == "Інший стовбур. оранжевий" and ce.current()[1].get("addon"), ce.current()
ce.cancel()
ed.cancel()
print("4 snippet dialog convert/view + clipboard variants across systems OK")

# зміна тексту конструкта переходить у його продовження (інакше спільна гілка понесла б чужий текст в інші записи)
ed_ = cm.CtorEditDialog(app, "S", {"options": [{"id": "p", "text": "S one", "children": [{"id": "k", "text": "S one two"}]}]})
ed_.root_opts[0]["text"] = "S uno"
ed_.accept()
assert ed_.result["options"][0]["children"][0]["text"] == "S uno two", ed_.result
print("VARIANTS CHECKS OK")
os._exit(0)
