import csv
import unicodedata
import uuid, base64
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional, Tuple, Dict

LANG_CODE_PATH = Path.cwd().joinpath("wiktionary_codes.csv")


@dataclass(frozen=True)
class Etymology:
    lang: str
    term: str
    reltype: str
    related_lang: Optional[str]
    related_term: Optional[str]
    position: int = 0
    group_tag: str = None
    parent_tag: str = None
    parent_position: int = None
    ipa: Optional[str] = None

    @classmethod
    def with_parent(cls, child: "Etymology", parent: "Etymology", position: int = 0):
        return cls(lang=child.lang, term=child.term, reltype=child.reltype, related_lang=child.related_lang,
                   related_term=child.related_term, position=child.position, group_tag=child.group_tag,
                   parent_tag=parent.group_tag, parent_position=position, ipa=child.ipa)

    @staticmethod
    def make_uuid(*terms):
        uuid_id = uuid.uuid5(uuid.NAMESPACE_OID, "^".join((str(t) for t in terms)))
        return base64.urlsafe_b64encode(uuid_id.bytes).decode("ascii").rstrip("=")

    @property
    def term_id(self) -> str:
        return self.make_uuid(self.lang, _fold_term(self.term))

    @property
    def related_term_id(self) -> Optional[str]:
        if not (self.related_lang_full and self.related_term):
            return
        return self.make_uuid(self.related_lang_full, _fold_term(self.related_term))

    @staticmethod
    def generate_root_tag() -> str:
        uuid_id = uuid.uuid4()
        return base64.urlsafe_b64encode(uuid_id.bytes).decode("ascii").rstrip("=")

    @property
    def related_lang_full(self):
        return lang_dict().get(self.related_lang, self.related_lang)

    def is_valid(self) -> bool:
        # May include more conditions in the future
        return self.related_term not in ("", "-")

    @staticmethod
    def header() -> Tuple[str, ...]:
        h = ("term_id", "lang", "term", "reltype", "related_term_id", "related_lang",
             "related_term", "position", "group_tag", "parent_tag", "parent_position", "ipa")
        return h

    def to_row(self) -> Tuple[str, str, str, str, Optional[str], Optional[str], Optional[str], int, Optional[str],
                              Optional[str], Optional[int], Optional[str]]:
        row = (self.term_id, self.lang, self.term, self.reltype, self.related_term_id, self.related_lang_full,
               self.related_term, self.position, self.group_tag, self.parent_tag, self.parent_position, self.ipa)
        return row


@lru_cache(maxsize=1)
def lang_dict() -> Dict[str, str]:
    with open(LANG_CODE_PATH, 'r') as f_in:
        reader = csv.reader(f_in)
        next(reader)
        return {row[0]: row[1] for row in reader}


def _fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def _fold_term(s: str) -> str:
    # Strip combining marks (e.g. stress accents like U+0301 in "орда́") so that
    # accented and unaccented spellings hash to the same term_id and chains stay
    # unbroken. Precomposed letters (é, ä, ...) are left intact.
    return "".join(c for c in s if not unicodedata.combining(c))


@lru_cache(maxsize=1)
def _lang_names() -> frozenset:
    return frozenset(lang_dict().values())


@lru_cache(maxsize=1)
def _folded_lang_map() -> Dict[str, str]:
    return {_fold(name): name for name in lang_dict().values()}


# 2026 section-title -> 2023 name, for languages renamed on Wiktionary since the
# 2023 release. Merge/split cases (information lost) are intentionally excluded.
RENAME_MAP = {
    "Central Bikol": "Bikol Central",
    "Venetan": "Venetian",
    "Romansh": "Romansch",
    "Louisiana Creole": "Louisiana Creole French",
    "Old Galician-Portuguese": "Old Portuguese",
    "Odia": "Oriya",
    "Carpathian Rusyn": "Rusyn",
    "West Circassian": "Adyghe",
    "East Circassian": "Kabardian",
    "Palula": "Phalura",
    "Ye'kwana": "Maquiritari",
    "Yaghnobi": "Yagnobi",
}


def normalize_lang(title: str) -> str:
    t = title.strip()
    if t in _lang_names():
        return t
    if t in RENAME_MAP:
        return RENAME_MAP[t]
    folded = _folded_lang_map()
    f = _fold(t)
    if f in folded:
        return folded[f]
    return t
