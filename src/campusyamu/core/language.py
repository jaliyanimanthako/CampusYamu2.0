"""Which language a student writes in: Sinhala or Tamil, in their own letters or typed in English letters, or English.

The words come from config/chat_language.yaml (with the chat's tone and fixed replies), so the people who check the
Sinhala and Tamil can correct them without code. No model is called here.

    language("මේ course එක අවුරුදු කීයද?")      # "si"
    language("mata me course eka karanna puluwanda")  # "si"
    language("How long is the course?")         # "en"  (also anything we are not sure about)
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

import yaml

from .paths import PROJECT_ROOT

LANGUAGE_FILE = PROJECT_ROOT / "config" / "chat_language.yaml"
NAMES = {"si": "Sinhala", "ta": "Tamil"}
LETTERS = {"si": re.compile("[\u0D80-\u0DFF]"), "ta": re.compile("[\u0B80-\u0BFF]")}
SCRIPT_SHARE = 0.1          # students mix in a lot of English words: this share of Sinhala / Tamil letters is enough
SHORT_MESSAGE = 6           # words: one clear typed word is enough in a message this short, else two are needed
NEUTRAL = set("""yes yeah yep ok okay okey sure no nope thanks thank you hi hello hey please pls start again retry go
ahead do it that""".split())


@lru_cache(maxsize=1)
def texts() -> dict[str, Any]:
    return yaml.safe_load(LANGUAGE_FILE.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _typed() -> dict[str, tuple[frozenset[str], frozenset[str]]]:
    words = texts()["typed_words"]
    return {lang: (frozenset(map(str, words[lang]["clear"])), frozenset(map(str, words[lang]["weak"]))) for lang in NAMES}


def written_in(text: str) -> str | None:
    """"si" or "ta" when the text has Sinhala or Tamil letters (enough of them), else None."""

    text = str(text or "")
    count = {lang: len(pattern.findall(text)) for lang, pattern in LETTERS.items()}
    lang = max(count, key=count.get)
    latin = len(re.findall(r"[A-Za-z]", text))
    return lang if count[lang] and count[lang] / (count[lang] + latin) >= SCRIPT_SHARE else None


def typed_in(text: str) -> str | None:
    """"si" or "ta" when the text is Sinhala or Tamil typed in English letters, else None."""

    words = re.findall(r"[a-z]+", str(text or "").lower())
    scores = {}
    for lang, (clear, weak) in _typed().items():
        strong, soft = sum(w in clear for w in words), sum(w in weak for w in words)
        if strong >= 2 or (strong and (soft or len(words) <= SHORT_MESSAGE)):
            scores[lang] = (strong, soft)
    return max(scores, key=scores.get) if scores else None


def language(text: str) -> str:
    return written_in(text) or typed_in(text) or "en"


def reply_language(question: str, earlier: list[str] = ()) -> str:
    """The language to answer in: the message's own, or for a bare "yes" / "ok" that of the student's last message
    that shows one (`earlier`: oldest first)."""

    own = language(question)
    words = re.findall(r"\w+", str(question or "").lower())
    if own == "en" and says_yes(question):              # "ow", "hari", "aama"
        own = next((lang for lang in NAMES if any(w in texts()["yes_words"][lang] for w in words)), own)
    if own != "en" or len(words) > 4 or not all(w in NEUTRAL for w in words):
        return own
    for text in reversed(list(earlier)):
        said = re.findall(r"\w+", str(text or "").lower())
        if said and not all(w in NEUTRAL for w in said):
            return language(text)
    return own


def says_yes(text: str) -> bool:
    """A short yes in Sinhala or Tamil, in either kind of letters ("ඔව්", "ow karanna", "ஆமா")."""

    words = re.findall(r"[^\s.,!?]+", str(text or "").lower())
    known = {str(w) for lang in NAMES for w in texts()["yes_words"][lang]}
    return 0 < len(words) <= 4 and words[0] in known | NEUTRAL - {"no", "nope"} and any(w in known for w in words)


def refusal(lang: str, course: str, university: str) -> str | None:
    """The fixed reply to an off-topic question, or None for English."""

    text = texts()["refusal"].get(lang)
    return text.replace("{course}", course).replace("{university}", university) if text else None


def style(lang: str) -> str:
    """The instructions sent to the chat model with a Sinhala or Tamil question; "" for English."""

    if lang not in NAMES:
        return ""
    name = NAMES[lang]
    return (f"The student writes in {name} (maybe typed in English letters). For this answer, these language rules "
            f"replace the earlier ones:\n"
            f"- Answer in {name}, in {name} letters, even when the student typed it in English letters.\n"
            f"- Keep these in English letters: course and university names, A/L subject names, codes, grades, numbers, "
            f"and the words students use in English: {', '.join(map(str, texts()['keep_in_english']))}.\n"
            f"- No letters from any script other than {name} and English. Keep the [S1]-style citations.\n"
            f"- The facts stay exact: every subject, grade, number and condition as in the sources, nothing added or left "
            f"out because of the casual tone.\n"
            f"- Short, complete sentences that each say one fact from the sources. No filler, no opinion of your own, no "
            f"general advice. Do not use the internal words band, NQC, margin, strong, competitive, reach "
            f"or unlikely: say what they mean in {name}.\n" + texts()["style"][lang].rstrip())


def interests_in_english(text: str) -> list[tuple[str, str]]:
    """(the student's word, English word) for the interests known without AI, in the order written."""

    found = []
    for english, words in texts()["interest_words"].items():
        for word in sorted(map(str, words), key=len, reverse=True):
            plain = word.isascii()
            match = re.search(rf"\b{re.escape(word)}\b" if plain else re.escape(word), text, re.I)
            if match:
                found.append((match.start(), word, english))
                break
    return [(word, english) for _, word, english in sorted(found)]
