import json
import os
import socket
import tempfile
import threading
import time
import unittest
from unittest import mock

import store

from store import (History, Preset, PresetError, Settings, default_preset_path, history_path,
                   migrate_legacy, open_startup_preset)
from formats import (append_result, apply_format, format_actions, format_cards_added, format_link_user,
                     join_values)
from winsys import acquire_single_instance, hotkey_label, parse_hotkey


class TmpCase(unittest.TestCase):
    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.dir = self._d.name

    def tearDown(self):
        self._d.cleanup()

    def p(self, *parts):
        return os.path.join(self.dir, *parts)


class PresetTests(TmpCase):
    def setUp(self):
        super().setUp()
        self.path = self.p("sub", "my.preset.json")
        self.pr = Preset.open_or_create(self.path)

    def test_create_writes_file_and_name_from_filename(self):
        self.assertTrue(os.path.exists(self.path))
        self.assertEqual(self.pr.name, "my")

    def test_category_crud_and_validation(self):
        work = self.pr.add_category("  Робота  ")
        self.assertEqual(work["name"], "Робота")
        self.assertIsNone(self.pr.add_category("робота"))
        self.assertIsNone(self.pr.add_category("   "))
        self.assertTrue(self.pr.rename_category(work["id"], "Робота 2"))
        self.assertTrue(self.pr.rename_category(work["id"], "робота 2"))
        other = self.pr.add_category("Дім")
        self.assertFalse(self.pr.rename_category(other["id"], "РОБОТА 2"))
        self.assertNotEqual(work["color"], other["color"])

    def test_new_category_gets_unused_color(self):
        a, b, c = (self.pr.add_category(n) for n in "ABC")
        self.pr.delete_category(a["id"])
        d = self.pr.add_category("D")
        self.assertNotIn(d["color"], (b["color"], c["color"]))

    def test_move_category(self):
        a, b, c = (self.pr.add_category(n) for n in "ABC")
        self.pr.move_category(c["id"], -1)
        self.assertEqual([x["name"] for x in self.pr.categories], ["A", "C", "B"])
        self.pr.move_category(a["id"], -5)  # межі
        self.assertEqual(self.pr.categories[0]["name"], "A")

    def test_snippets_crud(self):
        a, b = self.pr.add_category("A"), self.pr.add_category("B")
        s1 = self.pr.add_snippet(a["id"], "one")
        self.assertEqual(self.pr.add_snippet(a["id"], "one")["id"], s1["id"])  # без дублів у категорії
        self.assertIsNotNone(self.pr.add_snippet(b["id"], "one"))               # в іншій — можна
        self.assertIsNone(self.pr.add_snippet(a["id"], "  \n"))
        self.assertIsNone(self.pr.add_snippet("nope", "x"))
        self.assertTrue(self.pr.update_snippet(s1["id"], "uno", b["id"]))
        self.assertEqual([s["text"] for s in self.pr.snippets(b["id"])], ["one", "uno"])
        self.assertFalse(self.pr.update_snippet(s1["id"], " "))
        self.assertTrue(self.pr.move_snippet(s1["id"], a["id"]))
        self.assertEqual(self.pr.count(a["id"]), 1)
        self.pr.remove_snippet(s1["id"])
        self.assertEqual(self.pr.count(a["id"]), 0)

    def test_reorder_and_search(self):
        a = self.pr.add_category("A")
        s = [self.pr.add_snippet(a["id"], t) for t in ("apple", "Banana", "cherry")]
        self.pr.reorder_snippet(s[2]["id"], -2)
        self.assertEqual([x["text"] for x in self.pr.snippets(a["id"])], ["cherry", "apple", "Banana"])
        self.assertEqual([x["text"] for x in self.pr.snippets(None, "BAN")], ["Banana"])
        self.assertEqual(self.pr.snippets(a["id"])[0]["category"], a["id"])

    def test_delete_category_removes_its_snippets(self):
        a = self.pr.add_category("A")
        self.pr.add_snippet(a["id"], "x")
        self.assertEqual(self.pr.delete_category(a["id"]), 1)
        self.assertEqual(self.pr.categories, [])

    def test_persist_roundtrip_unicode_and_reserved_formats(self):
        a = self.pr.add_category("Шаблони 🌍")
        self.pr.add_snippet(a["id"], "Привіт, світе 🌍")
        self.pr.formats.append({"id": "f2", "name": "future", "type": "from-newer-version", "color": "#112233"})
        self.pr.save()
        again = Preset.open(self.path)
        self.assertEqual(again.categories[0]["name"], "Шаблони 🌍")
        self.assertEqual(again.categories[0]["snippets"][0]["text"], "Привіт, світе 🌍")
        self.assertEqual([f["name"] for f in again.formats], ["USER", "USER 2", "Added cards", "Suspicious cards", "future"])   # невідомий формат не губиться
        with open(self.path, encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["format"], "clipboard-memory-preset")

    def test_open_rejects_garbage(self):
        for content in ("{not json", "[]", '{"foo": 1}', '{"format": "other", "categories": []}'):
            bad = self.p("bad.json")
            with open(bad, "w", encoding="utf-8") as f:
                f.write(content)
            with self.assertRaises(PresetError):
                Preset.open(bad)
        with self.assertRaises(PresetError):
            Preset.open(self.p("missing.json"))

    def test_save_as_switches_file(self):
        a = self.pr.add_category("A")
        self.pr.add_snippet(a["id"], "x")
        new = self.p("copy.preset.json")
        self.pr.save_as(new, "Копія")
        self.assertEqual(self.pr.path, new)
        self.assertEqual(Preset.open(new).name, "Копія")
        self.pr.add_snippet(a["id"], "y")           # далі пишемо вже в новий файл
        self.assertEqual(len(Preset.open(new).snippets()), 2)
        self.assertEqual(len(Preset.open(self.path).snippets()), 1)

    def test_external_change_is_picked_up_but_own_writes_are_not(self):
        a = self.pr.add_category("A")
        self.pr.add_snippet(a["id"], "mine")
        self.assertFalse(self.pr.changed_on_disk())     # власний запис не «зовнішня зміна»
        other = Preset.open(self.path)
        time.sleep(0.02)
        other.add_snippet(other.categories[0]["id"], "from outside")
        self.assertTrue(self.pr.changed_on_disk())
        self.assertTrue(self.pr.reload())
        self.assertEqual([s["text"] for s in self.pr.snippets()], ["mine", "from outside"])
        self.assertFalse(self.pr.reload())

    def test_reload_ignores_half_written_file(self):
        self.pr.add_category("A")
        time.sleep(0.02)
        with open(self.path, "w") as f:
            f.write('{"categories": [')
        self.assertFalse(self.pr.reload())
        self.assertEqual(len(self.pr.categories), 1)    # пам'ять не зіпсовано

    def test_import_merges_by_category_name(self):
        a = self.pr.add_category("Робота")
        self.pr.add_snippet(a["id"], "same")
        other = Preset.open_or_create(self.p("other.preset.json"))
        oa, ob = other.add_category("робота"), other.add_category("Нова")
        other.add_snippet(oa["id"], "same")
        other.add_snippet(oa["id"], "extra")
        other.add_snippet(ob["id"], "n1")
        self.assertEqual(self.pr.import_from(other.path), (1, 2))
        self.assertEqual([s["text"] for s in self.pr.snippets(a["id"])], ["same", "extra"])
        self.assertEqual(self.pr.import_from(other.path), (0, 0))   # повторний імпорт нічого не додає


class ColorAndRenameTests(TmpCase):
    def setUp(self):
        super().setUp()
        self.pr = Preset.open_or_create(self.p("work.preset.json"))
        self.cat = self.pr.add_category("A")
        self.s1 = self.pr.add_snippet(self.cat["id"], "one")
        self.s2 = self.pr.add_snippet(self.cat["id"], "two")

    def test_category_color_applies_to_all_its_snippets(self):
        self.assertTrue(self.pr.set_category_color(self.cat["id"], "#AA0000"))
        colors = {s["text"]: s["color"] for s in self.pr.snippets(self.cat["id"])}
        self.assertEqual(colors, {"one": "#aa0000", "two": "#aa0000"})
        new = self.pr.add_snippet(self.cat["id"], "three")           # нові записи підхоплюють колір папки
        self.assertEqual(self.pr.snippets(self.cat["id"])[-1]["color"], "#aa0000")
        self.assertIsNone(self.pr.snippets(self.cat["id"])[-1]["own_color"])

    def test_snippet_color_overrides_and_survives_folder_color_change(self):
        self.pr.set_snippet_color(self.s1["id"], "#00AA00")
        self.pr.set_category_color(self.cat["id"], "#0000ff")
        by = {s["text"]: s for s in self.pr.snippets(self.cat["id"])}
        self.assertEqual((by["one"]["color"], by["one"]["own_color"]), ("#00aa00", "#00aa00"))
        self.assertEqual((by["two"]["color"], by["two"]["own_color"]), ("#0000ff", None))
        again = Preset.open(self.pr.path)                              # збереглось у файлі
        self.assertEqual(again.snippets(self.cat["id"])[0]["own_color"], "#00aa00")
        self.pr.set_snippet_color(self.s1["id"], None)                 # скидання → знову колір папки
        self.assertEqual(self.pr.snippets(self.cat["id"])[0]["color"], "#0000ff")

    def test_invalid_colors_rejected(self):
        for bad in ("red", "#12345", "#gggggg", "", None, 5):
            self.assertFalse(self.pr.set_category_color(self.cat["id"], bad), bad)
            self.assertFalse(self.pr.set_format_color("builtin-user", bad), bad)
        self.assertFalse(self.pr.set_snippet_color(self.s1["id"], "nope"))
        self.assertFalse(self.pr.set_snippet_color("missing", "#112233"))

    def test_builtin_user_format_exists_and_color_persists(self):
        self.assertEqual([(f["name"], f["type"]) for f in self.pr.formats],
                         [("USER", "link_user"), ("USER 2", "link_user_text"),
                          ("Added cards", "cards_added"), ("Suspicious cards", "suspicious_cards")])
        self.assertTrue(self.pr.set_format_color("builtin-user", "#ff8800"))
        self.assertEqual(Preset.open(self.pr.path).format("builtin-user")["color"], "#ff8800")

    def test_old_preset_without_formats_gets_user_format(self):
        with open(self.p("old.preset.json"), "w", encoding="utf-8") as f:
            f.write('{"format": "clipboard-memory-preset", "version": 1, "categories": []}')
        self.assertEqual(Preset.open(self.p("old.preset.json")).format("builtin-user")["name"], "USER")

    def test_import_keeps_snippet_colors(self):
        other = Preset.open_or_create(self.p("o.preset.json"))
        oc = other.add_category("Нова")
        sn = other.add_snippet(oc["id"], "x")
        other.set_snippet_color(sn["id"], "#123456")
        self.pr.import_from(other.path)
        mine = next(c for c in self.pr.categories if c["name"] == "Нова")
        self.assertEqual(mine["snippets"][0]["color"], "#123456")

    def test_rename_preset_renames_file_too(self):
        old = self.pr.path
        self.assertEqual(self.pr.rename("  Робочі   копіпасти "), "Робочі копіпасти")
        self.assertEqual(self.pr.name, "Робочі копіпасти")
        self.assertEqual(os.path.basename(self.pr.path), "Робочі копіпасти.preset.json")
        self.assertFalse(os.path.exists(old))
        again = Preset.open(self.pr.path)
        self.assertEqual((again.name, len(again.snippets())), ("Робочі копіпасти", 2))
        self.assertFalse(self.pr.changed_on_disk())                    # власне перейменування не «зовнішня зміна»

    def test_rename_name_only_keeps_file(self):
        old = self.pr.path
        self.pr.rename("Інша назва", rename_file=False)
        self.assertEqual(self.pr.path, old)
        self.assertEqual(Preset.open(old).name, "Інша назва")

    def test_rename_rejects_bad_names_and_collisions(self):
        for bad in ("", "   ", '<>:"/\\|?*'):
            with self.assertRaises(PresetError):
                self.pr.rename(bad)
        Preset.open_or_create(self.p("busy.preset.json"))
        with self.assertRaises(PresetError):
            self.pr.rename("busy")
        self.assertEqual(self.pr.name, "work")                          # не змінилось
        self.assertEqual(os.path.basename(self.pr.path), "work.preset.json")

    def test_rename_strips_forbidden_filename_characters(self):
        self.pr.rename('A/B:C*D?')
        self.assertEqual(os.path.basename(self.pr.path), "ABCD.preset.json")
        self.assertEqual(self.pr.name, "A/B:C*D?")      # назва для показу лишається як ввів користувач


class OrderAndScopeTests(TmpCase):
    def setUp(self):
        super().setUp()
        self.pr = Preset.open_or_create(self.p("o.preset.json"))
        self.a, self.b, self.c = (self.pr.add_category(n) for n in ("A", "B", "C"))

    def names(self):
        return [c["name"] for c in self.pr.categories]

    def test_move_category_to_index(self):
        self.assertTrue(self.pr.move_category_to(self.c["id"], 0))
        self.assertEqual(self.names(), ["C", "A", "B"])
        self.assertTrue(self.pr.move_category_to(self.c["id"], 99))        # поза межами → в кінець
        self.assertEqual(self.names(), ["A", "B", "C"])
        self.assertFalse(self.pr.move_category_to(self.c["id"], 2))        # вже там
        self.assertFalse(self.pr.move_category_to("nope", 0))
        self.assertEqual([c["name"] for c in Preset.open(self.pr.path).categories], ["A", "B", "C"])

    def test_move_snippet_to_index_within_category(self):
        s = [self.pr.add_snippet(self.a["id"], t) for t in ("one", "two", "three")]
        self.assertTrue(self.pr.move_snippet_to(s[2]["id"], 0))
        self.assertEqual([x["text"] for x in self.pr.snippets(self.a["id"])], ["three", "one", "two"])
        self.assertTrue(self.pr.move_snippet_to(s[2]["id"], 1))
        self.assertEqual([x["text"] for x in self.pr.snippets(self.a["id"])], ["one", "three", "two"])
        self.assertFalse(self.pr.move_snippet_to("nope", 0))

    def test_move_formats(self):
        ids = [f["id"] for f in self.pr.formats]
        base = ["builtin-user", "builtin-user2", "builtin-added-cards", "builtin-suspicious-cards"]
        self.assertEqual(ids, base)
        self.assertTrue(self.pr.move_format("builtin-user2", -1))
        self.assertEqual([f["id"] for f in self.pr.formats],
                         ["builtin-user2", "builtin-user", "builtin-added-cards", "builtin-suspicious-cards"])
        self.assertTrue(self.pr.move_format_to("builtin-user2", 1))
        self.assertEqual([f["id"] for f in self.pr.formats], base)
        self.assertFalse(self.pr.move_format("builtin-user", -1))          # вже перший
        self.assertEqual([f["id"] for f in Preset.open(self.pr.path).formats], base)

    def test_formats_visibility_per_folder(self):
        sl = self.pr.add_category("  suspicious LOGIN ")                    # назва без урахування регістру
        in_login = [f["name"] for f in self.pr.formats_for(sl["id"])]
        self.assertEqual(in_login, ["USER", "USER 2", "Added cards"])
        everywhere = ["USER", "USER 2"]
        self.assertEqual([f["name"] for f in self.pr.formats_for(self.a["id"])], everywhere)
        self.assertEqual([f["name"] for f in self.pr.formats_for(None)], everywhere)   # історія буфера
        sc = self.pr.add_category("Suspicious cards")
        self.assertEqual([f["name"] for f in self.pr.formats_for(sc["id"])], everywhere + ["Suspicious cards"])
        self.pr.rename_category(sl["id"], "Інша")
        self.assertEqual([f["name"] for f in self.pr.formats_for(sl["id"])], ["USER", "USER 2"])

    def test_old_preset_gets_added_cards_format(self):
        with open(self.p("old.preset.json"), "w", encoding="utf-8") as f:
            f.write('{"format": "clipboard-memory-preset", "version": 1, "categories": [], '
                    '"formats": [{"id": "builtin-user", "name": "USER", "type": "link_user", "color": "#ff0000"}]}')
        pr = Preset.open(self.p("old.preset.json"))
        self.assertEqual([f["name"] for f in pr.formats], ["USER", "USER 2", "Added cards", "Suspicious cards"])
        self.assertEqual(pr.format("builtin-user")["color"], "#ff0000")    # власний колір не затирається


class FormatTests(unittest.TestCase):
    def test_cards_added_examples_from_the_spec(self):
        f = format_cards_added
        self.assertEqual(f("1245, 1245, 3121, 2433"),
                         "Cards 1245, 1245, 3121, 2433 were added during suspicious login.")
        self.assertEqual(f("1245 1231 236532, 3256"),
                         "Cards 1245, 1231, 236532, 3256 were added during suspicious login.")
        self.assertEqual(f("23465"), "Card 23465 was added during suspicious login.")
        self.assertEqual(f("1234"), "Card 1234 was added during suspicious login.")
        self.assertEqual(f("  7 \n"), "Card 7 was added during suspicious login.")
        self.assertEqual(f(""), "")
        self.assertEqual(f("без чисел"), "")

    def test_append_result_does_not_mutate_and_joins_with_space(self):
        base = "Suspicious login confirmed. Unsolicited charges were refunded."
        res = format_cards_added("1234")
        self.assertEqual(append_result(base, res), base + " Card 1234 was added during suspicious login.")
        self.assertEqual(append_result(base + "  \n", res), base + " " + res)    # хвостові пробіли не дублюються
        self.assertEqual(append_result("", res), res)

    def test_join_values_and_actions(self):
        self.assertEqual(join_values(["1242", "1234", "5466", "2345"]), "1242, 1234, 5466, 2345")
        self.assertEqual(join_values([" a ", "", "  ", "b"]), "a, b")
        self.assertEqual(join_values([]), "")
        self.assertEqual(format_actions("cards_added"), ("copy", "append"))
        self.assertEqual(format_actions("link_user"), ("copy",))
        self.assertEqual(format_actions("unknown"), ("copy",))
        self.assertEqual(apply_format("cards_added", "9"), "Card 9 was added during suspicious login.")


    def test_user_format_examples_from_the_spec(self):
        f = format_link_user
        self.assertEqual(f("12334512"), "{LINK:USER:12334512:E}")
        self.assertEqual(f("123123 325413 1232154"),
                         "{LINK:USER:123123:E}, {LINK:USER:325413:E}, {LINK:USER:1232154:E}")
        self.assertEqual(f("1242145, 125412412 51325"),
                         "{LINK:USER:1242145:E}, {LINK:USER:125412412:E}, {LINK:USER:51325:E}")
        self.assertEqual(f("53125, 1254125, 12634634, 26243423"),
                         "{LINK:USER:53125:E}, {LINK:USER:1254125:E}, {LINK:USER:12634634:E}, {LINK:USER:26243423:E}")
        self.assertEqual(f("User#12312421"), "{LINK:USER:12312421:E}")
        self.assertEqual(f("User#12312421, User#23414132, User#1254124365"),
                         "{LINK:USER:12312421:E}, {LINK:USER:23414132:E}, {LINK:USER:1254124365:E}")
        self.assertEqual(f("User#7876976 User#67976, User#67987690"),
                         "{LINK:USER:7876976:E}, {LINK:USER:67976:E}, {LINK:USER:67987690:E}")
        self.assertEqual(f("123, User#45312  23512"),
                         "{LINK:USER:123:E}, {LINK:USER:45312:E}, {LINK:USER:23512:E}")

    def test_user_format_robustness(self):
        f = format_link_user
        self.assertEqual(f("  1\n2\r\n\t3 ,, 4;5  "), ", ".join("{LINK:USER:%d:E}" % n for n in range(1, 6)))
        self.assertEqual(f("user#007"), "{LINK:USER:007:E}")            # ведучі нулі зберігаються
        self.assertEqual(f(""), "")
        self.assertEqual(f("немає чисел, User#"), "")
        self.assertEqual(f(None), "")

    def test_apply_format_dispatch(self):
        self.assertEqual(apply_format("link_user", "5"), "{LINK:USER:5:E}")
        self.assertEqual(apply_format("unknown", "5"), "")


class HistoryTests(TmpCase):
    def test_add_dedupe_trim_persist(self):
        h = History(self.p("soon.json"))
        h.lazy = True
        h.add("фоновий запис")
        h.flush_soon()
        h.add("ще один")
        h.flush()                                  # чекає на фоновий і дописує решту
        self.assertEqual([i["text"] for i in History(self.p("soon.json")).items], ["ще один", "фоновий запис"])
        h = History(self.p("h.json"), max_items=3)
        for t in ("a", "b", "a", "c", "d"):
            h.add(t)
        self.assertEqual([i["text"] for i in h.items], ["d", "c", "a"])
        self.assertEqual([i["text"] for i in History(self.p("h.json")).items], ["d", "c", "a"])
        self.assertIsNone(h.add("   "))
        self.assertIsNone(h.add("x" * 200_000))

    def test_view_remove_clear_and_corrupt(self):
        h = History(self.p("h.json"))
        a = h.add("Hello")
        h.add("world")
        self.assertEqual([i["text"] for i in h.view("HEL")], ["Hello"])
        h.remove(a["id"])
        self.assertEqual(len(h.items), 1)
        h.clear()
        self.assertEqual(h.items, [])
        with open(self.p("bad.json"), "w") as f:
            f.write("{oops")
        self.assertEqual(History(self.p("bad.json")).items, [])
        self.assertTrue(os.path.exists(self.p("bad.json.bak")))


class StartupTests(TmpCase):
    def test_fresh_start_creates_default_preset(self):
        s = Settings(self.p("settings.json"))
        pr, warn = open_startup_preset(s, self.dir)
        self.assertIsNone(warn)
        self.assertEqual(pr.path, default_preset_path(self.dir))
        self.assertEqual(s["preset_path"], pr.path)
        self.assertIn(pr.path, s["recent_presets"])

    def test_remembered_and_cli_preset(self):
        mine = Preset.open_or_create(self.p("mine.preset.json"))
        mine.add_category("X")
        s = Settings(self.p("settings.json"))
        pr, _ = open_startup_preset(s, self.dir, preset_arg=mine.path)
        self.assertEqual(pr.categories[0]["name"], "X")
        pr2, _ = open_startup_preset(Settings(self.p("settings.json")), self.dir)   # без аргументу — запам'ятований
        self.assertEqual(pr2.path, mine.path)

    def test_broken_custom_preset_falls_back_with_warning_and_keeps_file(self):
        bad = self.p("broken.preset.json")
        with open(bad, "w") as f:
            f.write("{nope")
        s = Settings(self.p("settings.json"))
        pr, warn = open_startup_preset(s, self.dir, preset_arg=bad)
        self.assertIn("broken.preset.json", warn)
        self.assertEqual(pr.path, default_preset_path(self.dir))
        with open(bad) as f:
            self.assertEqual(f.read(), "{nope")          # чужий файл не чіпаємо

    def test_migration_from_v2_history(self):
        legacy = {"version": 2,
                  "categories": [{"id": "c1", "name": "Робота", "color": "#d83b01"}],
                  "items": [
                      {"id": "1", "text": "newest loose", "pinned": False, "ts": 3, "category": None},
                      {"id": "2", "text": "in work 2", "pinned": False, "ts": 2, "category": "c1"},
                      {"id": "3", "text": "pinned loose", "pinned": True, "ts": 2, "category": None},
                      {"id": "4", "text": "in work 1", "pinned": False, "ts": 1, "category": "c1"},
                  ]}
        with open(self.p("history.json"), "w", encoding="utf-8") as f:
            json.dump(legacy, f)
        pr, _ = open_startup_preset(Settings(self.p("settings.json")), self.dir)
        names = [c["name"] for c in pr.categories]
        self.assertEqual(names, ["Робота", "Закріплені"])
        self.assertEqual([s["text"] for s in pr.snippets(pr.categories[0]["id"])], ["in work 1", "in work 2"])
        self.assertEqual(pr.categories[0]["color"], "#d83b01")
        self.assertEqual([s["text"] for s in pr.snippets(pr.categories[1]["id"])], ["pinned loose"])
        self.assertEqual([i["text"] for i in History(history_path(self.dir)).items], ["newest loose"])
        self.assertTrue(os.path.exists(self.p("history.json.migrated")))
        self.assertFalse(os.path.exists(self.p("history.json")))

    def test_migrate_legacy_bad_file_is_noop(self):
        with open(self.p("history.json"), "w") as f:
            f.write("{bad")
        pr = Preset.open_or_create(self.p("p.preset.json"))
        self.assertFalse(migrate_legacy(self.p("history.json"), pr, History(self.p("h.json"))))


class SettingsTests(TmpCase):
    def test_defaults_roundtrip_and_bad_types(self):
        path = self.p("settings.json")
        s = Settings(path)
        self.assertEqual(s["hotkey"], "ctrl+x")
        self.assertEqual(s["theme"], "system")
        s["hotkey"] = "ctrl+alt+v"
        self.assertEqual(Settings(path)["hotkey"], "ctrl+alt+v")
        with open(path, "w") as f:
            f.write('{"hotkey": 5, "autohide": false}')
        t = Settings(path)
        self.assertEqual(t["hotkey"], "ctrl+x")
        self.assertFalse(t["autohide"])

    def test_remember_preset_keeps_recent_unique(self):
        s = Settings(self.p("settings.json"))
        for name in ("a", "b", "a"):
            s.remember_preset(name)
        self.assertEqual(s["recent_presets"], ["a", "b"])
        self.assertEqual(Settings(self.p("settings.json"))["preset_path"], "a")
        self.assertEqual(Settings(self.p("other.json"))["recent_presets"], [])   # дефолти не спільні


class SettingsPathTests(TmpCase):
    def test_replace_preset_path_updates_current_and_recent(self):
        s = Settings(self.p("s.json"))
        s.remember_preset("/a/old.preset.json")
        s.remember_preset("/b/other.preset.json")
        s.remember_preset("/a/old.preset.json")
        s.replace_preset_path("/a/old.preset.json", "/a/new.preset.json")
        self.assertEqual(s["preset_path"], "/a/new.preset.json")
        self.assertEqual(s["recent_presets"], ["/a/new.preset.json", "/b/other.preset.json"])
        s.replace_preset_path("/b/other.preset.json", "/b/renamed.preset.json")   # поточний не чіпається
        self.assertEqual(s["preset_path"], "/a/new.preset.json")


class HotkeyTests(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_hotkey("ctrl+x"), (0x2, ord("X")))
        self.assertEqual(parse_hotkey("Ctrl+Shift+X"), (0x2 | 0x4, ord("X")))
        self.assertEqual(parse_hotkey("ctrl+alt+v"), (0x1 | 0x2, ord("V")))
        for bad in ("off", "", "x", "foo+x", "ctrl+", "ctrl+f99", "shift+x", "mouse4"):
            self.assertIsNone(parse_hotkey(bad), bad)

    def test_label(self):
        self.assertEqual(hotkey_label("ctrl+shift+x"), "Ctrl+Shift+X")
        self.assertEqual(hotkey_label("off"), "")


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait(cond, tries=100):
    for _ in range(tries):
        if cond():
            return True
        time.sleep(0.02)
    return False


def _fake_server(port, handler):
    """Імітація чужого/старого сервера: handler(conn, data) відповідає як хоче."""
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port))
    srv.listen(5)

    def loop():
        while True:
            try:
                conn, _ = srv.accept()
            except OSError:
                return
            with conn:
                conn.settimeout(0.5)
                try:
                    handler(conn, conn.recv(8))
                except OSError:
                    pass

    threading.Thread(target=loop, daemon=True).start()
    return srv


class SingleInstanceTests(unittest.TestCase):
    def test_same_version_shows_existing_and_second_exits(self):
        port, shown = _free_port(), []
        first, st1 = acquire_single_instance(lambda: shown.append(1), lambda: None, version="3", port=port)
        self.assertEqual(st1, "primary")
        lock, st2 = acquire_single_instance(lambda: None, lambda: None, version="3", port=port)
        self.assertEqual((lock, st2), (None, "existing"))
        self.assertTrue(_wait(lambda: shown))
        first.close()

    def test_newer_version_replaces_older(self):
        port, quit_called = _free_port(), []
        first, _ = acquire_single_instance(lambda: None, lambda: quit_called.append(1), version="2", port=port)
        lock, status = acquire_single_instance(lambda: None, lambda: None, version="3", port=port)
        self.assertEqual(status, "replaced")
        self.assertIsNotNone(lock)
        self.assertTrue(_wait(lambda: quit_called))       # стара копія отримала команду закритись
        lock.close()

    def test_older_never_replaces_newer(self):
        port, quit_called = _free_port(), []
        first, _ = acquire_single_instance(lambda: None, lambda: quit_called.append(1), version="5", port=port)
        lock, status = acquire_single_instance(lambda: None, lambda: None, version="2", port=port)
        self.assertEqual((lock, status), (None, "existing"))
        time.sleep(0.1)
        self.assertEqual(quit_called, [])
        first.close()

    def test_legacy_instance_without_version_protocol_is_reported(self):
        port, shown = _free_port(), []

        def legacy(conn, data):                  # як у старих збірках: розуміє лише b"show"
            if data == b"show":
                conn.sendall(b"ok")
                shown.append(1)

        fake = _fake_server(port, legacy)
        lock, status = acquire_single_instance(lambda: None, lambda: None, version="3", port=port)
        self.assertEqual((lock, status), (None, "outdated"))
        self.assertTrue(_wait(lambda: shown))
        fake.close()

    def test_stuck_old_instance_is_reported(self):
        port = _free_port()
        fake = _fake_server(port, lambda conn, data: conn.sendall(b"ok 1") if data == b"ver?" else
                            (conn.sendall(b"ok") if data == b"quit" else None))   # відповідає, але не закривається
        t0 = time.time()
        lock, status = acquire_single_instance(lambda: None, lambda: None, version="3", port=port)
        self.assertEqual((lock, status), (None, "stuck"))
        self.assertGreater(time.time() - t0, 4)
        fake.close()

    def test_foreign_listener_does_not_block_start(self):
        port = _free_port()
        fake = _fake_server(port, lambda conn, data: None)     # приймає й мовчить
        lock, status = acquire_single_instance(lambda: None, lambda: None, version="3", port=port)
        self.assertEqual(status, "foreign")
        self.assertIsNotNone(lock)
        fake.close()


class Round7Tests(unittest.TestCase):
    def test_user2(self):
        from formats import apply_format, format_actions
        self.assertEqual(apply_format("link_user_text", "Привіт User #13513!"), "Привіт {LINK:USER:13513:E}!")
        self.assertEqual(apply_format("link_user_text", "User#1, user # 2 і User #3"),
                         "{LINK:USER:1:E}, {LINK:USER:2:E} і {LINK:USER:3:E}")
        self.assertEqual(apply_format("link_user_text", "Users 5 без решітки"), "Users {LINK:USER:5:E} без решітки")
        self.assertEqual(apply_format("link_user_text", "214, 215"), "{LINK:USER:214:E}, {LINK:USER:215:E}")
        self.assertEqual(apply_format("link_user_text", "вже {LINK:USER:9:E} і abc123"), "вже {LINK:USER:9:E} і abc123")
        self.assertEqual(apply_format("link_user_text", "   "), "")
        self.assertEqual(format_actions("link_user_text"), ("copy",))

    def test_history_keeps_last_15(self):
        import tempfile, os
        from store import MAX_HISTORY
        self.assertEqual(MAX_HISTORY, 15)
        path = os.path.join(tempfile.mkdtemp(), "h.json")
        h = History(path)
        for i in range(40):
            h.add(f"запис {i}")
        self.assertEqual(len(h.items), 15)
        self.assertEqual(h.items[0]["text"], "запис 39")
        self.assertEqual(h.items[-1]["text"], "запис 25")
        h2 = History(path, max_items=100)
        for i in range(40):
            h2.add(f"інший {i}")
        self.assertEqual(len(History(path, max_items=100).items), 55)
        self.assertEqual(len(History(path).items), 15, "стара довга історія обрізається при завантаженні")

    def test_edit_phrase(self):
        import tempfile, os
        pr = Preset(os.path.join(tempfile.mkdtemp(), "p.preset.json"))
        self.assertTrue(pr.edit_phrase("ph-noactive", "No active subscriptions found."))
        self.assertFalse(pr.edit_phrase("ph-noactive", "   "))
        self.assertFalse(pr.edit_phrase("ph-noactive", "Ignore billing check flag was set."))   # збіг з іншою
        self.assertFalse(pr.edit_phrase("nope", "x"))
        self.assertEqual(Preset.open(pr.path).phrases[-1]["text"], "No active subscriptions found.")


class MergeAndV2Tests(unittest.TestCase):
    def test_merge_actions(self):
        from formats import MERGE_ACTIONS, apply_merge
        vals = ["1242", "1234", "5466"]
        self.assertEqual([a[0] for a in MERGE_ACTIONS], ["suspicious", "test", "plain"])
        self.assertEqual(apply_merge("suspicious", vals), "Suspicious cards 1242, 1234, 5466 were added.")
        self.assertEqual(apply_merge("test", vals), "Test cards 1242, 1234, 5466 were added")
        self.assertEqual(apply_merge("plain", vals), "1242, 1234, 5466")
        self.assertEqual(apply_merge("suspicious", ["a, b ", " c"]), "Suspicious cards a, b, c were added.")
        self.assertEqual(apply_merge("test", []), "")
        self.assertEqual(apply_merge("невідомий", ["1", "2"]), "1, 2")

    def test_old_test_cards_format_is_dropped_on_load(self):
        import json, tempfile, os
        path = os.path.join(tempfile.mkdtemp(), "old.preset.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"format": "clipboard-memory-preset", "version": 1, "categories": [],
                       "formats": [{"id": "builtin-test-cards", "name": "Test cards", "type": "test_cards", "color": "#d83b01"}]}, f)
        self.assertNotIn("builtin-test-cards", [f["id"] for f in Preset.open(path).formats])

    def test_clean_v2(self):
        from formats import clean_v2
        self.assertIsNone(clean_v2(None))
        self.assertIsNone(clean_v2({"options": []}))
        self.assertIsNone(clean_v2({"options": [{"text": "  "}]}))
        v2 = clean_v2({"options": [
            {"text": "оранж", "kind": "group", "join": False, "children": [{"text": "рожевий", "kind": "group"},
                                                                          {"text": "синій"}, {"text": ""}]},
            {"text": "червоний", "kind": "addon", "on": True},
            {"text": "зелений", "kind": "що-завгодно"}]})
        o, r, g = v2["options"]
        self.assertEqual((o["kind"], o["join"], len(o["children"])), ("group", False, 2))
        self.assertEqual(o["children"][0]["join"], True)               # за замовчуванням підгрупа додається
        self.assertEqual(o["children"][0]["children"], [])
        self.assertEqual((r["kind"], r["on"]), ("addon", True))
        self.assertEqual(g["kind"], "end")

    def test_v2_compose(self):
        from formats import v2_compose
        self.assertEqual(v2_compose("Основний", ["оранж", "рожевий"], ["червоний"]), "Основний оранж рожевий червоний")
        self.assertEqual(v2_compose("Основний", [], []), "Основний")
        self.assertEqual(v2_compose(" Основний ", ["", "x"], [" "]), "Основний x")

    def test_v2_snippet_persist_and_edit(self):
        import tempfile, os
        pr = Preset(os.path.join(tempfile.mkdtemp(), "p.preset.json"))
        cat = pr.add_category("К")
        v2 = {"options": [{"text": "аппенд 1", "kind": "group", "children": [{"text": "вкладений"}]},
                          {"text": "додатковий", "kind": "addon", "on": True}]}
        sn = pr.add_snippet(cat["id"], "Основний текст", v2)
        self.assertEqual(sn["v2"]["options"][0]["children"][0]["text"], "вкладений")
        again = Preset.open(pr.path)
        got = again.snippets(cat["id"])[0]
        self.assertEqual(got["v2"], sn["v2"])
        self.assertTrue(again.update_snippet(sn["id"], "Основний 2"))          # без v2="keep" аппенди лишаються
        self.assertIn("v2", again.snippets(cat["id"])[0])
        self.assertTrue(again.update_snippet(sn["id"], "Основний 2", v2=None))  # зробити звичайною
        self.assertNotIn("v2", Preset.open(pr.path).snippets(cat["id"])[0])
        self.assertTrue(again.update_snippet(sn["id"], "Основний 2", v2={"options": [{"text": "x"}]}))
        self.assertEqual(Preset.open(pr.path).snippets(cat["id"])[0]["v2"]["options"][0]["kind"], "end")


class HistoryAutofillAndUserLinkTests(unittest.TestCase):
    def test_numbers_from_history(self):
        from formats import numbers_from_history
        self.assertEqual(numbers_from_history(["123", "542", "1234, 2365 4562", "Жовтень у Голосієві", "777"]),
                         "123, 542, 1234, 2365, 4562")
        self.assertEqual(numbers_from_history(["12.5", "7"]), "", "крапка — не число, стоп одразу")
        self.assertEqual(numbers_from_history(["1-2", "7"]), "")
        self.assertEqual(numbers_from_history(["  88 ,  99 "]), "88, 99")
        self.assertEqual(numbers_from_history([]), "")

    def test_formats_with_history_values(self):
        from formats import apply_format, numbers_from_history
        vals = numbers_from_history(["123", "542", "1234, 2365 4562", "текст"])
        self.assertEqual(apply_format("cards_added", vals),
                         "Cards 123, 542, 1234, 2365, 4562 were added during suspicious login.")
        self.assertEqual(apply_format("suspicious_cards", vals), "Suspicious cards 123, 542, 1234, 2365, 4562 were added.")

    def test_suspicious_append_robust_prefix(self):
        from formats import append_suspicious_cards
        res = "Suspicious cards 1234, 2365, 4562 were added."
        self.assertEqual(append_suspicious_cards("Suspicious cards were added. Blacklisted, unsolicited charges refunded", res),
                         "Suspicious cards 1234, 2365, 4562 were added. Blacklisted, unsolicited charges refunded")
        self.assertEqual(append_suspicious_cards("suspicious  cards were added. Blacklisted, unsolicited charges refunded "
                                                 "for the last 3 months.", res),
                         "Suspicious cards 1234, 2365, 4562 were added. Blacklisted, unsolicited charges refunded "
                         "for the last 3 months.")

    def test_last_user_and_apply_link(self):
        from formats import apply_user_link, has_user_placeholder, last_user_id
        self.assertEqual(last_user_id(["текст", "{LINK:USER:1236:E}", "214"]), "1236")
        self.assertEqual(last_user_id(["214", "{LINK:USER:1236:E}"]), "214")
        self.assertEqual(last_user_id(["User #77"]), "77")
        self.assertEqual(last_user_id(["12, 13", "текст"]), "12", "кілька номерів у записі — теж користувачі")
        self.assertIsNone(last_user_id(["текст", "ще текст"]))
        t1 = "User was blacklisted due to suspicious cards` usage in ___________"
        self.assertTrue(has_user_placeholder(t1))
        self.assertEqual(apply_user_link(t1, "214"), "User was blacklisted due to suspicious cards` usage in {LINK:USER:214:E}")
        self.assertEqual(apply_user_link("User was blacklisted and can't have account due to background check in _____", "5"),
                         "User was blacklisted and can't have account due to background check in {LINK:USER:5:E}")
        self.assertEqual(apply_user_link("Blacklisted due to TOS Violation, Third-party payments", "214"),
                         "Blacklisted due to TOS Violation, Third-party payments in {LINK:USER:214:E}")
        self.assertEqual(apply_user_link("x in ____", None), "x in ____")
        t2 = "Disputes on legit transactions in deleted duplicate account ___________. Clawback can't be set, card was blacklisted."
        self.assertTrue(has_user_placeholder(t2))
        self.assertEqual(apply_user_link(t2, "214"), "Disputes on legit transactions in deleted duplicate account "
                                                     "{LINK:USER:214:E}. Clawback can't be set, card was blacklisted.")
        self.assertEqual(apply_user_link("a ___ b ____", "1"), "a {LINK:USER:1:E} b ____", "1 користувач — 1 заглушка")

    def test_several_placeholders_take_users_in_turn(self):
        from formats import apply_user_link, fill_placeholders, user_ids_from_history
        hist = ["{LINK:USER:3:E}", "текст", "214", "3", "User #9", "12, 13", "{LINK:USER:5:E}"]
        self.assertEqual(user_ids_from_history(hist), ["3", "214", "9", "5"],
                         "для заглушок — попередня механіка: записи з ОДНИМ користувачем, найновіший першим, без повторів")
        self.assertEqual(apply_user_link("A ___ and B ___.", user_ids_from_history(hist)),
                         "A {LINK:USER:3:E} and B {LINK:USER:214:E}.")
        ids = [str(n) for n in range(1, 11)]
        txt = " ".join(["___"] * 10)
        out = apply_user_link(txt, ids)
        self.assertEqual(out.split(" ")[:8], ["{LINK:USER:%d:E}" % n for n in range(1, 9)])
        self.assertEqual(out.split(" ")[8:], ["___", "___"], "не більше 8 користувачів")
        self.assertEqual(fill_placeholders("Users ___ and ___", ["7"]), "Users {LINK:USER:7:E} and ___")

    def test_users_from_several_numbers_in_recent_entries(self):
        from formats import apply_user_link, recent_numbers, user_ids_from_history
        hist = ["214512 66413241, #124521", "2141", "якийсь текст", "777"]
        self.assertEqual(recent_numbers(hist), ["214512", "66413241", "124521", "2141"])
        self.assertEqual(apply_user_link("Blacklisted", user_ids_from_history(hist), recent_numbers(hist)),
                         "Blacklisted in {LINK:USER:214512:E}, {LINK:USER:66413241:E}, {LINK:USER:124521:E}, "
                         "{LINK:USER:2141:E}")
        self.assertEqual(recent_numbers(["User123; #User45. User #6", "{LINK:USER:7:E}, 8"]), ["123", "45", "6", "7", "8"])
        self.assertEqual(recent_numbers(["Cards 1, 2 were added"]), [], "речення — не номери")
        self.assertEqual(recent_numbers(["5, 5", "5"]), ["5"], "без повторів")
        mixed = ["7", "текст", "8"]
        self.assertEqual(apply_user_link("A in", user_ids_from_history(mixed), recent_numbers(mixed)),
                         "A in in {LINK:USER:7:E}", "« in …» — лише остання серія; старіші за текстом не додаються")
        self.assertEqual(apply_user_link("A ___ B ___", user_ids_from_history(mixed), recent_numbers(mixed)),
                         "A {LINK:USER:7:E} B {LINK:USER:8:E}")

    def test_round23_singular_and_split_numbers(self):
        from formats import (append_suspicious_cards, apply_format, apply_merge, apply_user_link, fill_placeholders,
                             user_ids_from_history)
        self.assertEqual(apply_format("suspicious_cards", "1234"), "Suspicious card 1234 was added.")
        self.assertEqual(apply_format("suspicious_cards", "1234, 5"), "Suspicious cards 1234, 5 were added.")
        self.assertEqual(apply_merge("suspicious", ["1234"]), "Suspicious card 1234 was added.")
        self.assertEqual(apply_merge("suspicious", ["1234", "5"]), "Suspicious cards 1234, 5 were added.")
        self.assertEqual(append_suspicious_cards("Suspicious cards were added. Blacklisted, unsolicited charges refunded",
                                                 "Suspicious card 1234 was added."),
                         "Suspicious card 1234 was added. Blacklisted, unsolicited charges refunded")
        hist = ["1245, 235636 135", "текст", "77"]
        self.assertEqual(user_ids_from_history(hist), ["77"], "без галочки — лише записи з одним користувачем")
        self.assertEqual(user_ids_from_history(hist, split=True), ["1245", "235636", "135", "77"])
        self.assertEqual(apply_user_link("A ___ B ___ C ___", user_ids_from_history(hist, split=True)),
                         "A {LINK:USER:1245:E} B {LINK:USER:235636:E} C {LINK:USER:135:E}")
        self.assertEqual(fill_placeholders("U ___ ___", hist, split=True), "U {LINK:USER:1245:E} {LINK:USER:235636:E}")
        self.assertEqual(user_ids_from_history(["Cards 1, 2 were added"], split=True), [], "речення — не номери")

    def test_round27_ctor_own_label(self):
        from formats import clean_ctor, ctor_display
        c = clean_ctor({"options": [{"text": "A b", "label": "  short  "}, {"text": "A c", "label": "   "},
                                    {"text": "A d", "label": 5}]})
        self.assertEqual(c["options"][0]["label"], "short")
        self.assertNotIn("label", c["options"][1])
        self.assertNotIn("label", c["options"][2])
        self.assertEqual(ctor_display("A", c["options"][0]), "short")
        self.assertEqual(ctor_display("A", c["options"][1]), "c")
        self.assertEqual(ctor_display("X", {"text": "Y z"}), "Y z")

    def test_round26_added_cards_four_digit_run(self):
        from formats import SINGLE_RESULT_FORMATS, recent_four_digit_entries
        self.assertIn("cards_added", SINGLE_RESULT_FORMATS)
        self.assertEqual(recent_four_digit_entries(["1111", " 2222 ", "2222", "3333", "12345", "4444"]),
                         ["1111", "2222", "3333"])
        self.assertEqual(recent_four_digit_entries(["text", "1111"]), [])
        self.assertEqual(recent_four_digit_entries(["1234, 5678", "1111"]), [])
        self.assertEqual(recent_four_digit_entries(["123", "1111"]), [])
        self.assertEqual(recent_four_digit_entries([]), [])

    def test_recent_numbers_colon_semicolon_dot(self):
        from formats import recent_numbers
        self.assertEqual(recent_numbers(["11: 22; 33", "44.55", "текст", "9"]), ["11", "22", "33", "44", "55"])
        self.assertEqual(recent_numbers(["{LINK:USER:7:E}: 8"]), ["7", "8"])

    def test_custom_tags(self):
        from formats import clean_tags, infer_tag, render_tag, resolve_tags
        t = infer_tag("1234", "Card #1234 was blocked.")
        self.assertEqual(render_tag(t, ["11", "22"]), "Card #11, #22 was blocked.")
        t = infer_tag("12", "{LINK:CARD:12:E}.")
        self.assertEqual(render_tag(t, ["1", "2"]), "{LINK:CARD:1:E}, {LINK:CARD:2:E}.")
        t = infer_tag("1 2", "IDs 1; 2")
        self.assertEqual(render_tag(t, ["7", "8", "9"]), "IDs 7; 8; 9")
        self.assertIsNone(infer_tag("abc", "abc"))
        self.assertIsNone(infer_tag("12", "no number"))
        tags = clean_tags([{"name": "card", "ex_in": "1", "ex_out": "{LINK:CARD:1:E}"},
                           {"name": "bad", "ex_in": "x", "ex_out": "y"}, {"name": "user", "ex_in": "1", "ex_out": "1"},
                           {"name": "CARD", "ex_in": "1", "ex_out": "1"}])
        self.assertEqual([t["name"] for t in tags], ["card"], "невалідні, зарезервовані й дублікати відкидаються")
        out, missing = resolve_tags("U {{user}} C {{ card }} X {{nope}}", tags, ["3 4", "текст"])
        self.assertEqual(out, "U {LINK:USER:3:E}, {LINK:USER:4:E} C {LINK:CARD:3:E}, {LINK:CARD:4:E} X {{nope}}")
        self.assertEqual(missing, [])
        out, missing = resolve_tags("U {{user}}", tags, ["текст"])
        self.assertEqual((out, missing), ("U {{user}}", ["user"]))

    def test_pull_counts_and_shapes(self):
        from formats import SHAPES, clean_count, clean_ctor, resolve_tags, shape_for_color, tag_ref
        tags = [{"name": "card", "ex_in": "1", "ex_out": "C1", "count": 1}]
        hist = ["5 6 7", "текст"]
        self.assertEqual(resolve_tags("{{user:2}}", [], hist)[0], "{LINK:USER:5:E}, {LINK:USER:6:E}")
        self.assertEqual(resolve_tags("{{user}}", [], hist)[0], "{LINK:USER:5:E}, {LINK:USER:6:E}, {LINK:USER:7:E}")
        self.assertEqual(resolve_tags("{{card}}", tags, hist)[0], "C5", "кількість із самого тегу")
        self.assertEqual(resolve_tags("{{ card : 3 }}", tags, hist)[0], "C5, C6, C7", "кількість у тексті важливіша")
        self.assertEqual(tag_ref("user", 2), "{{user:2}}")
        self.assertEqual(tag_ref("user"), "{{user}}")
        self.assertEqual([clean_count(v) for v in (0, "3", 99, "x", -1, -99)], [0, 3, 0, 0, -1, 0])   # −1 — лише 1-ше
        self.assertEqual(shape_for_color("#0f6cbd"), "●")
        self.assertIn(shape_for_color("#123456"), SHAPES)
        self.assertEqual(shape_for_color("#123456"), shape_for_color("#123456"))
        self.assertEqual(shape_for_color(None), "")
        c = clean_ctor({"options": [{"text": "a", "color": "#ABCDEF"}, {"text": "b", "color": "red"}]})
        self.assertEqual(c["options"][0]["color"], "#abcdef")
        self.assertNotIn("color", c["options"][1])

    def test_category_shapes_and_counts_persist(self):
        import tempfile, os
        from formats import SHAPES
        path = os.path.join(tempfile.mkdtemp(), "s.preset.json")
        p = Preset(path)
        a, b = p.add_category("A"), p.add_category("B")
        self.assertIn(a["shape"], SHAPES)
        self.assertNotEqual(a["shape"], b["shape"], "нова папка — ще не зайнята фігура")
        a["shape"] = next(x for x in SHAPES if x not in ("★", b["shape"]))     # фігура випадкова — могла вже бути ★
        self.assertTrue(p.set_category_shape(a["id"], "★"))
        self.assertFalse(p.set_category_shape(a["id"], "x"))
        sn = p.add_snippet(a["id"], "t")
        p.set_snippet_user_count(sn["id"], 2)
        ph = p.add_phrase("phrase")
        p.set_phrase_user_count(ph["id"], 3)
        p.save_tag("card", "1", "C1", count=2)
        q = Preset.open(path)
        self.assertEqual(q.category(a["id"])["shape"], "★")
        self.assertEqual(q.find_snippet(sn["id"])[1]["user_count"], 2)
        self.assertEqual(next(x for x in q.phrases if x["id"] == ph["id"])["user_count"], 3)
        self.assertEqual(q.tags[0]["count"], 2)
        p.set_snippet_user_count(sn["id"], 0)
        self.assertNotIn("user_count", Preset.open(path).find_snippet(sn["id"])[1])

    def test_constructor_tree(self):
        from formats import clean_ctor, ctor_count, ctor_label
        base = "Suspicious cards were added."
        self.assertEqual(ctor_label(base, base + " Blacklisted, unsolicited charges refunded"),
                         "Blacklisted, unsolicited charges refunded")
        self.assertEqual(ctor_label(base, "Other text"), "Other text", "не продовження — повний текст")
        self.assertEqual(ctor_label(base, base), base)
        c = clean_ctor({"options": [{"text": " a "}, {"text": ""}, {"text": "b", "children": [{"text": "b c"}, 5]}]})
        self.assertEqual([n["text"] for n in c["options"]], ["a", "b"])
        self.assertEqual(c["options"][1]["children"][0]["text"], "b c")
        self.assertNotIn("children", c["options"][0])
        self.assertEqual(ctor_count(c), 3)
        self.assertIsNone(clean_ctor({"options": [{"text": " "}]}))

    def test_email_from_history(self):
        from formats import fill_placeholders, has_user_placeholder, last_email
        hist = ["123", "Contact: John.Doe+x@mail.example.com please", "old@x.org"]
        self.assertEqual(last_email(hist), "John.Doe+x@mail.example.com")
        self.assertIsNone(last_email(["no mail", "a@b"]))
        self.assertEqual(fill_placeholders("Email _____ was connected during suspicious login", hist),
                         "Email John.Doe+x@mail.example.com was connected during suspicious login")
        self.assertEqual(fill_placeholders("Email _____ was connected during suspicious login", ["no"]),
                         "Email _____ was connected during suspicious login", "без email — заглушка лишається")
        self.assertFalse(has_user_placeholder("snake__case"))

    def test_tos_migration_and_user_link_flag(self):
        import json, tempfile, os
        path = os.path.join(tempfile.mkdtemp(), "t.preset.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"format": "clipboard-memory-preset", "version": 1, "categories": [
                {"id": "c1", "name": "TOS Violation", "color": "#d83b01", "snippets": [
                    {"id": "a", "text": "Blacklisted due to TOS Violation, ", "ts": 1},
                    {"id": "b", "text": "Delayed deactivation process was started with blacklisted mark due to TOS Violation,", "ts": 1},
                    {"id": "c", "text": "Інше", "ts": 1}]}],
                "formats": [{"id": "builtin-user2", "name": "User2", "type": "link_user_text", "color": "#038387"}]}, f)
        pr = Preset.open(path)
        a, b, c = pr.snippets("c1")
        self.assertEqual(a["v2"]["options"][0]["text"], "Third-party payments")
        self.assertTrue(a["user_link"] and b["user_link"] and "v2" in b)
        self.assertNotIn("v2", c)
        self.assertEqual(pr.format("builtin-user2")["name"], "USER 2")
        pr.update_snippet("a", a["text"], "c1", None)                      # прибрали аппенди — міграція не повертає їх
        self.assertNotIn("v2", Preset.open(path).snippets("c1")[0])
        self.assertTrue(pr.set_snippet_user_link("c", True))
        self.assertTrue(Preset.open(path).snippets("c1")[2]["user_link"])


class SuspiciousAndRefundTests(unittest.TestCase):
    def test_suspicious_cards_format(self):
        from formats import apply_format, format_actions
        self.assertEqual(apply_format("suspicious_cards", "1245, 1254 2365"), "Suspicious cards 1245, 1254, 2365 were added.")
        self.assertEqual(apply_format("suspicious_cards", "1246, 13254, 123, 124 13531 12423"),
                         "Suspicious cards 1246, 13254, 123, 124, 13531, 12423 were added.")
        self.assertEqual(apply_format("suspicious_cards", "нічого"), "")
        self.assertEqual(format_actions("suspicious_cards"), ("copy", "append"))

    def test_suspicious_cards_append_replaces_prefix(self):
        from formats import append_suspicious_cards
        res = "Suspicious cards 1245, 1254, 2365 were added."
        self.assertEqual(append_suspicious_cards("Suspicious cards were added. Blacklisted, unsolicited charges refunded", res),
                         "Suspicious cards 1245, 1254, 2365 were added. Blacklisted, unsolicited charges refunded")
        self.assertEqual(append_suspicious_cards("Suspicious cards were added. Blacklisted, no unsolicited charges to refund", res),
                         "Suspicious cards 1245, 1254, 2365 were added. Blacklisted, no unsolicited charges to refund")
        self.assertEqual(append_suspicious_cards("Інший текст", res), "Інший текст " + res)

    def test_phrases_compose(self):
        """v39: фраза копіюється САМЕ так, як написана; кілька — у порядку вибору, між реченнями крапка й пробіл."""
        from formats import compose_phrases
        from store import DEFAULT_PHRASES
        act, internal, ignore, noact = DEFAULT_PHRASES
        self.assertEqual(compose_phrases([]), "")
        self.assertEqual(compose_phrases([act]), "Active subscriptions were refunded.")
        self.assertEqual(compose_phrases([internal]), "Internal charges were refunded.")
        self.assertEqual(compose_phrases([act, internal]),
                         "Active subscriptions were refunded. Internal charges were refunded.")
        self.assertEqual(compose_phrases([noact, ignore]), "No active subscriptions. Ignore billing check flag was set.")
        self.assertEqual(compose_phrases([{"text": "Internal charges from disputed wallet top-ups were refunded"}]),
                         "Internal charges from disputed wallet top-ups were refunded")
        self.assertEqual(compose_phrases([{"text": "A"}, {"text": "B"}]), "A. B")
        self.assertEqual(compose_phrases([{"id": "x", "text": "  своя фраза:  "}]), "своя фраза:")

    def test_phrases_add_remove_persist(self):
        import tempfile, os
        pr = Preset(os.path.join(tempfile.mkdtemp(), "p.preset.json"))
        self.assertEqual([p["id"] for p in pr.phrases], ["ph-active", "ph-internal", "ph-ignore", "ph-noactive"])
        ph = pr.add_phrase("  User blacklisted due to repeated TOS Violations, multiple chargebacks in accounts:  ")
        self.assertEqual(ph["text"], "User blacklisted due to repeated TOS Violations, multiple chargebacks in accounts:")
        self.assertIsNone(pr.add_phrase(ph["text"]))        # дублікат
        self.assertIsNone(pr.add_phrase("   "))
        self.assertTrue(pr.remove_phrase("ph-ignore"))
        self.assertFalse(pr.remove_phrase("nope"))
        again = Preset.open(pr.path)
        self.assertEqual([p["id"] for p in again.phrases], ["ph-active", "ph-internal", "ph-noactive", ph["id"]])
        for p in list(again.phrases):                        # можна видалити всі; порожній список не відновлюється
            again.remove_phrase(p["id"])
        self.assertEqual(Preset.open(pr.path).phrases, [])

    def test_new_settings_defaults(self):
        import tempfile, os
        st = Settings(os.path.join(tempfile.mkdtemp(), "s.json"))
        self.assertEqual((st["cat_view"], st["rec_view"], st["left_w"], st["clear_on_exit"], st["phrases_collapsed"]),
                         ("list", "list", 0, True, False))


class FolderFirstSettingTest(unittest.TestCase):
    def test_default_on_and_persisted(self):
        import tempfile
        from store import Settings
        d = tempfile.mkdtemp()
        path = os.path.join(d, "settings.json")
        st = Settings(path)
        self.assertIs(st["folder_first"], True)
        st["folder_first"] = False
        self.assertIs(Settings(path)["folder_first"], False)


class Round15StoreTest(unittest.TestCase):
    def _preset(self):
        import tempfile
        from store import Preset
        d = tempfile.mkdtemp()
        return Preset.open_or_create(os.path.join(d, "t.preset.json")), Preset

    def test_phrase_color_and_user_link_persist(self):
        p, Preset = self._preset()
        self.assertTrue(p.set_phrase_color("ph-noactive", "#10AA20"))
        self.assertTrue(p.set_phrase_user_link("ph-noactive", True))
        self.assertFalse(p.set_phrase_color("ph-noactive", "red"))
        again = Preset.open_or_create(p.path)
        ph = next(x for x in again.phrases if x["id"] == "ph-noactive")
        self.assertEqual((ph.get("color"), ph.get("user_link")), ("#10aa20", True))
        again.set_phrase_color("ph-noactive", None)
        again.set_phrase_user_link("ph-noactive", False)
        ph = next(x for x in Preset.open_or_create(p.path).phrases if x["id"] == "ph-noactive")
        self.assertNotIn("color", ph)
        self.assertNotIn("user_link", ph)

    def test_snippet_cells_saved_and_validated(self):
        p, Preset = self._preset()
        c = p.add_category("Сітка")
        a = p.add_snippet(c["id"], "a")
        b = p.add_snippet(c["id"], "b")
        self.assertTrue(p.set_snippet_cells({a["id"]: (2, 1), b["id"]: (0, 0)}))
        self.assertFalse(p.set_snippet_cells({a["id"]: (2, 1)}))           # без змін — без запису
        again = Preset.open_or_create(p.path)
        cells = {s["id"]: s.get("cell") for s in again.category(c["id"])["snippets"]}
        self.assertEqual(cells, {a["id"]: [2, 1], b["id"]: [0, 0]})
        import json
        with open(p.path, encoding="utf-8") as f:
            data = json.load(f)
        data["categories"][0]["snippets"][0]["cell"] = [1, 99]               # поза межами — відкидається
        data["categories"][0]["snippets"][1]["cell"] = "x"
        with open(p.path, "w", encoding="utf-8") as f:
            json.dump(data, f)
        bad = Preset.open_or_create(p.path)
        self.assertTrue(all("cell" not in s for s in bad.category(c["id"])["snippets"]))

    def test_snippet_cell_dropped_when_moved_to_another_folder(self):
        # місце плитки — від старої папки: у новій запис стає в першу вільну клітинку, а не «десь унизу»
        p, Preset = self._preset()
        c1, c2 = p.add_category("Звідки"), p.add_category("Куди")
        a = p.add_snippet(c1["id"], "a")
        b = p.add_snippet(c1["id"], "b")
        p.set_snippet_cells({a["id"]: (5, 3), b["id"]: (4, 2)})
        self.assertTrue(p.move_snippet(a["id"], c2["id"]))
        self.assertNotIn("cell", p.find_snippet(a["id"])[1])
        self.assertTrue(p.update_snippet(b["id"], "b2", c2["id"]))
        self.assertNotIn("cell", p.find_snippet(b["id"])[1])
        again = Preset.open_or_create(p.path)
        self.assertTrue(all("cell" not in s for s in again.category(c2["id"])["snippets"]))
        p.set_snippet_cells({a["id"]: (1, 1)})
        self.assertTrue(p.update_snippet(a["id"], "a2", c2["id"]))          # та сама папка — місце лишається
        self.assertEqual(p.find_snippet(a["id"])[1]["cell"], [1, 1])

    def test_pick_font_default(self):
        import tempfile
        from store import Settings
        st = Settings(os.path.join(tempfile.mkdtemp(), "s.json"))
        self.assertEqual(st["pick_font"], 16.5)


if __name__ == "__main__":
    unittest.main()


class Round31Tests(unittest.TestCase):
    """v36: лише N-те значення тегу, email / картки з історії замість «___», варіанти конструкта через буфер,
    оформлення тексту (жирний / колір)."""

    def test_only_nth_value(self):
        from formats import clean_count, count_label, resolve_tags, tag_ref, take
        hist = ["5 6 7", "текст"]
        self.assertEqual(resolve_tags("{{user:#2}}", [], hist)[0], "{LINK:USER:6:E}", "лише друге, перше пропущено")
        self.assertEqual(resolve_tags("{{ user : #1 }}", [], hist)[0], "{LINK:USER:5:E}")
        self.assertEqual(resolve_tags("{{user:#5}}", [], hist), ("{{user:#5}}", ["user"]), "п'ятого немає")
        tags = [{"name": "wallet", "ex_in": "1", "ex_out": "W1", "count": -3}]
        self.assertEqual(resolve_tags("{{wallet}}", tags, hist)[0], "W7", "лише 3-тє — з налаштування тегу")
        self.assertEqual(resolve_tags("{{wallet:#2}}", tags, hist)[0], "W6")
        self.assertEqual(tag_ref("user", -2), "{{user:#2}}")
        self.assertEqual(take([1, 2, 3], -2), [2])
        self.assertEqual(take([1, 2, 3], -4), [])
        self.assertEqual(clean_count("-3"), -3)
        self.assertEqual(count_label(-2), "лише 2-те значення")
        self.assertEqual(count_label(0), "усі з останніх записів")

    def test_card_numbers_from_history(self):
        from formats import card_numbers_from_history, fill_cards
        self.assertEqual(card_numbers_from_history(["1245", "1257", "0000", "Hello", "1111"]), ["1245", "1257", "0000"])
        self.assertEqual(card_numbers_from_history(["1234 3531 2145, 1255, 1245. 2156; 2145"]),
                         ["1234", "3531", "2145", "1255", "1245", "2156", "2145"], "повтори зберігаються")
        self.assertEqual(card_numbers_from_history(["text", "1234"]), [], "найновіший запис не картки — стоп одразу")
        self.assertEqual(card_numbers_from_history(["12345", "1234"]), [], "5 цифр — не картка")
        self.assertEqual(card_numbers_from_history(["1234, 12"]), [])
        self.assertEqual(card_numbers_from_history(["  1234;\n5678. "]), ["1234", "5678"])
        self.assertEqual(fill_cards("Cards ______ were added", ["1234", "3531"]), "Cards 1234, 3531 were added")
        self.assertEqual(fill_cards("A ___ B ___", ["1"]), "A 1 B ___", "лише перша заглушка")
        self.assertEqual(fill_cards("A ___", []), "A ___")

    def test_email_fill_options(self):
        from formats import fill_emails_any, fill_from_history, recent_emails
        hist = ["new@x.com", "1234", "old@y.org and new@x.com"]
        self.assertEqual(recent_emails(hist), ["new@x.com", "old@y.org"])
        self.assertEqual(fill_emails_any("To ___ and ___ and ___", ["a@b.c"]), "To a@b.c and ___ and ___")
        out, _ = fill_from_history("Email ______ linked", hist)
        self.assertEqual(out, "Email new@x.com linked", "типово «email ___» → останній email")
        out, _ = fill_from_history("Email ______ linked", hist, email_word=False)
        self.assertEqual(out, "Email ______ linked", "опцію «email ___» вимкнено")
        out, _ = fill_from_history("Owner ______, backup ______", hist, email_any=True)
        self.assertEqual(out, "Owner new@x.com, backup old@y.org", "будь-яка «___» → email-и по черзі")
        out, info = fill_from_history("Owner ______", ["1234"], email_any=True)
        self.assertEqual(out, "Owner ______")
        self.assertTrue(info["emails"] and info["left"])

    def test_fill_order_cards_then_users(self):
        from formats import fill_from_history
        hist = ["1234 5678", "User #77", "text"]
        out, info = fill_from_history("Cards ___ added by ___", hist, users=True, cards=True)
        self.assertEqual(out, "Cards 1234, 5678 added by {LINK:USER:77:E}")
        self.assertFalse(any(info.values()), info)
        out, _ = fill_from_history("Cards ___ added", hist, users=True, cards=True)
        self.assertEqual(out, "Cards 1234, 5678 added", "заглушку зайняли картки — без « in …» у кінці")
        out, _ = fill_from_history("Blocked", ["5", "6"], users=True, count=-2)
        self.assertEqual(out, "Blocked in {LINK:USER:6:E}", "лише 2-й користувач")
        out, info = fill_from_history("Cards ___", ["hello", "1234"], cards=True)
        self.assertEqual(out, "Cards ___")
        self.assertTrue(info["cards"])

    def test_ctor_variants_clipboard(self):
        from formats import CTOR_CLIP_MARK, clean_ctor, ctor_from_clip, ctor_merge, ctor_to_clip
        src = clean_ctor({"options": [
            {"text": "Card blocked. Fraud", "label": "Fraud", "color": "#ff0000",
             "children": [{"text": "Card blocked. Fraud by {{user:#2}}"}]},
            {"text": "Card blocked. Other"}]})
        data = ctor_to_clip(src, "Card blocked.")
        self.assertTrue(data.startswith(CTOR_CLIP_MARK))
        self.assertEqual(ctor_to_clip(None), "")
        got = ctor_from_clip(data, "User banned.")
        self.assertEqual([n["text"] for n in got["options"]], ["User banned. Fraud", "User banned. Other"])
        self.assertEqual(got["options"][0]["children"][0]["text"], "User banned. Fraud by {{user:#2}}")
        self.assertEqual((got["options"][0]["label"], got["options"][0]["color"]), ("Fraud", "#ff0000"))
        self.assertNotEqual(got["options"][0]["id"], src["options"][0]["id"], "нові id — без конфліктів")
        self.assertEqual([n["text"] for n in ctor_from_clip(data)["options"]][0], "Card blocked. Fraud")
        self.assertIsNone(ctor_from_clip("just text"))
        self.assertIsNone(ctor_from_clip(CTOR_CLIP_MARK + "\n{broken"))
        base = clean_ctor({"options": [{"text": "User banned. Spam"}]})
        merged = ctor_merge(base, got)
        self.assertEqual([n["text"] for n in merged["options"]],
                         ["User banned. Spam", "User banned. Fraud", "User banned. Other"])

    def test_style_clean_remap_html(self):
        from formats import cf_html, clean_style, remap_style, style_html, style_runs_from_chars
        self.assertIsNone(clean_style({}))
        self.assertIsNone(clean_style({"bold": "yes", "color": "red", "runs": [{"s": 3, "e": 1, "b": True}]}))
        st = clean_style({"bold": True, "color": "#ABCDEF",
                          "runs": [{"s": 0, "e": 4, "b": True}, {"s": 2, "e": 6, "c": "#FF0000"},
                                   {"s": 6, "e": 8, "c": "#ff0000"}, {"s": 50, "e": 60, "b": True}]}, "Card in ___ ok")
        self.assertEqual(st, {"bold": True, "color": "#abcdef",
                              "runs": [{"s": 0, "e": 4, "b": True}, {"s": 4, "e": 8, "c": "#ff0000"}]},
                         "перетин обрізається, сусідні однакові зливаються, поза текстом — геть")
        self.assertEqual(style_runs_from_chars([(True, None), (True, None), (False, None), (False, "#00ff00")]),
                         [{"s": 0, "e": 2, "b": True}, {"s": 3, "e": 4, "c": "#00ff00"}])
        st = {"runs": [{"s": 0, "e": 4, "b": True}, {"s": 8, "e": 11, "c": "#ff0000"}]}
        new = remap_style("Card in ___ ok", "Card in {LINK:USER:5:E} ok", st)
        self.assertEqual(new["runs"], [{"s": 0, "e": 4, "b": True}, {"s": 8, "e": 23, "c": "#ff0000"}],
                         "підставлене замість червоної «___» — теж червоне")
        new = remap_style("Blocked", "Blocked in {LINK:USER:1:E}", {"runs": [{"s": 0, "e": 7, "b": True}]})
        self.assertEqual(new["runs"], [{"s": 0, "e": 7, "b": True}], "дописане в кінець — без оформлення")
        html = style_html("A <b> & B\nC", {"color": "#112233", "runs": [{"s": 0, "e": 1, "b": True}]})
        self.assertEqual(html, '<span style="color:#112233"><span style="font-weight:bold">A</span>'
                               ' &lt;b&gt; &amp; B<br>C</span>')
        raw = cf_html("<b>Привіт</b>")
        head = raw.split(b"<html>")[0].decode("ascii")
        nums = dict(line.split(":", 1) for line in head.strip().splitlines()[1:])
        self.assertEqual(raw[int(nums["StartFragment"]):int(nums["EndFragment"])].decode("utf-8"), "<b>Привіт</b>")
        self.assertEqual(int(nums["EndHTML"]), len(raw))

    def test_store_flags_and_style_persist(self):
        import os
        import tempfile
        path = os.path.join(tempfile.mkdtemp(), "r31.preset.json")
        p = Preset(path)
        cat = p.add_category("A")
        sn = p.add_snippet(cat["id"], "Card ___", style={"runs": [{"s": 0, "e": 4, "b": True}]})
        self.assertEqual(sn["style"], {"runs": [{"s": 0, "e": 4, "b": True}]})
        self.assertTrue(p.set_snippet_flag(sn["id"], "cards", True))
        self.assertTrue(p.set_snippet_flag(sn["id"], "email_word", False))
        self.assertTrue(p.set_snippet_flag(sn["id"], "email_any", False))
        self.assertFalse(p.set_snippet_flag(sn["id"], "nope", True))
        p.set_snippet_user_count(sn["id"], -2)
        ph = p.add_phrase("Email ___")
        self.assertTrue(p.set_phrase_flag(ph["id"], "email_any", True))
        q = Preset.open(path)
        s2 = q.find_snippet(sn["id"])[1]
        self.assertEqual((s2.get("cards"), s2.get("email_word"), "email_any" in s2, s2["user_count"]),
                         (True, False, False, -2), "типові значення не зберігаються")
        self.assertEqual(s2["style"]["runs"][0]["e"], 4)
        self.assertTrue(next(x for x in q.phrases if x["id"] == ph["id"])["email_any"])
        self.assertTrue(q.update_snippet(sn["id"], "Ca", cat["id"]))
        self.assertEqual(q.find_snippet(sn["id"])[1]["style"]["runs"], [{"s": 0, "e": 2, "b": True}],
                         "коротший текст — оформлення обрізається")
        self.assertTrue(q.update_snippet(sn["id"], "Ca", cat["id"], style=None))
        self.assertNotIn("style", q.find_snippet(sn["id"])[1])


class Round34Tests(unittest.TestCase):
    """Черга / одне для всіх ______, email «text@domen.text», насиченість окремої папки й запису, згортання
    правої колонки, вставка з нелатинською розкладкою."""

    HIST = ["1234", "5678", "x@y.z", "a.b-c@mail.example.org", "4444"]      # найновіший — першим

    def test_email_any_text_at_domain_dot_text(self):
        from formats import recent_emails
        self.assertEqual(recent_emails(["пишіть на ivan.petrenko+1@ukr.net!", "ні@дот", "a@b.c"]),
                         ["ivan.petrenko+1@ukr.net", "a@b.c"])
        self.assertEqual(recent_emails(["<user@домен.укр>", "user@host", "@x.y", "q@.y"]), ["user@домен.укр"])

    def test_fill_plan_queue_and_same(self):
        from formats import clean_fill_plan, fill_by_plan, fill_from_history, fill_plan_label
        hist = self.HIST
        self.assertIsNone(clean_fill_plan({"mode": "queue", "queue": ["nope"]}))
        self.assertEqual(clean_fill_plan({"mode": "queue", "queue": ["cards", "x", "email"]}),
                         {"mode": "queue", "queue": ["cards", "email"]})
        self.assertEqual(clean_fill_plan({"mode": "auto"}), {"mode": "auto"})
        plan = {"mode": "queue", "queue": ["cards", "email", "email"]}
        out, info = fill_by_plan("A ______ B ______ C ______ D ______", hist, plan)
        self.assertTrue(out.startswith("A 1234, 5678 B "), out)
        self.assertNotIn("______", out.split(" D ")[0], out)
        self.assertIn("x@y.z", out)
        self.assertIn("a.b-c@mail.example.org", out)
        self.assertTrue(out.endswith("D ______"), "поза чергою — лишається ______")
        self.assertEqual(info["missing"], [])
        same, _ = fill_by_plan("1 ______ 2 ______", hist, {"mode": "same", "same": "email"})
        self.assertEqual(same, "1 x@y.z 2 x@y.z")
        miss, info = fill_by_plan("1 ______", ["hello"], {"mode": "same", "same": "email"})
        self.assertEqual((miss, info["missing"]), ("1 ______", ["email"]))
        self.assertIn("черга", fill_plan_label(plan))
        out2, _ = fill_from_history("Hi ______", hist, plan={"mode": "same", "same": "email"})
        self.assertEqual(out2, "Hi x@y.z")

    def test_store_plan_sat_hide_right(self):
        import tempfile
        path = os.path.join(tempfile.mkdtemp(), "r34.preset.json")
        p = Preset(path)
        cat = p.add_category("A")
        sn = p.add_snippet(cat["id"], "1 ______ 2 ______")
        self.assertTrue(p.set_snippet_plan(sn["id"], {"mode": "same", "same": "cards"}))
        self.assertTrue(p.set_snippet_sat(sn["id"], 75))
        self.assertTrue(p.set_category_sat(cat["id"], 10))
        self.assertTrue(p.set_category_hide_right(cat["id"], True))
        q = Preset.open(path)
        s2 = q.find_snippet(sn["id"])[1]
        self.assertEqual((s2["fill_plan"], s2["sat"]), ({"mode": "same", "same": "cards"}, 75))
        c2 = q.category(cat["id"])
        self.assertEqual((c2["sat"], c2["hide_right"]), (10, True))
        self.assertTrue(q.set_snippet_plan(sn["id"], None))
        self.assertTrue(q.set_snippet_sat(sn["id"], None))
        self.assertTrue(q.set_category_hide_right(cat["id"], False))
        r = Preset.open(path)
        self.assertNotIn("fill_plan", r.find_snippet(sn["id"])[1])
        self.assertNotIn("sat", r.find_snippet(sn["id"])[1])
        self.assertFalse(r.category(cat["id"]).get("hide_right"))

    def test_settings_defaults(self):
        from store import DEFAULT_SETTINGS as DEFAULTS
        for key, val in (("fill_plan", {"mode": "auto"}), ("hide_right_home", False), ("auto_close_format", True),
                         ("sat_phrases", -1)):
            self.assertEqual(DEFAULTS[key], val)

    def test_edit_keys_any_layout(self):
        import clipboard_manager as cm
        f = cm.App.edit_event_for
        self.assertEqual(f("Cyrillic_em", 86, windows=True), "<<Paste>>")     # Ctrl+V з українською розкладкою
        self.assertEqual(f("Cyrillic_es", 67, windows=True), "<<Copy>>")
        self.assertEqual(f("Cyrillic_che", 88, windows=True), "<<Cut>>")
        self.assertEqual(f("Cyrillic_ef", 65, windows=True), "<<SelectAll>>")
        self.assertEqual(f("Cyrillic_ya", 90, windows=True), "<<Undo>>")
        self.assertEqual(f("Cyrillic_em", 55, windows=False), "<<Paste>>")    # X11
        self.assertIsNone(f("v", 86, windows=True), "латиниця — стандартні прив'язки Tk")
        self.assertIsNone(f("Return", 13, windows=True))


class Round35Tests(unittest.TestCase):
    """Система ______: N-те значення, цифрові значення й записи буфера з розбиттям на числа; папки конструктів."""

    HIST = ["12345, 35463", "32623", "Hello"]           # найновіший — першим

    def test_examples_from_request(self):
        from formats import fill_by_plan
        seq = {"mode": "seq", "seq": "num", "split": True}
        self.assertEqual(fill_by_plan("User is in ______, ______, ______.", self.HIST, seq)[0],
                         "User is in 12345, 35463, 32623.")
        self.assertEqual(fill_by_plan("User is in ______, ______.", self.HIST, seq)[0], "User is in 12345, 35463.")
        clip = {"mode": "queue", "queue": ["clip"], "split": True}
        self.assertEqual(fill_by_plan("User is in ______, ______.", self.HIST, clip)[0], "User is in 12345, 35463.",
                         "один запис буфера з двома числами — у два ______ поспіль")
        whole = {"mode": "seq", "seq": "num", "split": False}
        self.assertEqual(fill_by_plan("User is in ______, ______.", self.HIST, whole)[0],
                         "User is in 12345, 35463, 32623.", "без розбиття — запис цілком")

    def test_indexed_items(self):
        from formats import clean_fill_item, clean_fill_plan, fill_by_plan, fill_plan_label, split_fill_item
        self.assertEqual(clean_fill_item("email#3"), "email#3")
        self.assertEqual(clean_fill_item("cards#3"), "cards", "картки (усі) — без номера")
        self.assertIsNone(clean_fill_item("bogus"))
        self.assertEqual(split_fill_item("num#10"), ("num", 10))
        hist = ["x@y.z", "1234", "a@b.c", "5678 9999"]
        plan = {"mode": "queue", "queue": ["email#2", "card", "card", "clip#2", "email"]}
        out, info = fill_by_plan("1 ______ 2 ______ 3 ______ 4 ______ 5 ______", hist, plan)
        self.assertEqual(out, "1 a@b.c 2 1234 3 5678 4 1234 5 x@y.z")
        self.assertEqual(info["missing"], [])
        same = fill_by_plan("______ / ______", hist, {"mode": "same", "same": "num#2", "split": True})[0]
        self.assertEqual(same, "5678 / 5678")
        miss, info = fill_by_plan("______", hist, {"mode": "queue", "queue": ["email#9"]})
        self.assertEqual((miss, info["missing"]), ("______", ["email"]))
        self.assertIn("пошта №2", fill_plan_label(plan))
        self.assertEqual(clean_fill_plan({"mode": "seq", "seq": "skip"}), None)
        self.assertEqual(clean_fill_plan({"mode": "seq", "seq": "num#3", "split": True}),
                         {"mode": "seq", "seq": "num", "split": True})

    def test_ctor_folders(self):
        from formats import clean_ctor, ctor_compose, ctor_from_clip, ctor_to_clip
        raw = {"options": [{"text": "Base. A"},
                           {"folder": True, "text": "Extra", "children": [{"text": "Note", "folder": True}]}]}
        c = clean_ctor(raw)
        self.assertTrue(c["options"][1]["folder"])
        self.assertNotIn("folder", c["options"][1]["children"][0], "папка — лише на першому кроці")
        moved = ctor_from_clip(ctor_to_clip(c, "Base."), "Other.")
        self.assertEqual([n["text"] for n in moved["options"]], ["Other. A", "Extra"])
        self.assertEqual(moved["options"][1]["children"][0]["text"], "Note", "вміст папки не змінюється")
        self.assertEqual(ctor_compose("Base. Note", "Base. A", "Base."), "Base. Note A")
        self.assertEqual(ctor_compose("Base.", "Note", ""), "Base. Note")

    def test_store_keeps_new_plan(self):
        import tempfile
        path = os.path.join(tempfile.mkdtemp(), "r35.preset.json")
        p = Preset(path)
        cat = p.add_category("A")
        sn = p.add_snippet(cat["id"], "User is in ______, ______.")
        self.assertTrue(p.set_snippet_plan(sn["id"], {"mode": "seq", "seq": "clip", "split": True}))
        p.update_snippet(sn["id"], "User is in ______, ______!", cat["id"])
        self.assertEqual(Preset.open(path).find_snippet(sn["id"])[1]["fill_plan"],
                         {"mode": "seq", "seq": "clip", "split": True})


class Round35ComposeTests(unittest.TestCase):
    def test_changed_stem_replaces(self):
        from formats import ctor_compose
        self.assertEqual(ctor_compose("Refund was done.", "Refund was NOT done because of fraud.", "Refund was done."),
                         "Refund was NOT done because of fraud.")
        self.assertEqual(ctor_compose("Refund was done. Note.", "Refund NOT done.", "Refund was done."),
                         "Refund NOT done. Note.")


class Round36VariantsTests(unittest.TestCase):
    """Єдина модель варіантів: аппенди ⇄ конструктор без втрат, вигляд вибору, спільні (крос-копіпастні) варіанти."""

    V2 = {"options": [
        {"text": "оранжевий", "kind": "group", "join": True, "children": [
            {"text": "рожевий", "kind": "group", "children": [{"text": "глибокий"}]}, {"text": "синій"}]},
        {"text": "червоний", "kind": "addon", "on": True},
        {"text": "лише", "kind": "group", "join": False, "children": [{"text": "кінець"}]},
        {"text": "зелений", "color": "#107C10", "label": "Зел."},
        {"text": "Папка", "kind": "group", "folder": True, "children": [{"text": "шматок"}]},
        {"text": "Інший текст повністю", "full": True}]}

    def setUp(self):
        self._d = tempfile.TemporaryDirectory()
        self.path = os.path.join(self._d.name, "v.preset.json")

    def tearDown(self):
        self._d.cleanup()

    def _disk(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def test_v2_to_ctor_and_back_lossless(self):
        from formats import clean_v2, ctor_to_v2, strip_ids, v2_to_ctor
        c = v2_to_ctor("Основний", self.V2)
        o = c["options"]
        self.assertEqual(o[0]["text"], "Основний оранжевий")
        self.assertEqual(o[0]["children"][0]["children"][0]["text"], "Основний оранжевий рожевий глибокий")
        self.assertEqual((o[1]["text"], o[1]["addon"], o[1]["on"]), ("червоний", True, True))
        self.assertTrue(o[2]["pass"])
        self.assertEqual(o[2]["children"][0]["text"], "Основний кінець", "прохідна група — від стовбура")
        self.assertEqual((o[3]["color"], o[3]["label"]), ("#107c10", "Зел."))
        self.assertTrue(o[4]["folder"])
        self.assertEqual(o[4]["children"][0]["text"], "шматок")
        self.assertEqual(o[5]["text"], "Інший текст повністю")
        back = ctor_to_v2("Основний", c)
        self.assertEqual(strip_ids(back), strip_ids(clean_v2(self.V2)))
        self.assertEqual([n["id"] for n in back["options"]], [n["id"] for n in c["options"]], "id переносяться")

    def test_ctor_to_v2_and_back(self):
        from formats import clean_ctor, ctor_to_v2, strip_ids, v2_to_ctor
        ctor = clean_ctor({"options": [
            {"text": "Card blocked. Reason fraud", "children": [{"text": "Card blocked. Reason fraud by user"}]},
            {"text": "Refund NOT done."}, {"text": "Extra", "folder": True, "children": [{"text": "Note"}]}]})
        v2 = ctor_to_v2("Card blocked.", ctor)
        self.assertEqual(v2["options"][0]["text"], "Reason fraud")
        self.assertEqual(v2["options"][0]["children"][0]["text"], "by user")
        self.assertTrue(v2["options"][1]["full"], "конструкт, що не починається зі стовбура — повний текст")
        self.assertEqual(strip_ids(v2_to_ctor("Card blocked.", v2)), strip_ids(ctor))

    def test_compose_parity(self):
        from formats import ctor_compose, v2_compose, v2_to_ctor
        c = v2_to_ctor("Основний", self.V2)
        leaf = c["options"][0]["children"][0]["children"][0]["text"]
        self.assertEqual(v2_compose(ctor_compose("Основний", leaf, "Основний"), [], ["червоний"]),
                         v2_compose("Основний", ["оранжевий", "рожевий", "глибокий"], ["червоний"]))

    def test_clean_keeps_new_fields_and_old_data(self):
        from formats import clean_ctor, clean_v2
        self.assertIsNone(clean_ctor({"options": [{"text": "x", "pass": True}]})["options"][0].get("pass"),
                          "прохідна без продовжень — звичайна")
        a = clean_ctor({"options": [{"text": "a", "addon": True, "on": True, "children": [{"text": "b"}],
                                     "shared": "S"}]})["options"][0]
        self.assertEqual(a, {"id": a["id"], "text": "a", "shared": "S", "addon": True, "on": True})
        old = {"options": [{"id": "1", "text": "x", "kind": "end"}]}
        self.assertEqual(clean_v2(old), old, "старі аппенди — без змін")

    def test_view_and_convert_in_store(self):
        from formats import default_view, strip_ids, clean_v2
        p = Preset(self.path)
        cat = p.add_category("A")
        s = p.add_snippet(cat["id"], "Основний", self.V2)
        self.assertEqual(default_view(s), "list")
        self.assertTrue(p.convert_snippet_variants(s["id"], "ctor"))
        got = Preset.open(self.path).find_snippet(s["id"])[1]
        self.assertNotIn("v2", got)
        self.assertEqual(got["view"], "list", "вигляд не змінюється")
        self.assertTrue(p.convert_snippet_variants(s["id"], "v2"))
        self.assertEqual(strip_ids(p.find_snippet(s["id"])[1]["v2"]), strip_ids(clean_v2(self.V2)))
        self.assertFalse(p.convert_snippet_variants(s["id"], "v2"))
        p.set_snippet_view(s["id"], "tiles")
        self.assertEqual(Preset.open(self.path).find_snippet(s["id"])[1]["view"], "tiles")
        p.set_snippet_view(s["id"], None)
        self.assertNotIn("view", Preset.open(self.path).find_snippet(s["id"])[1])

    def test_shared_propagation(self):
        import copy
        from formats import strip_ids
        p = Preset(self.path)
        cat = p.add_category("A")
        a = p.add_snippet(cat["id"], "Card blocked.", ctor={"options": [
            {"text": "Card blocked. Reason fraud", "shared": "S1", "children": [
                {"text": "Card blocked. Reason fraud by user"}]}]})
        b = p.add_snippet(cat["id"], "User banned.", {"options": [{"text": "Spam"}]})
        c = p.add_snippet(cat["id"], "Plain.")
        self.assertEqual(p.shared("S1")["node"]["text"], "Reason fraud")
        p.link_shared("S1", [a["id"], b["id"], c["id"]])
        self.assertEqual(p.find_snippet(b["id"])[1]["v2"]["options"][1]["text"], "Reason fraud")
        self.assertEqual(p.find_snippet(c["id"])[1]["ctor"]["options"][0]["text"], "Plain. Reason fraud")
        # зміна в аппендах B → у конструкторах A і C
        v2 = copy.deepcopy(p.find_snippet(b["id"])[1]["v2"])
        v2["options"][1]["text"] = "Reason spam"
        v2["options"][1]["children"].append({"text": "twice"})
        p.update_snippet(b["id"], "User banned.", v2=v2)
        ca = p.find_snippet(a["id"])[1]["ctor"]["options"][0]
        self.assertEqual(ca["text"], "Card blocked. Reason spam")
        self.assertEqual([k["text"] for k in ca["children"]],
                         ["Card blocked. Reason spam by user", "Card blocked. Reason spam twice"])
        self.assertEqual(p.find_snippet(c["id"])[1]["ctor"]["options"][0]["children"][1]["text"],
                         "Plain. Reason spam twice")
        # змінений стовбур запису — копія оновлюється з бібліотеки, не псує інших
        p.update_snippet(a["id"], "Card frozen.")
        self.assertEqual(p.find_snippet(a["id"])[1]["ctor"]["options"][0]["text"], "Card frozen. Reason spam")
        self.assertEqual(p.shared("S1")["node"]["text"], "Reason spam")
        q = Preset.open(self.path)
        self.assertEqual(strip_ids(q.shared_variants), strip_ids(p.shared_variants))
        self.assertEqual(sorted(q.shared_usage("S1")), sorted([a["id"], b["id"], c["id"]]))
        # прибрати з одного запису — в інших лишається; видалити — з усіх
        p.link_shared("S1", [a["id"], b["id"]])
        self.assertNotIn("ctor", p.find_snippet(c["id"])[1])
        self.assertTrue(p.delete_shared("S1"))
        self.assertEqual([n["text"] for n in p.find_snippet(b["id"])[1]["v2"]["options"]], ["Spam"])
        self.assertNotIn("ctor", p.find_snippet(a["id"])[1])
        self.assertNotIn("shared_variants", self._disk())

    def test_old_preset_migration_idempotent(self):
        raw = {"format": "clipboard-memory-preset", "version": 1, "name": "old", "categories": [
            {"id": "c", "name": "A", "color": "#0f6cbd", "shape": "●", "snippets": [
                {"id": "s", "text": "T", "ts": 1.0, "v2": {"options": [{"id": "1", "text": "x", "kind": "end"}]},
                 "ctor": {"options": [{"id": "2", "text": "T y"}]}}]}],
            "migrations": ["tos-reasons-v1"],
            "shared_variants": [{"id": "S", "node": {"text": "z", "shared": "X"}}, {"id": "S"}, "bad"]}
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump(raw, f)
        p = Preset.open(self.path)
        s = p.find_snippet("s")[1]
        self.assertEqual(s["v2"], raw["categories"][0]["snippets"][0]["v2"])
        self.assertEqual(s["ctor"], raw["categories"][0]["snippets"][0]["ctor"])
        self.assertNotIn("view", s)
        self.assertEqual([e["id"] for e in p.shared_variants], ["S"])
        self.assertNotIn("shared", p.shared_variants[0]["node"])
        p.save()
        first = self._disk()
        Preset.open(self.path).save()
        self.assertEqual(self._disk(), first, "повторне відкриття нічого не змінює")


class Round36StoreTests(unittest.TestCase):
    """v39: папка «Швидкі фрази» (★ — у правій колонці), «Generic» → фрази, підпапки, злиття папок, вигляд і
    кольори окремої папки."""

    def _path(self):
        import tempfile
        return os.path.join(tempfile.mkdtemp(), "p.preset.json")

    def test_old_phrases_become_starred_folder_records(self):
        import json
        from store import PHRASES_ID
        path = self._path()
        with open(path, "w", encoding="utf-8") as f:
            json.dump({"format": "clipboard-memory-preset", "categories": [
                {"id": "g", "name": "Generic replies", "snippets": [{"id": "g1", "text": "Hello there"}]},
                {"id": "k", "name": "Chargebacks", "snippets": [{"id": "k1", "text": "CB"}]},
                {"id": "kid", "name": "Child", "parent": "g", "snippets": []}],
                "phrases": [{"id": "a", "text": "Internal charges from disputed wallet top-ups were refunded",
                             "part": "Internal charges", "color": "#ffee00", "user_link": True}],
                "migrations": ["tos-reasons-v1"]}, f)
        pr = Preset.open(path)
        self.assertEqual([p["id"] for p in pr.phrases], ["a"])
        self.assertEqual(pr.phrases[0]["text"], "Internal charges from disputed wallet top-ups were refunded")
        self.assertNotIn("part", pr.phrases[0])
        self.assertTrue(pr.phrases[0]["user_link"])
        # «Generic» — записи переїхали в папку фраз (без ★), папку видалено, підпапка стала кореневою
        self.assertEqual([c["name"] for c in pr.categories], ["Chargebacks", "Child"])
        self.assertNotIn("parent", pr.category("kid"))
        self.assertEqual([s["text"] for s in pr.snippets(PHRASES_ID)],
                         ["Internal charges from disputed wallet top-ups were refunded", "Hello there"])
        self.assertEqual(pr.find_snippet("g1")[0]["id"], PHRASES_ID)
        # повторне відкриття: міграція одноразова, нічого не дублюється
        pr2 = Preset.open(path)
        self.assertEqual(len(pr2.snippets(PHRASES_ID)), 2)
        self.assertEqual(len(pr2.phrases), 1)

    def test_star_and_phrase_ops(self):
        from store import PHRASES_ID
        pr = Preset(self._path())
        cat = pr.add_category("Folder")
        s = pr.add_snippet(cat["id"], "From folder")
        self.assertTrue(pr.set_snippet_star(s["id"], True))           # ★ з іншої папки — переїжджає у фрази
        self.assertEqual(pr.find_snippet(s["id"])[0]["id"], PHRASES_ID)
        self.assertEqual(pr.phrases[-1]["id"], s["id"])
        self.assertTrue(pr.move_phrase_to(s["id"], 0))
        self.assertEqual(pr.phrases[0]["id"], s["id"])
        self.assertTrue(pr.set_snippet_star(s["id"], False))
        self.assertNotIn(s["id"], [p["id"] for p in pr.phrases])
        self.assertIn(s["id"], [x["id"] for x in pr.snippets(PHRASES_ID)])
        n = len(pr.snippets(PHRASES_ID))
        ph = pr.add_phrase("Нова фраза")
        self.assertTrue(ph["star"])
        self.assertEqual(len(pr.snippets(PHRASES_ID)), n + 1)
        self.assertTrue(pr.remove_phrase(ph["id"]))
        self.assertEqual(Preset.open(pr.path).phrases[0]["id"], pr.phrases[0]["id"])
        self.assertNotIn(PHRASES_ID, [x["category"] for x in pr.snippets()])   # «усі записи» — без папки фраз

    def test_locked_preset_is_never_replaced(self):
        with tempfile.TemporaryDirectory() as d:
            st = Settings(os.path.join(d, "settings.json"))
            p, _ = open_startup_preset(st, d)
            p.add_category("Цінне")
            real, fails = store.Preset.load, [2]

            def flaky(self):
                if fails[0] > 0:
                    fails[0] -= 1
                    raise store.PresetBusy("зайнято")
                return real(self)
            with mock.patch.object(store.Preset, "load", flaky), mock.patch.object(store.time, "sleep"):
                q, warn = open_startup_preset(st, d)
                self.assertEqual([c["name"] for c in q.categories], ["Цінне"])
                self.assertIsNone(warn)
                fails[0] = 26                          # довго зайнятий: файл лишається на місці
                t, warn = open_startup_preset(st, d)
            self.assertTrue(warn)
            self.assertNotEqual(t.path, p.path)
            q, _ = open_startup_preset(st, d)
            self.assertEqual([c["name"] for c in q.categories], ["Цінне"])

    def test_history_flush_failure_keeps_changes(self):
        with tempfile.TemporaryDirectory() as d:
            h = History(os.path.join(d, "h.json"))
            h.lazy = True
            h.add("важливе")
            with mock.patch.object(store, "_write_json", side_effect=PermissionError):
                self.assertRaises(PermissionError, h.flush)
            h.flush()
            self.assertEqual(History(h.path).items[0]["text"], "важливе")

    def test_merge_keeps_different_appends(self):
        with tempfile.TemporaryDirectory() as d:
            p = Preset.open_or_create(os.path.join(d, "a.preset.json"), "A")
            a, b = p.add_category("A"), p.add_category("B")
            p.add_snippet(a["id"], "x")
            p.add_snippet(a["id"], "same")
            p.add_snippet(b["id"], "same")
            p.add_snippet(b["id"], "x", v2={"options": [{"text": "аппенд"}]})
            self.assertEqual(p.merge_category(b["id"], a["id"]), 1)
            self.assertEqual(sorted(s["text"] for s in p.category(a["id"])["snippets"]), ["same", "x", "x"])

    def test_subfolder_is_a_card_among_records(self):
        with tempfile.TemporaryDirectory() as d:
            p = Preset.open_or_create(os.path.join(d, "a.preset.json"), "A")
            top = p.add_category("Top")
            a, b = p.add_snippet(top["id"], "a"), p.add_snippet(top["id"], "b")
            kid = p.add_category("Kid", parent=top["id"])

            def ids(q):
                return [i["id"] for i in q.folder_items(top["id"])]
            self.assertEqual(ids(p), [a["id"], b["id"], kid["id"]])
            self.assertTrue(p.place_in_folder(top["id"], b["id"], 0))
            self.assertEqual(ids(p), [b["id"], a["id"], kid["id"]])
            self.assertTrue(p.place_in_folder(top["id"], kid["id"], 0))
            self.assertTrue(p.set_snippet_cells({kid["id"]: (2, 1)}))
            q = Preset.open_or_create(p.path)
            self.assertEqual(ids(q), [kid["id"], b["id"], a["id"]])
            self.assertEqual(q.folder_items(top["id"])[0]["cell"], [2, 1])
            q.nest_category(kid["id"], None)
            self.assertNotIn("cell", q.category(kid["id"]))
            self.assertEqual(ids(q), [b["id"], a["id"]])

    def test_subfolders_nest_merge_delete(self):
        pr = Preset(self._path())
        a, b = pr.add_category("Chargebacks"), pr.add_category("Suspicious cards")
        pr.add_snippet(a["id"], "same")
        pr.add_snippet(b["id"], "same")
        pr.add_snippet(b["id"], "only b")
        sub = pr.add_category("Inner", parent=b["id"])
        self.assertEqual([c["id"] for c in pr.roots()], [a["id"], b["id"]])
        self.assertEqual([c["id"] for c in pr.children(b["id"])], [sub["id"]])
        self.assertTrue(pr.nest_category(b["id"], a["id"]))          # Suspicious cards → підпапка Chargebacks
        self.assertEqual(pr.category_path(sub["id"]), "Chargebacks / Suspicious cards / Inner")
        self.assertFalse(pr.nest_category(a["id"], sub["id"]))       # цикл заборонено
        self.assertFalse(pr.nest_category(a["id"], a["id"]))
        pr2 = Preset.open(pr.path)
        self.assertEqual(pr2.category(b["id"])["parent"], a["id"])
        moved = pr.merge_category(b["id"], a["id"])                   # лише записи, без підпапки
        self.assertEqual(moved, 1)                                    # «same» не дублюється
        self.assertIsNone(pr.category(b["id"]))
        self.assertEqual(pr.category(sub["id"])["parent"], a["id"])   # підпапка — до цілі
        self.assertEqual([s["text"] for s in pr.snippets(a["id"])], ["same", "only b"])
        self.assertEqual(pr.delete_category(a["id"]), 2)
        self.assertNotIn("parent", pr.category(sub["id"]))           # видалили батька — підпапка лишилась
        self.assertIsNone(pr.add_category("X", parent="missing"))

    def test_view_colors_per_folder(self):
        pr = Preset(self._path())
        c = pr.add_category("F")
        s1, s2 = pr.add_snippet(c["id"], "one"), pr.add_snippet(c["id"], "two")
        pr.set_snippet_color(s1["id"], "#ff0000")
        self.assertTrue(pr.set_category_view(c["id"], "tiles"))
        self.assertTrue(pr.set_category_no_colors(c["id"], True))
        self.assertEqual(pr.clear_colors(c["id"]), 2)
        pr2 = Preset.open(pr.path)
        cat = pr2.category(c["id"])
        self.assertEqual((cat["view"], cat["no_colors"]), ("tiles", True))
        self.assertEqual({s["color"] for s in cat["snippets"]}, {"#ffffff"})
        self.assertTrue(pr.set_category_view(c["id"], None))
        self.assertNotIn("view", pr.category(c["id"]))
        self.assertEqual(s2["color"], "#ffffff")

    def test_new_preset_has_phrases_folder(self):
        from store import PHRASES_ID
        pr = Preset(self._path())
        pr.save()
        pr2 = Preset.open(pr.path)
        self.assertEqual(pr2.category(PHRASES_ID)["name"], "Швидкі фрази")
        self.assertEqual(len(pr2.phrases), 4)
        self.assertEqual(pr2.categories, [])


class Round36TriggerTests(unittest.TestCase):
    """v39: клавіші й кнопки миші для виклику, автозапуск."""

    def test_specs(self):
        import winsys as w
        self.assertEqual(w.parse_mouse("ctrl+mouse5"), (0x2, 5))
        self.assertEqual(w.parse_mouse("Mouse4"), (0, 4))
        self.assertIsNone(w.parse_mouse("mouse3"))                 # коліщатко — лише з модифікатором
        self.assertEqual(w.make_spec(0, mouse=4), "mouse4")
        self.assertEqual(w.make_spec(0x2 | 0x1, vk=0x51), "ctrl+alt+q")
        self.assertEqual(w.make_spec(0, vk=0x51), "")              # звичайна літера сама — не можна
        self.assertEqual(w.make_spec(0x4, vk=0x51), "")
        self.assertEqual(w.make_spec(0, vk=0x78), "f9")
        for spec in ("ctrl+alt+q", "f9", "mouse4", "shift+mouse3", "ctrl+x"):
            self.assertTrue(w.valid_trigger(spec), spec)
            self.assertTrue(w.hotkey_label(spec), spec)

    def test_mouse_match(self):
        import winsys as w
        self.assertEqual(w.mouse_match(0x020B, 1 << 16), (4, True))
        self.assertEqual(w.mouse_match(0x020C, 2 << 16), (5, False))
        self.assertEqual(w.mouse_match(0x0207, 0), (3, True))
        self.assertIsNone(w.mouse_match(0x0200, 0))
        self.assertIsNone(w.mouse_match(0x0201, 0))

    def test_autostart_fake_registry(self):
        import winsys as w

        class Reg:
            HKEY_CURRENT_USER, REG_SZ, data = 0, 1, {}

            class Key:
                __enter__ = lambda s: s
                __exit__ = lambda s, *a: False

            def OpenKey(self, *a):
                return self.Key()

            CreateKey = OpenKey

            def QueryValueEx(self, k, name):
                if name not in self.data:
                    raise FileNotFoundError(name)
                return self.data[name], 1

            def SetValueEx(self, k, name, _r, _t, v):
                self.data[name] = v

            def DeleteValue(self, k, name):
                if name not in self.data:
                    raise FileNotFoundError(name)
                del self.data[name]

        reg = Reg()
        self.assertIsNone(w.autostart_get(reg))
        self.assertTrue(w.autostart_set(True, reg))
        self.assertIn("--minimized", w.autostart_get(reg))
        self.assertTrue(w.autostart_set(False, reg))
        self.assertTrue(w.autostart_set(False, reg))                # вимкнути вимкнене — теж успіх
        self.assertIsNone(w.autostart_get(reg))

    @unittest.skipUnless(os.name == "nt" and os.environ.get("CI"), "справжній реєстр і хук миші — лише Windows CI")
    def test_real_windows(self):
        import ctypes
        import time
        import winsys as w
        self.assertTrue(w.autostart_set(True))
        self.assertIn("--minimized", w.autostart_get())
        self.assertTrue(w.autostart_set(False))
        self.assertIsNone(w.autostart_get())
        got = []
        hook = w.MouseHook(lambda mods, btn: got.append((mods, btn)), wanted=(0, 4))
        self.assertTrue(hook.start())
        try:
            for data in (2, 1):                                     # Mouse5 — не наша, Mouse4 — наша
                for flag in (0x80, 0x100):                          # MOUSEEVENTF_XDOWN / XUP
                    ctypes.windll.user32.mouse_event(flag, 0, 0, data, 0)
                    time.sleep(0.15)
        finally:
            hook.stop()
        self.assertEqual(got, [(0, 4)])


class RestemTests(unittest.TestCase):
    def test_children_follow_parent_text(self):
        from formats import restem_children
        node = {"text": "Стовбур A2", "children": [
            {"text": "Стовбур A далі", "children": [{"text": "Стовбур A далі кінець"}]},
            {"text": "Стовбур Ab інше"}, {"text": "Навмисно інше"},
            {"text": "Група", "pass": True, "children": [{"text": "Стовбур A з групи"}]},
            {"text": "Стовбур A", "addon": True}]}
        self.assertEqual(restem_children(node, "Стовбур A", "Стовбур A2"), 3)
        ch = node["children"]
        self.assertEqual([c["text"] for c in ch], ["Стовбур A2 далі", "Стовбур Ab інше", "Навмисно інше", "Група",
                                                   "Стовбур A"])
        self.assertEqual(ch[0]["children"][0]["text"], "Стовбур A2 далі кінець")
        self.assertEqual(ch[3]["children"][0]["text"], "Стовбур A2 з групи")
