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
        return self.make_uuid(self.lang, self.term)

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
        rt = self.related_term
        if rt is None:
            return True
        if rt in ("", "-"):
            return False
        # Drop placeholder terms that are only punctuation/whitespace (e.g. ","
        # from empty template params).
        return any(c.isalnum() for c in rt)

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
# 2023 release (derived from the 2023 vs 2026 code->name diff). Merge/split cases
# (information lost) are intentionally excluded.
RENAME_MAP = {
    "'Are'are": "Are'are",
    "Abipón": "Abipon",
    "Aborlan Tagbanwa": "Tagbanwa",
    "Abu'": "Abu' Arapesh",
    "Adivasi Odia": "Adivasi Oriya",
    "Aja (East Africa)": "Aja",
    "Aja (West Africa)": "Adja",
    "Alorese": "Alor",
    "Anāl": "Anal",
    "Apro": "Aproumu Aizi",
    "Apurucayali Ashéninka": "Ajyíninka Apurucayali",
    "Arára (Mato Grosso)": "Mato Grosso Arára",
    "Arára (Pará)": "Pará Arára",
    "Asaba": "Suarmin",
    "Atauran": "Adabe",
    "Australian Kriol": "Kriol",
    "Axi": "Axi Yi",
    "Baduy": "Badui",
    "Bai (South Sudan)": "Bai",
    "Bainouk Gubeeher": "Baïnounk Gubëeher",
    "Baniwa of Guainia": "Warekena",
    "Beli (New Guinea)": "Akuwagel",
    "Beli (South Sudan)": "Beli",
    "Bulungan": "Bolongan",
    "Burmbar": "Banam Bay",
    "Buyuan Jino": "Buyuan Jinuo",
    "Carpathian Rusyn": "Rusyn",
    "Cebaara": "Cebaara Senoufo",
    "Central Bikol": "Bikol Central",
    "Central Mahuatlán Zapotec": "Central Mahuatlán Zapoteco",
    "Central Min": "Min Zhong",
    "Chali Tati": "Chali",
    "Chontal Maya": "Tabasco Chontal",
    "Classical Chinese": "Literary Chinese",
    "Cèmuhî": "Cemuhî",
    "Cốông": "Côông",
    "Daakaka": "Dakaka",
    "Demotic Egyptian": "Demotic",
    "Digor Ossetian": "Digor",
    "Early Middle Mongol": "Early Middle Mongolian",
    "East Circassian": "Kabardian",
    "East Miraya Bikol": "Miraya Bikol",
    "Eastern Bolivian Guarani": "Eastern Bolivian Guaraní",
    "Eastern Min": "Min Dong",
    "Emamzada Esmaili": "Emamzada Esma’ili",
    "Galindian": "Galindan",
    "Gaya": "Kaya",
    "Geordie": "Geordie English",
    "Gimi (Papuan)": "Gimi (Goroka)",
    "Gorwaa": "Gorowa",
    "Grebo proper": "Grebo",
    "Guarani": "Guaraní",
    "Gurung": "Western Gurung",
    "Hadoti": "Hadothi",
    "Harappan": "Indus Valley Language",
    "Hassaniya Arabic": "Hassaniya",
    "Havigannada": "Havyaka Kannada",
    "Hember Avu": "Musar",
    "Hrê": "Hre",
    "Iron Ossetian": "Iron",
    "Israeli Hebrew": "Modern Israeli Hebrew",
    "Itsekiri": "Isekiri",
    "Itza'": "Itzá",
    "Kabiye": "Kabiyé",
    "Kalinago": "Island Carib",
    "Kallawaya": "Callawalla",
    "Kaqchikel-K'iche' Mixed Language": "Cakchiquel-Quiché Mixed Language",
    "Kare (Central Africa)": "Kare (Africa)",
    "Kari'na": "Galibi Carib",
    "Karian": "Bilakura",
    "Kombio": "Kómnzo",
    "Konso": "Khonso",
    "Koromu": "Kesawai",
    "Ktunaxa": "Kutenai",
    "Kursav": "Faita",
    "Kurtöp": "Kurtop",
    "Kurux": "Kurukh",
    "Larestani": "Lari",
    "Late Middle Mongol": "Late Middle Mongolian",
    "Leti": "Leti (Indonesia)",
    "Liberian Kreyol": "Liberian English",
    "Lokono": "Arawak",
    "Loma": "Looma",
    "Lope": "Awu",
    "Louisiana Creole": "Louisiana Creole French",
    "Lower Mandobo": "Mandobo Bawah",
    "Lucumí": "Lucumi",
    "Lutuv": "Lautu Chin",
    "Löyöp": "Lehalurup",
    "Magi": "Magɨ",
    "Maipure": "Maypure",
    "Mamara": "Mamara Senoufo",
    "Manat": "Paynamar",
    "Mangue": "Monimbo",
    "Manus Koro": "Koro (New Guinea)",
    "Mari": "Eastern Mari",
    "Mari (Austronesian)": "Austronesian Mari",
    "Mari (Sepik)": "Sepik Mari",
    "Marrgu": "Margu",
    "Mav̋ea": "Mafea",
    "Mbya Guarani": "Mbyá Guaraní",
    "Mekéns": "Sakirabiá",
    "Mende (New Guinea)": "Seim",
    "Mende (Sierra Leone)": "Mende",
    "Mengisa": "Leti (Cameroon)",
    "Micha": "Miqie",
    "Middle Mongol": "Middle Mongolian",
    "Middle Odia": "Middle Oriya",
    "Miriwoong": "Miriwung",
    "Mobu": "Mobumrin Aizi",
    "Mokati": "Wanambre",
    "Mwakai": "Mongol",
    "Mwerlap": "Merlav",
    "Māori": "Maori",
    "Mạ": "Maa",
    "Nanerige": "Nanerigé Sénoufo",
    "Naruo": "Naluo Yi",
    "Naʼvi": "Na'vi",
    "Nenets": "Tundra Nenets",
    "Ngen of Djonkro": "Ngen",
    "Ngwi": "Ngul",
    "Nocte": "Nocte Naga",
    "North Tukang Besi": "Tukang Besi North",
    "Northeast Malakula": "Uripiv-Wala-Rano-Atchin",
    "Northern Amami Ōshima": "Northern Amami-Oshima",
    "Northern Catanduanes Bikol": "Northern Catanduanes Bicolano",
    "Northern Kankanaey": "Northern Kankanay",
    "Northern Min": "Min Bei",
    "Northern Tidung": "Northern Tidong",
    "Northwest Alaskan Inupiatun": "Northwest Alaska Inupiatun",
    "Numèè": "Numee",
    "Nuosu": "Sichuan Yi",
    "Nyarafolo": "Nyarafolo Senoufo",
    "Nyelâyu": "Nyâlayu",
    "Nùng": "Nung",
    "Odia": "Oriya",
    "Okinoerabu": "Oki-No-Erabu",
    "Old Galician-Portuguese": "Old Portuguese",
    "Old Odia": "Old Oriya",
    "Olukumi": "Ulukwumi",
    "Paamese": "Paama",
    "Pajonal Ashéninka": "Ashéninka Pajonal",
    "Palaka": "Palaka Senoufo",
    "Palula": "Phalura",
    "Panyi Bai": "Northern Bai",
    "Paraguayan Guarani": "Paraguayan Guaraní",
    "Pasé": "Passé",
    "Pataxó Hã-Hã-Hãe": "Pataxó Hã-Ha-Hãe",
    "Paunaka": "Paunaca",
    "Perené Ashéninka": "Ashéninka Perené",
    "Pondi": "Langam",
    "Proto-Hmongic": "Proto-Hmong",
    "Proto-Koreanic": "Proto-Korean",
    "Proto-Mienic": "Proto-Mien",
    "Proto-Triqui": "Proto-Trique",
    "Proto-Yoruba": "Proto-Yoruboid",
    "Puroik": "Sulung",
    "Puxian Min": "Puxian",
    "Pwaamèi": "Pwaamei",
    "Pwapwâ": "Pwapwa",
    "Pyu (Myanmar)": "Tircul",
    "Pyu (New Guinea)": "Pyu",
    "Rinconada Bikol": "Iriga Bicolano",
    "Romano-Greek": "Romani Greek",
    "Romansh": "Romansch",
    "San Andres Creole English": "Islander Creole English",
    "Semigallian": "Zemgalian",
    "Senara": "Senara Sénoufo",
    "Senhaja de Srair": "Senhaja De Srair",
    "Sicite": "Sìcìté Sénoufo",
    "Silesian East Central German": "Silesian German",
    "Sirva": "Sileibi",
    "Sisaala": "Sissala",
    "Sougb": "Manikion",
    "South Tukang Besi": "Tukang Besi South",
    "Southern Amami Ōshima": "Southern Amami-Oshima",
    "Southern Catanduanes Bikol": "Southern Catanduanes Bicolano",
    "Southern Lushootseed": "Southern Puget Sound Salish",
    "Southern Scots": "South Scots",
    "Southern Tidung": "Southern Tidong",
    "Sungwadaga": "Central Maewo",
    "Sungwadia": "Marino",
    "Swiss French": "Switzerland French",
    "Switzerland German": "Swiss High German",
    "Syenara": "Syenara Senoufo",
    "Sîshëë": "Zire",
    "Taba": "East Makian",
    "Tagwana": "Tagwana Senoufo",
    "Taman (Myanmar)": "Taman (Burma)",
    "Tanah Merah": "Tanahmerah",
    "Tanchangya": "Tangchangya",
    "Tiagba": "Tiagbamrin Aizi",
    "Tinrin": "Tiri",
    "Tirax": "Mae",
    "Tokunoshima": "Toku-No-Shima",
    "Toloza": "Tanglang",
    "Tsucuba": "Shuba",
    "Tsuut'ina": "Sarcee",
    "Tây Bồi": "Tay Boi",
    "Ulwa (New Guinea)": "Yaul",
    "Ulwa (Nicaragua)": "Ulwa",
    "Upper Mandobo": "Mandobo Atas",
    "Upper Saxon German": "Upper Saxon",
    "Venetan": "Venetian",
    "Vinitiri": "Minigir",
    "Waxiang": "Waxianghua",
    "Wayumara": "Wayumará",
    "West Circassian": "Adyghe",
    "West Miraya Bikol": "West Albay Bikol",
    "Western Bolivian Guarani": "Western Bolivian Guaraní",
    "Western Parbate Kham": "Kham",
    "Western Punjabi": "Western Panjabi",
    "Wiradjuri": "Wiradhuri",
    "Wobé": "Wè Northern",
    "Wumeng": "Wumeng Nasu",
    "Wusa": "Wusa Nasu",
    "Xârâgurè": "Xaragure",
    "Yaghnobi": "Yagnobi",
    "Yanomam": "Yanomámi",
    "Yao (Africa)": "Yao",
    "Yau (Finisterre)": "Finisterre Yau",
    "Yau (Torricelli)": "Torricelli Yau",
    "Ye'kwana": "Maquiritari",
    "Yemaek": "Maek",
    "Yenish": "Yeniche",
    "Yeri": "Yapunda",
    "Youle Jino": "Youle Jinuo",
    "Yuanga": "Yuaga",
    "Äiwoo": "Aiwoo",
    "Äynu": "Aynu",
    "Ỹaroamë": "Yaroamë",
}


def normalize_lang(title: str) -> str:
    t = title.strip()
    if t in RENAME_MAP:
        return RENAME_MAP[t]
    if t in _lang_names():
        return t
    folded = _folded_lang_map()
    f = _fold(t)
    if f in folded:
        return folded[f]
    return t
