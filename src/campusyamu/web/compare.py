"""Which other courses a chat question is about, so the course chat can be given both sides of a comparison.

Each chat is opened on one course. When the student names another one ("how is this different from Engineering?",
"Law at Colombo or Jaffna?"), find_others() returns its offering: at the university they named, else at the chat's own
university, else the first one in their own results. Plain text matching on the question and its English rewrite (the
one made for the handbook search): no AI call. Anything doubtful is left out, and the chat answers as before.
"""

from __future__ import annotations

import re
from typing import Any

MAX_OTHERS = 2

COMPARES = re.compile(r"\b(?:compar\w+|differ\w*|versus|vs|better|best|easier|harder|rather than|instead|between|similar\w*"
                      r"|same as|other course|both|than)\b", re.I)
# a one-word name ("Management", "Design", "Arts") is also an everyday word: it counts in a comparison or as here
AS_COURSE = (r"(?:what about|how about|general|normal)\s+(?:the\s+)?{name}\b"
             r"|\b{name}\s+(?:at|in)\s+(?:the\s+)?(?:university|uni|campus)\b"
             r"|\b{name}\s+(?:course|degree|programme|program)s?\b")
NOT_A_COURSE = r"(?!\s+(?:stream|subject|modules?|results?|grades?|skills?|aspects?|side)\b)"
# names students use that are not in the course list
ALIASES = {"tmle": "057", "transport and logistics": "057", "transport and logistics management": "057",
           "transport management": "057", "general engineering": "008", "qs": "011", "cs": "012", "mbbs": "001", "dental": "002",
           "bioscience": "006", "bio science": "006", "mass media": "020", "physio": "054", "tesl": "105"}
UNI_NOISE = {"university", "of", "the", "and", "sri", "lanka", "campus", "institute", "for", "studies", "affiliated", "to"}
UNI_ALIASES = {"japura": "jayewardenepura", "jpura": "jayewardenepura", "usjp": "jayewardenepura", "mora": "moratuwa",
               "uom": "moratuwa", "uoc": "colombo", "pera": "peradeniya", "uop": "peradeniya", "kelani": "kelaniya",
               "ucsc": "colombo school computing"}


def _plain(text: Any) -> str:
    text = re.sub(r"\([^)]*\)", " ", str(text or "").casefold()).replace("&", " and ")
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


def _offering(row: dict[str, Any]) -> tuple[str, str]:
    return str(row.get("course_code") or ""), str(row.get("uni_code") or "")


def _names(offerings: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """(name, course code), longest first, so "Engineering Technology" is not read as "Engineering"."""

    full = {_plain(re.sub(r"[()]", " ", str(o.get("course_name")))): str(o.get("course_code")) for o in offerings}
    names, codes = dict(full), set(full.values())
    for o in offerings:             # "Engineering (TM)" without its brackets is another course: that name stays taken
        names.setdefault(_plain(o.get("course_name")), str(o.get("course_code")))
    names.update({alias: code for alias, code in ALIASES.items() if code in codes})
    return sorted(((n, c) for n, c in names.items() if n), key=lambda item: -len(item[0]))


def named_courses(text: str, offerings: list[dict[str, Any]], comparing: bool) -> list[str]:
    """Course codes named in `text`, in the order named."""

    left, found = " " + _plain(re.sub(r"[()]", " ", str(text or ""))) + " ", []
    for name, code in _names(offerings):
        word = re.escape(name)
        loose = " " in name or name in ALIASES or comparing
        pattern = rf"\b{word}\b{NOT_A_COURSE}" if loose else AS_COURSE.replace("{name}", word)
        for m in re.finditer(pattern, left):
            found.append((m.start(), code))
        left = re.sub(rf"\b{word}\b", lambda m: "#" * len(m.group(0)), left)
    return list(dict.fromkeys(code for _, code in sorted(found)))


def named_universities(text: str, offerings: list[dict[str, Any]]) -> list[str]:
    """Universities named in `text`, in the order named ("South Eastern" is not read as "Eastern")."""

    words = _plain(text).split()
    left, found = " " + " ".join(UNI_ALIASES.get(w, w) for w in words if w not in UNI_NOISE) + " ", []
    keys = {}
    for o in offerings:
        university = str(o.get("university") or "")
        if key := " ".join(w for w in _plain(university).split() if w not in UNI_NOISE):
            keys.setdefault(key, university)
            if " " in key and key.split()[-1] == "jayewardenepura":
                keys.setdefault("jayewardenepura", university)
    for key in sorted(keys, key=len, reverse=True):
        for m in re.finditer(rf"\b{re.escape(key)}\b(?!\s+district\b)", left):
            found.append((m.start(), keys[key]))
        left = re.sub(rf"\b{re.escape(key)}\b", lambda m: "#" * len(m.group(0)), left)
    return list(dict.fromkeys(u for _, u in sorted(found)))


def find_others(texts: list[str], earlier: list[str], course: dict[str, Any],
                offerings: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The other offerings a question is about, at most MAX_OTHERS, [] for a question about the chat's own course.

    texts: the question and its English rewrite. earlier: the last messages of the chat, newest first, read only when
    the question compares but names nothing ("and the modules, which has more?"). offerings: every course at every
    university, the student's own results first."""

    question = " ".join(dict.fromkeys(str(t or "") for t in texts))
    comparing = COMPARES.search(question) is not None
    own = _offering(course)
    others = _pick(question, course, own, offerings, comparing)
    if not others and comparing:
        for text in earlier:
            if others := _pick(text, course, own, offerings, COMPARES.search(text) is not None):
                break
    return others


def _pick(text: str, course: dict[str, Any], own: tuple[str, str], offerings: list[dict[str, Any]],
          comparing: bool) -> list[dict[str, Any]]:
    codes = [c for c in named_courses(text, offerings, comparing) if c != own[0]]
    here = str(course.get("university") or "")
    # a town can be the student's home: for the same course elsewhere, only in a comparison or as "Jaffna campus"
    universities = named_universities(text, offerings)
    away = [u for u in universities if _plain(u) != _plain(here)]
    picked = []
    for code in codes:
        rows = [o for o in offerings if str(o.get("course_code")) == code]
        wanted = [*away, here]
        rows.sort(key=lambda o: next((i for i, u in enumerate(wanted) if _plain(u) == _plain(o.get("university"))), 99))
        picked += rows[:1]
    if not codes and away and comparing:
        for university in away:
            picked += [o for o in offerings if str(o.get("course_code")) == own[0]
                       and _plain(o.get("university")) == _plain(university) and _offering(o) != own][:1]
    return picked[:MAX_OTHERS]


def offerings_from_graph(graph: Any) -> list[dict[str, Any]]:
    """Every course at every university in the live handbook, from the knowledge graph."""

    out = []
    for node, a in graph.nodes(data=True):
        if a.get("type") != "Offering":
            continue
        near = [graph.nodes[n] for n in graph.successors(node)]
        course = next((n for n in near if n.get("type") == "Course"), None)
        place = next((n for n in near if n.get("type") == "Institution"), None)
        if course and place:
            out.append({"uni_code": a["uni_code"], "course_code": course["code"], "course_name": course["name"],
                        "university": place["name"], "proposed_intake": a.get("proposed_intake")})
    return sorted(out, key=lambda o: o["uni_code"])
