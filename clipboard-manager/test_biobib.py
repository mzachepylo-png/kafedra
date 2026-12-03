"""Автотести BioBib (сторінка «Посилання»): форматування ДСТУ 8302:2015, розділи (папки → підпапки) і API
бібліотеки. Тести API пропускаються, якщо FastAPI не встановлено (pip install -r requirements.txt)."""

import os
import shutil
import tempfile
import unittest

os.environ.setdefault("BIOBIB_NO_UPDATE", "1")     # тести не ходять на GitHub (оновлення перевіряються з підставкою)

from biobib import config
from biobib.citations.dstu8302 import format_dstu8302, format_in_text_citation
from biobib import sections
from biobib.database import get_connection, init_db

try:
    import fastapi  # noqa: F401
    import httpx  # noqa: F401
    HAVE_API = True
except ImportError:
    HAVE_API = False


# ---- ДСТУ 8302:2015 (тести з ТЗ BioBib) ---------------------------------------------------------------------
def test_dstu_article_ukrainian_exact_spec():
    source = {
        "type": "article",
        "language": "uk",
        "authors": [
            {"role": "author", "family": "Іваненко", "given_initials": "І. І."},
            {"role": "author", "family": "Петренко", "given_initials": "П. П."},
        ],
        "title": "Назва статті",
        "container_title": "Назва журналу",
        "year": 2020,
        "volume": "5",
        "issue": "2",
        "pages": "15-20",
        "doi": "10.xxxx/xxxxx",
    }
    expected = (
        "Іваненко І. І., Петренко П. П. Назва статті. Назва журналу. "
        "2020. Т. 5, № 2. С. 15–20. DOI: 10.xxxx/xxxxx."
    )
    assert format_dstu8302(source) == expected


def test_dstu_article_english_exact_spec():
    source = {
        "type": "article",
        "language": "en",
        "authors": [
            {"role": "author", "family": "Smith", "given_initials": "J."},
            {"role": "author", "family": "Brown", "given_initials": "A."},
        ],
        "title": "Title of the article",
        "container_title": "Journal Name",
        "year": 2019,
        "volume": "12",
        "issue": "3",
        "pages": "45-50",
        "doi": "https://doi.org/10.xxxx/xxxxx",
    }
    expected = (
        "Smith J., Brown A. Title of the article. Journal Name. "
        "2019. Vol. 12, no. 3. P. 45–50. DOI: 10.xxxx/xxxxx."
    )
    assert format_dstu8302(source) == expected


def test_dstu_book_exact_spec():
    source = {
        "type": "book",
        "language": "uk",
        "authors": [
            {"role": "author", "family": "Прізвище", "given_initials": "І. Б."},
        ],
        "title": "Назва книги",
        "subtitle": "навч. посіб.",
        "place": "Київ",
        "publisher": "Видавництво",
        "year": 2018,
        "page_count": 250,
    }
    expected = "Прізвище І. Б. Назва книги : навч. посіб. Київ : Видавництво, 2018. 250 с."
    assert format_dstu8302(source) == expected


def test_dstu_web_exact_spec():
    source = {
        "type": "web",
        "language": "uk",
        "authors": [],
        "title": "Назва сторінки",
        "container_title": "Назва сайту",
        "url": "https://…",
        "accessed_date": "2026-11-19",
    }
    expected = "Назва сторінки. Назва сайту. URL: https://… (дата звернення: 19.11.2026)."
    assert format_dstu8302(source) == expected


def test_dstu_four_plus_authors_modes():
    source = {
        "type": "article",
        "language": "en",
        "authors": [
            {"role": "author", "family": "Alpha", "given_initials": "A."},
            {"role": "author", "family": "Beta", "given_initials": "B."},
            {"role": "author", "family": "Gamma", "given_initials": "G."},
            {"role": "author", "family": "Delta", "given_initials": "D."},
        ],
        "title": "Endophytic bacteria of Solanum nigrum",
        "container_title": "Plant Soil",
        "year": 2024,
        "volume": "500",
        "pages": "10–22",
    }

    assert format_dstu8302(source, "first_3_et_al").startswith(
        "Alpha A., Beta B., Gamma G. et al. Endophytic bacteria"
    )
    assert format_dstu8302(source, "first_1_et_al").startswith(
        "Alpha A. et al. Endophytic bacteria"
    )
    assert format_dstu8302(source, "all").startswith(
        "Alpha A., Beta B., Gamma G., Delta D. Endophytic bacteria"
    )
    assert format_dstu8302(source, "title_first").startswith(
        "Endophytic bacteria of Solanum nigrum / A. Alpha et al."
    )


def test_in_text_citations():
    src = {
        "id": 12,
        "language": "en",
        "year": 2019,
        "authors": [{"role": "author", "family": "Smith", "given_initials": "J."}],
    }
    assert format_in_text_citation(src, number=12, style="dstu8302") == "[12]"
    assert format_in_text_citation(src, number=12, style="dstu8302", page="47") == "[12, p. 47]"
    assert format_in_text_citation(src, style="apa") == "(Smith, 2019)"


class DstuTests(unittest.TestCase):
    pass


for _name, _fn in list(globals().items()):
    if _name.startswith("test_") and callable(_fn):
        setattr(DstuTests, _name, lambda self, f=_fn: f())
del _name, _fn


class _TmpData(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.saved = (config.DATA_DIR, config.DB_PATH, config.STORAGE_DIR)
        config.configure(self.tmp)
        init_db()
        self.conn = get_connection()

    def tearDown(self):
        self.conn.close()
        config.DATA_DIR, config.DB_PATH, config.STORAGE_DIR = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def add_source(self, title, year=2020, family="Іваненко"):
        now = "2026-01-01T00:00:00"
        cur = self.conn.execute(
            "INSERT INTO sources (type, title, container_title, year, language, created_at, updated_at) "
            "VALUES ('article', ?, 'Назва журналу', ?, 'uk', ?, ?)", (title, year, now, now))
        self.conn.execute("INSERT INTO authors (source_id, family, given_initials) VALUES (?, ?, 'І. І.')",
                          (cur.lastrowid, family))
        self.conn.commit()
        return cur.lastrowid


class SectionsTests(_TmpData):
    def test_default_sections_dissertation_relevance(self):
        tops = sections.list_sections(self.conn)
        self.assertEqual([t["title"] for t in tops], ["Дисертація"])
        subs = sections.list_sections(self.conn, tops[0]["id"])
        self.assertEqual([s["title"] for s in subs], ["Актуальність"])
        self.assertEqual(subs[0]["path"], "Дисертація › Актуальність")
        init_db()                                            # повторний запуск не дублює
        self.assertEqual(len(sections.list_sections(self.conn, all_levels=True)), 2)

    def test_only_two_levels_and_crud(self):
        top = sections.create_section(self.conn, "  Огляд   літератури ")
        self.assertEqual(top["title"], "Огляд літератури")
        sub = sections.create_section(self.conn, "Розділ 1", top["id"])
        self.assertIsNotNone(sub)
        self.assertIsNone(sections.create_section(self.conn, "Глибше", sub["id"]), "лише підпапки")
        self.assertIsNone(sections.create_section(self.conn, "   "))
        self.assertTrue(sections.rename_section(self.conn, sub["id"], "Розділ 1. Огляд"))
        self.assertEqual(sections.get_section(self.conn, sub["id"])["title"], "Розділ 1. Огляд")
        second = sections.create_section(self.conn, "Розділ 2", top["id"])
        self.assertTrue(sections.move_section(self.conn, second["id"], -1))
        self.assertEqual([s["title"] for s in sections.list_sections(self.conn, top["id"])],
                         ["Розділ 2", "Розділ 1. Огляд"])
        self.assertTrue(sections.delete_section(self.conn, top["id"]))
        self.assertIsNone(sections.get_section(self.conn, sub["id"]), "підпапки видаляються разом із папкою")

    def test_sources_in_section_citation_and_bibliography(self):
        sub = sections.list_sections(self.conn, sections.list_sections(self.conn)[0]["id"])[0]
        a = self.add_source("Перша стаття", 2021, "Петренко")
        b = self.add_source("Друга стаття", 2019, "Іваненко")
        self.assertTrue(sections.attach(self.conn, a, sub["id"]))
        self.assertTrue(sections.attach(self.conn, b, sub["id"]))
        self.assertFalse(sections.attach(self.conn, a, sub["id"]), "вдруге не додається")
        items = sections.sources_in(self.conn, sub["id"])
        self.assertEqual([s["id"] for s in items], [a, b])
        self.assertEqual(items[0]["citation_dstu"], "Петренко І. І. Перша стаття. Назва журналу. 2021.")
        self.assertEqual(sections.get_section(self.conn, sub["id"])["count"], 2)
        self.assertTrue(sections.move_source(self.conn, b, sub["id"], -1))
        bib = sections.bibliography(self.conn, sub["id"])
        self.assertEqual(bib.splitlines(), ["1. Іваненко І. І. Друга стаття. Назва журналу. 2019.",
                                            "2. Петренко І. І. Перша стаття. Назва журналу. 2021."])
        self.assertEqual([s["id"] for s in sections.all_sources(self.conn, "петренко")], [a])
        self.assertTrue(sections.detach(self.conn, a, sub["id"]))
        self.assertEqual([s["id"] for s in sections.sources_in(self.conn, sub["id"])], [b])
        sections.set_source_sections(self.conn, a, [sub["id"]])
        self.conn.commit()
        self.assertEqual(sections.section_ids_of(self.conn, a), [sub["id"]])


@unittest.skipUnless(HAVE_API, "FastAPI/httpx не встановлено")
class ApiTests(_TmpData):
    def client(self):
        from fastapi.testclient import TestClient

        from biobib.main import app
        return TestClient(app)

    def test_api_flow(self):
        with self.client() as c:
            _api_flow(c, config)

    def test_api_sections(self):
        with self.client() as c:
            secs = c.get("/api/sections").json()
            self.assertEqual([s["path"] for s in secs], ["Дисертація", "Дисертація › Актуальність"])
            sub = secs[1]["id"]
            r = c.post("/api/sources", json={"title": "Стаття для актуальності", "year": 2024,
                                             "section_ids": [sub],
                                             "authors": [{"family": "Коваль", "given_initials": "О. В."}]})
            self.assertEqual(r.status_code, 201)
            self.assertEqual(r.json()["section_ids"], [sub])
            c.post("/api/sources", json={"title": "Поза розділами"})
            self.assertEqual(len(c.get("/api/sources").json()), 2)
            self.assertEqual([s["title"] for s in c.get("/api/sources", params={"section": sub}).json()],
                             ["Стаття для актуальності"])
            self.assertEqual(len(c.get("/api/sources", params={"section": secs[0]["id"]}).json()), 1,
                             "папка показує й джерела підпапок")
            bib = c.get(f"/api/sections/{sub}/bibliography").json()["text"]
            self.assertTrue(bib.startswith("1. Коваль О. В. Стаття для актуальності."), bib)
            new = c.post("/api/sections", json={"title": "Методи", "parent_id": secs[0]["id"]})
            self.assertEqual(new.status_code, 201)
            self.assertEqual(c.post("/api/sections", json={"title": "x", "parent_id": new.json()["id"]}).status_code,
                             400)
            self.assertEqual(c.get("/").status_code, 200)


# ---- сценарій API з ТЗ BioBib: CRUD, пошук FTS5, нотатки, файли --------------------------------------------
def _api_flow(client, config):
    payload = {
        "type": "article",
        "language": "en",
        "title": "Endophytic Bacillus subtilis promotes growth of Solanum nigrum",
        "container_title": "Journal of Applied Microbiology",
        "year": 2023,
        "volume": "134",
        "issue": "4",
        "pages": "101-112",
        "doi": "10.1093/jambio/lxad001",
        "status": "processed",
        "rating": 5,
        "tags": ["Solanum nigrum", "ендофіти", "ростостимуляція"],
        "study_object": "Solanum nigrum, Bacillus subtilis strain SN-12",
        "methods": "16S rRNA sequencing, IAA assay",
        "description": "Корисна стаття про стимуляцію росту пасльону чорного.",
        "authors": [
            {"role": "author", "family": "Kovalenko", "given_initials": "O. V."}
        ],
    }

    resp = client.post("/api/sources", json=payload)
    assert resp.status_code == 201
    created = resp.json()
    source_id = created["id"]
    assert "Vol. 134, no. 4. P. 101–112." in created["citation_dstu"]
    assert len(created["notes"]) == 1

    # Пошук за латинською назвою виду (префіксний)
    search_latin = client.get("/api/sources", params={"q": "Solan"})
    assert search_latin.status_code == 200
    assert len(search_latin.json()) == 1

    # Пошук за українським словом з опису
    search_uk = client.get("/api/sources", params={"q": "пасльону"})
    assert search_uk.status_code == 200
    assert len(search_uk.json()) == 1
    assert search_uk.json()[0]["match_field"] == "notes"

    # Додавання нотатки-цитати
    note_resp = client.post(
        f"/api/sources/{source_id}/notes",
        json={
            "kind": "quote",
            "page": "105",
            "text": "Strain SN-12 produced 42 ug/mL of indole-3-acetic acid.",
            "comment": "Взяти в розділ 1",
        },
    )
    assert note_resp.status_code == 201
    assert len(client.get("/api/sources", params={"q": "indole"}).json()) == 1

    # Прикріплення файлу
    file_resp = client.post(
        f"/api/sources/{source_id}/files",
        files={"file": ("supplementary_S1.txt", b"heavy metals cadmium tolerance", "text/plain")},
        data={"label": "supplementary S1"},
    )
    assert file_resp.status_code == 201
    file_id = file_resp.json()["id"]

    # Завантаження файлу
    dl = client.get(f"/api/files/{file_id}")
    assert dl.status_code == 200
    assert dl.content == b"heavy metals cadmium tolerance"

    # Видалення джерела разом із файлами
    del_resp = client.delete(f"/api/sources/{source_id}", params={"delete_files": "true"})
    assert del_resp.status_code == 200
    assert client.get(f"/api/sources/{source_id}").status_code == 404
    assert not (config.STORAGE_DIR / file_resp.json()["path"]).exists()


if __name__ == "__main__":
    unittest.main()


# ---- раунд 28: набір джерел дисертації, дублікати, PDF «пачкою», відкриття на диску, читалка -----------------
try:
    import pypdf  # noqa: F401
    HAVE_PDF = True
except ImportError:
    HAVE_PDF = False


def make_pdf(lines):
    """Найпростіший PDF з текстом (рядки — Helvetica) — для тестів без справжніх статей."""
    ops = ["BT /F1 11 Tf 50 780 Td 14 TL"] + ["(%s) Tj T*" % ln.replace("\\", "\\\\").replace("(", "\\(")
                                                .replace(")", "\\)") for ln in lines] + ["ET"]
    stream = "\n".join(ops).encode("latin-1")
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out = bytearray(b"%PDF-1.4\n")
    offs = []
    for n, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % n + o + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


class LibraryTests(_TmpData):
    def setUp(self):
        super().setUp()
        from biobib import library
        self.lib = library

    def test_seed_sources_sections_descriptions_idempotent(self):
        data = self.lib.load_seed()
        self.assertEqual(len(data["sources"]), 27)
        self.assertEqual(len({s["source"].get("doi") or s["source"]["title"] for s in data["sources"]}), 27,
                         "у наборі немає дублікатів")
        rep = self.lib.import_seed(self.conn)
        self.assertEqual(len(rep["added"]), 27)
        self.assertTrue(self.lib.import_seed(self.conn)["skipped"], "вдруге автоматично не імпортується")
        rep2 = self.lib.import_seed(self.conn, force=True)
        self.assertEqual((len(rep2["added"]), len(rep2["existing"])), (0, 27), "примусово — без дублікатів")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0], 27)
        self.assertEqual([t["title"] for t in sections.list_sections(self.conn)],
                         ["Дисертація", "Метааналіз ендофітів"], "окрема папка для набору")
        paths = {s["path"]: s["count"] for s in sections.list_sections(self.conn, all_levels=True)}
        self.assertEqual(paths["Дисертація › Актуальність"], 0)
        self.assertEqual(paths["Метааналіз ендофітів › Метааналізи ефективності PGPB"], 14)
        self.assertEqual(paths["Метааналіз ендофітів › Ендофіти пасльонових (Solanum)"], 7)
        self.assertEqual(len(self.lib.descriptions(self.conn)), 27, "у кожного джерела — опис")
        sid = self.lib.find_source(self.conn, "https://doi.org/10.1093/JXB/erac228")
        src = sections.source_brief(self.conn, self.conn.execute("SELECT * FROM sources WHERE id = ?",
                                                                (sid,)).fetchone())
        self.assertEqual(src["citation_dstu"], "Tran T., French E., Iyer-Pascuzzi A. S. In vitro functional "
                         "characterization predicts the impact of bacterial root endophytes on plant growth. Journal of "
                         "Experimental Botany. 2022. Vol. 73, no. 16. P. 5758–5772. DOI: 10.1093/jxb/erac228.")
        sec = [s for s in sections.list_sections(self.conn, all_levels=True) if s["title"] == "Метааналізи ефективності PGPB"][0]
        bib = sections.bibliography(self.conn, sec["id"]).splitlines()
        self.assertTrue(bib[0].startswith("1. Azarbad H., Junker R. R."), "за абеткою")
        self.assertIn("Art. 858804", "\n".join(bib), "номер статті замість сторінок")

    def test_seed_fills_existing_source_and_dedupe_merges(self):
        own = self.add_source("Carotenoids as antioxidants", 2001, "Krinsky")      # уже було, без DOI й опису
        sub = sections.list_sections(self.conn, sections.list_sections(self.conn)[0]["id"])[0]
        sections.attach(self.conn, own, sub["id"])
        self.lib.import_seed(self.conn)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0], 27)
        row = self.conn.execute("SELECT doi, container_title FROM sources WHERE id = ?", (own,)).fetchone()
        self.assertEqual(row["doi"], "10.1016/S0899-9007(01)00651-7")
        self.assertEqual(row["container_title"], "Назва журналу", "своє, заповнене, не переписується")
        # дублікат з іншим записом DOI: зливається в старіше джерело разом із розділами й нотатками
        dup = self.add_source("Інша назва того самого", 2001, "Krinsky")
        self.conn.execute("UPDATE sources SET doi = 'https://doi.org/10.1016/s0899-9007(01)00651-7' WHERE id = ?",
                          (dup,))
        self.conn.execute("INSERT INTO notes (source_id, kind, text, created_at, updated_at) "
                          "VALUES (?, 'quote', 'Цитата з дубліката', 'x', 'x')", (dup,))
        other = sections.create_section(self.conn, "Розділ 3", sections.list_sections(self.conn)[0]["id"])
        sections.attach(self.conn, dup, other["id"])
        merged = self.lib.dedupe_sources(self.conn)
        self.assertEqual([(m["kept"], m["removed"]) for m in merged], [(own, [dup])])
        self.assertIsNone(self.conn.execute("SELECT 1 FROM sources WHERE id = ?", (dup,)).fetchone())
        self.assertIn(other["id"], sections.section_ids_of(self.conn, own))
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM notes WHERE source_id = ? AND kind = 'quote'",
                                           (own,)).fetchone()[0], 1)
        self.assertEqual(self.lib.dedupe_sources(self.conn), [])

    def test_attach_pdfs_files_zip_duplicates(self):
        import zipfile
        self.lib.import_seed(self.conn)
        sid = self.lib.find_source(self.conn, "10.1111/ppl.13806")
        pdf = make_pdf(["Physiologia Plantarum 2022", "DOI: 10.1111/ppl.13806", "Introduction", "Text."])
        d = os.path.join(self.tmp, "in")
        os.makedirs(d)
        with open(os.path.join(d, "a.pdf"), "wb") as fh:
            fh.write(pdf)
        with open(os.path.join(d, "mili2023.pdf"), "wb") as fh:
            fh.write(b"<html><title>404 Not Found</title></html>")
        rep = self.lib.attach_pdfs(self.conn, [os.path.join(d, "a.pdf"), os.path.join(d, "mili2023.pdf")],
                                   source_id=None if HAVE_PDF else sid)
        self.assertEqual([(n, s_) for n, s_, _t, _h in rep["attached"]], [("a.pdf", sid)])
        self.assertEqual(rep["not_pdf"], ["mili2023.pdf"])
        zpath = os.path.join(self.tmp, "pdfs.zip")
        with zipfile.ZipFile(zpath, "w") as zf:
            zf.writestr("a (1).pdf", pdf)
        rep2 = self.lib.attach_pdfs(self.conn, [zpath, d])
        self.assertEqual(rep2["attached"], [])
        self.assertEqual(len(rep2["duplicate"]), 2, "той самий файл — з ZIP і з теки")
        files = self.lib.files_of(self.conn, sid)
        self.assertEqual(len(files), 1)
        path = self.lib.file_path(self.conn, files[0]["id"])
        self.assertTrue(path.exists() and path.read_bytes() == pdf)
        if HAVE_PDF:
            self.assertIn("10.1111/ppl.13806", self.conn.execute("SELECT extracted_text FROM files").fetchone()[0])

    def test_all_seeds_biopesticides_article_and_non_pdf_files(self):
        names = self.lib.seed_names()
        self.assertEqual(names[0], self.lib.SEED_FILE, "основний набір — першим")
        self.assertIn("biopesticides_article_sources.json", names)
        art = self.lib.load_seed("biopesticides_article_sources.json")
        self.assertEqual(len(art["sources"]), 115)
        self.assertEqual(len({s["files"][0]["sha256"] for s in art["sources"]}), 115, "файли набору не повторюються")
        rep = self.lib.import_all_seeds(self.conn)
        self.assertEqual(len(rep["biopesticides-article-2026-11"]["added"]), 115)
        self.assertTrue(all(r["skipped"] for r in self.lib.import_all_seeds(self.conn).values()), "вдруге — ні")
        self.assertIn("biopesticides_article_sources_2.json", names)
        art2 = self.lib.load_seed("biopesticides_article_sources_2.json")
        self.assertEqual(len(art2["sources"]), 50)
        self.assertEqual(art2["parent_section"], art["parent_section"], "друга порція — у ту саму папку статті")
        self.assertEqual(len(rep["biopesticides-article-2026-11-part2"]["added"]), 50)
        self.assertEqual(len(rep["biopesticides-article-2026-11-part3"]["added"]), 2)
        art4 = self.lib.load_seed("biopesticides_article_sources_4.json")
        self.assertEqual(len(art4["sources"]), 50)
        self.assertEqual(art4["parent_section"], art["parent_section"], "четверта порція — у ту саму папку статті")
        self.assertEqual(len({s["files"][0]["sha256"] for s in art4["sources"]}), 50, "файли набору не повторюються")
        self.assertEqual(len(rep["biopesticides-article-2026-12-part4"]["added"]), 50)
        art5 = self.lib.load_seed("biopesticides_article_sources_5.json")
        self.assertEqual(len(art5["sources"]), 6)
        self.assertEqual(art5["parent_section"], art["parent_section"], "п'ята порція — у ту саму папку статті")
        self.assertEqual(len(rep["biopesticides-article-2026-12-part5"]["added"]), 6)
        art6 = self.lib.load_seed("biopesticides_article_sources_6.json")
        self.assertEqual(len(art6["sources"]), 5)
        self.assertEqual(art6["parent_section"], art["parent_section"], "шоста порція — у ту саму папку статті")
        self.assertEqual(len(rep["biopesticides-article-2026-12-part6"]["added"]), 5)
        art7 = self.lib.load_seed("biopesticides_article_sources_7.json")
        self.assertEqual(len(art7["sources"]), 78, "джерела розділу 1 за порядком появи в тексті")
        self.assertEqual(art7["parent_section"], "Стаття, розділ 1: джерела за порядком")
        rep7 = rep["biopesticides-article-2026-12-chapter1"]
        self.assertEqual(len(rep7["added"]), 2, "нові лише два джерела без PDF (офіційні дані про органіку)")
        self.assertEqual(len(rep7["added"]) + len(rep7["updated"]) + len(rep7["existing"]), 78)
        self.assertTrue(all(it["source"]["for_dissertation"].startswith("№ ") for it in art7["sources"]),
                        "номер у списку розділу 1 — у полі «для дисертації»")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0],
                         27 + 115 + 50 + 2 + 50 + 6 + 5 + 2)
        sid5 = self.lib.find_source(self.conn, "10.36742/2410-0919-2026-1-17")
        self.assertIsNotNone(sid5)
        paths = {s["path"]: s["count"] for s in sections.list_sections(self.conn, all_levels=True)}
        self.assertEqual(paths["Стаття: препаративні форми біопестицидів › Тверді та полімерні форми"], 8 + 13)
        self.assertEqual(paths["Стаття: препаративні форми біопестицидів › Техніка внесення, ад'юванти, бакові суміші"], 14)
        self.assertIn("Метааналіз ендофітів › Інше", paths, "старий набір на місці")
        self.assertEqual(paths["Стаття: препаративні форми біопестицидів › Інокуляція насіння (вітчизняні дослідження)"], 6)
        sid = self.lib.find_source(self.conn, "10.3390/pr14121996")
        src = sections.source_brief(self.conn, self.conn.execute("SELECT * FROM sources WHERE id = ?",
                                                                (sid,)).fetchone())
        self.assertTrue(src["citation_dstu"].startswith("Luft L., Tonato D., Valente I. L. et al. Development of"))
        # не-PDF файл набору (вивантаження реєстру .xlsx) прикріплюється до свого джерела за вмістом
        item = [s for s in art["sources"] if s["file_name"].endswith(".xlsx") and "Derzhreiestr" in s["file_name"]][0]
        fake = os.path.join(self.tmp, "reg.xlsx")
        with open(fake, "wb") as fh:
            fh.write(b"PK\x03\x04 not really a workbook")
        saved = self.lib.sha256
        self.lib.sha256 = lambda b: item["files"][0]["sha256"] if b.startswith(b"PK\x03\x04 not") else saved(b)
        try:
            rep = self.lib.attach_pdfs(self.conn, [fake])
        finally:
            self.lib.sha256 = saved
        reg = self.lib.find_source(self.conn, "", item["source"]["title"], item["source"].get("year"))
        self.assertEqual([(s_, how) for _n, s_, _t, how in rep["attached"]], [(reg, "файл набору")])
        self.assertTrue(self.lib.files_of(self.conn, reg)[0]["original_name"].endswith(".xlsx"))

    def test_open_on_disk(self):
        calls = []
        saved = self.lib.OPENER
        self.lib.OPENER = calls.append
        try:
            p = os.path.join(self.tmp, "x.pdf")
            with open(p, "wb") as fh:
                fh.write(make_pdf(["x"]))
            self.assertTrue(self.lib.open_on_disk(p))
            self.assertTrue(self.lib.open_on_disk(p, reveal=True))
            self.assertFalse(self.lib.open_on_disk(p + ".missing"))
        finally:
            self.lib.OPENER = saved
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[0][-1].endswith("x.pdf"))

    def test_reflow_paragraphs_headings_headers_refs(self):
        body = ("Plant growth promoting bacteria are widely studied as biofertilizers in many crops and "
                "regions of the world today")
        pages = []
        for n in range(1, 5):
            lines = [f"Journal of Things {n} (2022) 1-10", "Smith et al. Bacteria and plants"]
            if n == 1:
                lines += ["Abstract", body, "and they help plants under drought.", "1. Introduction"]
            lines += [body + f" (page {n})", "with some hyphen-", "ated words and com-", "pound P-", "uptake terms here.", "Short end.",
                      body + f" again {n}", "final sentence of the page."]
            if n == 4:
                lines += ["References", "Smith, A. (2020). First paper title. Journal 1, 1-2.",
                          "Brown, B. (2019). Second paper. Journal 2, 3-4."]
            lines.append(str(n))
            pages.append("\n".join(lines))
        blocks = self.lib.reflow(pages)
        texts = [b["text"] for b in blocks]
        self.assertFalse([t for t in texts if t.startswith(("Journal of Things", "Smith et al."))], "колонтитули")
        heads = [b["text"] for b in blocks if b["t"] == "h"]
        self.assertEqual(heads, ["Abstract", "1. Introduction", "References"])
        joined = " ".join(texts)
        self.assertIn("hyphenated words and compound P-uptake terms here.", joined)
        refs = [b["text"] for b in blocks if b["t"] == "r"]
        self.assertEqual(len(refs), 2)
        self.assertTrue(refs[1].startswith("Brown, B."))
        self.assertNotIn("4", [t.strip() for t in texts], "номери сторінок прибрано")

    @unittest.skipUnless(HAVE_API and HAVE_PDF, "FastAPI/httpx/pypdf не встановлено")
    def test_api_reader_and_open(self):
        from fastapi.testclient import TestClient

        from biobib.main import app
        self.lib.import_seed(self.conn)
        sid = self.lib.find_source(self.conn, "10.1111/ppl.13806")
        d = os.path.join(self.tmp, "p.pdf")
        with open(d, "wb") as fh:
            fh.write(make_pdf(["DOI 10.1111/ppl.13806", "Introduction", "Bacteria help plants under drought."]))
        self.lib.attach_pdfs(self.conn, [d])
        calls = []
        saved = self.lib.OPENER
        self.lib.OPENER = calls.append
        try:
            with TestClient(app) as c:
                data = c.get(f"/api/read/{sid}").json()
                self.assertIn("Tufail", data["source"]["citation_dstu"])
                self.assertTrue(data["source"]["description"])
                self.assertIn("Introduction", [t["text"] for t in data["toc"]])
                self.assertIn("Bacteria help plants", " ".join(b["text"] for b in data["blocks"]))
                self.assertEqual(c.get(f"/reader/{sid}").status_code, 200)
                fid = data["file_id"]
                self.assertEqual(c.post(f"/api/files/{fid}/open").status_code, 403, "без X-BioBib — ні")
                self.assertEqual(c.post(f"/api/files/{fid}/open?reveal=1", headers={"X-BioBib": "1"}).status_code,
                                 200)
                self.assertEqual(c.get("/api/read/99999").status_code, 404)
        finally:
            self.lib.OPENER = saved
        self.assertEqual(len(calls), 1)


# ---- раунд 30: BioBib — окрема програма (BioBib.exe): тека даних, перенесення, одна копія, нові API -----------
class UpdatesTests(_TmpData):
    """Автооновлення наборів з GitHub (updates.py) — з підставним «GitHub» замість мережі."""

    BASE = "https://api.github.com/repos/o/r/contents/clipboard-manager/biobib/seed?ref="
    RAW = "https://raw.githubusercontent.com/o/r/main/clipboard-manager/biobib/seed/"

    def setUp(self):
        super().setUp()
        import json
        import urllib.error

        from biobib import library, updates
        self.json, self.err, self.lib, self.upd = json, urllib.error, library, updates
        self.files: dict[str, bytes] = {}
        self.calls: list[str] = []
        os.environ.pop("BIOBIB_SEED_BRANCH", None)

    def seed(self, n, sid="extra-2026-12", parent="Нова стаття"):
        return {"version": 1, "id": sid, "parent_section": parent, "sections": ["Огляди"],
                "sources": [{"files": [], "sections": ["Огляди"],
                             "source": {"type": "article", "title": f"Extra source number {i}", "year": 2025,
                                        "doi": f"10.9999/extra.{i}", "authors": [{"family": "Smith",
                                                                                   "given_initials": "J."}]}}
                            for i in range(1, n + 1)]}

    def put(self, name, data):
        self.files[name] = data if isinstance(data, bytes) else self.json.dumps(data).encode()

    def fetch(self, url):
        self.calls.append(url)
        if url == self.BASE + "main":
            import hashlib
            return self.json.dumps([{"type": "file", "name": n, "size": len(b),
                                     "sha": hashlib.sha1(b).hexdigest(), "download_url": self.RAW + n}
                                    for n, b in self.files.items()]).encode()
        if url.startswith(self.RAW) and url[len(self.RAW):] in self.files:
            return self.files[url[len(self.RAW):]]
        raise self.err.HTTPError(url, 404, "Not Found", None, None)

    def sync(self):
        return self.upd.sync(fetch=self.fetch, repo="o/r")

    def count(self):
        return self.conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]

    def test_new_set_from_github_is_downloaded_and_imported_once(self):
        first = self.sync()                              # вбудовані набори + нічого нового на «GitHub»
        base = self.count()
        self.assertTrue(first["ok"])
        self.put("extra_sources.json", self.seed(2))
        st = self.sync()
        self.assertEqual((st["ok"], st["branch"], st["downloaded"], st["added"]),
                         (True, "main", ["extra_sources.json"], 2))
        self.assertEqual(self.count(), base + 2)
        self.assertIn("Extra source number 1", st["added_titles"])
        self.assertTrue((self.lib.updates_dir() / "extra_sources.json").is_file())
        self.assertEqual(list(st["sets"]), ["extra-2026-12"], "службові файли — не набори")
        (self.lib.updates_dir() / "junk.json").write_text("[1, 2]", encoding="utf-8")
        self.assertNotIn("seed", self.lib.import_all_seeds(self.conn), "не набір — пропускається")
        paths = {s["path"] for s in sections.list_sections(self.conn, all_levels=True)}
        self.assertIn("Нова стаття › Огляди", paths)
        again = self.sync()
        self.assertEqual((again["downloaded"], again["added"]), ([], 0), "без змін — нічого не качає й не додає")
        self.assertEqual(self.count(), base + 2)
        self.assertEqual(self.upd.last_status(self.conn)["added"], 0)

    def test_changed_set_adds_only_new_sources_and_keeps_user_edits_and_deletions(self):
        self.put("extra_sources.json", self.seed(2))
        self.sync()
        sid1 = self.lib.find_source(self.conn, "10.9999/extra.1")
        sid2 = self.lib.find_source(self.conn, "10.9999/extra.2")
        self.conn.execute("UPDATE sources SET title = 'Моя назва' WHERE id = ?", (sid1,))
        self.conn.commit()
        from fastapi.testclient import TestClient

        from biobib.main import app
        with TestClient(app) as c:                        # видаляє користувач — у бібліотеці
            self.assertEqual(c.delete(f"/api/sources/{sid2}").status_code, 200)
        self.put("extra_sources.json", self.seed(3))      # на GitHub закомітили нову версію набору: +1 джерело
        st = self.sync()
        self.assertEqual((st["downloaded"], st["added"]), (["extra_sources.json"], 1))
        self.assertIsNotNone(self.lib.find_source(self.conn, "10.9999/extra.3"))
        self.assertIsNone(self.lib.find_source(self.conn, "10.9999/extra.2"), "видалене не повертається")
        self.assertEqual(self.conn.execute("SELECT title FROM sources WHERE id = ?", (sid1,)).fetchone()[0],
                         "Моя назва", "правки користувача не перезаписуються")

    def test_github_version_of_bundled_set_wins(self):
        self.lib.import_all_seeds(self.conn)
        base = self.count()
        data = self.lib.load_seed()
        data["sources"].append(self.seed(1)["sources"][0])
        self.put(self.lib.SEED_FILE, data)
        st = self.sync()
        self.assertEqual(st["added"], 1)
        self.assertEqual(len(self.lib.load_seed()["sources"]), 28, "свіжіша версія з GitHub")
        self.assertEqual(self.count(), base + 1)

    def test_bad_files_offline_and_legacy_markers(self):
        self.put("broken.json", b"{not json")
        self.put("notes.txt", b"hello")
        self.put("evil.json", {"id": "x", "sources": [{"source": {}}]})
        st = self.sync()
        self.assertEqual(sorted(st["rejected"]), ["broken.json", "evil.json"])
        self.assertEqual(st["downloaded"], [])
        self.assertFalse((self.lib.updates_dir() / "notes.txt").exists())

        def offline(url):
            raise self.err.URLError("no network")
        n = self.count()
        st = self.upd.sync(fetch=offline, repo="o/r")
        self.assertFalse(st["ok"])
        self.assertIn("немає зв'язку", st["error"])
        self.assertEqual(self.count(), n, "без мережі — бібліотека як була")
        # позначка старої версії програми (без відбитка): набір не імпортується вдруге, лише отримує відбиток
        self.conn.execute("UPDATE settings SET value = '{\"added\": 27}' WHERE key = 'seed_imported:endophyte-meta-2026-11'")
        self.conn.commit()
        self.assertTrue(self.lib.import_seed(self.conn)["skipped"])
        row = self.conn.execute("SELECT value FROM settings WHERE key = 'seed_imported:endophyte-meta-2026-11'").fetchone()
        self.assertEqual(self.json.loads(row[0])["sha"], self.lib.seed_digest(self.lib.load_seed()))

    def test_branch_order_and_missing_branch(self):
        os.environ["BIOBIB_SEED_BRANCH"] = "feature/x"
        try:
            self.assertEqual(self.upd.branches()[0], "feature/x")
            self.assertEqual(self.upd.branches()[-1], "main")
            self.lib.import_all_seeds(self.conn)
            self.put("extra_sources.json", self.seed(1))
            st = self.sync()                              # гілки feature/x немає (злили PR) — береться main
            self.assertEqual((st["branch"], st["added"]), ("main", 1))
            self.assertTrue(self.calls[0].endswith("ref=feature%2Fx"))
        finally:
            del os.environ["BIOBIB_SEED_BRANCH"]

    @unittest.skipUnless(HAVE_API, "FastAPI/httpx не встановлено")
    def test_api_status(self):
        from fastapi.testclient import TestClient

        from biobib.main import app
        self.lib.import_all_seeds(self.conn)
        self.put("extra_sources.json", self.seed(1))
        self.sync()
        with TestClient(app) as c:
            st = c.get("/api/updates").json()
            self.assertEqual((st["added"], st["branch"], st["running"]), (1, "main", False))
            self.assertEqual(c.post("/api/updates/sync").status_code, 409, "у тестах оновлення вимкнено")


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.saved = (config.DATA_DIR, config.DB_PATH, config.STORAGE_DIR)

    def tearDown(self):
        config.DATA_DIR, config.DB_PATH, config.STORAGE_DIR = self.saved
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_data_dir_and_migration_from_clipboard_memory(self):
        from pathlib import Path

        from biobib import desktop
        os.environ["BIOBIB_DIR"] = os.path.join(self.tmp, "bb")
        os.environ["CLIPBOARD_MEMORY_DIR"] = os.path.join(self.tmp, "cm")
        try:
            self.assertEqual(desktop.default_data_dir(), Path(self.tmp) / "bb")
            self.assertEqual(desktop.legacy_data_dir(), Path(self.tmp) / "cm" / "biobib")
        finally:
            del os.environ["BIOBIB_DIR"], os.environ["CLIPBOARD_MEMORY_DIR"]
        old, new = Path(self.tmp) / "cm" / "biobib", Path(self.tmp) / "bb"
        self.assertFalse(desktop.migrate(new, old), "нема старої бібліотеки — нічого")
        (old / "storage" / "3").mkdir(parents=True)
        (old / "biobib.db").write_bytes(b"db")
        (old / "storage" / "3" / "a.pdf").write_bytes(b"%PDF-1.4")
        self.assertTrue(desktop.migrate(new, old))
        self.assertEqual((new / "biobib.db").read_bytes(), b"db")
        self.assertEqual((new / "storage" / "3" / "a.pdf").read_bytes(), b"%PDF-1.4")
        self.assertTrue((old / "biobib.db").exists(), "стара копія лишається")
        (new / "biobib.db").write_bytes(b"newer")
        self.assertFalse(desktop.migrate(new, old), "уже перенесено — не перезаписує")
        self.assertEqual((new / "biobib.db").read_bytes(), b"newer")

    @unittest.skipUnless(HAVE_API, "FastAPI/httpx не встановлено")
    def test_single_instance_and_run(self):
        from pathlib import Path

        from biobib import desktop, server
        d = Path(self.tmp) / "lib"
        config.configure(d)
        url = server.ensure_running()
        try:
            self.assertEqual(desktop.find_running(d), url)
            self.assertIsNone(desktop.find_running(Path(self.tmp) / "other"), "інша тека — інша бібліотека")
            # друга копія: не запускає сервер, лише повертає адресу першої
            self.assertEqual(desktop.main(["--data-dir", str(d), "--no-browser"]), 0)
        finally:
            server.stop()
        self.assertEqual(desktop.main(["--data-dir", str(Path(self.tmp) / "run"), "--no-browser", "--no-tray",
                                       "--exit-after", "0.5"]), 0)
        self.assertTrue((Path(self.tmp) / "run" / "biobib.db").exists())


@unittest.skipUnless(HAVE_API and HAVE_PDF, "FastAPI/httpx/pypdf не встановлено")
class WebLibraryTests(_TmpData):
    def test_attach_pdfs_dedupe_sections_description(self):
        from fastapi.testclient import TestClient

        from biobib import library
        from biobib.main import app
        library.import_seed(self.conn)
        sid = library.find_source(self.conn, "10.3389/fpls.2022.858804")
        pdf = make_pdf(["Frontiers in Plant Science", "doi: 10.3389/fpls.2022.858804", "INTRODUCTION", "Text."])
        with TestClient(app) as c:
            self.assertEqual(c.get("/api/health").json()["app"], "biobib")
            files = [("files", ("a.pdf", pdf, "application/pdf")), ("files", ("a copy.pdf", pdf, "application/pdf")),
                     ("files", ("page.pdf", b"<html>404</html>", "application/pdf"))]
            rep = c.post("/api/attach-pdfs", files=files).json()
            self.assertEqual([a["source_id"] for a in rep["attached"]], [sid])
            self.assertEqual(len(rep["duplicate"]), 1)
            self.assertEqual(rep["not_pdf"], ["page.pdf"])
            listed = {s["id"]: s for s in c.get("/api/sources").json()}
            self.assertTrue(listed[sid]["description"].startswith("Метааналіз ефективності PSB"))
            self.assertEqual(listed[sid]["file_count"], 1)
            # дублікат джерела — зливається
            r = c.post("/api/sources", json={"title": "Копія", "doi": "https://doi.org/10.3389/FPLS.2022.858804"})
            self.assertEqual(r.status_code, 201)
            self.assertEqual(c.post("/api/dedupe").json()["sources_removed"], 1)
            self.assertEqual(len(c.get("/api/sources").json()), 27)
            # розділи: порядок
            tops = [s for s in c.get("/api/sections").json() if s["parent_id"] is None]
            self.assertEqual([t["title"] for t in tops], ["Дисертація", "Метааналіз ендофітів"])
            self.assertTrue(c.post(f"/api/sections/{tops[1]['id']}/move?delta=-1").json()["moved"])
            self.assertEqual([s["title"] for s in c.get("/api/sections").json() if s["parent_id"] is None],
                             ["Метааналіз ендофітів", "Дисертація"])
