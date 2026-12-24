"""Форматування: перетворення введеного тексту на готовий до вставки результат (без GUI)."""

from __future__ import annotations

import re

_NUMBERS = re.compile(r"[0-9]+")
_HEX = re.compile(r"^#[0-9a-fA-F]{6}$")


def format_link_user(text: str) -> str:
    """Приймає ID користувачів — поодинокі чи кілька, розділені комою та/або пробілами/переносами,
    у будь-якому вигляді, зокрема «User#123». З кожного значення береться лише число, і для кожного
    видається конструкція ``{LINK:USER:<число>:E}``; кілька конструкцій розділяються «, ».

    ``123, User#45312  23512`` → ``{LINK:USER:123:E}, {LINK:USER:45312:E}, {LINK:USER:23512:E}``
    Порожній результат — якщо в тексті немає жодного числа."""
    return ", ".join("{LINK:USER:%s:E}" % n for n in _NUMBERS.findall(text or ""))


def format_cards_added(text: str) -> str:
    """Числа (ID карток) → речення для звіту про підозрілий вхід.

    ``1245 1231, 236532`` → ``Cards 1245, 1231, 236532 were added during suspicious login.``
    ``23465``             → ``Card 23465 was added during suspicious login.``
    Дублікати зберігаються як введено. Порожній результат — якщо чисел немає."""
    nums = _NUMBERS.findall(text or "")
    if not nums:
        return ""
    if len(nums) == 1:
        return f"Card {nums[0]} was added during suspicious login."
    return f"Cards {', '.join(nums)} were added during suspicious login."


_USER_REF = re.compile(r"user\s*#\s*([0-9]+)", re.IGNORECASE)


_USER2 = re.compile(r"\{LINK:USER:[0-9]+:E\}|user\s*#\s*([0-9]+)|(?<![\w#{:])([0-9]+)(?![\w}])", re.IGNORECASE)


def format_user_text(text: str) -> str:
    """USER 2: довільний текст, у якому кожне «User #13513» («User#13513», «user # 13513») і кожне окреме число
    («214», як у USER) замінюється на ``{LINK:USER:13513:E}``; готові ``{LINK:USER:…:E}`` і решта тексту — без змін."""
    text = text or ""
    if not text.strip():
        return ""

    def sub(m):
        num = m.group(1) or m.group(2)
        return "{LINK:USER:%s:E}" % num if num else m.group(0)
    return _USER2.sub(sub, text)


SUSPICIOUS_PREFIX = "Suspicious cards were added."
_SUSPICIOUS_PREFIX_RE = re.compile(r"^\s*suspicious\s+(?:cards\s+were|card\s+was)\s+added\s*\.?", re.IGNORECASE)


def format_suspicious_cards(text: str) -> str:
    """Числа (ID карток) → ``Suspicious cards 1245, 1254, 2365 were added.``

    ``1246, 13254, 123, 124 13531`` → ``Suspicious cards 1246, 13254, 123, 124, 13531 were added.``
    ``1234`` (одне значення) → ``Suspicious card 1234 was added.``
    Порожній результат — якщо чисел немає."""
    nums = _NUMBERS.findall(text or "")
    if not nums:
        return ""
    if len(nums) == 1:
        return f"Suspicious card {nums[0]} was added."
    return f"Suspicious cards {', '.join(nums)} were added."


def append_suspicious_cards(base: str, result: str) -> str:
    """Append для «Suspicious cards»: у записі «Suspicious cards were added. Blacklisted, …» початок
    «Suspicious cards were added.» замінюється на результат форматування (з номерами), решта лишається:

    ``Suspicious cards were added. Blacklisted, unsolicited charges refunded`` + ``Suspicious cards 1245, 1254 were added.``
    → ``Suspicious cards 1245, 1254 were added. Blacklisted, unsolicited charges refunded``
    ``Suspicious cards were added. Blacklisted`` + ``Suspicious card 1245 was added.`` → ``Suspicious card 1245 was added. Blacklisted``
    Якщо запис починається інакше — результат просто дописується в кінець."""
    base = (base or "").strip()
    m = _SUSPICIOUS_PREFIX_RE.match(base)
    if m:                                   # регістр і зайві пробіли в початку запису не заважають
        rest = base[m.end():]
        return result + (" " + rest if rest and not rest[0].isspace() else rest)
    return append_result(base, result)


def compose_phrases(chosen) -> str:
    """Швидкі фрази → готовий текст: кожна фраза — САМЕ той текст, що написано на ній, у порядку вибору (номери
    1, 2, 3 у правій колонці). Між реченнями — пробіл; фраза без розділового знака в кінці отримує крапку, якщо
    за нею йде ще одна («Active subscriptions were refunded. Ignore billing check flag was set.»)."""
    texts = [(p.get("text") or "").strip() for p in (chosen or ())]
    return join_sentences([t for t in texts if t])


def join_sentences(texts) -> str:
    texts = [t.strip() for t in texts if t and t.strip()]
    out = []
    for i, t in enumerate(texts):
        if i < len(texts) - 1 and t[-1] not in ".!?:;,…":
            t += "."
        out.append(t)
    return " ".join(out)


FORMATTERS = {
    "link_user": format_link_user,
    "cards_added": format_cards_added,
    "suspicious_cards": format_suspicious_cards,
    "link_user_text": format_user_text,
}

# Які кнопки має панель формату: copy — просто скопіювати результат;
# append — дописати результат до вибраного запису (і скопіювати вже склеєний текст)
FORMAT_ACTIONS = {
    "link_user": ("copy",),
    "cards_added": ("copy", "append"),
    "suspicious_cards": ("copy", "append"),
}

# Формати, у яких Append склеює текст не просто через пробіл
APPENDERS = {
    "suspicious_cards": lambda base, result: append_suspicious_cards(base, result),
}


def format_actions(fmt_type: str) -> tuple[str, ...]:
    return FORMAT_ACTIONS.get(fmt_type, ("copy",))


def append_result(base: str, result: str) -> str:
    """Дописує результат форматування до тексту запису через пробіл (сам запис не змінюється)."""
    base = (base or "").rstrip()
    return f"{base} {result}" if base else result


def join_values(values, sep: str = ", ") -> str:
    """Об'єднує кілька значень в одне через кому: ``["1242", "1234"]`` → ``1242, 1234``."""
    return sep.join(v.strip() for v in values if v and v.strip())


def apply_format(fmt_type: str, text: str) -> str:
    fn = FORMATTERS.get(fmt_type)
    return fn(text) if fn else ""


# --------------------------------------------------------------------------- #
#  «Об'єднати і копіювати» з історії: варіанти склеювання (реєстр; нові варіанти додаються сюди)
# --------------------------------------------------------------------------- #
# (id, підпис у меню, шаблон або None). Шаблон: {values} — обрані значення через кому, від старішого до новішого.
MERGE_ACTIONS = [
    ("suspicious", "Копіювати як Suspicious cards", "Suspicious cards {values} were added."),
    ("test", "Копіювати як Test cards", "Test cards {values} were added"),
    ("plain", "Об'єднати і копіювати", None),
]


def apply_merge(action_id: str, values) -> str:
    """Значення (у хронологічному порядку) → текст для буфера за варіантом ``action_id``."""
    joined = join_values(values)
    if not joined:
        return ""
    if action_id == "suspicious" and len([v for v in re.split(r"[,\s]+", joined) if v]) == 1:
        return f"Suspicious card {joined} was added."      # одне значення — однина
    for aid, _label, template in MERGE_ACTIONS:
        if aid == action_id:
            return template.format(values=joined) if template else joined
    return joined


# --------------------------------------------------------------------------- #
#  Копіпасти v.2: основний текст + дерево аппендів
# --------------------------------------------------------------------------- #
V2_KINDS = ("end", "group", "addon")      # кінцевий · підгрупа (відкриває наступне вікно) · додатковий (з галочкою)
V2_MAX_DEPTH = 8                          # ті самі межі, що й у конструктора: аппенди ⇄ конструктор без втрат
V2_MAX_NODES = 80
V2_MAX_TEXT = 3000
MAX_SHARED_ID = 64


def _shared_id(raw) -> str | None:
    """Посилання вузла на спільний (крос-копіпастний) варіант пресета; None, якщо немає / недійсне."""
    return raw.strip()[:MAX_SHARED_ID] if isinstance(raw, str) and raw.strip() else None


def clean_v2(raw) -> dict | None:
    """Перевіряє/нормалізує ``{"options": [вузли]}``; None, якщо аппендів немає. Вузол: {id, text, kind, join?, on?,
    children?} і, як у конструктора, color? / label? (як показувати у виборі) / folder? (підгрупа-папка на першому
    кроці) / full? (текст — ПОВНИЙ, замінює побудоване до нього) / shared? (id спільного варіанта)."""
    import uuid

    def clean_list(items, depth: int) -> list[dict]:
        out = []
        if not isinstance(items, list) or depth > V2_MAX_DEPTH:
            return out
        for n in items[:V2_MAX_NODES]:
            if not isinstance(n, dict) or not isinstance(n.get("text"), str) or not n["text"].strip():
                continue
            kind = n.get("kind") if n.get("kind") in V2_KINDS else "end"
            node = {"id": str(n.get("id") or uuid.uuid4().hex), "text": n["text"].strip()[:V2_MAX_TEXT], "kind": kind}
            if kind == "group":
                node["join"] = bool(n.get("join", True))      # чи додається текст самої підгрупи в результат
                node["children"] = clean_list(n.get("children"), depth + 1)
                if n.get("folder") is True and depth == 0:
                    node["folder"] = True                     # папка: обраний у ній шлях дописується, вибір — знову
                    node["join"] = False
            elif kind == "addon":
                node["on"] = bool(n.get("on", False))          # увімкнений за замовчуванням
            if kind != "addon" and not node.get("folder") and n.get("full") is True:
                node["full"] = True
            if isinstance(n.get("color"), str) and _HEX.match(n["color"]):
                node["color"] = n["color"].lower()
            if isinstance(n.get("label"), str) and n["label"].strip():
                node["label"] = n["label"].strip()[:V2_MAX_TEXT]
            if _shared_id(n.get("shared")):
                node["shared"] = _shared_id(n["shared"])
            out.append(node)
        return out

    opts = clean_list(raw.get("options") if isinstance(raw, dict) else None, 0)
    return {"options": opts} if opts else None


def v2_compose(main: str, steps, addons) -> str:
    """Основний текст + обрані аппенди (у порядку кліків) + позначені додаткові — через пробіл."""
    parts = [main or "", *steps, *addons]
    return " ".join(p.strip() for p in parts if p and p.strip())


# --------------------------------------------------------------------------- #
#  Дані з історії буфера (найновіші — першими)
# --------------------------------------------------------------------------- #
_NUMERIC_ENTRY = re.compile(r"^[0-9][0-9,\s]*$")
# формати, що з порожнім полем беруть останні числові значення з історії
AUTO_HISTORY_FORMATS = {"suspicious_cards", "cards_added"}


def numbers_from_history(texts) -> str:
    """Останні поспіль числові записи історії (найновіший першим) → «123, 542, 1234, 2365, 4562».
    Числовий запис — лише цифри, коми й пробіли; перший запис з будь-яким іншим знаком (текст, крапка, дефіс…) — стоп."""
    nums: list[str] = []
    for t in texts:
        s = (t or "").strip()
        if not s or not _NUMERIC_ENTRY.match(s):
            break
        nums += _NUMBERS.findall(s)
    return ", ".join(nums)


# «Added cards» (папка «Suspicious login») — попередня логіка: лише останні поспіль записи, що є РІВНО 4 цифрами
# (останні цифри картки); перший запис, що не є просто 4 цифрами, — стоп. Одне вікно результату.
SINGLE_RESULT_FORMATS = {"cards_added"}
_FOUR_DIGITS = re.compile(r"^[0-9]{4}$")


def recent_four_digit_entries(texts) -> list[str]:
    """Останні поспіль записи історії з рівно 4 цифр (найновіший першим, без повторів); перший інший запис — стоп.

    ``["1234", "5678", "text", "9999"]`` → ``["1234", "5678"]``;  ``["12345", "1234"]`` → ``[]``"""
    out: list[str] = []
    for t in texts:
        s = (t or "").strip()
        if not _FOUR_DIGITS.match(s):
            break
        if s not in out:
            out.append(s)
    return out


# Запис історії, що складається лише з номерів (користувачі, картки, …): «214512 66413241, #124521», «User123»,
# «#User123», «User #5», «{LINK:USER:7:E}»; номери розділяються пробілами, «,», «.», «;» або «:».
_NUM_TOKEN = re.compile(r"\{LINK:[A-Z_]+:([0-9]+):E\}|#?\s*(?:[A-Za-z]+\s*)?#?\s*([0-9]+)|[\s,.;:]+")
MAX_RECENT_NUMBERS = 30


def numbers_of_entry(text: str) -> list[str] | None:
    """Номери з одного запису історії (у порядку тексту) або None, якщо в записі є ще щось, крім номерів і розділювачів."""
    s = (text or "").strip()
    if not s:
        return None
    pos, out = 0, []
    while pos < len(s):
        m = _NUM_TOKEN.match(s, pos)
        if not m or m.end() == pos:
            return None
        num = m.group(1) or m.group(2)
        if num:
            out.append(num)
        pos = m.end()
    return out or None


def recent_numbers(texts, limit: int = MAX_RECENT_NUMBERS) -> list[str]:
    """Номери з ОСТАННІХ записів історії (найновіший запис першим): записи з текстом на початку пропускаються,
    далі береться неперервна серія «номерних» записів (до першого запису з текстом). Без повторів, до ``limit``.

    ``["214512 66413241, #124521", "2141"]`` → ``["214512", "66413241", "124521", "2141"]``"""
    out: list[str] = []
    started = False
    for t in texts:
        nums = numbers_of_entry(t)
        if nums is None:
            if started:
                break
            continue
        started = True
        for n in nums:
            if n not in out:
                out.append(n)
                if len(out) >= limit:
                    return out
    return out


_USER_ENTRY = re.compile(r"^\s*(?:\{LINK:USER:([0-9]+):E\}|(?:user\s*#\s*)?([0-9]+))\s*$", re.IGNORECASE)


def user_ids_from_history(texts, limit: int = 8, split: bool = False) -> list[str]:
    """Користувачі для заглушок «___» по черзі (попередня механіка): записи історії, що є ОДНИМ користувачем
    (``{LINK:USER:1236:E}``, «User #1236» або просто число), найновіший першим, без повторів, до ``limit``;
    решта записів пропускається.

    ``split=True`` (галочка «Кілька чисел в одному записі — окремі користувачі»): запис лише з номерів
    («1245, 235636 135») дає кількох користувачів — у порядку тексту: 1245, 235636, 135."""
    out: list[str] = []
    for t in texts:
        if split:
            uids = numbers_of_entry(t) or []
        else:
            m = _USER_ENTRY.match(t or "")
            uids = [m.group(1) or m.group(2)] if m else []
        for uid in uids:
            if uid not in out:
                out.append(uid)
                if len(out) >= limit:
                    return out
    return out


# Email — будь-що вигляду «текст@домен.текст» (будь-які символи, крім пробілів і розділових знаків навколо):
# name@mail.com, ім'я@пошта.укр, a+b@sub.domain.co.uk. Крапка в кінці речення до email не входить.
_EMAIL_CH = r"[^\s@<>()\[\]{}\"',;:!?«»…]"
_EMAIL = re.compile(r"%s+@%s+\.(?:(?!\.)%s)+" % (_EMAIL_CH, _EMAIL_CH, _EMAIL_CH))


def last_email(texts) -> str | None:
    """Найновіший email в історії буфера (перший email у найновішому записі, де він є)."""
    for t in texts:
        m = _EMAIL.search(t or "")
        if m:
            return m.group(0)
    return None


def last_user_id(texts) -> str | None:
    """Найновіший користувач з історії: ``{LINK:USER:1236:E}``, «User #1236», «#User12» або просто число «214»."""
    users = recent_numbers(texts, 1)
    return users[0] if users else None


def user_links(uids) -> str:
    """``["1", "2"]`` → ``{LINK:USER:1:E}, {LINK:USER:2:E}``."""
    return ", ".join(user_link(u) for u in uids if u)


def user_link(uid: str) -> str:
    return "{LINK:USER:%s:E}" % uid


_PLACEHOLDER = re.compile(r"_{3,}")


def has_user_placeholder(text: str) -> bool:
    """Текст із заглушкою «___» (3+ підкреслення) — такі записи за замовчуванням підставляють користувача з історії."""
    return bool(_PLACEHOLDER.search(text or ""))


_EMAIL_PLACEHOLDER = re.compile(r"(\be-?mail\s+)_{3,}", re.IGNORECASE)
MAX_USER_PLACEHOLDERS = 8


def fill_email(text: str, email: str | None) -> str:
    """«Email _____ was connected …» → «Email name@mail.com was connected …» (заглушка одразу після слова Email)."""
    if not email:
        return text
    return _EMAIL_PLACEHOLDER.sub(lambda m: m.group(1) + email, text or "")


def apply_user_link(text: str, uids, tail_uids=None) -> str:
    """Заглушки «___» (3+ підкреслення) → користувачі з історії ПО ЧЕРЗІ: перша — останній користувач,
    друга — передостанній … (до 8). Якщо користувачів менше, ніж заглушок, решта лишається «___».
    Без заглушки — дописує « in {LINK:USER:…:E}, {LINK:USER:…:E}» (усі користувачі з останніх записів) у кінець.
    ``uids`` — рядок або список (найновіший першим); ``tail_uids`` — користувачі для « in …» (типово — ``uids``)."""
    if isinstance(uids, str):
        uids = [uids]
    uids = [u for u in (uids or []) if u]
    if _PLACEHOLDER.search(text or ""):
        if not uids:
            return text
        users = uids[:MAX_USER_PLACEHOLDERS]
        used = 0

        def sub(m):
            nonlocal used
            if used < len(users):
                used += 1
                return user_link(users[used - 1])
            return m.group(0)
        return _PLACEHOLDER.sub(sub, text)
    tail = [u for u in (uids if tail_uids is None else tail_uids) or [] if u]
    if not tail:
        return text
    return f"{(text or '').rstrip()} in {user_links(tail)}"


def recent_emails(texts, limit: int = MAX_USER_PLACEHOLDERS) -> list[str]:
    """Email-и з історії буфера: найновіший запис першим, у записі — по порядку; без повторів, до ``limit``."""
    out: list[str] = []
    for t in texts:
        for m in _EMAIL.finditer(t or ""):
            e = m.group(0)
            if e.casefold() not in {x.casefold() for x in out}:
                out.append(e)
                if len(out) >= limit:
                    return out
    return out


def fill_emails_any(text: str, emails) -> str:
    """Опція «емейл з історії замість ______»: БУДЬ-ЯКА заглушка «___» → email-и з історії по черзі (перша —
    найновіший). Якщо email-ів менше, ніж заглушок, решта лишається «___» (для користувачів / карток)."""
    emails = [e for e in emails or () if e]
    if not emails:
        return text
    used = 0

    def sub(m):
        nonlocal used
        if used < len(emails):
            used += 1
            return emails[used - 1]
        return m.group(0)
    return _PLACEHOLDER.sub(sub, text or "")


# Картки з історії: запис — це ЛИШЕ 4-цифрові значення, розділені «.», «,», «;» або пробілами
# («1245», «1234 3531 2145, 1255, 1245. 2156; 2145»).
_CARD_ENTRY = re.compile(r"^[0-9]{4}(?:[\s.,;]+[0-9]{4})*[\s.,;]*$")
_CARD_NUM = re.compile(r"[0-9]{4}")
MAX_CARDS = 60


def card_numbers_from_history(texts, limit: int = MAX_CARDS) -> list[str]:
    """Опція «карти замість ______»: усі ОСТАННІ поспіль записи буфера, що складаються лише з 4-цифрових значень
    (найновіший запис першим, усередині — по порядку тексту, повтори зберігаються); перший запис, що не підходить
    (інший текст, 5 цифр, email…), — стоп.

    ``["1234 3531 2145, 1255", "0000", "Hello", "9999"]`` → ``["1234", "3531", "2145", "1255", "0000"]``"""
    out: list[str] = []
    for t in texts:
        s = (t or "").strip()
        if not _CARD_ENTRY.match(s):
            break
        out += _CARD_NUM.findall(s)
        if len(out) >= limit:
            return out[:limit]
    return out


def fill_cards(text: str, cards) -> str:
    """Перша заглушка «___» → усі картки з історії через «, » (``1234, 3531, 2145``)."""
    cards = [c for c in cards or () if c]
    if not cards:
        return text
    return _PLACEHOLDER.sub(lambda m: ", ".join(cards), text or "", count=1)


def fill_from_history(text: str, history_texts, *, users: bool = False, count: int = 0, split: bool = False,
                      email_word: bool = True, email_any: bool = False, cards: bool = False,
                      plan=None) -> tuple[str, dict]:
    """Усі підстановки з історії буфера по черзі (кожна наступна бере заглушки, що лишились):
      1. ``email_word`` — «Email ___» (заглушка одразу після слова email) → останній email;
      2. ``email_any``  — будь-яка «___» → email-и по черзі;
      3. ``cards``      — перша «___» → картки з останніх записів (``card_numbers_from_history``);
      4. ``users``      — решта «___» → користувачі по черзі; якщо заглушок у тексті не було зовсім —
         « in {LINK:USER:…:E}, …» у кінець (``count`` — скільки з останньої серії номерів; < 0 — лише N-й).
    Повертає (текст, що бракувало: {"users": bool, "cards": bool, "emails": bool, "left": bool})."""
    texts = list(history_texts)
    info = {"users": False, "cards": False, "emails": False, "left": False}
    plan = clean_fill_plan(plan)
    if plan and plan["mode"] != "auto":
        # план (черга / одне для всіх) задає КОЖЕН ______; без заглушок — як і раніше « in {LINK:USER:…:E}»
        had = has_user_placeholder(text)
        out, pinfo = fill_by_plan(text or "", texts, plan, split)
        miss = pinfo["missing"]
        info.update(users="user" in miss, cards="cards" in miss, emails="email" in miss)
        if users and not had:
            tail = take(recent_numbers(texts), clean_count(count))
            info["users"] = not tail
            out = apply_user_link(out, [], tail)
        info["left"] = has_user_placeholder(out) and bool(miss)
        return out, info
    out = fill_email(text, last_email(texts)) if email_word else (text or "")
    had = has_user_placeholder(out)
    if email_any and has_user_placeholder(out):
        emails = recent_emails(texts)
        info["emails"] = not emails
        out = fill_emails_any(out, emails)
    if cards and has_user_placeholder(out):
        nums = card_numbers_from_history(texts)
        info["cards"] = not nums
        out = fill_cards(out, nums)
    if users and (has_user_placeholder(out) or not had):
        uids = user_ids_from_history(texts, split=split)
        tail = take(recent_numbers(texts), clean_count(count))
        info["users"] = not (uids if has_user_placeholder(out) else tail)
        out = apply_user_link(out, uids, tail)
    info["left"] = has_user_placeholder(out) and (users or cards or email_any)
    return out, info


# --------------------------------------------------------------------------- #
#  Порядок підстановки замість «______» (меню «Підстановка замість ______»): черга або одне для всіх
#  plan = {"mode": "auto"} — як в опціях (галочки email / картки / користувачі);
#         {"mode": "queue", "queue": ["cards", "email", "user"]} — 1-й ______ картки, 2-й email, 3-й користувач…;
#         {"mode": "same", "same": "email"} — у КОЖЕН ______ одне й те саме значення.
# --------------------------------------------------------------------------- #
FILL_SOURCES = {"user": "Акаунт користувача {LINK:USER:…:E}", "email": "Пошта (email)", "card": "Картка (одна, 4 цифри)",
                "cards": "Картки (усі останні, 4 цифри)", "num": "Цифрове значення", "clip": "Запис буфера обміну",
                "skip": "Нічого — лишити ______"}
FILL_INDEXED = ("user", "email", "card", "num", "clip")     # джерела, де можна обрати «N-те значення»
FILL_MODES = ("auto", "queue", "same", "seq")
MAX_FILL_QUEUE = 12
MAX_FILL_NTH = 50
_FILL_ITEM = re.compile(r"^(%s)(?:#([0-9]{1,2}))?$" % "|".join(FILL_SOURCES))


def clean_fill_item(raw) -> str | None:
    """Елемент черги: «джерело» (наступне значення по черзі) або «джерело#N» (саме N-те значення, 1 — останнє)."""
    m = _FILL_ITEM.match(raw) if isinstance(raw, str) else None
    if not m:
        return None
    src, n = m.group(1), m.group(2)
    if n is None or src not in FILL_INDEXED:
        return src
    n = int(n)
    return f"{src}#{n}" if 1 <= n <= MAX_FILL_NTH else src


def split_fill_item(item: str) -> tuple[str, int]:
    """«email#3» → ("email", 3); «email» → ("email", 0) — 0 означає «наступне по черзі»."""
    src, _, n = item.partition("#")
    return src, int(n) if n else 0


def fill_item_label(item: str) -> str:
    src, n = split_fill_item(item)
    name = FILL_SOURCES[src].split(" {")[0].split(" (")[0].lower()
    return f"{name} №{n}" if n else name


def clean_fill_plan(raw) -> dict | None:
    """Нормалізований план або None (немає / невалідний). Режими: auto (галочки запису), queue (кожен ______ — своє
    джерело), same (в усі ______ — те саме), seq (усі ______ по черзі з одного джерела). "split" — розбивати записи
    буфера на числа («12345, 35463» → 12345 і 35463); немає — як у загальних налаштуваннях."""
    if not isinstance(raw, dict) or raw.get("mode") not in FILL_MODES:
        return None
    out: dict
    if raw["mode"] == "queue":
        q = [x for x in (clean_fill_item(i) for i in raw.get("queue")) if x][:MAX_FILL_QUEUE] \
            if isinstance(raw.get("queue"), list) else []
        if not q:
            return None
        out = {"mode": "queue", "queue": q}
    elif raw["mode"] == "same":
        item = clean_fill_item(raw.get("same"))
        if not item:
            return None
        out = {"mode": "same", "same": item}
    elif raw["mode"] == "seq":
        item = clean_fill_item(raw.get("seq"))
        if not item or item == "skip":
            return None
        out = {"mode": "seq", "seq": split_fill_item(item)[0]}
    else:
        return {"mode": "auto"}
    if isinstance(raw.get("split"), bool):
        out["split"] = raw["split"]
    return out


def fill_plan_label(plan) -> str:
    plan = clean_fill_plan(plan) or {"mode": "auto"}
    tail = {True: ", з розбиттям на числа", False: ", без розбиття"}.get(plan.get("split"), "")
    if plan["mode"] == "queue":
        return "черга: " + " → ".join(fill_item_label(x) for x in plan["queue"]) + tail
    if plan["mode"] == "same":
        return "в усі ______: " + fill_item_label(plan["same"]) + tail
    if plan["mode"] == "seq":
        return "усі ______ по черзі: " + fill_item_label(plan["seq"]) + tail
    return "як в опціях (галочки)"


def _fill_units(src: str, texts: list, split: bool) -> list[list[str]]:
    """Значення джерела від найновішого. Кожна «одиниця» — список значень: зазвичай одне; запис буфера з кількома
    числами при розбитті дає кілька — вони йдуть у кілька ______ поспіль («12345, 35463» → ______, ______)."""
    if src == "user":
        return [[user_link(u)] for u in user_ids_from_history(texts, limit=MAX_FILL_NTH, split=split)]
    if src == "email":
        return [[e] for e in recent_emails(texts, limit=MAX_FILL_NTH)]
    if src == "cards":
        nums = card_numbers_from_history(texts)
        return [[", ".join(nums)]] if nums else []
    if src == "card":
        out = []
        for t in texts:
            nums = numbers_of_entry(t)
            out += [[n] for n in (nums or []) if len(n) == 4]
        return out[:MAX_FILL_NTH]
    if src in ("num", "clip"):
        out = []
        for t in texts:
            nums = numbers_of_entry(t)
            if nums is None:
                if src == "clip" and (t or "").strip():
                    out.append([t.strip()])
                continue
            if split:
                out += [[n] for n in nums] if src == "num" else [list(nums)]
            else:
                out.append([(t or "").strip()])
            if len(out) >= MAX_FILL_NTH:
                break
        return out
    return []


def fill_by_plan(text: str, history_texts, plan, split: bool = False) -> tuple[str, dict]:
    """Заповнення «______» за планом. Черга: кожен елемент черги дає значення для наступного ______ (запис буфера з
    кількома числами при розбитті — для кількох ______ поспіль); «джерело» без номера — наступне значення цього
    джерела по черзі, «джерело#N» — саме N-те (1 — останнє). Картки (усі) — одним значенням через «, ». «Одне для
    всіх» — кожен ______ отримує те саме; «по черзі» — усі ______ беруть наступні значення одного джерела.
    Чого бракує — лишається ______. Повертає (текст, {"missing": [джерела]})."""
    plan = clean_fill_plan(plan)
    texts = list(history_texts)
    info = {"missing": []}
    if not plan or plan["mode"] == "auto" or not has_user_placeholder(text):
        return text, info
    split = plan.get("split", split)
    cache: dict = {}
    pos: dict = {}

    def units(src: str) -> list:
        if src not in cache:
            cache[src] = _fill_units(src, texts, split)
        return cache[src]

    def miss(src: str) -> None:
        if src not in info["missing"]:
            info["missing"].append(src)

    def take_item(item: str) -> list | None:
        """Значення одного елемента черги (список) або None — бракує."""
        src, n = split_fill_item(item)
        if src == "skip":
            return [None]
        us = units(src)
        if n:
            k = n - 1
        else:
            k = pos.get(src, 0)
            if src != "cards":
                pos[src] = k + 1
        if k < len(us):
            return us[k]
        miss(src)
        return None
    blanks = len(_PLACEHOLDER.findall(text))
    vals: list = []
    if plan["mode"] == "same":
        got = take_item(plan["same"])
        one = None if got is None or got == [None] else ", ".join(got)
        vals = [one] * blanks
    elif plan["mode"] == "seq":
        while len(vals) < blanks:
            got = take_item(plan["seq"])
            if got is None:
                break
            vals += got
    else:
        for item in plan["queue"]:
            if len(vals) >= blanks:
                break
            got = take_item(item)
            vals += got if got is not None else [None]
    it = iter(vals)

    def sub(m):
        v = next(it, None)
        return v if v is not None else m.group(0)
    return _PLACEHOLDER.sub(sub, text), info


def fill_placeholders(text: str, history_texts, split: bool = False) -> str:
    """Повне заповнення тексту з історії: спершу «Email ___» — останній email, потім «___» — користувачі по черзі."""
    texts = list(history_texts)
    out = fill_email(text, last_email(texts))
    return apply_user_link(out, user_ids_from_history(texts, split=split)) if _PLACEHOLDER.search(out) else out



# --------------------------------------------------------------------------- #
#  Теги в тексті: {{user}} — користувачі з буфера; власні теги {{назва}} — за прикладом «вхід → вихід»
# --------------------------------------------------------------------------- #
USER_TAG = "user"
MAX_TAG_NAME = 30
MAX_TAG_EXAMPLE = 300
MAX_PULL = 30            # найбільша кількість значень, яку можна задати для підтягування
# {{назва}} · {{назва:5}} — 5 найновіших · {{назва:#2}} — ЛИШЕ друге (найновіше пропускається, підставляється старіше)
_TAG_REF = re.compile(r"\{\{\s*([^{}:]{1,%d}?)\s*(?::\s*(#?)\s*([0-9]{1,2})\s*)?\}\}" % MAX_TAG_NAME)
_TAG_NAME = re.compile(r"^[^{}:\s][^{}:]{0,%d}$" % (MAX_TAG_NAME - 1))


def tag_ref(name: str, count: int = 0) -> str:
    """``{{name}}`` — усі значення (або скільки задано в самому тезі); ``{{name:2}}`` — 2 найновіші;
    ``count < 0`` → ``{{name:#2}}`` — лише друге значення (саме воно, без першого)."""
    if count < 0:
        return "{{%s:#%d}}" % (name, -count)
    return "{{%s:%d}}" % (name, count) if count else "{{%s}}" % name


def clean_count(value) -> int:
    """Скільки значень підтягувати: 0 — усі; 1…MAX_PULL — стільки найновіших; −1…−MAX_PULL — ЛИШЕ N-те значення
    (−2: найновіше пропускається, береться друге)."""
    try:
        n = int(value)
    except (TypeError, ValueError):
        return 0
    return n if 0 < abs(n) <= MAX_PULL else 0


def take(values, count: int):
    """Перші ``count`` значень (0 — усі); ``count < 0`` — лише значення номер ``-count`` (або нічого, якщо його немає).

    ``take("abc", 2)`` → ``["a", "b"]``;  ``take("abc", -2)`` → ``["b"]``;  ``take("abc", -5)`` → ``[]``"""
    values = list(values)
    if count < 0:
        return values[-count - 1:-count]
    return values[:count] if count else values


def count_label(count: int) -> str:
    """Підпис вибору кількості: «усі з останніх записів» / «5 найновіших» / «лише 2-ге»."""
    if count < 0:
        return f"лише {-count}-те значення"
    return f"{count} найновіш{'е' if count == 1 else 'і'}" if count else "усі з останніх записів"


def tag_name_ok(name: str) -> bool:
    return bool(_TAG_NAME.match((name or "").strip()))


def _num_spans(out: str, nums) -> list[tuple[int, int]]:
    """Позиції номерів ``nums`` у тексті ``out`` по черзі (номер не може бути частиною довшого числа)."""
    spans, pos = [], 0
    for n in nums:
        m = re.compile(r"(?<![0-9])%s(?![0-9])" % re.escape(n)).search(out, pos)
        if not m:
            break
        spans.append((m.start(), m.end()))
        pos = m.end()
    return spans


def infer_tag(example_in: str, example_out: str) -> dict | None:
    """Шаблон тегу з прикладу: номери з входу шукаються у виході, решта виходу стає шаблоном.

    ``"1234"`` → ``"Card #1234 was blocked."``: для «11, 22» буде ``Card #11, #22 was blocked.``
    ``"1, 2"`` → ``"{LINK:CARD:1:E}; {LINK:CARD:2:E}"``: роздільник між номерами береться з прикладу.
    None — якщо у вході немає номерів або їх немає у виході."""
    nums = _NUMBERS.findall(example_in or "")
    out = example_out or ""
    spans = _num_spans(out, nums)
    if not spans:
        return None
    if len(spans) >= 2:
        return {"prefix": out[:spans[0][0]], "item_pre": "", "item_post": "",
                "sep": out[spans[0][1]:spans[1][0]], "suffix": out[spans[-1][1]:]}
    s, e = spans[0]
    before, after = out[:s], out[e:]
    pre = re.search(r"[^\s,;(\"']*$", before).group(0)
    post = re.match(r"[^\s,;]*", after).group(0).rstrip(".!?)\"'")
    return {"prefix": before[:len(before) - len(pre)], "item_pre": pre, "item_post": post,
            "sep": ", ", "suffix": after[len(post):]}


def render_tag(tpl: dict, nums) -> str:
    nums = [n for n in nums if n]
    if not nums or not tpl:
        return ""
    items = [tpl["item_pre"] + n + tpl["item_post"] for n in nums]
    return tpl["prefix"] + tpl["sep"].join(items) + tpl["suffix"]


def clean_tags(raw) -> list[dict]:
    """Власні теги пресета: [{id, name, ex_in, ex_out}] — лише ті, для яких вдається вивести шаблон."""
    import uuid
    out, seen = [], {USER_TAG}
    for t in raw if isinstance(raw, list) else []:
        if not isinstance(t, dict):
            continue
        name = str(t.get("name") or "").strip()
        ex_in, ex_out = str(t.get("ex_in") or "")[:MAX_TAG_EXAMPLE], str(t.get("ex_out") or "")[:MAX_TAG_EXAMPLE]
        if not tag_name_ok(name) or name.casefold() in seen or not infer_tag(ex_in, ex_out):
            continue
        seen.add(name.casefold())
        tag = {"id": str(t.get("id") or uuid.uuid4().hex), "name": name, "ex_in": ex_in, "ex_out": ex_out}
        if clean_count(t.get("count")):
            tag["count"] = clean_count(t.get("count"))     # скільки номерів брати за замовчуванням (немає — усі)
        out.append(tag)
    return out


def has_tags(text: str) -> bool:
    return bool(_TAG_REF.search(text or ""))


def resolve_tags(text: str, tags, history_texts) -> tuple[str, list[str]]:
    """Підставляє теги: {{user}} → користувачі з останніх записів буфера, власні — номери з тих самих записів
    за шаблоном тегу. ``{{назва:N}}`` — лише N найновіших номерів (без числа — скільки задано в тезі, інакше всі);
    ``{{назва:#N}}`` — лише N-й номер (``{{user:#2}}``: найновіший пропускається, підставляється другий).
    Повертає (текст, назви тегів, для яких у буфері не знайшлось номерів — вони лишаються як є)."""
    if not has_tags(text):
        return text, []
    nums = recent_numbers(list(history_texts))
    by_name = {t["name"].casefold(): t for t in tags or ()}
    missing: list[str] = []

    def sub(m):
        name = m.group(1).strip()
        key = name.casefold()
        count = clean_count(m.group(3))
        if m.group(2) and count:
            count = -count                     # {{назва:#N}} — лише N-те значення
        if key == USER_TAG:
            val = user_links(take(nums, count))
        elif key in by_name:
            tag = by_name[key]
            val = render_tag(infer_tag(tag["ex_in"], tag["ex_out"]), take(nums, count or clean_count(tag.get("count"))))
        else:
            return m.group(0)                  # невідомий тег — текст як є
        if not val:
            missing.append(name)
            return m.group(0)
        return val
    return _TAG_REF.sub(sub, text), missing


# --------------------------------------------------------------------------- #
#  Копіпаста-конструктор: основний текст («стовбур») + дерево конструктів. Кожен конструкт — ПОВНИЙ текст
#  (продовження тексту батька); у вікні вибору показується лише нова частина. «None» — копіювати вже побудоване.
# --------------------------------------------------------------------------- #
CTOR_MAX_DEPTH = 8
CTOR_MAX_NODES = 80
CTOR_MAX_TEXT = 3000


def clean_ctor(raw) -> dict | None:
    """``{"options": [{id, text, children?}]}`` або None, якщо конструктів немає."""
    import uuid

    def clean_list(items, depth: int) -> list[dict]:
        out = []
        if not isinstance(items, list) or depth > CTOR_MAX_DEPTH:
            return out
        for n in items[:CTOR_MAX_NODES]:
            if not isinstance(n, dict) or not isinstance(n.get("text"), str) or not n["text"].strip():
                continue
            node = {"id": str(n.get("id") or uuid.uuid4().hex), "text": n["text"].strip()[:CTOR_MAX_TEXT]}
            if isinstance(n.get("color"), str) and _HEX.match(n["color"]):
                node["color"] = n["color"].lower()            # власний колір конструкту
            if isinstance(n.get("label"), str) and n["label"].strip():
                node["label"] = n["label"].strip()[:CTOR_MAX_TEXT]   # як показувати у виборі (замість авто)
            if _shared_id(n.get("shared")):
                node["shared"] = _shared_id(n["shared"])     # спільний (крос-копіпастний) варіант пресета
            if n.get("addon") is True:
                # додатковий (як в аппендах): у виборі — галочка; його текст (ШМАТОК, не повний) дописується в кінець
                node["addon"] = True
                if n.get("on") is True:
                    node["on"] = True
                out.append(node)
                continue
            if n.get("folder") is True and depth == 0:
                # папка конструктів: text — назва; її продовження — окремі шматки, що ДОПИСУЮТЬСЯ до копіпасти,
                # після чого вибір відкривається знову (можна обрати іншу папку чи конструкт або ту саму ще раз)
                node["folder"] = True
            kids = clean_list(n.get("children"), depth + 1)
            if kids:
                node["children"] = kids
                if n.get("pass") is True and not node.get("folder"):
                    # прохідна група (як підгрупа аппендів без «додавати текст»): text — лише назва плитки,
                    # її продовження пишуться від тексту ДО неї
                    node["pass"] = True
            out.append(node)
        return out

    opts = clean_list(raw.get("options") if isinstance(raw, dict) else None, 0)
    return {"options": opts} if opts else None


def ctor_label(parent: str, text: str) -> str:
    """Нова частина конструкту: текст без початку, що повторює текст батька (без урахування регістру й пробілів
    на межі). Якщо конструкт не починається з тексту батька — повний текст."""
    p, t = (parent or "").strip(), (text or "").strip()
    if p and t.casefold().startswith(p.casefold()):
        rest = t[len(p):].lstrip()
        if rest:
            return rest
    return t


def ctor_display(parent: str, node: dict) -> str:
    """Що показати на плитці у виборі конструкта: власний підпис (якщо задано в редакторі) або нова частина тексту
    (ctor_label — повний текст, якщо попередню частину в цьому конструкті змінено)."""
    own = (node.get("label") or "").strip()
    if node.get("addon") or node.get("pass") or node.get("folder"):
        return own or (node.get("text") or "").strip()       # шматок / назва — показуються як є
    return own or ctor_label(parent, node.get("text", ""))


def ctor_count(ctor: dict | None) -> int:
    def cnt(items):
        return sum(1 + cnt(n.get("children", [])) for n in items or [])
    return cnt((ctor or {}).get("options"))


# --------------------------------------------------------------------------- #
#  Фігури-позначки (чорні значки замість кружечка кольору): у папок — своя (випадкова, змінюється вручну),
#  у записів і конструктів — залежить від кольору
# --------------------------------------------------------------------------- #
SHAPES = ["●", "■", "▲", "◆", "★", "♥", "♠", "♣", "✚", "▼", "⬟", "⬢", "☀", "☂", "✿", "❖", "♪", "⚑", "☾", "✖",
          "✈", "☘", "❄", "☁", "✂", "✉", "☎", "♞", "♜", "☯", "⚙", "♛", "☢", "⚖", "✌", "☺", "⌘", "✦", "⚓", "✎"]
_COLOR_SHAPES = {"#0f6cbd": "●", "#107c10": "■", "#c239b3": "♥", "#d83b01": "▲", "#8764b8": "◆", "#038387": "♣",
                 "#986f0b": "★", "#e3008c": "✿", "#e81123": "✚", "#ffb900": "☀", "#00b294": "♠", "#69797e": "⬢"}


def shape_for_color(color: str | None) -> str:
    """Фігура для кольору: для стандартних кольорів — фіксована, для інших — стабільно за самим кольором."""
    if not color or not _HEX.match(color):
        return ""
    c = color.lower()
    if c in _COLOR_SHAPES:
        return _COLOR_SHAPES[c]
    return SHAPES[int(c[1:], 16) % len(SHAPES)]


# --------------------------------------------------------------------------- #
#  Варіанти конструкта через буфер обміну: «Копіювати варіанти» в одному конструкторі → «Вставити варіанти» в іншому
# --------------------------------------------------------------------------- #
CTOR_CLIP_MARK = "ClipboardMemory/ctor-variants v1"


def ctor_to_clip(ctor, base: str = "") -> str:
    """Варіанти конструкта → текст для буфера обміну (позначка + JSON). ``base`` — текст, з якого починаються
    варіанти цього рівня (стовбур запису або батьківський конструкт), — щоб у іншому конструкторі замінити його
    на свій. Порожньо, якщо конструктів немає."""
    import json
    c = clean_ctor(ctor)
    if not c:
        return ""
    return CTOR_CLIP_MARK + "\n" + json.dumps({"base": (base or "").strip(), "options": c["options"]},
                                              ensure_ascii=False, indent=1)


def ctor_from_clip(text: str, new_base: str | None = None) -> dict | None:
    """Текст з буфера → дерево конструктів (з новими id) або None, якщо там не варіанти конструкта.
    ``new_base`` — текст, з якого мають починатись варіанти тут: початок кожного варіанта (старий стовбур)
    замінюється на нього («Card blocked. Reason A» з «Card blocked.» → «User banned. Reason A» для «User banned.»)."""
    import json
    s = (text or "").strip()
    if not s.startswith(CTOR_CLIP_MARK):
        return None
    try:
        raw = json.loads(s[len(CTOR_CLIP_MARK):])
    except ValueError:
        return None
    if not isinstance(raw, dict):
        return None
    old = str(raw.get("base") or "").strip()
    new = (new_base or "").strip() if new_base is not None else old

    def conv(items):
        out = []
        for n in items if isinstance(items, list) else []:
            if not isinstance(n, dict) or not isinstance(n.get("text"), str):
                continue
            n = {k: v for k, v in n.items() if k != "id"}
            if n.get("folder") or n.get("addon"):  # папка / додатковий: назва, вміст і шматок не залежать від стовбура
                out.append(n)
                continue
            if n.get("pass"):                      # прохідна група: назва як є, продовження — від нового стовбура
                n["children"] = conv(n.get("children"))
                out.append(n)
                continue
            t = n["text"].strip()
            if old != new and old and t.startswith(old):
                rest = t[len(old):]
                n["text"] = (new + (rest if rest[:1].isspace() or not new else " " + rest.lstrip())).strip() \
                    if new else rest.strip()
            elif old != new and not old and new:
                n["text"] = new + " " + t
            if "children" in n:
                n["children"] = conv(n["children"])
            out.append(n)
        return out
    return clean_ctor({"options": conv(raw.get("options"))})


def ctor_join(acc: str, piece: str) -> str:
    """Дописати шматок із папки конструктів до вже побудованого тексту — через пробіл."""
    a, p = (acc or "").rstrip(), (piece or "").strip()
    if not p:
        return a
    return (a + " " + p) if a else p


def ctor_compose(acc: str, text: str, stem: str) -> str:
    """Готовий текст: побудоване (acc) + нова частина конструкту ``text`` відносно його стовбура ``stem``.
    Звичайний конструкт починається зі стовбура запису — дописується лише продовження; шматок із папки (стовбур
    порожній) — дописується цілком через пробіл."""
    t, st = (text or "").strip(), (stem or "").strip()
    if st and t.casefold().startswith(st.casefold()):
        rest = t[len(st):]
        if not rest.strip():
            return (acc or "").strip()
        return ((acc or "").rstrip() + (rest if rest[:1].isspace() else " " + rest)).strip() if acc.strip() else t
    if not st:
        return ctor_join(acc, t)
    # у конструкті змінено попередню частину — він замінює стовбур (дописане з папок лишається після нього)
    a = (acc or "").strip()
    return ctor_join(t, a[len(st):]) if a.casefold().startswith(st.casefold()) else t


def ctor_merge(base, extra) -> dict | None:
    """Вставлені варіанти дописуються ПІСЛЯ наявних (той самий рівень; вкладені — разом зі своїми підгрупами)."""
    opts = list((clean_ctor(base) or {}).get("options", [])) + list((clean_ctor(extra) or {}).get("options", []))
    return clean_ctor({"options": opts[:CTOR_MAX_NODES]})


# --------------------------------------------------------------------------- #
#  Єдина модель варіантів продовження: аппенди (v.2) ⇄ конструктор — без втрат.
#  Аппенд зберігає ШМАТОК (дописується через пробіл), конструкт — ПОВНИЙ текст (від стовбура). Відповідність:
#    ● кінцевий / ▶ підгрупа «додавати текст»  ⇄  конструкт «стовбур + шматок» (з продовженнями — підгрупа)
#    ▶ підгрупа без «додавати текст»            ⇄  прохідна група (pass): назва плитки, продовження від стовбура
#    ◆ додатковий (галочка)                     ⇄  додатковий конструкт (addon): шматок у кінці
#    підгрупа-папка (folder)                    ⇄  папка конструктів
#    аппенд з «повним текстом» (full)           ⇄  конструкт, що не починається зі стовбура (замінює побудоване)
#  Колір, підпис у виборі (label) і посилання на спільний варіант (shared) переносяться як є. Обидва вікна вибору —
#  один рушій (CtorDialog), тож усе, що вміє одна система, вміє й інша.
# --------------------------------------------------------------------------- #
VARIANT_VIEWS = ("tiles", "list")         # вигляд вікна вибору: плитки · список (як аппенди)
_NODE_KEEP = ("color", "label", "shared")


def default_view(snip: dict | None) -> str:
    """Вигляд вибору запису: збережений, інакше — аппенди списком, конструктор плитками."""
    v = (snip or {}).get("view")
    if v in VARIANT_VIEWS:
        return v
    return "tiles" if (snip or {}).get("ctor") or not (snip or {}).get("v2") else "list"


def _piece_join(stem: str, piece: str) -> str:
    s, p = (stem or "").strip(), (piece or "").strip()
    return f"{s} {p}" if s and p else (s or p)


def variant_node_to_ctor(n: dict, stem: str, depth: int = 0) -> dict | None:
    """Один вузол аппендів (з піддеревом) → конструкт відносно ``stem`` (повного тексту до нього)."""
    node = {"id": n.get("id")} if n.get("id") else {}
    for k in _NODE_KEEP:
        if n.get(k):
            node[k] = n[k]
    kind = n.get("kind", "end")
    text = (n.get("text") or "").strip()
    if not text:
        return None
    if kind == "addon":
        node.update(text=text, addon=True)
        if n.get("on"):
            node["on"] = True
        return node
    kids = (n.get("children") or []) if kind == "group" else []
    if n.get("folder") and depth == 0:
        node.update(text=text, folder=True)
        ch = [c for c in (variant_node_to_ctor(k, "", depth + 1) for k in kids) if c]
        if ch:
            node["children"] = ch
        return node
    if kind == "group" and kids and not n.get("join", True) and not n.get("full"):
        node.update(text=text, **{"pass": True})
        node["children"] = [c for c in (variant_node_to_ctor(k, stem, depth + 1) for k in kids) if c]
        return node
    full = text if n.get("full") else _piece_join(stem, text)
    node["text"] = full
    if kids:
        node["children"] = [c for c in (variant_node_to_ctor(k, full, depth + 1) for k in kids) if c]
    return node


def restem_children(node: dict, old: str, new: str) -> int:
    """Текст конструкта змінено з ``old`` на ``new`` → його продовження, що починались зі старого тексту, тепер
    починаються з нового (на всю глибину). Ті, де попередню частину змінено навмисно, лишаються як є."""
    old, new, n = (old or "").strip(), (new or "").strip(), 0
    if not old or not new or old == new:
        return 0
    for c in node.get("children") or []:
        t = c.get("text") or ""
        if not (c.get("addon") or c.get("pass") or c.get("folder")) and (t.strip() == old or t.startswith(old + " ")):
            c["text"] = new + t[len(old):]
            n += 1
        n += restem_children(c, old, new)
    return n


def ctor_node_to_variant(n: dict, stem: str, depth: int = 0) -> dict | None:
    """Один конструкт (з піддеревом) відносно ``stem`` → вузол аппендів (шматок замість повного тексту)."""
    node = {"id": n.get("id")} if n.get("id") else {}
    for k in _NODE_KEEP:
        if n.get(k):
            node[k] = n[k]
    text = (n.get("text") or "").strip()
    if not text:
        return None
    kids = n.get("children") or []
    if n.get("addon"):
        node.update(text=text, kind="addon", on=bool(n.get("on")))
        return node
    if n.get("folder") and depth == 0:
        node.update(text=text, kind="group", join=False, folder=True,
                    children=[c for c in (ctor_node_to_variant(k, "", depth + 1) for k in kids) if c])
        return node
    if n.get("pass") and kids:
        node.update(text=text, kind="group", join=False,
                    children=[c for c in (ctor_node_to_variant(k, stem, depth + 1) for k in kids) if c])
        return node
    st = (stem or "").strip()
    if not st:
        piece = text                              # у папці: шматок дописується цілком
    elif text.startswith(st + " ") and text[len(st) + 1:].strip() == text[len(st) + 1:] and text[len(st) + 1:]:
        piece = text[len(st) + 1:]
    else:
        piece = None                              # попередню частину змінено — аппенд із повним текстом
    node["text"] = text if piece is None else piece
    if piece is None:
        node["full"] = True
    if kids:
        node.update(kind="group", join=True,
                    children=[c for c in (ctor_node_to_variant(k, text, depth + 1) for k in kids) if c])
    else:
        node["kind"] = "end"
    return node


def v2_to_ctor(main: str, v2) -> dict | None:
    """Аппенди запису (основний текст ``main``) → дерево конструктора; None, якщо аппендів немає."""
    v = clean_v2(v2)
    if not v:
        return None
    stem = (main or "").strip()
    return clean_ctor({"options": [c for c in (variant_node_to_ctor(n, stem) for n in v["options"]) if c]})


def ctor_to_v2(main: str, ctor) -> dict | None:
    """Дерево конструктора запису → аппенди (шматки); None, якщо конструктів немає. Вкладені рівні стають
    підгрупами — нічого не губиться (обмеження глибини й кількості в обох однакові)."""
    c = clean_ctor(ctor)
    if not c:
        return None
    stem = (main or "").strip()
    return clean_v2({"options": [v for v in (ctor_node_to_variant(n, stem) for n in c["options"]) if v]})


def strip_ids(node):
    """Копія вузла / списку без id (для порівняння вмісту спільних варіантів)."""
    if isinstance(node, list):
        return [strip_ids(n) for n in node]
    if isinstance(node, dict):
        return {k: strip_ids(v) for k, v in node.items() if k != "id"}
    return node


def strip_shared(node, keep_top: bool = True):
    """Прибирає позначки «спільний» усередині вузла (вкладених спільних у спільному не буває)."""
    out = dict(node)
    if not keep_top:
        out.pop("shared", None)
    if isinstance(out.get("children"), list):
        out["children"] = [strip_shared(c, False) for c in out["children"]]
    return out


def variant_title(node: dict | None) -> str:
    """Як назвати спільний варіант у списках: підпис або текст (шматок)."""
    n = node or {}
    return ((n.get("label") or n.get("text") or "").strip().replace("\n", " ")) or "…"


# --------------------------------------------------------------------------- #
#  Оформлення тексту запису: жирний / колір — для всього тексту і для окремих фрагментів (речень, символів)
#  style = {"bold": bool?, "color": "#rrggbb"?, "runs": [{"s": 0, "e": 5, "b": True?, "c": "#rrggbb"?}, …]}
#  runs — фрагменти без перетинів, у порядку тексту (s/e — позиції символів у тексті запису).
# --------------------------------------------------------------------------- #
MAX_STYLE_RUNS = 400


def clean_style(raw, text: str | None = None) -> dict | None:
    """Нормалізований style або None (без оформлення). ``text`` — обрізати фрагменти до довжини тексту."""
    if not isinstance(raw, dict):
        return None
    n = len(text) if text is not None else None
    out: dict = {}
    if raw.get("bold") is True:
        out["bold"] = True
    if isinstance(raw.get("color"), str) and _HEX.match(raw["color"]):
        out["color"] = raw["color"].lower()
    runs = []
    for r in raw.get("runs") if isinstance(raw.get("runs"), list) else []:
        if not isinstance(r, dict) or type(r.get("s")) is not int or type(r.get("e")) is not int:
            continue
        s, e = max(0, r["s"]), r["e"] if n is None else min(r["e"], n)
        run = {"s": s, "e": e}
        if r.get("b") is True:
            run["b"] = True
        if isinstance(r.get("c"), str) and _HEX.match(r["c"]):
            run["c"] = r["c"].lower()
        if e > s and len(run) > 2:
            runs.append(run)
    runs.sort(key=lambda r: r["s"])
    merged: list[dict] = []
    for r in runs:
        if merged and r["s"] < merged[-1]["e"]:          # перетин — пізніший фрагмент обрізається
            r = dict(r, s=merged[-1]["e"])
            if r["e"] <= r["s"]:
                continue
        if merged and r["s"] == merged[-1]["e"] and {k: v for k, v in r.items() if k not in "se"} == \
                {k: v for k, v in merged[-1].items() if k not in "se"}:
            merged[-1]["e"] = r["e"]                     # сусідні однакові — один фрагмент
            continue
        merged.append(r)
    if merged:
        out["runs"] = merged[:MAX_STYLE_RUNS]
    return out or None


def style_runs_from_chars(attrs) -> list[dict]:
    """Посимвольні атрибути [(bold, color), …] → фрагменти runs (для збереження з редактора)."""
    runs: list[dict] = []
    for i, (b, c) in enumerate(attrs):
        if not b and not c:
            continue
        if runs and runs[-1]["e"] == i and bool(runs[-1].get("b")) == bool(b) and runs[-1].get("c") == c:
            runs[-1]["e"] = i + 1
            continue
        run = {"s": i, "e": i + 1}
        if b:
            run["b"] = True
        if c:
            run["c"] = c
        runs.append(run)
    return runs


def char_attrs(style, n: int) -> list[tuple[bool, str | None]]:
    """style → посимвольні атрибути фрагментів (без загального оформлення) для тексту довжиною ``n``."""
    attrs: list[tuple[bool, str | None]] = [(False, None)] * n
    for r in (clean_style(style) or {}).get("runs", []):
        for i in range(r["s"], min(r["e"], n)):
            attrs[i] = (bool(r.get("b")), r.get("c"))
    return attrs


def remap_style(old: str, new: str, style) -> dict | None:
    """Оформлення тексту ``old`` → для зміненого тексту ``new`` (після підстановок «___», тегів, аппендів):
    незмінені частини зберігають своє оформлення; підставлене замість фрагмента — оформлення цього фрагмента
    (жирна «___» → жирний {LINK:USER:…:E}); дописане в кінець — без оформлення фрагментів."""
    st = clean_style(style, old)
    if not st:
        return None
    if old == new or not st.get("runs"):
        return st
    import difflib
    src = char_attrs(st, len(old))
    dst: list[tuple[bool, str | None]] = [(False, None)] * len(new)
    sm = difflib.SequenceMatcher(None, old, new, autojunk=False)
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        if op == "equal":
            dst[j1:j2] = src[i1:i2]
        elif op == "replace":
            dst[j1:j2] = [src[i1]] * (j2 - j1)
        elif op == "insert" and 0 < i1 < len(old) and src[i1 - 1] == src[i1]:
            dst[j1:j2] = [src[i1]] * (j2 - j1)          # вставка всередині оформленого фрагмента — як він
    out = {k: v for k, v in st.items() if k != "runs"}
    runs = style_runs_from_chars(dst)
    if runs:
        out["runs"] = runs
    return out or None


def style_html(text: str, style) -> str:
    """Текст з оформленням → HTML-фрагмент (для вставки з форматуванням у Word, пошту, месенджери)."""
    import html as _html
    st = clean_style(style, text) or {}
    pos, parts = 0, []

    def esc(s: str) -> str:
        return _html.escape(s).replace("\r\n", "\n").replace("\n", "<br>")
    for r in st.get("runs", []):
        parts.append(esc(text[pos:r["s"]]))
        css = (["font-weight:bold"] if r.get("b") else []) + ([f"color:{r['c']}"] if r.get("c") else [])
        parts.append(f'<span style="{";".join(css)}">{esc(text[r["s"]:r["e"]])}</span>')
        pos = r["e"]
    parts.append(esc(text[pos:]))
    body = "".join(parts)
    css = (["font-weight:bold"] if st.get("bold") else []) + ([f"color:{st['color']}"] if st.get("color") else [])
    return f'<span style="{";".join(css)}">{body}</span>' if css else body


def cf_html(fragment: str) -> bytes:
    """HTML-фрагмент → дані формату «HTML Format» буфера Windows (заголовок із байтовими зміщеннями, UTF-8)."""
    head = ("Version:0.9\r\nStartHTML:{0:010d}\r\nEndHTML:{1:010d}\r\n"
            "StartFragment:{2:010d}\r\nEndFragment:{3:010d}\r\n")
    pre = "<html><body>\r\n<!--StartFragment-->"
    post = "<!--EndFragment-->\r\n</body>\r\n</html>"
    hlen = len(head.format(0, 0, 0, 0).encode("ascii"))
    frag = fragment.encode("utf-8")
    start_html = hlen
    start_frag = start_html + len(pre.encode("utf-8"))
    end_frag = start_frag + len(frag)
    end_html = end_frag + len(post.encode("utf-8"))
    return head.format(start_html, end_html, start_frag, end_frag).encode("ascii") + pre.encode("utf-8") + frag + \
        post.encode("utf-8")
