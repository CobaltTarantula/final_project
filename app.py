"""A small local English/Faeric translator backed by SQLite."""

import csv
import html
import io
import json
import os
import re
import sqlite3
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from flask import (
    Flask, Response, abort, g, jsonify, redirect, render_template, request,
    send_from_directory, stream_with_context, url_for,
)


ROOT = Path(__file__).resolve().parent
DATABASE = Path(
    os.environ.get("FAERIC_DATABASE", ROOT / "instance" / "faeric.sqlite3")
).expanduser().resolve()
TOKEN_RE = re.compile(r"\w+|[^\w\s]+|\s+", re.UNICODE)
ENGLISH_POSSESSIVE_RE = re.compile(
    r"(?P<owner>\b[\w-]+)(?:\x27|\u2019)s(?P<space>\s+)(?P<owned>[\w-]+)", re.UNICODE
)
ENGLISH_NEGATION_CONTRACTIONS = {
    "don't": "do not", "doesn't": "does not", "didn't": "did not",
    "isn't": "is not", "aren't": "are not", "wasn't": "was not",
    "weren't": "were not", "haven't": "have not", "hasn't": "has not",
    "hadn't": "had not", "won't": "will not",
}
ENGLISH_NEGATION_CONTRACTION_RE = re.compile(
    r"\b(?:don['’]t|doesn['’]t|didn['’]t|isn['’]t|aren['’]t|wasn['’]t|"
    r"weren['’]t|haven['’]t|hasn['’]t|hadn['’]t|won['’]t)\b",
    re.IGNORECASE,
)
ENGLISH_INVERTED_QUESTION_RE = re.compile(
    r"^(?P<leading>\s*)(?:(?P<wh>who|what|when|where|why|how|which)\s+)?"
    r"(?P<aux>do|does|did|will|am|is|are|was|were|have|has|had)\s+"
    r"(?:(?P<negative_before>not)\s+)?"
    r"(?P<subject>i|you|he|she|we|they)\b(?P<negative_after>\s+not\b)?(?P<rest>.*)$",
    re.IGNORECASE,
)
NON_POSSESSIVE_CONTRACTION_OWNERS = {
    "he", "how", "it", "let", "she", "that", "there", "they", "we", "what",
    "when", "where", "which", "who", "why", "you",
}
MAX_TEXT_LENGTH = 500
LEXICON_PAGE_SIZE = 50
LEXICON_LOOKUP_BATCH_SIZE = 500
NUMBER_WORDS = (
    ("zero", 0), ("one", 1), ("two", 2), ("three", 3), ("four", 4),
    ("five", 5), ("six", 6), ("seven", 7), ("eight", 8), ("nine", 9),
)
DICTIONARY_FILTER_FIELDS = (
    "english", "faeric", "pronunciation", "transliteration", "part_of_speech", "notes",
)
DONOR_LANGUAGES = (("es", "Spanish"), ("fr", "French"), ("la", "Latin"))
MYMEMORY_TRANSLATION_URL = "https://api.mymemory.translated.net/get"
MYMEMORY_TIMEOUT_SECONDS = 4

# Transcribed from sources/Fae Rune Pronunciation Guide and Dictionary.docx.
# The Faeric spellings are the document's Latin-keyboard rune transcriptions.
SOURCE_LEXICON = [
    ("light", "t", "rune meaning", "Trye", "Rune name; also life and joy"),
    ("life", "t", "rune meaning", "Trye", "Rune name; also light and joy"),
    ("joy", "t", "rune meaning", "Trye", "Rune name; also light and life"),
    ("sun", "d", "rune meaning", "Drye", "Rune name"),
    ("heat", "f", "rune meaning", "Frey", "Rune name"),
    ("fire", "v", "rune meaning", "Vey", "Rune name"),
    ("air", "i", "rune meaning", "Ave", "Rune name"),
    ("cloud", "e", "rune meaning", "Eve", "Rune name"),
    ("water", "w", "rune meaning", "Uan", "Rune name"),
    ("rain", "W", "rune meaning", "Uan", "Rune name"),
    ("earth", "R", "rune meaning", "T’r", "Rune name"),
    ("stone", "R", "rune meaning", "T’r", "Rune name"),
    ("lava", "A", "rune meaning", "Aine", "Rune name"),
    ("lightning", "L", "rune meaning", "L’v", "Rune name"),
    ("cold", "s", "rune meaning", "Syle", "Rune name"),
    ("ice", "Z", "rune meaning", "Zyle", "Rune name"),
    ("plant", "p", "rune meaning", "Pl’v", "Rune name"),
    ("wood", "B", "rune meaning", "Bl’v", "Rune name"),
    ("dark", "k", "rune meaning", "Kor", "Rune name; also death and misery"),
    ("death", "k", "rune meaning", "Kor", "Rune name; also dark and misery"),
    ("misery", "k", "rune meaning", "Kor", "Rune name; also dark and death"),
    ("moon", "K", "rune meaning", "Kor", "Rune name"),
    ("yet", "G", "rune meaning", "Gyur", "Rune name"),
    ("and", "H", "rune meaning", "Yhol", "Rune name"),
    ("to", "j", "rune meaning", "Jhu", "Rune name"),
    ("from", "J", "rune meaning", "Zhu", "Rune name; also of"),
    ("of", "J", "rune meaning", "Zhu", "Rune name; also from"),
    ("this", "est", "demonstrative", "", "Singular, near"),
    ("that", "es", "demonstrative", "", "Singular, far"),
    ("these", "estu", "demonstrative", "", "Plural, near"),
    ("those", "eso", "demonstrative", "", "Plural, far"),
    ("or", "n", "rune meaning", "Nur", "Rune name"),
    ("nor", "m", "rune meaning", "Mur", "Rune name"),
    ("so", "u", "rune meaning", "Urd", "Rune name"),
    ("but", "O", "rune meaning", "Ord", "Rune name"),
    ("for", "y", "rune meaning", "Yere", "Rune name"),
    ("I", "ni", "pronoun", "Nai", ""),
    ("you", "uz", "pronoun", "Uze", "Singular, very informal"),
    ("you", "us", "pronoun", "Usse", "Singular, informal"),
    ("you", "nu", "pronoun", "nu", "Singular, neutral"),
    ("you", "on", "pronoun", "Ohn", "Singular, formal"),
    ("you", "Om", "pronoun", "Ome", "Singular, very formal"),
    ("he", "ki", "pronoun", "Kai", "Singular"),
    ("they (singular)", "ki", "pronoun", "Kai", "Singular"),
    ("she", "dki", "pronoun", "D’kai", ""),
    ("we", "nam", "pronoun", "Naym", ""),
    ("you", "urz", "pronoun", "Urz", "Plural, very informal"),
    ("you", "urs", "pronoun", "Urs", "Plural, informal"),
    ("you", "ur", "pronoun", "Ur", "Plural, neutral"),
    ("you", "orn", "pronoun", "Orn", "Plural, formal"),
    ("you", "Orm", "pronoun", "Orm", "Plural, very formal"),
    ("they", "kir", "pronoun", "Kayr", "Plural"),
    ("our", "namum", "possessive", "Naymum", "Possessive form of we"),
    ("ours", "namum", "possessive", "Naymum", "Possessive form of we"),
    ("her", "dkium", "possessive", "D’kaium", "Possessive form of she"),
    ("hers", "dkium", "possessive", "D’kaium", "Possessive form of she"),
    ("happy", "fl", "adjective", "F’l", ""),
    ("sad", "tres", "adjective", "Trese", ""),
    ("angry", "fre", "adjective", "F’ree", ""),
    ("worried", "Oku", "adjective", "Oku", ""),
    ("good", "Bn", "adjective", "B’n", ""),
    ("okay", "pn", "adjective", "P’n", ""),
    ("bad", "nl", "adjective", "N’l", ""),
    ("tired", "ts", "adjective", "T’s", ""),
    ("awake", "pr", "adjective", "P’r", ""),
    ("travel", "jhJvihar", "verb", "Vy’hare", "Source gloss: to and from/travel"),
    ("seal", "ziyar", "verb", "Ziyare", ""),
    ("circle", "Serklar", "verb", "Seerklare", ""),
    ("hold", "kdar", "verb", "K’dare", ""),
    ("protect", "Proter", "verb", "Protere", ""),
    ("be", "seR", "verb", "", ""),
    ("who", "not", "question word", "Note", ""),
    ("what", "nod", "question word", "Node", ""),
    ("when", "tki", "question word", "Tkai", ""),
    ("where", "pri", "question word", "P’rai", ""),
    ("why", "ynod", "question word", "Y’node", ""),
    ("how", "jorn", "question word", "Jor’n", ""),
    ("which", "nin", "question word", "Naiy’n", ""),
    ("with", "hun", "preposition", "H’un", ""),
    ("without", "hum", "preposition", "H’um", ""),
    ("not", "zun", "negation", "", ""),
    ("yes", "hi", "answer", "Hai", ""),
    ("no", "Mai", "answer", "Mai", ""),
    ("hello", "hol", "greeting", "Hol", ""),
    ("goodbye", "Nteo", "greeting", "‘Nteo", ""),
    ("friend", "Mego", "noun", "Mego", ""),
]

SOURCE_CONJUGATIONS = [
    ("present", "u", "", "Present = u + pronoun + verb"),
    ("ongoing", "o", "", "Ongoing = o + pronoun + full infinitive verb"),
    ("completed", "n", "", "Completed = n + pronoun + full infinitive verb"),
    ("passive", "m", "", "Passive = m + pronoun + full infinitive verb"),
    ("past", "", "n", "Past = pronoun + verb + n"),
    ("future", "", "m", "Future = pronoun + verb + m"),
]
# In compounds/affixes, a rune contributes its phonetic sound. A standalone
# rune used as a word instead uses that rune's name from its lexicon entry.
RUNE_REFERENCE = [
    {"rune": "t", "name": "Trye", "meaning": "Light, life, joy", "english": "t in top", "ipa": "/t/"},
    {"rune": "d", "name": "Drye", "meaning": "Sun", "english": "d in dog", "ipa": "/d/"},
    {"rune": "f", "name": "Frey", "meaning": "Heat", "english": "f in fish", "ipa": "/f/"},
    {"rune": "v", "name": "Vey", "meaning": "Fire", "english": "v in van", "ipa": "/v/"},
    {"rune": "i", "name": "Ave", "meaning": "Air", "english": "ay in day", "ipa": "/eɪ/"},
    {"rune": "e", "name": "Eve", "meaning": "Cloud", "english": "ee in see", "ipa": "/iː/"},
    {"rune": "w", "name": "Uan", "meaning": "Water", "english": "w in water", "ipa": "/w/"},
    {"rune": "W", "name": "Uan", "meaning": "Rain", "english": "w in water", "ipa": "/w/"},
    {"rune": "R", "name": "T'r", "meaning": "Earth", "english": "r in red", "ipa": "/ɹ/"},
    {"rune": "R", "name": "T'r", "meaning": "Stone", "english": "r in red", "ipa": "/ɹ/"},
    {"rune": "A", "name": "Aine", "meaning": "Lava", "english": "i in time", "ipa": "/aɪ/"},
    {"rune": "L", "name": "L'v", "meaning": "Lightning", "english": "l in light", "ipa": "/l/"},
    {"rune": "s", "name": "Syle", "meaning": "Cold", "english": "s in sun", "ipa": "/s/"},
    {"rune": "Z", "name": "Zyle", "meaning": "Ice", "english": "z in zip", "ipa": "/z/"},
    {"rune": "p", "name": "Pl'v", "meaning": "Plant", "english": "p in pen", "ipa": "/p/"},
    {"rune": "B", "name": "Bl'v", "meaning": "Wood", "english": "b in book", "ipa": "/b/"},
    {"rune": "k", "name": "Kor", "meaning": "Dark, death, misery", "english": "k in king", "ipa": "/k/"},
    {"rune": "K", "name": "Kor", "meaning": "Moon", "english": "k in king", "ipa": "/k/"},
    {"rune": "G", "name": "Gyur", "meaning": "Yet", "english": "g in go", "ipa": "/g/"},
    {"rune": "H", "name": "Yhol", "meaning": "And", "english": "h in hat", "ipa": "/h/"},
    {"rune": "j", "name": "Jhu", "meaning": "To", "english": "j in jam", "ipa": "/d͡ʒ/"},
    {"rune": "J", "name": "Zhu", "meaning": "From, of", "english": "j in jam", "ipa": "/d͡ʒ/"},
    {"rune": "n", "name": "Nur", "meaning": "Or", "english": "n in no", "ipa": "/n/"},
    {"rune": "m", "name": "Mur", "meaning": "Nor", "english": "m in moon", "ipa": "/m/"},
    {"rune": "u", "name": "Urd", "meaning": "So", "english": "oo in food", "ipa": "/uː/"},
    {"rune": "O", "name": "Ord", "meaning": "But", "english": "o in go", "ipa": "/o͡ʊ/"},
    {"rune": "y", "name": "Yere", "meaning": "For", "english": "y in yes", "ipa": "/j/"},
    {"rune": "x", "name": "Glottal stop", "meaning": "Glottal stop", "english": "the break in uh-oh", "ipa": "/ʔ/"},
]
# Keep the rune reference as the single source for rune names and phonemes.
RUNE_NAMES = {item["rune"]: item["name"] for item in RUNE_REFERENCE}
RUNE_PRONUNCIATIONS = {
    item["rune"]: item["ipa"].strip("/") for item in RUNE_REFERENCE
}
RUNE_PRONUNCIATIONS["x"] = "ʔ"
FAERIC_PLURAL_MARKER = "x"
FAERIC_CONSONANT_CLASHES = {("k", "m"), ("m", "n")}
IRREGULAR_PAST_FORMS = {"hold": "held", "have": "had"}
ENGLISH_BE_FORMS = {
    "am": "present", "is": "present", "are": "present",
    "was": "past", "were": "past",
}
ENGLISH_HAVE_FORMS = {"have": "present", "has": "present", "had": "past"}
IRREGULAR_PARTICIPLE_FORMS = {
    "hold": "held", "have": "had", "be": "been", "do": "done",
    "go": "gone", "see": "seen", "eat": "eaten", "write": "written",
    "take": "taken", "give": "given", "know": "known", "make": "made",
    "come": "come", "run": "run", "read": "read", "speak": "spoken",
    "break": "broken", "choose": "chosen", "drive": "driven",
}
IRREGULAR_PARTICIPLE_TO_VERB = {
    participle: lemma for lemma, participle in IRREGULAR_PARTICIPLE_FORMS.items()
}
IRREGULAR_GERUND_FORMS = {
    "lie": "lying", "die": "dying", "tie": "tying", "run": "running",
    "sit": "sitting", "stop": "stopping", "swim": "swimming",
    "get": "getting", "put": "putting", "begin": "beginning", "plan": "planning",
}
IRREGULAR_GERUND_TO_VERB = {
    gerund: lemma for lemma, gerund in IRREGULAR_GERUND_FORMS.items()
}
IRREGULAR_PLURAL_TO_SINGULAR = {
    "children": "child", "men": "man", "women": "woman", "people": "person",
    "mice": "mouse", "geese": "goose", "teeth": "tooth", "feet": "foot",
    "oxen": "ox", "leaves": "leaf", "wolves": "wolf", "knives": "knife",
    "lives": "life", "wives": "wife", "loaves": "loaf", "halves": "half",
    "calves": "calf", "shelves": "shelf", "thieves": "thief",
}
IRREGULAR_SINGULAR_TO_PLURAL = {
    singular: plural for plural, singular in IRREGULAR_PLURAL_TO_SINGULAR.items()
}
ADJECTIVE_DEGREE_SUFFIXES = (
    ("superlative", "est", "ros"),
    ("comparative", "er", "ro"),
)
IRREGULAR_ADJECTIVE_FORMS = {
    "better": (("good", "comparative"), ("well", "comparative")),
    "best": (("good", "superlative"), ("well", "superlative")),
    "worse": (("bad", "comparative"), ("ill", "comparative")),
    "worst": (("bad", "superlative"), ("ill", "superlative")),
    "farther": (("far", "comparative"),),
    "further": (("far", "comparative"),),
    "farthest": (("far", "superlative"),),
    "furthest": (("far", "superlative"),),
    "less": (("little", "comparative"),),
    "least": (("little", "superlative"),),
    "more": (("much", "comparative"), ("many", "comparative")),
    "most": (("much", "superlative"), ("many", "superlative")),
    "elder": (("old", "comparative"),),
    "eldest": (("old", "superlative"),),
}
PRONOUN_ALIASES = {
    "me": ("i", ""),
    "myself": ("i", ""),
    "it": ("he", ""),
    "mine": ("my", ""),
    "us": ("we", ""),
    "ourselves": ("we", ""),
    "yourself": ("you", "singular, neutral"),
    "yourselves": ("you", "plural, neutral"),
    "yours": ("your", ""),
    "him": ("he", ""),
    "himself": ("he", ""),
    "her": ("she", ""),
    "hers": ("her", ""),
    "herself": ("she", ""),
    "them": ("they", ""),
    "themself": ("they (singular)", ""),
    "themselves": ("they", ""),
    "theirs": ("their", ""),
}

app = Flask(__name__)
IS_PRODUCTION = os.environ.get("APP_ENV", "development").casefold() == "production"
SECRET_KEY = os.environ.get("SECRET_KEY")
if IS_PRODUCTION and not SECRET_KEY:
    raise RuntimeError("Set SECRET_KEY in the production environment before starting the app.")
app.config.update(
    DATABASE=DATABASE,
    SECRET_KEY=SECRET_KEY or "local-development-only",
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=IS_PRODUCTION,
)


def normalize_english(value):
    return unicodedata.normalize("NFC", value).casefold()


FAERIC_RUNE_KEY_CASES = str.maketrans("roalh", "ROALH")


def canonicalize_faeric_spelling(value):
    """Canonicalize rune keys and store glottal stops as the x rune."""
    value = value.replace("'", "x").replace("’", "x").replace("‘", "x")
    return unicodedata.normalize("NFC", value.translate(FAERIC_RUNE_KEY_CASES))


def faeric_english_transliteration(value):
    """Show the x glottal rune as an apostrophe in Latin transliteration."""
    return canonicalize_faeric_spelling(value or "").lower().replace("x", "'")


def faeric_numeral_for_integer(value):
    """Encode each nonzero place as zero markers followed by its digit."""
    if value < 0:
        return None
    digits = str(value)
    if value == 0:
        return "0"
    return "".join(
        "0" * (len(digits) - index - 1) + digit
        for index, digit in enumerate(digits)
        if digit != "0"
    )


def integer_from_faeric_numeral(value):
    """Sum numeral terms, using each zero run as a power-of-ten marker."""
    if not value or not value.isascii() or not value.isdigit():
        return None
    if set(value) == {"0"}:
        return 0
    total = 0
    index = 0
    while index < len(value):
        zero_count = 0
        while index < len(value) and value[index] == "0":
            zero_count += 1
            index += 1
        if index >= len(value):
            return None
        digit = int(value[index])
        total += digit * (10 ** zero_count)
        index += 1
    return total


def normalize_faeric(value):
    # Capitalization distinguishes standalone rune keys. Inside words, rune
    # capitalization is visual, so case-insensitive spellings should match.
    canonical = canonicalize_faeric_spelling(value)
    return "".join(
        part if part.isspace() or len(part) == 1 else part.lower()
        for part in re.split(r"(\s+)", canonical)
    )


def faeric_conjugation_form(*components):
    """Join conjugation parts, inserting x when a morpheme boundary clashes."""
    result = ""
    vowels = set("aeiou")
    for component in components:
        component = canonicalize_faeric_spelling(component or "")
        if not component:
            continue
        if result:
            left = result[-1].casefold()
            right = component[0].casefold()
            left_is_consonant = left.isalpha() and left not in vowels and left != "x"
            right_is_consonant = right.isalpha() and right not in vowels and right != "x"
            if left_is_consonant and right_is_consonant and (
                left == right or (left, right) in FAERIC_CONSONANT_CLASHES
            ):
                result += "x"
        result += component
    return canonicalize_faeric_spelling(result)


def faeric_plural_form(noun):
    """Mark a Faeric noun as plural with the final glottal-stop rune."""
    return canonicalize_faeric_spelling(noun + FAERIC_PLURAL_MARKER)


def connect_db():
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(app.config["DATABASE"])
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def get_db():
    if "db" not in g:
        g.db = connect_db()
    return g.db


@app.teardown_appcontext
def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


@app.get("/health")
def health():
    """Lightweight readiness endpoint for a hosting platform's health probe."""
    get_db().execute("SELECT 1")
    return jsonify(status="ok")


def initialize_db():
    db = connect_db()
    db.executescript(
        """
        CREATE TABLE IF NOT EXISTS languages (
            code TEXT PRIMARY KEY,
            name TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS app_metadata (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS lexicon_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            english TEXT NOT NULL,
            faeric TEXT NOT NULL,
            english_norm TEXT NOT NULL,
            faeric_norm TEXT NOT NULL,
            part_of_speech TEXT NOT NULL DEFAULT '',
            notes TEXT NOT NULL DEFAULT '',
            pronunciation TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS language_rules (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL DEFAULT 'suffix',
            name TEXT NOT NULL,
            source_suffix TEXT NOT NULL DEFAULT '',
            target_suffix TEXT NOT NULL DEFAULT '',
            tense TEXT NOT NULL DEFAULT '',
            prefix TEXT NOT NULL DEFAULT '',
            suffix TEXT NOT NULL DEFAULT '',
            description TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1))
        );

        CREATE TABLE IF NOT EXISTS translation_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_language TEXT NOT NULL REFERENCES languages(code),
            target_language TEXT NOT NULL REFERENCES languages(code),
            original_text TEXT NOT NULL,
            translated_text TEXT NOT NULL,
            pronunciation_text TEXT NOT NULL DEFAULT '',
            unknown_words TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS donor_translation_cache (
            english_norm TEXT NOT NULL,
            language TEXT NOT NULL,
            translation TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (english_norm, language)
        );

        CREATE INDEX IF NOT EXISTS idx_history_created
            ON translation_history(created_at DESC);
        """
    )

    # Plural marking is built into noun translation. Remove the old UI rule
    # that applied English -s -> Faeric x as a generic suffix to any word.
    db.execute(
        """DELETE FROM language_rules
           WHERE kind = 'suffix' AND lower(name) = 'plural'
             AND lower(source_suffix) = 's' AND lower(target_suffix) = 'x'"""
    )

    # Upgrade databases created by the first starter version. It required every
    # English and Faeric spelling to be unique, so only duplicate pairs are barred.
    lexicon_columns = {row["name"] for row in db.execute("PRAGMA table_info(lexicon_entries)")}
    if "pronunciation" not in lexicon_columns:
        db.execute(
            "ALTER TABLE lexicon_entries ADD COLUMN pronunciation TEXT NOT NULL DEFAULT ''"
        )
    single_value_unique = set()
    for index in db.execute("PRAGMA index_list(lexicon_entries)"):
        if index["unique"]:
            indexed_columns = tuple(
                row["name"] for row in db.execute(f"PRAGMA index_info('{index['name']}')")
            )
            if indexed_columns in {("english_norm",), ("faeric_norm",)}:
                single_value_unique.add(indexed_columns)
    if single_value_unique:
        db.execute(
            """CREATE TABLE lexicon_entries_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                english TEXT NOT NULL,
                faeric TEXT NOT NULL,
                english_norm TEXT NOT NULL,
                faeric_norm TEXT NOT NULL,
                part_of_speech TEXT NOT NULL DEFAULT '',
                notes TEXT NOT NULL DEFAULT '',
                pronunciation TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""
        )
        db.execute(
            """INSERT OR IGNORE INTO lexicon_entries_new
               (id, english, faeric, english_norm, faeric_norm, part_of_speech,
                notes, pronunciation, created_at)
               SELECT id, english, faeric, english_norm, faeric_norm, part_of_speech,
                      notes, pronunciation, created_at
               FROM lexicon_entries"""
        )
        db.execute("DROP TABLE lexicon_entries")
        db.execute("ALTER TABLE lexicon_entries_new RENAME TO lexicon_entries")
    normalization_version = db.execute(
        "SELECT value FROM app_metadata WHERE key = 'lexicon_normalization_version'"
    ).fetchone()
    if normalization_version is None or normalization_version["value"] != "4":
        last_id = 0
        while True:
            batch = db.execute(
                "SELECT id, english, faeric FROM lexicon_entries "
                "WHERE id > ? ORDER BY id LIMIT 2000",
                (last_id,),
            ).fetchall()
            if not batch:
                break
            db.executemany(
                "UPDATE lexicon_entries SET faeric = ?, english_norm = ?, faeric_norm = ?, "
                "pronunciation = ? WHERE id = ?",
                [
                    (
                        canonicalize_faeric_spelling(row["faeric"]),
                        normalize_english(row["english"]),
                        normalize_faeric(row["faeric"]),
                        pronunciation_for_faeric(row["faeric"]),
                        row["id"],
                    )
                    for row in batch
                ],
            )
            last_id = batch[-1]["id"]
        db.execute(
            "INSERT OR REPLACE INTO app_metadata(key, value) "
            "VALUES ('lexicon_normalization_version', '4')"
        )
    # Update the original source entry in databases initialized before the user
    # changed the Faeric form for "no" from ni / Nai to Mai.
    db.execute(
        """UPDATE lexicon_entries
           SET faeric = 'MAi', faeric_norm = 'MAi', pronunciation = 'MAi', notes = ''
           WHERE english_norm = 'no' AND faeric_norm = 'ni'
             AND part_of_speech = 'answer'"""
    )
    # Single runes used as whole words are pronounced by rune name. Their
    # phonetic values remain in RUNE_PRONUNCIATIONS for use inside compounds.
    for english, faeric, pos, pronunciation, notes in SOURCE_LEXICON:
        if pos == "rune meaning" and len(faeric) == 1 and pronunciation:
            db.execute(
                """UPDATE lexicon_entries SET pronunciation = ?, notes = ?
                   WHERE english_norm = ? AND faeric_norm = ? AND part_of_speech = ?""",
                (pronunciation, notes, normalize_english(english), normalize_faeric(faeric), pos),
            )
    db.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS idx_lexicon_pair "
        "ON lexicon_entries(english_norm, faeric_norm)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_lexicon_english_norm "
        "ON lexicon_entries(english_norm, id)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_lexicon_faeric_norm "
        "ON lexicon_entries(faeric_norm, id)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_lexicon_faeric_norm_nocase "
        "ON lexicon_entries(faeric_norm COLLATE NOCASE, id)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_lexicon_pos_faeric "
        "ON lexicon_entries(part_of_speech, faeric_norm)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_lexicon_pronunciation_nocase "
        "ON lexicon_entries(pronunciation COLLATE NOCASE, id)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_lexicon_pos_nocase "
        "ON lexicon_entries(part_of_speech COLLATE NOCASE, id)"
    )
    db.execute(
        "CREATE INDEX IF NOT EXISTS idx_lexicon_notes_nocase "
        "ON lexicon_entries(notes COLLATE NOCASE, id)"
    )

    rule_columns = {row["name"] for row in db.execute("PRAGMA table_info(language_rules)")}
    for column, declaration in (
        ("kind", "TEXT NOT NULL DEFAULT 'suffix'"),
        ("tense", "TEXT NOT NULL DEFAULT ''"),
        ("prefix", "TEXT NOT NULL DEFAULT ''"),
        ("suffix", "TEXT NOT NULL DEFAULT ''"),
    ):
        if column not in rule_columns:
            db.execute(f"ALTER TABLE language_rules ADD COLUMN {column} {declaration}")

    for rule in db.execute(
        "SELECT id, target_suffix, prefix, suffix FROM language_rules"
    ).fetchall():
        canonical_values = tuple(
            canonicalize_faeric_spelling(rule[column])
            for column in ("target_suffix", "prefix", "suffix")
        )
        if canonical_values != tuple(rule[column] for column in ("target_suffix", "prefix", "suffix")):
            db.execute(
                "UPDATE language_rules SET target_suffix = ?, prefix = ?, suffix = ? WHERE id = ?",
                (*canonical_values, rule["id"]),
            )

    history_columns = {row["name"] for row in db.execute("PRAGMA table_info(translation_history)")}
    if "pronunciation_text" not in history_columns:
        db.execute(
            "ALTER TABLE translation_history ADD COLUMN pronunciation_text "
            "TEXT NOT NULL DEFAULT ''"
        )

    glottal_migration = db.execute(
        "SELECT value FROM app_metadata WHERE key = 'glottal_rune_migration_version'"
    ).fetchone()
    if glottal_migration is None or glottal_migration["value"] != "1":
        last_history_id = 0
        while True:
            history_batch = db.execute(
                "SELECT id, source_language, target_language, original_text, translated_text "
                "FROM translation_history WHERE id > ? ORDER BY id LIMIT 1000",
                (last_history_id,),
            ).fetchall()
            if not history_batch:
                break
            for history_row in history_batch:
                original_text = history_row["original_text"]
                translated_text = history_row["translated_text"]
                if history_row["source_language"] == "fae":
                    original_text = canonicalize_faeric_spelling(original_text)
                if history_row["target_language"] == "fae":
                    translated_text = canonicalize_faeric_spelling(translated_text)
                    db.execute(
                        "UPDATE translation_history SET original_text = ?, translated_text = ?, "
                        "pronunciation_text = ? WHERE id = ?",
                        (
                            original_text, translated_text,
                            pronunciation_for_faeric(translated_text), history_row["id"],
                        ),
                    )
                elif original_text != history_row["original_text"]:
                    db.execute(
                        "UPDATE translation_history SET original_text = ? WHERE id = ?",
                        (original_text, history_row["id"]),
                    )
            last_history_id = history_batch[-1]["id"]
        db.execute(
            "INSERT OR REPLACE INTO app_metadata(key, value) "
            "VALUES ('glottal_rune_migration_version', '1')"
        )

    db.executemany(
        "INSERT OR IGNORE INTO languages (code, name) VALUES (?, ?)",
        [("en", "English"), ("fae", "Faeric")],
    )

    lexicon_count_already_initialized = db.execute(
        "SELECT 1 FROM app_metadata WHERE key = 'lexicon_entry_count'"
    ).fetchone() is not None
    source_lexicon_version = db.execute(
        "SELECT value FROM app_metadata WHERE key = 'source_lexicon_version'"
    ).fetchone()
    lexicon_already_populated = db.execute(
        "SELECT EXISTS(SELECT 1 FROM lexicon_entries)"
    ).fetchone()[0]
    new_source_entries = 0
    if source_lexicon_version is None:
        # Bootstrap the lexicon once for an empty database. Existing databases
        # are treated as authoritative so prior user edits and deletions stay.
        if not lexicon_count_already_initialized and not lexicon_already_populated:
            source_lexicon_change_start = db.total_changes
            db.executemany(
                """INSERT OR IGNORE INTO lexicon_entries
                   (english, faeric, english_norm, faeric_norm, part_of_speech, notes, pronunciation)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        english, canonicalize_faeric_spelling(faeric),
                        normalize_english(english), normalize_faeric(faeric), pos, notes,
                        pronunciation_for_faeric(faeric)
                    )
                    for english, faeric, pos, pronunciation, notes in SOURCE_LEXICON
                ],
            )
            new_source_entries = db.total_changes - source_lexicon_change_start
        db.execute(
            "INSERT OR REPLACE INTO app_metadata(key, value) "
            "VALUES ('source_lexicon_version', '1')"
        )
    legacy_negation = db.execute(
        """SELECT id FROM lexicon_entries
           WHERE english_norm = 'not' AND faeric_norm = 'km'
             AND part_of_speech = 'negation' ORDER BY id LIMIT 1"""
    ).fetchone()
    if legacy_negation is not None:
        new_negation = db.execute(
            """SELECT id FROM lexicon_entries
               WHERE english_norm = 'not' AND faeric_norm = 'zun'
                 AND part_of_speech = 'negation' LIMIT 1"""
        ).fetchone()
        if new_negation is not None:
            db.execute("DELETE FROM lexicon_entries WHERE id = ?", (legacy_negation["id"],))
            db.execute(
                "UPDATE app_metadata SET value = "
                "CAST(MAX(0, CAST(value AS INTEGER) - 1) AS TEXT) "
                "WHERE key = 'lexicon_entry_count'"
            )
        else:
            db.execute(
                """UPDATE lexicon_entries
                   SET faeric = 'zun', faeric_norm = 'zun',
                       pronunciation = ? WHERE id = ?""",
                (pronunciation_for_faeric("zun"), legacy_negation["id"]),
            )
    for tense, prefix, suffix, description in SOURCE_CONJUGATIONS:
        db.execute(
            """INSERT INTO language_rules
               (kind, name, source_suffix, target_suffix, tense, prefix, suffix, description)
               SELECT 'conjugation', ?, '', '', ?, ?, ?, ?
               WHERE NOT EXISTS (
                   SELECT 1 FROM language_rules WHERE kind = 'conjugation' AND tense = ?
               )""",
            (tense.title(), tense, prefix, suffix, description, tense),
        )
    db.execute(
        "INSERT OR IGNORE INTO app_metadata(key, value) "
        "SELECT 'lexicon_entry_count', CAST(COUNT(*) AS TEXT) FROM lexicon_entries"
    )
    if lexicon_count_already_initialized and new_source_entries:
        db.execute(
            "UPDATE app_metadata SET value = "
            "CAST(CAST(value AS INTEGER) + ? AS TEXT) "
            "WHERE key = 'lexicon_entry_count'",
            (new_source_entries,),
        )

    conjugation_boundary_migration = db.execute(
        "SELECT value FROM app_metadata WHERE key = 'conjugation_boundary_migration'"
    ).fetchone()
    if conjugation_boundary_migration is None or conjugation_boundary_migration["value"] != "2":
        boundary_migration_complete = True
        generated_forms = db.execute(
            """SELECT id, english, english_norm, faeric, notes
               FROM lexicon_entries WHERE part_of_speech = 'verb form'
                 AND notes LIKE 'Generated % form of %'"""
        ).fetchall()
        for generated in generated_forms:
            match = re.fullmatch(
                r"Generated (past|future) form of (.+)", generated["notes"], re.IGNORECASE
            )
            if match is None:
                continue
            tense, root_english = match.groups()
            root = db.execute(
                """SELECT faeric FROM lexicon_entries
                   WHERE english_norm = ? AND part_of_speech = 'verb' ORDER BY id LIMIT 1""",
                (normalize_english(root_english),),
            ).fetchone()
            if root is None:
                continue
            suffix = "n" if tense.casefold() == "past" else "m"
            updated_faeric = faeric_conjugation_form(root["faeric"], suffix)
            updated_norm = normalize_faeric(updated_faeric)
            collision = db.execute(
                """SELECT id FROM lexicon_entries
                   WHERE english_norm = ? AND faeric_norm = ? AND id != ?""",
                (generated["english_norm"], updated_norm, generated["id"]),
            ).fetchone()
            if collision is not None:
                boundary_migration_complete = False
                continue
            db.execute(
                """UPDATE lexicon_entries SET faeric = ?, faeric_norm = ?, pronunciation = ?
                   WHERE id = ?""",
                (
                    updated_faeric, updated_norm,
                    pronunciation_for_faeric(updated_faeric), generated["id"],
                ),
            )
        if boundary_migration_complete:
            db.execute(
                "INSERT OR REPLACE INTO app_metadata(key, value) "
                "VALUES ('conjugation_boundary_migration', '2')"
            )

    verb_suggestion_version = db.execute(
        "SELECT value FROM app_metadata WHERE key = 'verb_suggestion_version'"
    ).fetchone()
    if verb_suggestion_version is None:
        removed_generated_forms = db.execute(
            """DELETE FROM lexicon_entries
               WHERE part_of_speech = 'verb form'
                 AND (notes LIKE 'Generated past form of %'
                      OR notes LIKE 'Generated future form of %')"""
        ).rowcount
        if removed_generated_forms:
            db.execute(
                "UPDATE app_metadata SET value = "
                "CAST(MAX(0, CAST(value AS INTEGER) - ?) AS TEXT) "
                "WHERE key = 'lexicon_entry_count'",
                (removed_generated_forms,),
            )
        db.execute(
            "INSERT OR REPLACE INTO app_metadata(key, value) "
            "VALUES ('verb_suggestion_version', '1')"
        )
    db.commit()
    db.close()


def english_verb_form(lemma, tense, subject=""):
    normalized_lemma = normalize_english(lemma)
    subject = normalize_english(subject)
    if normalized_lemma == "be":
        singular_be = subject in {"i", "he", "she", "it"}
        if tense == "past":
            return "was" if singular_be else "were"
        if tense == "present":
            return "am" if subject == "i" else "is" if subject in {"he", "she", "it"} else "are"
    if normalized_lemma == "have" and tense == "present":
        return "has" if subject in {"he", "she", "it"} else "have"
    if tense == "past":
        if lemma in IRREGULAR_PAST_FORMS:
            return IRREGULAR_PAST_FORMS[lemma]
        if lemma.endswith("e"):
            return lemma + "d"
        if len(lemma) > 1 and lemma.endswith("y") and lemma[-2] not in "aeiou":
            return lemma[:-1] + "ied"
        return lemma + "ed"
    if tense == "future":
        return "will " + lemma
    return lemma


def english_completed_form(lemma, subject):
    normalized = normalize_english(lemma)
    participle = IRREGULAR_PARTICIPLE_FORMS.get(normalized)
    if participle is None:
        participle = english_verb_form(lemma, "past", subject)
    auxiliary = "has" if normalize_english(subject) in {"he", "she", "it"} else "have"
    return f"{auxiliary} {participle}"


def english_passive_form(lemma, subject):
    normalized_subject = normalize_english(subject)
    if normalized_subject == "i":
        auxiliary = "am"
    elif normalized_subject in {"he", "she", "it"}:
        auxiliary = "is"
    else:
        auxiliary = "are"
    normalized_lemma = normalize_english(lemma)
    participle = IRREGULAR_PARTICIPLE_FORMS.get(normalized_lemma)
    if participle is None:
        participle = english_verb_form(lemma, "past", subject)
    return f"{auxiliary} {participle}"


def english_negative_conjugation_form(lemma, tense, subject):
    subject_key = normalize_english(subject)
    if tense == "ongoing":
        positive = english_progressive_form(lemma, subject)
        auxiliary, remainder = positive.split(" ", 1)
        return f"{subject} {auxiliary} not {remainder}"
    if tense == "completed":
        positive = english_completed_form(lemma, subject)
        auxiliary, remainder = positive.split(" ", 1)
        return f"{subject} {auxiliary} not {remainder}"
    if tense == "passive":
        positive = english_passive_form(lemma, subject)
        auxiliary, remainder = positive.split(" ", 1)
        return f"{subject} {auxiliary} not {remainder}"
    if normalize_english(lemma) == "be":
        auxiliary = english_verb_form(lemma, tense, subject)
        return f"{subject} {auxiliary} not"
    if tense == "past":
        return f"{subject} did not {lemma}"
    if tense == "future":
        return f"{subject} will not {lemma}"
    auxiliary = "does" if subject_key in {"he", "she", "it"} else "do"
    return f"{subject} {auxiliary} not {lemma}"


def english_noun_lemma_candidates(word):
    """Return likely singular noun forms for an English plural."""
    normalized = normalize_english(word)
    candidates = []
    irregular = IRREGULAR_PLURAL_TO_SINGULAR.get(normalized)
    if irregular:
        candidates.append(irregular)
    if normalized.endswith("ies") and len(normalized) > 3:
        candidates.append(normalized[:-3] + "y")
    if normalized.endswith("ves") and len(normalized) > 3:
        candidates.extend((normalized[:-3] + "f", normalized[:-3] + "fe"))
    if normalized.endswith("es") and len(normalized) > 2:
        candidates.append(normalized[:-2])
    if normalized.endswith("s") and len(normalized) > 1:
        candidates.append(normalized[:-1])
    return list(dict.fromkeys(candidates))


def english_plural_form(noun):
    """Form a common English plural for a known Faeric noun lemma."""
    normalized = normalize_english(noun)
    if normalized in IRREGULAR_SINGULAR_TO_PLURAL:
        plural = IRREGULAR_SINGULAR_TO_PLURAL[normalized]
    elif len(normalized) > 1 and normalized.endswith("y") and normalized[-2] not in "aeiou":
        plural = noun[:-1] + "ies"
    elif normalized.endswith(("s", "x", "z", "ch", "sh")):
        plural = noun + "es"
    else:
        plural = noun + "s"
    if noun[:1].isupper():
        plural = plural[:1].upper() + plural[1:]
    return plural


def english_gerund_lemma_candidates(word):
    """Return likely English verb lemmas for an -ing form."""
    normalized = normalize_english(word)
    candidates = []
    irregular = IRREGULAR_GERUND_TO_VERB.get(normalized)
    if irregular:
        candidates.append(irregular)
    if normalized.endswith("ing") and len(normalized) > 3:
        stem = normalized[:-3]
        candidates.extend((stem, stem + "e"))
        if len(stem) > 1 and stem[-1] == stem[-2]:
            candidates.append(stem[:-1])
        if stem.endswith("y"):
            candidates.append(stem[:-1] + "ie")
    return list(dict.fromkeys(candidates))


def find_english_gerund_verb(word, verb_entries):
    for lemma in english_gerund_lemma_candidates(word):
        match = next((row for row in verb_entries if row["english_norm"] == lemma), None)
        if match is not None:
            return match
    return None


def english_participle_lemma_candidates(word):
    normalized = normalize_english(word)
    candidates = []
    irregular = IRREGULAR_PARTICIPLE_TO_VERB.get(normalized)
    if irregular:
        candidates.append(irregular)
    if normalized.endswith("ed"):
        stem = normalized[:-2]
        candidates.extend((stem, stem + "e", normalized[:-1]))
        if len(stem) > 1 and stem[-1] == stem[-2]:
            candidates.append(stem[:-1])
        if stem.endswith("i"):
            candidates.append(stem[:-1] + "y")
    return list(dict.fromkeys(candidates))


def find_english_participle_verb(word, verb_entries):
    for lemma in english_participle_lemma_candidates(word):
        match = next((row for row in verb_entries if row["english_norm"] == lemma), None)
        if match is not None:
            return match
    return None


def english_gerund_form(lemma):
    normalized = normalize_english(lemma)
    if normalized in IRREGULAR_GERUND_FORMS:
        return IRREGULAR_GERUND_FORMS[normalized]
    if normalized.endswith("ie"):
        return lemma[:-2] + "ying"
    if normalized.endswith("e") and not normalized.endswith("ee"):
        return lemma[:-1] + "ing"
    if (
        len(normalized) <= 4
        and re.search(r"[^aeiou][aeiou][bcdfghjklmnpqrstvz]$", normalized)
        and not normalized.endswith(("w", "x", "y"))
    ):
        return lemma + lemma[-1] + "ing"
    return lemma + "ing"


def english_progressive_form(lemma, subject):
    subject = normalize_english(subject)
    auxiliary = "am" if subject == "i" else "is" if subject in {"he", "she", "it"} else "are"
    return f"{auxiliary} {english_gerund_form(lemma)}"


def english_word_has_noun_entry(word, words):
    normalized = normalize_english(word)
    if any(row["part_of_speech"] == "noun" for row in words.get(normalized, [])):
        return True
    return any(
        row["part_of_speech"] == "noun"
        for lemma in english_noun_lemma_candidates(word)
        for row in words.get(lemma, [])
    )


def her_is_possessive_determiner(pieces, piece_index, words):
    """Recognize 'her' before a known noun, optionally with one adjective."""
    next_index = piece_index + 1
    while next_index < len(pieces) and pieces[next_index].isspace():
        next_index += 1
    if next_index >= len(pieces) or not pieces[next_index].isalnum():
        return False
    next_word = pieces[next_index]
    if english_word_has_noun_entry(next_word, words):
        return True
    adjective_rows = words.get(normalize_english(next_word), [])
    if not any(row["part_of_speech"] == "adjective" for row in adjective_rows):
        return False
    noun_index = next_index + 1
    while noun_index < len(pieces) and pieces[noun_index].isspace():
        noun_index += 1
    return (
        noun_index < len(pieces)
        and pieces[noun_index].isalnum()
        and english_word_has_noun_entry(pieces[noun_index], words)
    )


def find_english_verb(word, verb_entries, allow_past=False):
    normalized = word.casefold()
    for row in verb_entries:
        if normalized == row["english_norm"]:
            return row, "present"
    if normalized in ENGLISH_BE_FORMS:
        match = next((row for row in verb_entries if row["english_norm"] == "be"), None)
        if match is not None:
            return match, ENGLISH_BE_FORMS[normalized]
    if normalized in ENGLISH_HAVE_FORMS:
        match = next((row for row in verb_entries if row["english_norm"] == "have"), None)
        if match is not None:
            return match, ENGLISH_HAVE_FORMS[normalized]
    if allow_past and normalized.endswith("s"):
        present_candidates = [normalized[:-1]]
        if normalized.endswith("es"):
            present_candidates.append(normalized[:-2])
        for candidate in present_candidates:
            for row in verb_entries:
                if candidate == row["english_norm"]:
                    return row, "present"
    if allow_past:
        for lemma, past_form in IRREGULAR_PAST_FORMS.items():
            if normalized == past_form:
                match = next((row for row in verb_entries if row["english_norm"] == lemma), None)
                if match is not None:
                    return match, "past"
    if allow_past and normalized.endswith("ed"):
        candidates = [normalized[:-2], normalized[:-2] + "e", normalized[:-1]]
        if len(candidates[0]) > 1 and candidates[0][-1] == candidates[0][-2]:
            candidates.append(candidates[0][:-1])
        if candidates[0].endswith("i"):
            candidates.append(candidates[0][:-1] + "y")
        for candidate in candidates:
            for row in verb_entries:
                if candidate == row["english_norm"]:
                    return row, "past"
    return None, None


def english_verb_lookup_candidates(word):
    """Return likely English lemmas needed to recognize common inflections."""
    normalized = normalize_english(word)
    candidates = {normalized}
    if normalized in ENGLISH_BE_FORMS:
        candidates.add("be")
    if normalized in ENGLISH_HAVE_FORMS:
        candidates.add("have")
    if normalized in IRREGULAR_PARTICIPLE_TO_VERB:
        candidates.add(IRREGULAR_PARTICIPLE_TO_VERB[normalized])
    if normalized.endswith("s"):
        candidates.add(normalized[:-1])
        if normalized.endswith("es"):
            candidates.add(normalized[:-2])
    for lemma, past_form in IRREGULAR_PAST_FORMS.items():
        if normalized == past_form:
            candidates.add(lemma)
    if normalized.endswith("ed"):
        stem = normalized[:-2]
        candidates.update((stem, stem + "e", normalized[:-1]))
        if len(stem) > 1 and stem[-1] == stem[-2]:
            candidates.add(stem[:-1])
        if stem.endswith("i"):
            candidates.add(stem[:-1] + "y")
    return candidates


def rewrite_english_possessives(text):
    """Turn simple English ``owner's noun`` forms into ``the noun of owner``."""
    def reorder(match):
        owner = match.group("owner")
        if owner.casefold() in NON_POSSESSIVE_CONTRACTION_OWNERS:
            return match.group(0)
        return f"the {match.group('owned')} of {owner}"

    return ENGLISH_POSSESSIVE_RE.sub(reorder, text)


def expand_english_negation_contractions(text):
    def expand(match):
        contraction = match.group(0).replace("’", "'").casefold()
        expanded = ENGLISH_NEGATION_CONTRACTIONS[contraction]
        return expanded.capitalize() if match.group(0)[:1].isupper() else expanded

    return ENGLISH_NEGATION_CONTRACTION_RE.sub(expand, text)


def normalize_english_question_order(text):
    """Reorder common English auxiliary questions for the subject-first parser."""
    if not text.rstrip().endswith("?"):
        return text
    match = ENGLISH_INVERTED_QUESTION_RE.match(text)
    if match is None:
        return text
    leading = match.group("leading") or ""
    wh = match.group("wh")
    auxiliary = match.group("aux")
    subject = match.group("subject")
    negative = match.group("negative_before") or match.group("negative_after") or ""
    rest = match.group("rest")
    prefix = f"{wh} " if wh else ""
    negative_text = f" {negative}" if negative else ""
    return f"{leading}{prefix}{subject} {auxiliary}{negative_text}{rest}"


def english_question_conjugation_form(lemma, tense, subject):
    """Render a translated Faeric conjugation as a natural English question."""
    subject_key = normalize_english(subject)
    if tense == "ongoing":
        positive = english_progressive_form(lemma, subject)
        auxiliary, remainder = positive.split(" ", 1)
    elif tense == "completed":
        positive = english_completed_form(lemma, subject)
        auxiliary, remainder = positive.split(" ", 1)
    elif tense == "passive":
        positive = english_passive_form(lemma, subject)
        auxiliary, remainder = positive.split(" ", 1)
    elif normalize_english(lemma) == "be":
        auxiliary = english_verb_form(lemma, tense, subject)
        remainder = ""
    elif tense == "past":
        auxiliary, remainder = "did", lemma
    elif tense == "future":
        auxiliary, remainder = "will", lemma
    else:
        auxiliary = "does" if subject_key in {"he", "she", "it"} else "do"
        remainder = lemma
    return f"{auxiliary} {subject}" + (f" {remainder}" if remainder else "")


def english_negative_question_conjugation_form(lemma, tense, subject):
    """Render a negative Faeric conjugation as an English question."""
    subject_key = normalize_english(subject)
    if tense == "ongoing":
        positive = english_progressive_form(lemma, subject)
        auxiliary, remainder = positive.split(" ", 1)
    elif tense == "completed":
        positive = english_completed_form(lemma, subject)
        auxiliary, remainder = positive.split(" ", 1)
    elif tense == "passive":
        positive = english_passive_form(lemma, subject)
        auxiliary, remainder = positive.split(" ", 1)
    elif normalize_english(lemma) == "be":
        auxiliary = english_verb_form(lemma, tense, subject)
        remainder = ""
    elif tense == "past":
        auxiliary, remainder = "did", lemma
    elif tense == "future":
        auxiliary, remainder = "will", lemma
    else:
        auxiliary = "does" if subject_key in {"he", "she", "it"} else "do"
        remainder = lemma
    return f"{auxiliary} {subject} not" + (f" {remainder}" if remainder else "")


def candidate_lexicon_keys(text, direction, rules):
    """Build bounded lookup keys from the input, including possible phrases."""
    pieces = TOKEN_RE.findall(text)
    word_positions = [index for index, piece in enumerate(pieces) if piece.isalnum()]
    normalize = normalize_english if direction == "en_to_fae" else normalize_faeric
    keys = set()

    for position_index, start in enumerate(word_positions):
        word = pieces[start]
        normalized_word = normalize(word)
        keys.add(normalized_word)

        if direction == "en_to_fae":
            pronoun_alias = PRONOUN_ALIASES.get(normalized_word)
            if pronoun_alias:
                keys.add(normalize_english(pronoun_alias[0]))
            if normalized_word in ENGLISH_BE_FORMS:
                # Noun subjects may need the inferred singular/plural pronoun
                # inserted by translate_text before the be-form is conjugated.
                keys.update(("he", "they"))
            keys.update(english_verb_lookup_candidates(word))
            keys.update(english_gerund_lemma_candidates(word))
            keys.update(english_participle_lemma_candidates(word))
            keys.update(
                lemma for lemma, _degree in english_adjective_lemma_candidates(word)
            )
        else:
            # The final x glottal-stop plural marker is stripped during reverse
            # lookup so the singular noun entry is available to the translator.
            if normalized_word.endswith(FAERIC_PLURAL_MARKER) and len(normalized_word) > 1:
                keys.add(normalized_word[:-len(FAERIC_PLURAL_MARKER)])
            for _degree, _source_suffix, target_suffix in ADJECTIVE_DEGREE_SUFFIXES:
                if normalized_word.endswith(target_suffix) and len(normalized_word) > len(target_suffix):
                    keys.add(normalized_word[:-len(target_suffix)])

        for rule in rules:
            source_suffix = (
                rule["source_suffix"] if direction == "en_to_fae" else rule["target_suffix"]
            )
            suffix = normalize(source_suffix)
            if suffix and normalized_word.endswith(suffix) and len(normalized_word) > len(suffix):
                keys.add(normalized_word[:-len(suffix)])

        # Dictionary entries may be words or phrases. Candidate phrases are
        # drawn only from the submitted text, never from the whole lexicon.
        for end in word_positions[position_index:]:
            phrase = "".join(pieces[start:end + 1])
            if len(phrase) > 120:
                break
            keys.add(normalize(phrase))

    return keys


def english_adjective_lemma_candidates(word):
    """Return likely adjective lemmas for regular comparative/superlative forms."""
    normalized = normalize_english(word)
    irregular = IRREGULAR_ADJECTIVE_FORMS.get(normalized)
    if irregular is not None:
        return list(irregular)
    candidates = []
    for degree, suffix, _target_suffix in ADJECTIVE_DEGREE_SUFFIXES:
        if not normalized.endswith(suffix) or len(normalized) <= len(suffix):
            continue
        stem = normalized[:-len(suffix)]
        stems = [stem]
        if len(stem) > 2 and stem[-1] == stem[-2]:
            stems.append(stem[:-1])
        if stem.endswith("i"):
            stems.append(stem[:-1] + "y")
        stems.append(stem + "e")
        candidates.extend((candidate, degree) for candidate in dict.fromkeys(stems))
    return candidates


def english_adjective_form(lemma, degree):
    """Build a regular English adjective degree form from its dictionary lemma."""
    normalized = normalize_english(lemma)
    ending = "er" if degree == "comparative" else "est"
    if normalized.endswith("e"):
        return normalized + ("r" if degree == "comparative" else "st")
    if len(normalized) > 1 and normalized.endswith("y") and normalized[-2] not in "aeiou":
        return normalized[:-1] + "i" + ending
    if re.search(r"[a-z][aeiou][bcdfghjklmnpqrstvz]$", normalized):
        return normalized + normalized[-1] + ending
    return normalized + ending


def fetch_lexicon_entries(db, field, keys):
    """Fetch only indexed lexicon keys present in this translation request."""
    if field not in {"english_norm", "faeric_norm"}:
        raise ValueError("Unsupported lexicon lookup field")
    rows_by_id = {}
    expected_faeric_keys = set(keys) if field == "faeric_norm" else None
    key_list = list(keys)
    for start in range(0, len(key_list), LEXICON_LOOKUP_BATCH_SIZE):
        batch = key_list[start:start + LEXICON_LOOKUP_BATCH_SIZE]
        placeholders = ",".join("?" for _ in batch)
        collation = " COLLATE NOCASE" if field == "faeric_norm" else ""
        query = (
            f"SELECT * FROM lexicon_entries WHERE {field}{collation} IN ({placeholders}) "
            "ORDER BY id"
        )
        for row in db.execute(query, batch):
            if expected_faeric_keys is not None and normalize_faeric(row["faeric"]) not in expected_faeric_keys:
                continue
            rows_by_id[row["id"]] = row
    return sorted(rows_by_id.values(), key=lambda row: row["id"])


def lookup_entries_for_translation(db, text, direction, rules, conjugations):
    """Look up matching words and phrases without loading the full dictionary."""
    field = "english_norm" if direction == "en_to_fae" else "faeric_norm"
    keys = candidate_lexicon_keys(text, direction, rules)

    pronouns = []
    if direction == "fae_to_en":
        # Pronoun forms are needed to split fused Faeric conjugations into their
        # pronoun and verb parts. This is a small indexed category, not the lexicon.
        pronouns = db.execute(
            "SELECT * FROM lexicon_entries WHERE part_of_speech = 'pronoun'"
        ).fetchall()
        pieces = TOKEN_RE.findall(text)
        for piece in pieces:
            if not piece.isalnum():
                continue
            normalized = normalize_faeric(piece)
            for pronoun in pronouns:
                for rule in conjugations:
                    prefix = normalize_faeric(
                        faeric_conjugation_form(rule["prefix"], pronoun["faeric"])
                    )
                    suffix = normalize_faeric(rule["suffix"])
                    if normalized.startswith(prefix) and (not suffix or normalized.endswith(suffix)):
                        suffix_length = len(suffix) if suffix else 0
                        end = len(normalized) - suffix_length if suffix_length else len(normalized)
                        verb_key = normalized[len(prefix):end]
                        if verb_key:
                            keys.add(verb_key)
                            if verb_key.endswith("x"):
                                keys.add(verb_key[:-1])

    entries = fetch_lexicon_entries(db, field, keys)
    if pronouns:
        found_ids = {row["id"] for row in entries}
        entries.extend(row for row in pronouns if row["id"] not in found_ids)
    return entries


def preferred_entry(rows, direction):
    candidates = [row for row in rows if row["part_of_speech"] == "pronoun"]
    if not candidates:
        return rows[0]
    # "you" has several politeness and number variants. Use the documented
    # neutral singular form as the default when translating from English.
    if direction == "en_to_fae":
        neutral = [row for row in candidates if "singular, neutral" in row["notes"].casefold()]
        if neutral:
            return neutral[0]
    return candidates[0]


def preferred_pronoun(rows, direction):
    target_field = "faeric" if direction == "en_to_fae" else "english"
    return preferred_entry(rows, direction)[target_field]


def pronunciation_for_affix(value):
    value = canonicalize_faeric_spelling(value)
    return "".join(
        RUNE_PRONUNCIATIONS.get(char)
        or RUNE_PRONUNCIATIONS.get(char.lower())
        or char
        for char in value
    )


def pronunciation_for_faeric(value):
    """Derive IPA from Faeric rune keys; standalone rune words use rune names."""
    value = canonicalize_faeric_spelling(value or "")
    output = []
    for part in re.split(r"(\s+)", value):
        if not part:
            continue
        if part.isspace():
            output.append(part)
        elif len(part) == 1 and part in RUNE_NAMES and part != "x":
            output.append(RUNE_NAMES[part])
        else:
            output.append("/" + pronunciation_for_affix(part) + "/")
    return "".join(output)


def normalize_pronunciation_text(value):
    """Preserve IPA symbols and rune names as authored by the pronunciation rules."""
    return value


def fetch_mymemory_translation(word, language):
    params = urllib.parse.urlencode({
        "q": word,
        "langpair": f"en|{language}",
        "mt": "1",
    })
    request_object = urllib.request.Request(
        f"{MYMEMORY_TRANSLATION_URL}?{params}",
        headers={"User-Agent": "FaericTranslator/1.0"},
    )
    try:
        with urllib.request.urlopen(
            request_object, timeout=MYMEMORY_TIMEOUT_SECONDS
        ) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, TimeoutError, urllib.error.URLError, json.JSONDecodeError):
        # Leave transient failures uncached so a later request can retry.
        return None

    if not isinstance(payload, dict) or str(payload.get("responseStatus", "")) != "200":
        return None
    response_data = payload.get("responseData")
    if not isinstance(response_data, dict):
        return None

    translated = html.unescape(
        str(response_data.get("translatedText", ""))
    ).strip().strip(".,;:!?\"“”")
    if not translated or any(character.isspace() for character in translated):
        return ""
    if normalize_english(translated) == normalize_english(word):
        return ""
    if not any(character.isalpha() for character in translated):
        return ""
    return translated


def donor_translations_for_word(db, word):
    """Return cached or free word-level Spanish, French, and Latin candidates."""
    normalized = normalize_english(word)
    cached_rows = {
        row["language"]: row["translation"]
        for row in db.execute(
            "SELECT language, translation FROM donor_translation_cache "
            "WHERE english_norm = ?",
            (normalized,),
        )
    }
    missing = [
        (code, name) for code, name in DONOR_LANGUAGES if code not in cached_rows
    ]
    if missing:
        with ThreadPoolExecutor(max_workers=len(missing)) as executor:
            fetched = list(executor.map(
                lambda item: fetch_mymemory_translation(word, item[0]), missing
            ))
        for (code, _name), translation in zip(missing, fetched):
            if translation is None:
                continue
            cached_rows[code] = translation
            db.execute(
                "INSERT OR REPLACE INTO donor_translation_cache "
                "(english_norm, language, translation) VALUES (?, ?, ?)",
                (normalized, code, translation),
            )

    return [
        {"code": code, "language": name, "word": cached_rows[code]}
        for code, name in DONOR_LANGUAGES
        if cached_rows.get(code)
    ]


DONOR_VERB_INFINITIVE_ENDINGS = {
    "es": ("ar", "er", "ir"),
    "fr": ("er", "ir", "re", "oir"),
    "la": ("are", "ere", "ire", "esse", "posse", "velle", "nolle", "malle", "ferre", "fieri"),
}


def donor_word_is_verb_infinitive(code, word):
    normalized = orthographic_key(word)
    return normalized.endswith(DONOR_VERB_INFINITIVE_ENDINGS.get(code, ()))


def donor_verb_translations_for_word(db, lemma):
    """Ask donor languages for an infinitive by translating English 'to <verb>'."""
    infinitive_query = f"to {lemma}"
    return [
        candidate
        for candidate in donor_translations_for_word(db, infinitive_query)
        if donor_word_is_verb_infinitive(candidate["code"], candidate["word"])
    ]


def orthographic_key(value):
    decomposed = unicodedata.normalize("NFKD", value).casefold()
    return "".join(
        "x" if character in {"'", "’", "‘"} else character
        for character in decomposed
        if not unicodedata.combining(character)
        and (character.isalpha() or character in {"'", "’", "‘"})
    )


def normalized_edit_distance(left, right):
    left = orthographic_key(left)
    right = orthographic_key(right)
    if not left and not right:
        return 0.0
    previous = list(range(len(right) + 1))
    for left_index, left_character in enumerate(left, start=1):
        current = [left_index]
        for right_index, right_character in enumerate(right, start=1):
            current.append(min(
                current[-1] + 1,
                previous[right_index] + 1,
                previous[right_index - 1] + (left_character != right_character),
            ))
        previous = current
    return previous[-1] / max(len(left), len(right), 1)


def faeric_edit_neighbors(word):
    alphabet = "abcdefghijklmnopqrstuvwyz"
    if not word or len(word) > 32:
        return set()
    neighbors = set()
    for index, character in enumerate(word):
        neighbors.add(word[:index] + word[index + 1:])
        for replacement in alphabet:
            if replacement != character:
                neighbors.add(word[:index] + replacement + word[index + 1:])
        if index + 1 < len(word):
            neighbors.add(
                word[:index] + word[index + 1] + character + word[index + 2:]
            )
    if len(word) < 32:
        for index in range(len(word) + 1):
            for inserted in alphabet:
                neighbors.add(word[:index] + inserted + word[index:])
    return {candidate for candidate in neighbors if candidate}


def glottal_stop_candidates(word):
    """Add x only for one vowel replacement or between adjacent consonants."""
    vowels = set("aeiou")
    consonants = set("bcdfghjklmnpqrstvwzy")
    candidates = set()
    for index, character in enumerate(word):
        if character in vowels:
            candidates.add(word[:index] + "x" + word[index + 1:])
    for index in range(len(word) - 1):
        if word[index] in consonants and word[index + 1] in consonants:
            candidates.add(word[:index + 1] + "x" + word[index + 1:])
    return candidates


def distinctness_score(candidate, references, original_candidate):
    distance = min(
        normalized_edit_distance(candidate, reference) for reference in references
    )
    length_change = abs(len(candidate) - len(original_candidate)) / max(
        len(original_candidate), 1
    )
    return distance - min(length_change * 0.08, 0.16)


def pronounce_suggested_faeric(word):
    """Return the rune-based pronunciation for a generated Faeric spelling."""
    return pronunciation_for_faeric(word)


def faeric_verb_infinitive(word):
    """Ensure a generated Faeric verb ends in a long vowel rune followed by R."""
    word = canonicalize_faeric_spelling(word)
    folded = word.casefold()
    vowels = "aeiou"
    if len(folded) >= 2 and folded[-1] == "r" and folded[-2] in vowels:
        return word
    if folded.endswith("r"):
        return canonicalize_faeric_spelling(word[:-1] + "a" + word[-1:])
    if folded and folded[-1] in vowels:
        return canonicalize_faeric_spelling(word + "r")
    return canonicalize_faeric_spelling(word + "ar")


def faeric_form_from_donor_word(english_word, donor_words, infinitive_verb=False):
    """Choose the most distinct donor word, then score vowel and letter changes."""
    base_words = []
    for donor in donor_words:
        word = orthographic_key(donor["word"])
        if word and word not in {orthographic_key(english_word), *base_words}:
            base_words.append(word)
    if not base_words:
        return None

    selected = max(
        donor_words,
        key=lambda donor: normalized_edit_distance(english_word, donor["word"]),
    )
    # A literal x in a reference-language spelling is not automatically the
    # Faeric glottal rune; represent its usual /ks/ sound without using x.
    selected_word = orthographic_key(selected["word"]).replace("x", "ks")
    references = list(dict.fromkeys([orthographic_key(english_word), *base_words]))
    vowels = set("aeiou")
    candidates = {
        selected_word,
        "".join(character for character in selected_word if character not in vowels),
    }
    candidates = {candidate for candidate in candidates if candidate}
    original_candidate = selected_word
    best = max(
        candidates,
        key=lambda candidate: distinctness_score(candidate, references, original_candidate),
    )
    best_score = distinctness_score(best, references, original_candidate)
    for _ in range(2):
        neighbors = faeric_edit_neighbors(best)
        if not neighbors:
            break
        improved = max(
            neighbors,
            key=lambda candidate: distinctness_score(
                candidate, references, original_candidate
            ),
        )
        improved_score = distinctness_score(
            improved, references, original_candidate
        )
        if improved_score <= best_score:
            break
        best, best_score = improved, improved_score

    glottal_candidates = glottal_stop_candidates(best)
    if glottal_candidates:
        best = max(
            {best, *glottal_candidates},
            key=lambda candidate: distinctness_score(
                candidate, references, original_candidate
            ),
        )

    if infinitive_verb:
        best = faeric_verb_infinitive(best)

    return {
        "english": english_word,
        "faeric": best,
        "pronunciation": pronounce_suggested_faeric(best),
        "source_language": selected["language"],
        "source_word": selected["word"],
        "alternatives": donor_words,
    }


def suggest_faeric_words(db, unknown_words):
    suggestions = []
    for word in unknown_words:
        donor_words = donor_translations_for_word(db, word)
        suggestion = faeric_form_from_donor_word(word, donor_words)
        if suggestion:
            suggestions.append(suggestion)
    return suggestions


@app.template_filter("pronunciation_case")
def pronunciation_case(value):
    return normalize_pronunciation_text(value or "")


@app.template_filter("english_transliteration")
def english_transliteration(value):
    return faeric_english_transliteration(value)


def pronunciation_for_word(entry, fallback):
    return pronunciation_for_faeric(entry["faeric"]) or fallback


def pronunciation_for_component(entry):
    return pronunciation_for_affix(entry["faeric"])


def suggest_unadded_verb_forms(text, entries, conjugations):
    """Suggest missing past/future forms derived from known Faeric verbs."""
    words = {}
    for row in entries:
        words.setdefault(row["english_norm"], []).append(row)
    verb_entries = [row for row in entries if row["part_of_speech"] == "verb"]
    if not verb_entries:
        return [], set()

    rules_by_tense = {rule["tense"]: rule for rule in conjugations}
    raw_pieces = TOKEN_RE.findall(text)
    suggestions = []
    suggested_forms = set()

    def suggest_form(english_form, verb, tense):
        rule = rules_by_tense.get(tense)
        if rule is None or not (rule["prefix"] or rule["suffix"]):
            return
        english_norm = normalize_english(english_form)
        if english_norm in words or english_norm in suggested_forms:
            return
        faeric_form = faeric_conjugation_form(
            rule["prefix"], verb["faeric"], rule["suffix"]
        )
        suggestions.append({
            "english": english_form,
            "faeric": faeric_form,
            "pronunciation": pronunciation_for_faeric(faeric_form),
            "source_language": f"Faeric {tense} conjugation",
            "source_word": f"{verb['english']} → {verb['faeric']}",
            "source_lemma": verb["english"],
            "suggestion_type": "verb_conjugation",
            "tense": tense,
            "alternatives": [],
        })
        suggested_forms.add(english_norm)

    suppress_external_words = set()

    for index, piece in enumerate(raw_pieces):
        if not piece.isalnum():
            continue
        normalized = normalize_english(piece)
        if normalized not in words:
            verb, tense = find_english_verb(piece, verb_entries, allow_past=True)
            if verb is not None and tense == "past":
                suggest_form(piece, verb, "past")
                if normalized in suggested_forms:
                    suppress_external_words.add(normalized)

        if normalized != "will":
            continue
        next_index = index + 1
        while next_index < len(raw_pieces) and raw_pieces[next_index].isspace():
            next_index += 1
        if next_index >= len(raw_pieces) or not raw_pieces[next_index].isalnum():
            continue
        english_form = "".join(raw_pieces[index:next_index + 1])
        if normalize_english(english_form) in words:
            continue
        verb, _ = find_english_verb(raw_pieces[next_index], verb_entries)
        if verb is not None:
            before_count = len(suggestions)
            suggest_form(english_form, verb, "future")
            if len(suggestions) > before_count or normalize_english(english_form) in suggested_forms:
                suppress_external_words.add(normalized)

    return suggestions, suppress_external_words


def inferred_past_verb_root(word):
    normalized = normalize_english(word)
    irregular_roots = {
        past_form: lemma for lemma, past_form in IRREGULAR_PAST_FORMS.items()
    }
    if normalized in irregular_roots:
        return irregular_roots[normalized]
    if normalized.endswith("ied") and len(normalized) > 3:
        stem = normalized[:-3]
        return stem + ("y" if len(stem) > 1 else "ie")
    if not normalized.endswith("ed") or len(normalized) <= 2:
        return None

    stem = normalized[:-2]
    if len(stem) > 2 and stem[-1] == stem[-2] and stem[-1] in "bdfgklmnprt":
        return stem[:-1]
    if stem.endswith(("v", "c")):
        return stem + "e"
    if (
        len(stem) >= 3
        and stem[-1] not in "aeiou"
        and stem[-2] in "aeiou"
        and stem[-3] not in "aeiou"
    ):
        return stem + "e"
    if stem.endswith("ng"):
        return stem + "e"
    return stem


def suggest_verb_forms_from_unknown_roots(
    db, text, entries, conjugations, already_handled_words
):
    """Translate an inferred missing verb root, then apply its tense rule."""
    words = {row["english_norm"] for row in entries}
    verbs = [row for row in entries if row["part_of_speech"] == "verb"]
    rules_by_tense = {rule["tense"]: rule for rule in conjugations}
    raw_pieces = TOKEN_RE.findall(text)
    suggestions = []
    suppressed_unknowns = set()
    attempted_online_lookup = False
    handled_forms = set()

    def missing_root_suggestion(english_form, root_english, tense, suppress_words):
        nonlocal attempted_online_lookup
        english_norm = normalize_english(english_form)
        if english_norm in words or english_norm in handled_forms:
            return
        rule = rules_by_tense.get(tense)
        if rule is None or not (rule["prefix"] or rule["suffix"]):
            return
        root_norm = normalize_english(root_english)
        if any(verb["english_norm"] == root_norm for verb in verbs):
            return

        attempted_online_lookup = True
        donor_words = donor_verb_translations_for_word(db, root_english)
        root_suggestion = faeric_form_from_donor_word(
            root_english, donor_words, infinitive_verb=True
        )
        if root_suggestion is None:
            suppressed_unknowns.update(normalize_english(word) for word in suppress_words)
            handled_forms.add(english_norm)
            return

        root_faeric = root_suggestion["faeric"]
        conjugated_faeric = faeric_conjugation_form(
            rule["prefix"], root_faeric, rule["suffix"]
        )
        suggestions.append({
            "english": english_form,
            "faeric": conjugated_faeric,
            "pronunciation": pronunciation_for_faeric(conjugated_faeric),
            "source_language": root_suggestion["source_language"],
            "source_word": root_suggestion["source_word"],
            "source_lemma": root_english,
            "root_english": root_english,
            "root_faeric": root_faeric,
            "root_pronunciation": root_suggestion["pronunciation"],
            "suggestion_type": "verb_conjugation_from_root",
            "tense": tense,
            "prefix": rule["prefix"],
            "suffix": rule["suffix"],
            "alternatives": donor_words,
        })
        handled_forms.add(english_norm)
        suppressed_unknowns.update(normalize_english(word) for word in suppress_words)

    for index, piece in enumerate(raw_pieces):
        if not piece.isalnum():
            continue
        normalized = normalize_english(piece)
        if (
            normalized not in words
            and normalized not in already_handled_words
            and inferred_past_verb_root(normalized) is not None
        ):
            root = inferred_past_verb_root(normalized)
            missing_root_suggestion(piece, root, "past", {piece})

        if normalized != "will":
            continue
        next_index = index + 1
        while next_index < len(raw_pieces) and raw_pieces[next_index].isspace():
            next_index += 1
        if next_index >= len(raw_pieces) or not raw_pieces[next_index].isalnum():
            continue
        english_form = "".join(raw_pieces[index:next_index + 1])
        if (
            normalize_english(english_form) in words
            or normalize_english(english_form) in handled_forms
        ):
            continue
        root = raw_pieces[next_index]
        if normalize_english(root) in already_handled_words:
            continue
        if find_english_verb(root, verbs)[0] is not None:
            continue
        missing_root_suggestion(
            english_form, root, "future", {piece, root}
        )

    return suggestions, suppressed_unknowns, attempted_online_lookup


def next_nonspace_index(pieces, index):
    while index < len(pieces) and pieces[index].isspace():
        index += 1
    return index


def inject_implicit_copular_pronouns(pieces, words):
    """Supply a Faeric agreement pronoun for noun subjects before forms of be."""
    insertions = {}
    for auxiliary_index, piece in enumerate(pieces):
        auxiliary = piece.casefold() if piece.isalnum() else ""
        if auxiliary not in ENGLISH_BE_FORMS:
            continue

        subject_words = []
        cursor = auxiliary_index - 1
        while cursor >= 0 and len(subject_words) < 6:
            if pieces[cursor].isspace():
                cursor -= 1
                continue
            if not pieces[cursor].isalnum():
                break
            subject_words.append(pieces[cursor].casefold())
            cursor -= 1

        if not subject_words:
            continue
        if any(word in ENGLISH_BE_FORMS for word in subject_words):
            continue
        if any(
            word in PRONOUN_ALIASES
            or any(row["part_of_speech"] == "pronoun" for row in words.get(word, []))
            for word in subject_words
        ):
            continue

        demonstrative = next(
            (word for word in subject_words if word in {"this", "that", "these", "those"}),
            None,
        )
        if demonstrative in {"these", "those"}:
            inferred_pronoun = "they"
        elif demonstrative in {"this", "that"}:
            inferred_pronoun = "it"
        else:
            # Without an explicit demonstrative, the English be form provides
            # number for a noun subject: is/was are singular; are/were plural.
            inferred_pronoun = "they" if auxiliary in {"are", "were"} else "it"

        insertions[auxiliary_index] = inferred_pronoun

    if not insertions:
        return pieces
    expanded = []
    for index, piece in enumerate(pieces):
        if index in insertions:
            expanded.append(insertions[index])
        expanded.append(piece)
    return expanded


def translate_text(text, direction, entries, rules, conjugations):
    """Translate vocabulary and apply configured affix and conjugation rules."""
    forward = direction == "en_to_fae"
    source_key = "english_norm" if forward else "faeric_norm"
    target_key = "faeric" if forward else "english"
    words = {}
    for row in entries:
        normalized_source = (
            row[source_key] if forward else normalize_faeric(row["faeric"])
        )
        words.setdefault(normalized_source, []).append(row)
    if forward:
        for alias, (canonical, note_match) in PRONOUN_ALIASES.items():
            if alias in words:
                continue
            alias_rows = words.get(normalize_english(canonical), [])
            if note_match:
                alias_rows = [
                    row for row in alias_rows
                    if note_match in row["notes"].casefold()
                ]
            if alias_rows:
                words[alias] = alias_rows
    verb_entries = [row for row in entries if row["part_of_speech"] == "verb"]
    pronoun_entries = [row for row in entries if row["part_of_speech"] == "pronoun"]
    translated = []
    pronunciation_pieces = []
    unknown = []
    negative_conjugated_forms = {}

    if forward:
        # Apply the source document's pronoun + verb conjugation to simple
        # English subject/verb phrases. English past and "will" are recognized.
        raw_pieces = inject_implicit_copular_pronouns(
            TOKEN_RE.findall(text), words
        )
        index = 0
        generated_forms = set()
        generated_pronunciations = {}
        while index < len(raw_pieces):
            piece = raw_pieces[index]
            pronouns = words.get(normalize_english(piece), []) if piece.isalnum() else []
            pronoun = next((row for row in pronouns if row["part_of_speech"] == "pronoun"), None)
            if pronoun is not None:
                j = next_nonspace_index(raw_pieces, index + 1)
                tense = "present"
                verb = None
                detected_tense = None
                negative = False
                advance_index = j
                auxiliary = raw_pieces[j].casefold() if j < len(raw_pieces) else ""

                if auxiliary in {"do", "does", "did"}:
                    verb_index = next_nonspace_index(raw_pieces, j + 1)
                    if verb_index < len(raw_pieces) and raw_pieces[verb_index].casefold() == "not":
                        negative = True
                        verb_index = next_nonspace_index(raw_pieces, verb_index + 1)
                    if verb_index < len(raw_pieces) and raw_pieces[verb_index].isalnum():
                        verb = find_english_verb(raw_pieces[verb_index], verb_entries)[0]
                        if verb is not None:
                            tense = "past" if auxiliary == "did" else "present"
                            j = verb_index
                            advance_index = j
                elif auxiliary in {"am", "is", "are", "was", "were"}:
                    auxiliary_index = j
                    gerund_index = next_nonspace_index(raw_pieces, j + 1)
                    negative_index = None
                    if gerund_index < len(raw_pieces) and raw_pieces[gerund_index].casefold() == "not":
                        negative = True
                        negative_index = gerund_index
                        gerund_index = next_nonspace_index(raw_pieces, gerund_index + 1)
                    progressive_verb = (
                        find_english_gerund_verb(raw_pieces[gerund_index], verb_entries)
                        if gerund_index < len(raw_pieces)
                        and raw_pieces[gerund_index].isalnum()
                        else None
                    )
                    passive_verb = (
                        find_english_participle_verb(raw_pieces[gerund_index], verb_entries)
                        if gerund_index < len(raw_pieces)
                        and raw_pieces[gerund_index].isalnum()
                        else None
                    )
                    if progressive_verb is not None:
                        tense = "ongoing"
                        j = gerund_index
                        verb = progressive_verb
                        detected_tense = "ongoing"
                        advance_index = j
                    elif passive_verb is not None:
                        tense = "passive"
                        j = gerund_index
                        verb = passive_verb
                        detected_tense = "passive"
                        advance_index = j
                    else:
                        verb, detected_tense = find_english_verb(
                            raw_pieces[auxiliary_index], verb_entries
                        )
                        tense = detected_tense or "present"
                        advance_index = negative_index if negative_index is not None else auxiliary_index
                elif auxiliary in ENGLISH_HAVE_FORMS:
                    auxiliary_index = j
                    participle_index = next_nonspace_index(raw_pieces, j + 1)
                    negative_index = None
                    if participle_index < len(raw_pieces) and raw_pieces[participle_index].casefold() == "not":
                        negative = True
                        negative_index = participle_index
                        participle_index = next_nonspace_index(raw_pieces, participle_index + 1)
                    completed_verb = (
                        find_english_participle_verb(
                            raw_pieces[participle_index], verb_entries
                        )
                        if participle_index < len(raw_pieces)
                        and raw_pieces[participle_index].isalnum()
                        else None
                    )
                    if completed_verb is not None:
                        tense = "completed"
                        j = participle_index
                        verb = completed_verb
                        detected_tense = "completed"
                        advance_index = j
                    else:
                        verb, detected_tense = find_english_verb(
                            raw_pieces[auxiliary_index], verb_entries
                        )
                        tense = detected_tense or "present"
                        advance_index = negative_index if negative_index is not None else auxiliary_index
                elif auxiliary == "will":
                    tense = "future"
                    verb_index = next_nonspace_index(raw_pieces, j + 1)
                    if verb_index < len(raw_pieces) and raw_pieces[verb_index].casefold() == "not":
                        negative = True
                        verb_index = next_nonspace_index(raw_pieces, verb_index + 1)
                    j = verb_index
                    advance_index = j
                if j < len(raw_pieces) and raw_pieces[j].isalnum():
                    if verb is None:
                        verb, detected_tense = find_english_verb(
                            raw_pieces[j], verb_entries, allow_past=(tense == "present")
                        )
                    if verb is not None:
                        if tense == "present" and detected_tense is not None:
                            tense = detected_tense
                        conjugation = next(
                            (rule for rule in conjugations if rule["tense"] == tense), None
                        )
                        if conjugation is not None:
                            pronoun_entry = preferred_entry(pronouns, direction)
                            faeric_pronoun = pronoun_entry["faeric"]
                            if negative:
                                negation_rows = [
                                    row for row in words.get("not", [])
                                    if row["part_of_speech"] == "negation"
                                ]
                                if negation_rows:
                                    translated.append(negation_rows[0]["faeric"])
                                    translated.append(" ")
                            form = faeric_conjugation_form(
                                conjugation["prefix"],
                                faeric_pronoun,
                                verb["faeric"],
                                conjugation["suffix"],
                            )
                            translated.append(form)
                            form_key = normalize_faeric(form)
                            generated_forms.add(form_key)
                            generated_pronunciations[form_key] = pronunciation_for_faeric(
                                form
                            ).lower()
                            index = advance_index + 1
                            continue
            translated.append(piece)
            index += 1
        raw_pieces = translated
        translated = []
        # Preserve conjugated Faeric forms during the ordinary vocabulary pass.
        conjugated_forms = generated_forms
    else:
        raw_pieces = TOKEN_RE.findall(text)
        conjugated_forms = {}
        negative_conjugated_forms = {}
        # Recognize the source conjugation templates in reverse.
        for piece in raw_pieces:
            if not piece.isalnum():
                continue
            normalized = normalize_faeric(piece)
            for pronoun in pronoun_entries:
                for verb in verb_entries:
                    for rule in conjugations:
                        form = faeric_conjugation_form(
                            rule["prefix"],
                            pronoun["faeric"],
                            verb["faeric"],
                            rule["suffix"],
                        )
                        form = normalize_faeric(form)
                        if normalized == form:
                            english_subject = pronoun["english"]
                            if english_subject == "they (singular)":
                                english_subject = "they"
                            if rule["tense"] == "ongoing":
                                english_verb = english_progressive_form(
                                    verb["english"], english_subject
                                )
                            elif rule["tense"] == "completed":
                                english_verb = english_completed_form(
                                    verb["english"], english_subject
                                )
                            elif rule["tense"] == "passive":
                                english_verb = english_passive_form(
                                    verb["english"], english_subject
                                )
                            else:
                                english_verb = english_verb_form(
                                    verb["english"], rule["tense"], english_subject
                                )
                            if text.rstrip().endswith("?"):
                                conjugated_forms[normalized] = english_question_conjugation_form(
                                    verb["english"], rule["tense"], english_subject
                                )
                                negative_conjugated_forms[normalized] = (
                                    english_negative_question_conjugation_form(
                                        verb["english"], rule["tense"], english_subject
                                    )
                                )
                            else:
                                conjugated_forms[normalized] = english_subject + " " + english_verb
                                negative_conjugated_forms[normalized] = (
                                    english_negative_conjugation_form(
                                        verb["english"], rule["tense"], english_subject
                                    )
                                )
                            break
                    if normalized in conjugated_forms:
                        break
                if normalized in conjugated_forms:
                    break

    # Match saved multiword entries before tokenizing the remaining text.
    source_text = "".join(raw_pieces)
    phrase_keys = sorted((key for key in words if re.search(r"\s", key)), key=len, reverse=True)
    if phrase_keys:
        phrase_pattern = re.compile(
            r"(?<!\w)(" + "|".join(re.escape(key) for key in phrase_keys) + r")(?!\w)",
            re.IGNORECASE if forward else 0,
        )
        pieces = []
        for part in phrase_pattern.split(source_text):
            if (normalize_english(part) if forward else normalize_faeric(part)) in words:
                pieces.append(part)
            else:
                pieces.extend(TOKEN_RE.findall(part))
    else:
        pieces = TOKEN_RE.findall(source_text)

    consumed_pieces = set()
    for piece_index, piece in enumerate(pieces):
        if piece_index in consumed_pieces:
            continue
        if not piece or piece.isspace() or not any(char.isalnum() for char in piece):
            translated.append(piece)
            if forward:
                pronunciation_pieces.append(piece)
            continue

        if piece.isascii() and piece.isdigit():
            adjacent_decimal_or_group_separator = (
                piece_index >= 2
                and pieces[piece_index - 1] in {".", ","}
                and pieces[piece_index - 2].isascii()
                and pieces[piece_index - 2].isdigit()
            ) or (
                piece_index + 2 < len(pieces)
                and pieces[piece_index + 1] in {".", ","}
                and pieces[piece_index + 2].isascii()
                and pieces[piece_index + 2].isdigit()
            )
            if adjacent_decimal_or_group_separator:
                translated.append(piece)
                if forward:
                    pronunciation_pieces.append("")
                continue
            if forward:
                numeric_value = int(piece)
                faeric_number = faeric_numeral_for_integer(numeric_value)
                if faeric_number is not None:
                    translated.append(faeric_number)
                    # Number names have not been defined yet.
                    pronunciation_pieces.append("")
                    continue
            else:
                numeric_value = integer_from_faeric_numeral(piece)
                if numeric_value is not None:
                    translated.append(str(numeric_value))
                    continue
            translated.append(piece)
            unknown.append(piece)
            if forward:
                pronunciation_pieces.append("")
            continue

        normalized = normalize_english(piece) if forward else normalize_faeric(piece)
        if not forward and any(
            row["part_of_speech"] == "negation" for row in words.get(normalized, [])
        ):
            next_index = next_nonspace_index(pieces, piece_index + 1)
            if next_index < len(pieces):
                next_normalized = normalize_faeric(pieces[next_index])
                if next_normalized in negative_conjugated_forms:
                    translated.append(negative_conjugated_forms[next_normalized])
                    consumed_pieces.update(range(piece_index + 1, next_index + 1))
                    continue
        if forward and normalize_faeric(piece) in conjugated_forms:
            translated.append(piece)
            pronunciation_pieces.append(
                generated_pronunciations.get(normalize_faeric(piece), piece)
            )
            continue
        if not forward and normalized in conjugated_forms:
            translated.append(conjugated_forms[normalized])
            continue
        candidates = words.get(normalized, [])
        if forward and normalized == "her":
            if her_is_possessive_determiner(pieces, piece_index, words):
                possessive_rows = [
                    row for row in candidates
                    if row["part_of_speech"] == "possessive"
                ]
                if possessive_rows:
                    candidates = possessive_rows
            else:
                object_pronoun_rows = [
                    row for row in words.get("she", [])
                    if row["part_of_speech"] == "pronoun"
                ]
                if object_pronoun_rows:
                    candidates = object_pronoun_rows
        result = None
        result_pronunciation = None
        if candidates:
            if forward:
                chosen = preferred_entry(candidates, direction)
                result = chosen[target_key]
                result_pronunciation = pronunciation_for_word(chosen, result)
            else:
                # Keep real homonyms visible instead of silently choosing one.
                result = " / ".join(dict.fromkeys(row[target_key] for row in candidates))
        if result is None and forward:
            for lemma in english_noun_lemma_candidates(piece):
                noun_rows = [
                    row for row in words.get(lemma, [])
                    if row["part_of_speech"] == "noun"
                ]
                if noun_rows:
                    chosen = noun_rows[0]
                    result = faeric_plural_form(chosen[target_key])
                    result_pronunciation = pronunciation_for_faeric(result)
                    break
        if result is None and not forward and normalized.endswith(FAERIC_PLURAL_MARKER):
            noun_rows = [
                row for row in words.get(normalized[:-len(FAERIC_PLURAL_MARKER)], [])
                if row["part_of_speech"] == "noun"
            ]
            if noun_rows:
                result = " / ".join(
                    dict.fromkeys(english_plural_form(row["english"]) for row in noun_rows)
                )
        if result is None and forward:
            target_suffixes = {
                degree: target_suffix
                for degree, _source_suffix, target_suffix in ADJECTIVE_DEGREE_SUFFIXES
            }
            for lemma, degree in english_adjective_lemma_candidates(piece):
                adjective_rows = [
                    row for row in words.get(lemma, [])
                    if row["part_of_speech"] == "adjective"
                ]
                if adjective_rows:
                    chosen = preferred_entry(adjective_rows, direction)
                    target_suffix = target_suffixes[degree]
                    result = canonicalize_faeric_spelling(chosen[target_key] + target_suffix)
                    result_pronunciation = (
                        pronunciation_for_component(chosen)
                        + pronunciation_for_affix(target_suffix)
                    ).lower()
                    break
        elif result is None:
            for degree, _source_suffix, target_suffix in ADJECTIVE_DEGREE_SUFFIXES:
                if normalized.endswith(target_suffix) and len(normalized) > len(target_suffix):
                    stem = normalized[:-len(target_suffix)]
                    adjective_rows = [
                        row for row in words.get(stem, [])
                        if row["part_of_speech"] == "adjective"
                    ]
                    if adjective_rows:
                        chosen = preferred_entry(adjective_rows, direction)
                        result = english_adjective_form(chosen["english"], degree)
                        break
        if result is None:
            for rule in rules:
                in_suffix = rule["source_suffix"] if forward else rule["target_suffix"]
                out_suffix = rule["target_suffix"] if forward else rule["source_suffix"]
                in_suffix = normalize_english(in_suffix) if forward else normalize_faeric(in_suffix)
                if in_suffix and normalized.endswith(in_suffix) and len(normalized) > len(in_suffix):
                    stem = normalized[: -len(in_suffix)]
                    stem_rows = words.get(stem)
                    if stem_rows:
                        chosen = preferred_entry(stem_rows, direction)
                        stem_translation = chosen[target_key]
                        result = (
                            canonicalize_faeric_spelling(stem_translation + out_suffix)
                            if forward else stem_translation + out_suffix
                        )
                        if forward:
                            pronunciation_parts = [pronunciation_for_component(chosen)]
                            if out_suffix:
                                pronunciation_parts.append(pronunciation_for_affix(out_suffix))
                            result_pronunciation = " ".join(pronunciation_parts)
                        break
        if result is None:
            translated.append(piece)
            unknown.append(piece)
            if forward:
                pronunciation_pieces.append(piece)
        else:
            translated.append(result)
            if forward:
                pronunciation_pieces.append(result_pronunciation or result)

    pronunciation = "".join(pronunciation_pieces) if forward else ""
    pronunciation = normalize_pronunciation_text(pronunciation)
    return "".join(translated), list(dict.fromkeys(unknown)), pronunciation


def page_data():
    db = get_db()
    entry_count = db.execute(
        "SELECT value FROM app_metadata WHERE key = 'lexicon_entry_count'"
    ).fetchone()
    return {
        "entry_count": int(entry_count["value"]) if entry_count else 0,
        "rule_count": db.execute(
            "SELECT COUNT(*) FROM language_rules WHERE enabled = 1"
        ).fetchone()[0],
    }


def csv_attachment(filename, headers, rows):
    def generate():
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        yield "\ufeff"
        writer.writerow(headers)
        yield buffer.getvalue()
        for row in rows:
            buffer.seek(0)
            buffer.truncate(0)
            writer.writerow(row)
            yield buffer.getvalue()

    return Response(
        stream_with_context(generate()),
        content_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def prefix_upper_bound(prefix):
    """Return the exclusive Unicode sort bound for a BINARY prefix range."""
    characters = list(prefix)
    for index in range(len(characters) - 1, -1, -1):
        codepoint = ord(characters[index])
        if codepoint < 0x10FFFF:
            next_codepoint = codepoint + 1
            if 0xD800 <= next_codepoint <= 0xDFFF:
                next_codepoint = 0xE000
            return "".join(characters[:index]) + chr(next_codepoint)
    return None


def dictionary_filters(source):
    columns = source.getlist("filter_column")
    values = source.getlist("filter_value")
    filters = []
    for index in range(max(len(columns), len(values))):
        column = columns[index] if index < len(columns) else "all"
        value = values[index].strip()[:120] if index < len(values) else ""
        if column not in {"all", *DICTIONARY_FILTER_FIELDS}:
            column = "all"
        filters.append({"column": column, "value": value})

    # Accept links and submitted forms from the earlier fixed-column filter UI.
    if not filters:
        for field in DICTIONARY_FILTER_FIELDS:
            value = source.get(f"filter_{field}", "").strip()[:120]
            if value:
                filters.append({"column": field, "value": value})
    return filters


def dictionary_filter_query_params(filters):
    return {
        "filter_column": [item["column"] for item in filters],
        "filter_value": [item["value"] for item in filters],
    } if filters else {}


def indexed_prefix_conditions(field, prefix, case_insensitive=False, pronunciation=False):
    prefixes = [prefix]
    if pronunciation and not prefix.startswith("/"):
        prefixes.append("/" + prefix)

    clauses = []
    parameters = []
    collation = " COLLATE NOCASE" if case_insensitive else ""
    for field_prefix in dict.fromkeys(prefixes):
        upper_bound = prefix_upper_bound(field_prefix)
        lower_clause = f"{field}{collation} >= ?"
        if upper_bound is not None:
            clauses.append(f"({lower_clause} AND {field}{collation} < ?)")
            parameters.extend((field_prefix, upper_bound))
        else:
            clauses.append(lower_clause)
            parameters.append(field_prefix)
    return clauses, parameters


@app.route("/", methods=["GET", "POST"])
def translate():
    db = get_db()
    result = None
    pronunciation = None
    transliteration = None
    unknown_words = []
    suggestions = []
    uses_online_suggestions = False
    message = None
    original = ""
    direction = "en_to_fae"

    if request.method == "POST":
        action = request.form.get("action", "")
        original = (
            request.form.get("source_text", "").strip()
            if action == "accept_suggestion"
            else request.form.get("text", "").strip()
        )
        direction = (
            "en_to_fae" if action == "accept_suggestion"
            else request.form.get("direction", "en_to_fae")
        )
        if direction not in {"en_to_fae", "fae_to_en"}:
            direction = "en_to_fae"
        if not original and action == "switch_direction":
            direction = "fae_to_en" if direction == "en_to_fae" else "en_to_fae"
        elif not original:
            message = "Enter a word or short phrase to translate."
        elif len(original) > MAX_TEXT_LENGTH:
            message = f"Keep phrases to {MAX_TEXT_LENGTH} characters or fewer."
        else:
            if action == "accept_suggestion":
                english = request.form.get("suggestion_english", "").strip()
                faeric = canonicalize_faeric_spelling(
                    request.form.get("suggestion_faeric", "").strip()
                )
                source_language = request.form.get("suggestion_source_language", "").strip()
                suggestion_type = request.form.get("suggestion_type", "")
                root_english = request.form.get("suggestion_root_english", "").strip()
                root_faeric = canonicalize_faeric_spelling(
                    request.form.get("suggestion_root_faeric", "").strip()
                )
                tense = request.form.get("suggestion_tense", "")
                if suggestion_type == "verb_conjugation_from_root":
                    rule = db.execute(
                        "SELECT * FROM language_rules WHERE kind = 'conjugation' "
                        "AND enabled = 1 AND tense = ?", (tense,)
                    ).fetchone()
                    if not english or not root_english or not root_faeric or not rule:
                        message = "Enter a root Faeric verb and keep the conjugation rule valid."
                    elif max(len(english), len(faeric), len(root_english), len(root_faeric)) > 120:
                        message = "Keep each English and Faeric word to 120 characters or fewer."
                    else:
                        derived_faeric = faeric_conjugation_form(
                            rule["prefix"], root_faeric, rule["suffix"]
                        )
                        before = db.total_changes
                        for entry_english, entry_faeric, part_of_speech, notes in (
                            (root_english, root_faeric, "verb", "Accepted suggested root verb"),
                            (english, derived_faeric, "verb form", f"Generated {tense} form of {root_english}"),
                        ):
                            db.execute(
                                """INSERT OR IGNORE INTO lexicon_entries
                                   (english, faeric, english_norm, faeric_norm,
                                    part_of_speech, notes, pronunciation)
                                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                                (
                                    entry_english, entry_faeric,
                                    normalize_english(entry_english), normalize_faeric(entry_faeric),
                                    part_of_speech, notes,
                                    pronunciation_for_faeric(entry_faeric),
                                ),
                            )
                        added = db.total_changes - before
                        if added:
                            db.execute(
                                "UPDATE app_metadata SET value = "
                                "CAST(CAST(value AS INTEGER) + ? AS TEXT) "
                                "WHERE key = 'lexicon_entry_count'", (added,)
                            )
                            message = f"Added the root verb and {tense} form for ‘{english}’."
                        else:
                            message = f"Those forms for ‘{english}’ are already in the dictionary."
                elif not english or not faeric or max(len(english), len(faeric)) > 120:
                    message = "Enter a Faeric word of 120 characters or fewer."
                else:
                    before = db.total_changes
                    suggested_pos = (
                        "number"
                        if normalize_english(english) in {word for word, _digit in NUMBER_WORDS}
                        else ""
                    )
                    db.execute(
                        """INSERT OR IGNORE INTO lexicon_entries
                           (english, faeric, english_norm, faeric_norm,
                            part_of_speech, notes, pronunciation)
                           VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (
                            english, faeric, normalize_english(english),
                            normalize_faeric(faeric),
                            suggested_pos,
                            f"Accepted algorithmic suggestion based on {source_language}",
                            pronounce_suggested_faeric(faeric),
                        ),
                    )
                    if db.total_changes > before:
                        db.execute(
                            "UPDATE app_metadata SET value = "
                            "CAST(CAST(value AS INTEGER) + 1 AS TEXT) "
                            "WHERE key = 'lexicon_entry_count'"
                        )
                        message = f"Added “{english}” to the dictionary."
                    else:
                        message = f"That Faeric form for “{english}” is already in the dictionary."

            if action == "switch_direction":
                starting_direction = direction
                starting_input = (
                    normalize_english_question_order(
                        expand_english_negation_contractions(
                            rewrite_english_possessives(original)
                        )
                    )
                    if starting_direction == "en_to_fae"
                    else canonicalize_faeric_spelling(original)
                )
                starting_rules = db.execute(
                    "SELECT * FROM language_rules WHERE enabled = 1 AND kind = 'suffix' ORDER BY id"
                ).fetchall()
                starting_suffix_field = (
                    "source_suffix" if starting_direction == "en_to_fae" else "target_suffix"
                )
                starting_rules = sorted(
                    starting_rules,
                    key=lambda rule: len(rule[starting_suffix_field]),
                    reverse=True,
                )
                starting_conjugations = db.execute(
                    "SELECT * FROM language_rules WHERE enabled = 1 AND kind = 'conjugation'"
                ).fetchall()
                starting_entries = lookup_entries_for_translation(
                    db, starting_input, starting_direction,
                    starting_rules, starting_conjugations,
                )
                swapped_text, switch_unknown, _ = translate_text(
                    starting_input, starting_direction,
                    starting_entries, starting_rules, starting_conjugations,
                )
                if switch_unknown:
                    message = (
                        "Some words were not found, so I kept the current direction. "
                        "Resolve the missing words before switching."
                    )
                else:
                    original = swapped_text
                    direction = "fae_to_en" if starting_direction == "en_to_fae" else "en_to_fae"

            translation_input = (
                normalize_english_question_order(
                    expand_english_negation_contractions(
                        rewrite_english_possessives(original)
                    )
                )
                if direction == "en_to_fae"
                else canonicalize_faeric_spelling(original)
            )
            rules = db.execute(
                "SELECT * FROM language_rules WHERE enabled = 1 AND kind = 'suffix' ORDER BY id"
            ).fetchall()
            suffix_field = "source_suffix" if direction == "en_to_fae" else "target_suffix"
            rules = sorted(rules, key=lambda rule: len(rule[suffix_field]), reverse=True)
            conjugations = db.execute(
                "SELECT * FROM language_rules WHERE enabled = 1 AND kind = 'conjugation'"
            ).fetchall()
            entries = lookup_entries_for_translation(
                db, translation_input, direction, rules, conjugations
            )
            conjugation_suggestions = []
            conjugation_unknowns = set()
            root_conjugation_suggestions = []
            root_conjugation_unknowns = set()
            attempted_root_lookup = False
            if direction == "en_to_fae":
                conjugation_suggestions, conjugation_unknowns = suggest_unadded_verb_forms(
                    translation_input, entries, conjugations
                )
                (
                    root_conjugation_suggestions,
                    root_conjugation_unknowns,
                    attempted_root_lookup,
                ) = suggest_verb_forms_from_unknown_roots(
                    db, translation_input, entries, conjugations, conjugation_unknowns
                )
            result, unknown_words, pronunciation = translate_text(
                translation_input, direction, entries, rules, conjugations
            )
            if direction == "en_to_fae":
                transliteration = faeric_english_transliteration(result)
            if direction == "en_to_fae":
                suggestions.extend(conjugation_suggestions)
                suggestions.extend(root_conjugation_suggestions)
                uses_online_suggestions = attempted_root_lookup
                donor_unknowns = [
                    word for word in unknown_words
                    if normalize_english(word) not in conjugation_unknowns
                    and normalize_english(word) not in root_conjugation_unknowns
                    and not (word.isascii() and word.isdigit())
                ]
                if donor_unknowns:
                    uses_online_suggestions = True
                    suggestions.extend(suggest_faeric_words(db, donor_unknowns))
            source, target = ("en", "fae") if direction == "en_to_fae" else ("fae", "en")
            db.execute(
                "INSERT INTO translation_history "
                "(source_language, target_language, original_text, translated_text, "
                "pronunciation_text, unknown_words) VALUES (?, ?, ?, ?, ?, ?)",
                (source, target, original, result, pronunciation, ", ".join(unknown_words)),
            )
            db.commit()

    recent = db.execute(
        "SELECT * FROM translation_history ORDER BY id DESC LIMIT 4"
    ).fetchall()
    recent = [
        {
            **dict(row),
            "pronunciation_text": (
                pronunciation_for_faeric(row["translated_text"])
                if row["target_language"] == "fae" and not row["unknown_words"]
                else row["pronunciation_text"]
            ),
        }
        for row in recent
    ]
    return render_template(
        "translate.html",
        result=result,
        pronunciation=pronunciation,
        transliteration=transliteration,
        rune_pronunciations=RUNE_PRONUNCIATIONS,
        rune_names=RUNE_NAMES,
        unknown_words=unknown_words,
        suggestions=suggestions,
        uses_online_suggestions=uses_online_suggestions,
        message=message,
        original=original,
        direction=direction,
        recent=recent,
        **page_data(),
    )


@app.route("/dictionary", methods=["GET", "POST"])
def dictionary():
    db = get_db()
    message = None
    if request.method == "POST":
        english = request.form.get("english", "").strip()
        faeric = canonicalize_faeric_spelling(request.form.get("faeric", "").strip())
        part_of_speech = request.form.get("part_of_speech", "").strip()
        notes = request.form.get("notes", "").strip()
        if not english or not faeric:
            message = "Enter both the English and Faeric word."
        elif max(map(len, (english, faeric, part_of_speech, notes))) > 120:
            message = "Keep each field to 120 characters or fewer."
        else:
            pronunciation = pronunciation_for_faeric(faeric)
            try:
                db.execute(
                    "INSERT INTO lexicon_entries "
                    "(english, faeric, english_norm, faeric_norm, part_of_speech, notes, pronunciation) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (english, faeric, normalize_english(english), normalize_faeric(faeric), part_of_speech, notes, pronunciation),
                )
                db.execute(
                    "UPDATE app_metadata SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT) "
                    "WHERE key = 'lexicon_entry_count'"
                )
                db.commit()
                return redirect(url_for(
                    "dictionary", saved="1", q=request.form.get("q", "")[:120],
                    column=request.form.get("column", "all"),
                    page=request.form.get("page", 1),
                    **dictionary_filter_query_params(dictionary_filters(request.form)),
                ))
            except sqlite3.IntegrityError:
                db.rollback()
                message = "That exact English–Faeric pair is already in the lexicon."

    filter_source = request.form if request.method == "POST" else request.args
    search = filter_source.get("q", "").strip()[:120]
    search_column = filter_source.get("column", "all")
    filters = dictionary_filters(filter_source)
    if search_column not in {
        "all", "english", "faeric", "pronunciation", "transliteration",
        "part_of_speech", "notes",
    }:
        search_column = "all"
    page = filter_source.get("page", default=1, type=int) or 1
    page = max(1, page)
    where = ""
    parameters = []
    conditions = []

    def search_field_specs(column, value):
        fields_by_column = {
            "english": [("english_norm", normalize_english(value), False)],
            "faeric": [("faeric_norm", normalize_faeric(value), False)],
            "transliteration": [("faeric_norm", normalize_faeric(value), False)],
            "pronunciation": [("pronunciation", value.casefold(), True)],
            "part_of_speech": [("part_of_speech", value.casefold(), True)],
            "notes": [("notes", value.casefold(), True)],
            "all": [
                ("english_norm", normalize_english(value), False),
                ("faeric_norm", normalize_faeric(value), False),
                ("pronunciation", value.casefold(), True),
                ("part_of_speech", value.casefold(), True),
                ("notes", value.casefold(), True),
            ],
        }
        return fields_by_column[column]

    def append_filter(value, column):
        filter_clauses = []
        for field, prefix, case_insensitive in search_field_specs(column, value):
            clauses, values = indexed_prefix_conditions(
                field, prefix, case_insensitive,
                pronunciation=(field == "pronunciation"),
            )
            filter_clauses.extend(clauses)
            parameters.extend(values)
        conditions.append("(" + " OR ".join(filter_clauses) + ")")

    if search:
        append_filter(search, search_column)
    for filter_item in filters:
        value = filter_item["value"]
        if not value:
            continue
        append_filter(value, filter_item["column"])

    if conditions:
        where = "WHERE " + " AND ".join(conditions)

    total_entries = db.execute(
        f"SELECT COUNT(*) FROM lexicon_entries {where}", parameters
    ).fetchone()[0]
    page_count = max(1, (total_entries + LEXICON_PAGE_SIZE - 1) // LEXICON_PAGE_SIZE)
    page = min(page, page_count)
    entries = db.execute(
        f"SELECT * FROM lexicon_entries {where} "
        "ORDER BY english_norm, id LIMIT ? OFFSET ?",
        [*parameters, LEXICON_PAGE_SIZE, (page - 1) * LEXICON_PAGE_SIZE],
    ).fetchall()
    entries = [
        {**dict(entry), "pronunciation": pronunciation_for_faeric(entry["faeric"])}
        for entry in entries
    ]
    if request.args.get("saved"):
        message = "Word added to your lexicon."
    if request.args.get("deleted"):
        message = "Word removed from your lexicon."
    if request.args.get("updated"):
        message = "Dictionary entry updated."
    if request.args.get("import_error"):
        message = request.args.get("import_error", "CSV import failed.")[:200]
    if request.args.get("imported"):
        message = (
            f"Imported {request.args.get('imported')} entries and updated "
            f"{request.args.get('updated', '0')} starter entries; "
            f"skipped {request.args.get('skipped', '0')} duplicates and "
            f"{request.args.get('invalid', '0')} invalid rows."
        )
    return render_template(
        "dictionary.html", entries=entries, message=message, search=search,
        search_column=search_column, page=page, page_count=page_count,
        total_entries=total_entries, filters=filters,
        filter_columns=[item["column"] for item in filters],
        filter_values=[item["value"] for item in filters],
        **page_data()
    )


@app.get("/dictionary/export.csv")
def export_dictionary():
    source_by_english = {}
    source_by_faeric = {}
    source_signatures = set()
    for english, faeric, part_of_speech, _pronunciation, notes in SOURCE_LEXICON:
        faeric = canonicalize_faeric_spelling(faeric)
        source = {
            "english_norm": normalize_english(english),
            "english": english,
            "faeric": faeric,
            "faeric_norm": normalize_faeric(faeric),
            "part_of_speech": part_of_speech,
            "notes": notes,
        }
        source["signature"] = (
            source["english_norm"], source["faeric_norm"], part_of_speech, notes
        )
        source_by_english.setdefault(source["english_norm"], []).append(source)
        source_by_faeric.setdefault(source["faeric_norm"], []).append(source)
        source_signatures.add(source["signature"])

    def rows():
        db = connect_db()
        try:
            source_english = list(source_by_english)
            if source_english:
                placeholders = ",".join("?" for _ in source_english)
                current_source_rows = db.execute(
                    f"SELECT english_norm, faeric, part_of_speech, notes "
                    f"FROM lexicon_entries WHERE english_norm IN ({placeholders})",
                    source_english,
                ).fetchall()
            else:
                current_source_rows = []
            current_signatures = {
                (
                    row["english_norm"], normalize_faeric(row["faeric"]),
                    row["part_of_speech"], row["notes"],
                )
                for row in current_source_rows
            }

            for row in db.execute(
                "SELECT english, faeric, english_norm, part_of_speech, notes "
                "FROM lexicon_entries ORDER BY id"
            ):
                signature = (
                    row["english_norm"], normalize_faeric(row["faeric"]),
                    row["part_of_speech"], row["notes"],
                )
                if signature in source_signatures:
                    continue

                replacement = None
                normalized_faeric = normalize_faeric(row["faeric"])
                for source in source_by_faeric.get(normalized_faeric, []):
                    if source["signature"] not in current_signatures:
                        replacement = source
                        break
                if replacement is None:
                    for source in source_by_english.get(row["english_norm"], []):
                        if source["signature"] not in current_signatures:
                            replacement = source
                            break

                yield (
                    row["english"], row["faeric"], row["part_of_speech"], row["notes"],
                    "replace" if replacement else "add",
                    replacement["english"] if replacement else "",
                    replacement["faeric"] if replacement else "",
                )
        finally:
            db.close()

    return csv_attachment(
        "faeric-dictionary-changes.csv",
        ("english", "faeric", "part_of_speech", "notes", "action",
         "previous_english", "previous_faeric"),
        rows(),
    )


@app.route("/dictionary/<int:entry_id>/edit", methods=["GET", "POST"])
def edit_entry(entry_id):
    db = get_db()
    stored_entry = db.execute(
        "SELECT * FROM lexicon_entries WHERE id = ?", (entry_id,)
    ).fetchone()
    if stored_entry is None:
        abort(404)

    entry = dict(stored_entry)
    entry["pronunciation"] = pronunciation_for_faeric(entry["faeric"])
    message = None
    filter_source = request.form if request.method == "POST" else request.args
    page = filter_source.get("page", default=1, type=int) or 1
    page = max(1, page)
    search = filter_source.get("q", "").strip()[:120]
    search_column = filter_source.get("column", "all")
    filters = dictionary_filters(filter_source)
    if search_column not in {
        "all", "english", "faeric", "pronunciation", "transliteration",
        "part_of_speech", "notes",
    }:
        search_column = "all"
    if request.method == "POST":
        for field in ("english", "faeric", "part_of_speech", "notes"):
            entry[field] = request.form.get(field, "").strip()
        entry["faeric"] = canonicalize_faeric_spelling(entry["faeric"])
        entry["pronunciation"] = pronunciation_for_faeric(entry["faeric"])
        if not entry["english"] or not entry["faeric"]:
            message = "Enter both the English and Faeric word."
        elif max(len(entry[field]) for field in (
            "english", "faeric", "part_of_speech", "notes"
        )) > 120:
            message = "Keep each field to 120 characters or fewer."
        else:
            try:
                db.execute(
                    "UPDATE lexicon_entries SET english = ?, faeric = ?, english_norm = ?, "
                    "faeric_norm = ?, part_of_speech = ?, notes = ?, pronunciation = ? "
                    "WHERE id = ?",
                    (
                        entry["english"], entry["faeric"],
                        normalize_english(entry["english"]), normalize_faeric(entry["faeric"]),
                        entry["part_of_speech"], entry["notes"], entry["pronunciation"], entry_id,
                    ),
                )
                db.commit()
                return redirect(
                    url_for(
                        "dictionary", updated="1", page=page, q=search,
                        column=search_column,
                        **dictionary_filter_query_params(filters),
                    )
                )
            except sqlite3.IntegrityError:
                db.rollback()
                message = "That exact English–Faeric pair is already in the lexicon."

    return render_template(
        "edit_entry.html", entry=entry, message=message, page=page, search=search,
        search_column=search_column, filters=filters,
        filter_columns=[item["column"] for item in filters],
        filter_values=[item["value"] for item in filters],
        **page_data(),
    )


@app.post("/dictionary/import")
def import_dictionary():
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return redirect(url_for(
            "dictionary", import_error="Choose a CSV file.",
            q=request.form.get("q", "")[:120],
            column=request.form.get("column", "all"),
            page=request.form.get("page", 1),
            **dictionary_filter_query_params(dictionary_filters(request.form)),
        ))

    text_stream = io.TextIOWrapper(upload.stream, encoding="utf-8-sig", newline="")
    reader = csv.DictReader(text_stream)
    headers = {name.strip().casefold() for name in (reader.fieldnames or []) if name}
    if not {"english", "faeric"}.issubset(headers):
        return redirect(
            url_for(
                "dictionary", import_error="CSV needs English and Faeric columns.",
                q=request.form.get("q", "")[:120],
                column=request.form.get("column", "all"),
                page=request.form.get("page", 1),
                **dictionary_filter_query_params(dictionary_filters(request.form)),
            )
        )

    db = get_db()
    imported = skipped = invalid = updated = 0
    batch = []

    def flush_batch():
        nonlocal imported, skipped
        if not batch:
            return
        before = db.total_changes
        db.executemany(
            """INSERT OR IGNORE INTO lexicon_entries
               (english, faeric, english_norm, faeric_norm, part_of_speech, notes, pronunciation)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            batch,
        )
        inserted = db.total_changes - before
        imported += inserted
        skipped += len(batch) - inserted
        batch.clear()

    db.execute("BEGIN")
    try:
        for source_row in reader:
            if any(key is None or not isinstance(value, str) for key, value in source_row.items()):
                invalid += 1
                continue
            row = {
                (key or "").strip().casefold(): (value or "").strip()
                for key, value in source_row.items()
            }
            english = row.get("english", "")
            faeric = canonicalize_faeric_spelling(row.get("faeric", ""))
            pronunciation = pronunciation_for_faeric(faeric)
            part_of_speech = row.get("part_of_speech", "")
            notes = row.get("notes", "")
            action = row.get("action", "add").casefold() or "add"
            previous_english = row.get("previous_english", "").strip()
            previous_faeric = canonicalize_faeric_spelling(
                row.get("previous_faeric", "").strip()
            )
            values = (english, faeric, part_of_speech, notes, previous_english, previous_faeric)
            if not english or not faeric or max(map(len, values)) > 120:
                invalid += 1
                continue
            if action not in {"add", "replace"}:
                invalid += 1
                continue
            if action == "replace" and (not previous_english or not previous_faeric):
                invalid += 1
                continue

            if action == "replace":
                flush_batch()
                previous_norm = normalize_faeric(previous_faeric)
                prior_rows = db.execute(
                    "SELECT id, faeric FROM lexicon_entries "
                    "WHERE english_norm = ? AND faeric_norm COLLATE NOCASE = ? ORDER BY id",
                    (normalize_english(previous_english), previous_norm),
                ).fetchall()
                prior = next(
                    (candidate for candidate in prior_rows
                     if normalize_faeric(candidate["faeric"]) == previous_norm),
                    None,
                )
                if prior is not None:
                    try:
                        db.execute(
                            "UPDATE lexicon_entries SET english = ?, faeric = ?, "
                            "english_norm = ?, faeric_norm = ?, part_of_speech = ?, "
                            "notes = ?, pronunciation = ? WHERE id = ?",
                            (
                                english, faeric, normalize_english(english),
                                normalize_faeric(faeric), part_of_speech, notes,
                                pronunciation, prior["id"],
                            ),
                        )
                        updated += 1
                    except sqlite3.IntegrityError:
                        skipped += 1
                    continue

            batch.append(
                (
                    english, faeric, normalize_english(english), normalize_faeric(faeric),
                    part_of_speech, notes, pronunciation,
                )
            )
            if len(batch) >= 1000:
                flush_batch()

        flush_batch()
        db.execute(
            "UPDATE app_metadata SET value = "
            "CAST(CAST(value AS INTEGER) + ? AS TEXT) WHERE key = 'lexicon_entry_count'",
            (imported,),
        )
        db.commit()
    except (csv.Error, UnicodeDecodeError):
        db.rollback()
        return redirect(
            url_for(
                "dictionary",
                import_error="Could not read the CSV. Save it as UTF-8 and try again.",
                q=request.form.get("q", "")[:120],
                column=request.form.get("column", "all"),
                page=request.form.get("page", 1),
                **dictionary_filter_query_params(dictionary_filters(request.form)),
            )
        )
    finally:
        text_stream.detach()

    return redirect(
        url_for(
            "dictionary", imported=imported, updated=updated, skipped=skipped, invalid=invalid,
            q=request.form.get("q", "")[:120],
            column=request.form.get("column", "all"),
            page=request.form.get("page", 1),
            **dictionary_filter_query_params(dictionary_filters(request.form)),
        )
    )


@app.post("/dictionary/<int:entry_id>/delete")
def delete_entry(entry_id):
    db = get_db()
    deleted = db.execute("DELETE FROM lexicon_entries WHERE id = ?", (entry_id,)).rowcount
    if deleted:
        db.execute(
            "UPDATE app_metadata SET value = "
            "CAST(MAX(0, CAST(value AS INTEGER) - ?) AS TEXT) "
            "WHERE key = 'lexicon_entry_count'",
            (deleted,),
        )
    db.commit()
    return redirect(
        url_for(
            "dictionary", deleted="1", page=request.form.get("page", 1),
            q=request.form.get("q", "")[:120],
            column=request.form.get("column", "all"),
            **dictionary_filter_query_params(dictionary_filters(request.form)),
        )
    )


@app.route("/rules", methods=["GET", "POST"])
def rules():
    db = get_db()
    message = None
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        source_suffix = request.form.get("source_suffix", "").strip()
        target_suffix = canonicalize_faeric_spelling(
            request.form.get("target_suffix", "").strip()
        )
        description = request.form.get("description", "").strip()
        if not name or not source_suffix or not target_suffix:
            message = "Enter a name and both suffixes."
        elif max(map(len, (name, source_suffix, target_suffix, description))) > 80:
            message = "Keep each rule field to 80 characters or fewer."
        else:
            db.execute(
                "INSERT INTO language_rules (name, source_suffix, target_suffix, description) "
                "VALUES (?, ?, ?, ?)",
                (name, source_suffix, target_suffix, description),
            )
            db.commit()
            return redirect(url_for("rules", saved="1"))

    all_rules = db.execute(
        "SELECT * FROM language_rules WHERE kind = 'suffix' ORDER BY id DESC"
    ).fetchall()
    conjugations = db.execute(
        "SELECT * FROM language_rules WHERE kind = 'conjugation' ORDER BY "
        "CASE tense WHEN 'present' THEN 1 WHEN 'past' THEN 2 ELSE 3 END"
    ).fetchall()
    if request.args.get("saved"):
        message = "Language rule added."
    if request.args.get("deleted"):
        message = "Rule deleted."
    return render_template(
        "rules.html", rules=all_rules, conjugations=conjugations,
        message=message, **page_data()
    )


@app.post("/rules/<int:rule_id>/delete")
def delete_rule(rule_id):
    db = get_db()
    db.execute("DELETE FROM language_rules WHERE id = ?", (rule_id,))
    db.commit()
    return redirect(url_for("rules", deleted="1"))


@app.get("/history/export.csv")
def export_history():
    def rows():
        db = connect_db()
        try:
            for row in db.execute(
                "SELECT source_language, target_language, original_text, translated_text, "
                "pronunciation_text, unknown_words, created_at "
                "FROM translation_history ORDER BY id"
            ):
                yield tuple(row)
        finally:
            db.close()

    return csv_attachment(
        "faeric-translation-history.csv",
        ("source_language", "target_language", "original_text", "translated_text",
         "pronunciation", "unknown_words", "created_at"),
        rows(),
    )


@app.post("/history/import")
def import_history():
    upload = request.files.get("file")
    if upload is None or not upload.filename:
        return redirect(url_for("history", import_error="Choose a CSV file."))

    text_stream = io.TextIOWrapper(upload.stream, encoding="utf-8-sig", newline="")
    reader = csv.DictReader(text_stream)
    required_columns = {
        "source_language", "target_language", "original_text", "translated_text",
        "pronunciation", "unknown_words", "created_at",
    }
    headers = {name.strip().casefold() for name in (reader.fieldnames or []) if name}
    if not required_columns.issubset(headers):
        text_stream.detach()
        return redirect(url_for(
            "history",
            import_error="History CSV needs source_language, target_language, original_text, "
                         "translated_text, pronunciation, unknown_words, and created_at columns.",
        ))

    db = get_db()
    valid_languages = {
        row["code"] for row in db.execute("SELECT code FROM languages")
    }
    imported = skipped = invalid = 0
    db.execute("BEGIN")
    try:
        for source_row in reader:
            if any(key is None or not isinstance(value, str) for key, value in source_row.items()):
                invalid += 1
                continue
            row = {
                (key or "").strip().casefold(): value
                for key, value in source_row.items()
            }
            source_language = row.get("source_language", "").strip()
            target_language = row.get("target_language", "").strip()
            original_text = row.get("original_text", "")
            translated_text = row.get("translated_text", "")
            pronunciation = row.get("pronunciation", "")
            unknown_words = row.get("unknown_words", "")
            created_at = row.get("created_at", "").strip()

            if (
                source_language not in valid_languages
                or target_language not in valid_languages
                or not original_text.strip()
                or not created_at
                or max(
                    len(original_text), len(translated_text), len(pronunciation),
                    len(unknown_words), len(created_at),
                ) > 10000
            ):
                invalid += 1
                continue

            values = (
                source_language, target_language, original_text, translated_text,
                pronunciation, unknown_words, created_at,
            )
            exists = db.execute(
                "SELECT 1 FROM translation_history WHERE source_language = ? "
                "AND target_language = ? AND original_text = ? AND translated_text = ? "
                "AND pronunciation_text = ? AND unknown_words = ? AND created_at = ? LIMIT 1",
                values,
            ).fetchone()
            if exists:
                skipped += 1
                continue

            db.execute(
                "INSERT INTO translation_history "
                "(source_language, target_language, original_text, translated_text, "
                "pronunciation_text, unknown_words, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                values,
            )
            imported += 1

        db.commit()
    except (csv.Error, UnicodeDecodeError, sqlite3.Error):
        db.rollback()
        return redirect(url_for(
            "history", import_error="Could not import that CSV. Save it as UTF-8 and try again."
        ))
    finally:
        text_stream.detach()

    return redirect(url_for(
        "history", imported=imported, skipped=skipped, invalid=invalid
    ))


@app.route("/history")
def history():
    db = get_db()
    rows = db.execute(
        """SELECT h.*, source.name AS source_name, target.name AS target_name
           FROM translation_history AS h
           JOIN languages AS source ON source.code = h.source_language
           JOIN languages AS target ON target.code = h.target_language
           ORDER BY h.id DESC LIMIT 100"""
    ).fetchall()
    rows = [
        {
            **dict(row),
            "pronunciation_text": (
                pronunciation_for_faeric(row["translated_text"])
                if row["target_language"] == "fae" and not row["unknown_words"]
                else row["pronunciation_text"]
            ),
        }
        for row in rows
    ]
    message = None
    if request.args.get("import_error"):
        message = request.args.get("import_error", "History CSV import failed.")[:300]
    elif request.args.get("imported") is not None:
        message = (
            f"Imported {request.args.get('imported')} history rows; "
            f"skipped {request.args.get('skipped', '0')} duplicates and "
            f"{request.args.get('invalid', '0')} invalid rows."
        )
    return render_template("history.html", rows=rows, message=message, **page_data())


@app.get("/runes")
def runes():
    return render_template("runes.html", runes=RUNE_REFERENCE, **page_data())


@app.get("/source-textures/rocks.jpg")
def stone_texture():
    return send_from_directory(
        str(ROOT / "sources"), "rocks.jpg", mimetype="image/jpeg", conditional=True
    )


@app.get("/rune-art")
def rune_art():
    text = request.args.get("text", "")[:MAX_TEXT_LENGTH]
    return render_template("artwork.html", text=text, **page_data())


@app.get("/numbers")
def numbers():
    db = get_db()
    word_set = {word for word, _digit in NUMBER_WORDS}
    entry_rows = db.execute(
        "SELECT english, english_norm, faeric, pronunciation FROM lexicon_entries "
        "WHERE part_of_speech = 'number' AND english_norm IN ("
        + ",".join("?" for _ in word_set) + ") "
        "ORDER BY id",
        tuple(word_set),
    ).fetchall()
    entries_by_word = {}
    for row in entry_rows:
        entries_by_word.setdefault(row["english_norm"], row)
    number_reference = [
        {
            "digit": digit,
            "english": word,
            "entry": entries_by_word.get(normalize_english(word)),
        }
        for word, digit in NUMBER_WORDS
    ]
    tens_mappings = [
        {"digit": digit, "faeric": f"0{digit}", "value": digit * 10}
        for digit in range(1, 10)
    ]
    return render_template(
        "numbers.html", number_reference=number_reference,
        tens_mappings=tens_mappings,
        **page_data()
    )


initialize_db()


if __name__ == "__main__":
    app.run(debug=False)
