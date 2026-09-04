import logging
import re
from dataclasses import replace
from functools import partial
from multiprocessing import Manager
from enum import Enum
from typing import Callable, List

from mwparserfromhell.nodes.template import Template

from elements import Etymology, lang_dict


unparsed_templates = dict()
_local_unparsed = {}


def _record_unparsed(template_name: str) -> None:
    _local_unparsed[template_name] = _local_unparsed.get(template_name, 0) + 1


def flush_unparsed() -> None:
    for name, count in _local_unparsed.items():
        unparsed_templates[name] = unparsed_templates.get(name, 0) + count
    _local_unparsed.clear()


def _positional(template: Template) -> List:
    positional = []
    for param in template.params:
        name = str(param.name).strip()
        if name.isdigit():
            positional.append((int(name), str(param.value).strip()))
    positional.sort(key=lambda x: x[0])
    return [v for _, v in positional]


def _src_term(p: List, idx: int, term: str):
    if len(p) > idx and str(p[idx]).strip():
        return str(p[idx])
    return term


class RelType(Enum):
    Inherited = "inherited_from"
    Derived = "derived_from"
    Borrowed = "borrowed_from"
    LearnedBorrowing = "learned_borrowing_from"
    SemiLearnedBorrowing = "semi_learned_borrowing_from"
    OrthographicBorrowing = "orthographic_borrowing_from"
    UnadaptedBorrowing = "unadapted_borrowing_from"
    Root = "has_root"
    Affix = "has_affix"
    Prefix = "has_prefix"
    PrefixRoot = "has_prefix_with_root"
    Suffix = "has_suffix"
    SuffixRoot = "has_prefix_with_root"
    Confix = "has_confix"
    Compound = "compound_of"
    Blend = "blend_of"
    Abbreviation = "abbreviation_of"
    Initialism = "initialism_of"
    Clipping = "clipping_of"
    BackForm = "back-formation_from"
    Doublet = "doublet_with"
    Onomatopoeia = "is_onomatopoeic"
    Calque = "calque_of"
    SemanticLoan = "semantic_loan_of"
    NamedAfter = "named_after"
    PhonoSemanticMatching = "phono-semantic_matching_of"
    Mention = "etymologically_related_to"
    Cognate = "cognate_of"
    GroupAffix = "group_affix_root"
    GroupMention = "group_related_root"
    GroupDerived = "group_derived_root"


def parse_template(template_name: str, term: str, lang: str, template: Template) -> List[Etymology]:
    parser_func = get_template_parser(template_name.strip())
    if not parser_func:
        _record_unparsed(template_name)
        logging.debug(f"Unrecognized template name `{template_name}` (term: {term}, lang: {lang})")
        return []
    try:
        result = parser_func(term, lang, template)
    except Exception:
        logging.warning(f"Error while parsing:\nTerm: {term}\nLanguage: {lang}\n"
                      f"Wikicode: {template}\n", exc_info=True)
        return []
    etys = [result] if isinstance(result, Etymology) else result
    return _expand_multi_lang(etys)


def _split_top_level_commas(s: str) -> List[str]:
    parts = []
    depth = 0
    start = 0
    for i, c in enumerate(s):
        if c == "<":
            depth += 1
        elif c == ">":
            depth = max(0, depth - 1)
        elif c == "," and depth == 0:
            parts.append(s[start:i].strip())
            start = i + 1
    parts.append(s[start:].strip())
    return [p for p in parts if p]


_ALT_FORM_RELTYPES = {
    RelType.Inherited.value,
    RelType.Derived.value,
    RelType.Borrowed.value,
    RelType.LearnedBorrowing.value,
    RelType.SemiLearnedBorrowing.value,
    RelType.OrthographicBorrowing.value,
    RelType.UnadaptedBorrowing.value,
    RelType.Calque.value,
    RelType.SemanticLoan.value,
    RelType.PhonoSemanticMatching.value,
    RelType.BackForm.value,
    RelType.Clipping.value,
    RelType.Abbreviation.value,
    RelType.Initialism.value,
}


def _expand_multi_lang(etys: List[Etymology]) -> List[Etymology]:
    """
    Normalize parsed rows:
      * split related_lang on comma-separated language codes ({{cog|fo,is|...}});
      * split related_term on top-level commas for derivation reltypes, so
        alternative forms ({{bor|en|nl|orang-oetan,orang-oetang}}) become
        separate rows that link to their own entries.
    """
    out = []
    for e in etys:
        rl = e.related_lang
        if rl and isinstance(rl, str) and "," in rl:
            codes = [c for c in (x.strip() for x in rl.split(",")) if c]
        else:
            codes = [rl]
        rt = e.related_term
        terms = _split_top_level_commas(rt) if (
            isinstance(rt, str) and "," in rt and e.reltype in _ALT_FORM_RELTYPES
        ) else [rt]
        for code in codes:
            for term in terms:
                out.append(replace(e, related_lang=code, related_term=term))
    return out


def get_template_parser(template_name: str) -> Callable[[str, str, Template], Etymology]:
    default_func = lambda x, y, z: []
    parse_dict = {
        "inherited": inherited,
        "inh": inherited,
        "derived": derived,
        "der": derived,
        "borrowed": borrowed,
        "bor": borrowed,
        "learned borrowing": learned_borrowing,
        "learned_borrowing": learned_borrowing,
        "lbor": learned_borrowing,
        "orthographic borrowing": orthographic_borrowing,
        "obor": orthographic_borrowing,
        "slbor": semi_learned_borrowing,
        "unadapted borrowing": unadapted_borrowing,
        "ubor": unadapted_borrowing,
        "PIE root": pie_root,
        "root": root,
        "affix": affix,
        "af": affix,
        "prefix": prefix,
        "pre": prefix,
        "confix": confix,
        "suffix": suffix,
        "suf": suffix,
        "compound": compound,
        "com": compound,
        "blend": blend,
        "clipping": clipping,
        "clipping of": clipping,
        "back_form": back_form,
        "back-form": back_form,
        "back-formation": back_form,
        "doublet": doublet,
        "onomatopoeic": onomatopoeic,
        "onom": onomatopoeic,
        "calque": calque,
        "cal": calque,
        "semantic loan": semantic_loan,
        "named-after": named_after,
        "phono-semantifc matching": phono_semantic_matching,
        "psm": phono_semantic_matching,
        "mention": mention,
        "m": mention,
        "cognate": cognate,
        "cog": cognate,
        "noncognate": non_cognate,
        "noncog": non_cognate,
        "ncog": non_cognate,
        "langname-mention": mention,
        "m+": mention,
        "link": mention,
        "l": mention,
        "derived-parsed": derived_parsed,
        "affix-parsed": affix_parsed,
        "from-parsed": from_parsed,
        "related-parsed": related_parsed,
        "abbreviation of": abbreviation,
        "initialism of": initialism,
        # Templates not related to etymology
        # Wikipedia link
        "w": default_func,
        "wikipedia": default_func,
        # Derived category, shortens chains that exist elsewhere
        "dercat": default_func,
        # Unrelated metadata
        "rel-top": default_func,
        "rel-bottom": default_func,
        "small": default_func,
        "section link": default_func,
        "CE": default_func,
        "C.E.": default_func,
        "B.C.E.": default_func,
        "gloss": default_func,
        "glossary": default_func,
        # Unknown/low-information
        "unk": default_func,
        "unknown": default_func,
        "etystub": default_func,
        "nonlemma": default_func,
        "rfe": default_func,
        "IPAchar": default_func,
        "ja-l": default_func,
        "ja-r": default_func,
        "ja-kanjitab": default_func,
        # Qualifiers/extras to ignore for now
        "sense": default_func,
        "senseid": default_func,
        "senseid-close": default_func,
        "defdate": default_func,
        "qualifier": default_func,
        "nb...": default_func,
        "rfv-etym": default_func,
        "inflection of": default_func,
        # Modern etymology template aliases (2024+)
        "uder": derived,
        "undefined derivation": derived,
        "clq": calque,
        "sl": semantic_loan,
        "clip": clipping,
        "abbrev": abbreviation,
        "dbt": doublet,
        "deverbal": derived_simple,
        "rdp": derived_simple,
        "reduplication": derived_simple,
        "surf": derived_components,
        "surface analysis": derived_components,
        "univerbation": derived_components,
        "m-g": mention,
        "mention-gloss": mention,
        "internationalism": default_func,
        "intnat": default_func,
        "coin": default_func,
        "coinage": default_func,
        "undefined": default_func,
        # Language-fixed compound/etymology templates
        "ja-com": partial(_fixed_lang, code="ja", reltype=RelType.Compound.value),
        "ja-compound": partial(_fixed_lang, code="ja", reltype=RelType.Compound.value),
        "ko-etym-sino": partial(_fixed_lang, code="zh", reltype=RelType.Derived.value),
        "ko-etym-Sino": partial(_fixed_lang, code="zh", reltype=RelType.Derived.value),
        "ko-etym-native": partial(_fixed_lang, code="ko", reltype=RelType.Derived.value),
        "vi-etym-sino": partial(_fixed_lang, code="zh", reltype=RelType.Derived.value),
        # Additional modern aliases
        "from": derived,
        "bf": back_form,
        "partial calque": calque,
        "pcal": calque,
        "ellipsis": derived_simple,
        "ellip": derived_simple,
        "translit": derived,
        "transliteration": derived,
        "univ": derived_components,
        "pseudo-loan": derived_simple,
        "infix": derived_simple,
        "redup": derived_simple,
        "con": compound,
        "lw": mention,
        "displaced": mention,
        "sound-symbolic": onomatopoeic,
        "initialism": initialism,
        # Language-fixed affix/root templates
        "it-verb-obj": partial(_fixed_lang, code="it", reltype=RelType.Compound.value),
        "ar-root": partial(_fixed_lang, code="ar", reltype=RelType.Root.value),
        "aii-root": partial(_fixed_lang, code="aii", reltype=RelType.Root.value),
        "syc-root": partial(_fixed_lang, code="syc", reltype=RelType.Root.value),
        "sa-root": partial(_fixed_lang, code="sa", reltype=RelType.Root.value),
        "ar-rootbox": partial(_fixed_lang, code="ar", reltype=RelType.Root.value),
        "he-rootbox": partial(_fixed_lang, code="he", reltype=RelType.Root.value),
        "ar-verbal noun": partial(_fixed_lang, code="ar", reltype=RelType.Derived.value),
        "ar-active participle": partial(_fixed_lang, code="ar", reltype=RelType.Derived.value),
        "ar-passive participle": partial(_fixed_lang, code="ar", reltype=RelType.Derived.value),
        "es-verb-obj": partial(_fixed_lang, code="es", reltype=RelType.Compound.value),
        "km-affix": partial(_fixed_lang, code="km", reltype=RelType.Affix.value),
        "sa-af": partial(_fixed_lang, code="sa", reltype=RelType.Affix.value),
        "sa-com": partial(_fixed_lang, code="sa", reltype=RelType.Compound.value),
        "it-deverbal": partial(_fixed_lang, code="it", reltype=RelType.Derived.value),
        "rendaku2": partial(_fixed_lang, code="ja", reltype=RelType.Derived.value),
        "zh-etym-short": partial(_fixed_lang, code="zh", reltype=RelType.Derived.value),
        "contraction": derived_simple,
        "piecewise doublet": doublet,
        "io-bor": borrowed_simple,
        "inc-ext": derived,
        "PIE word": partial(_fixed_lang, code="ine-pro", reltype=RelType.Root.value),
    }
    parse_dict["etymon"] = etymon
    parse_dict["ety"] = etymon
    return parse_dict.get(template_name) or parse_dict.get(template_name.rstrip("+"))


def derived(term: str, lang: str, template: Template):
    """
    This template is a "catch-all" that is used when neither {{inherited}} nor {{borrowed}} is applicable.

    Params: (lang, source lang, source word)
    """
    p = _positional(template)
    if len(p) < 2:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Derived.value,
        related_lang=str(p[1]),
        related_term=_src_term(p, 2, term)
    )


def borrowed(term: str, lang: str, template: Template):
    """
    This template is for loanwords that were borrowed during the time the borrowing language was spoken.

    Params: (lang, source lang, source word)
    """
    p = _positional(template)
    if len(p) < 2:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Borrowed.value,
        related_lang=str(p[1]),
        related_term=_src_term(p, 2, term)
    )


def learned_borrowing(term: str, lang: str, template: Template):
    """
    This template is intended specifically for learned borrowings, those that were intentionally taken into a language
    from another not through normal means of language contact.

    Params: (lang, source lang, source word)
    """
    p = _positional(template)
    if len(p) < 2:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.LearnedBorrowing.value,
        related_lang=str(p[1]),
        related_term=_src_term(p, 2, term)
    )


def semi_learned_borrowing(term: str, lang: str, template: Template):
    """
    This template is intended specifically for semi-learned borrowings,
    which are borrowings that have been partly reshaped by later sound change or analogy with inherited terms

    Params: (lang, source lang, source word)
    """
    p = _positional(template)
    if len(p) < 2:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.SemiLearnedBorrowing.value,
        related_lang=str(p[1]),
        related_term=_src_term(p, 2, term)
    )


def unadapted_borrowing(term: str, lang: str, template: Template):
    """
    This template is intended for loanwords that have not been conformed to the morpho-syntactic,
    phonological and/or phonotactical rules of the target language.

    Params: (lang, source lang, source word)
    """
    p = _positional(template)
    if len(p) < 2:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.UnadaptedBorrowing.value,
        related_lang=str(p[1]),
        related_term=_src_term(p, 2, term)
    )


def orthographic_borrowing(term: str, lang: str, template: Template):
    """
    This template is intended specifically for loans from language A into language B, which are loaned only in its
    script form and not pronunciation and often become new words which are phonetically quite dissimilar.

    Params: (lang, source lang, source word)
    """
    p = _positional(template)
    if len(p) < 2:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.OrthographicBorrowing.value,
        related_lang=str(p[1]),
        related_term=_src_term(p, 2, term)
    )


def inherited(term: str, lang: str, template: Template):
    """
    This template is intended for terms that have an unbroken chain of inheritance from the source term in question.

    Params: (lang, source lang, source word)
    """
    p = _positional(template)
    if len(p) < 2:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Inherited.value,
        related_lang=str(p[1]),
        related_term=_src_term(p, 2, term)
    )


def root(term: str, lang: str, template: Template):
    """
    Root language derivation, a generalization of the deprecated pie root

    Params: (lang, PIE root 1, PIE root n...)
    """
    p = _positional(template)
    etys = []
    for i, root in enumerate(p[2:]):
        etys.append(
            Etymology(
                term=term,
                lang=lang,
                reltype=RelType.Root.value,
                related_lang=str(p[1]),
                related_term=str(root),
                position=i
            ))
    return etys


def pie_root(term: str, lang: str, template: Template):
    """
    This template adds entries to a subcategory of Category:Terms derived from Proto-Indo-European roots.

    Params: (lang, PIE root 1, PIE root n...)
    """
    p = _positional(template)
    etys = []
    for i, root in enumerate(p[1:]):
        etys.append(
            Etymology(
                term=term,
                lang=lang,
                reltype=RelType.Root.value,
                related_lang="ine-pro",
                related_term=str(root),
                position=i
            ))
    return etys


def affix(term: str, lang: str, template: Template):
    """
    This template shows the parts (morphemes) that make up a word.

    Params: (lang, word part 1, word part n....)
    """
    p = _positional(template)
    etys = []
    for i, root in enumerate(p[1:]):
        etys.append(
            Etymology(
                term=term,
                lang=lang,
                reltype=RelType.Affix.value,
                related_lang=str(p[0]),
                related_term=str(root),
                position=i
            ))
    return etys


def prefix(term: str, lang: str, template: Template):
    """
    This template shows the parts (morphemes) that make up a word.

    Params: (lang, prefix, root)
    """
    p = _positional(template)
    pre = Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Prefix.value,
        related_lang=str(p[0]),
        related_term=str(p[1])
    )
    if len(p) > 2 and str(p[2]):
        root = Etymology(
            term=term,
            lang=lang,
            reltype=RelType.PrefixRoot.value,
            related_lang=str(p[0]),
            related_term=str(p[2])
        )
        return [pre, root]
    else:
        return pre


def confix(term: str, lang: str, template: Template):
    """
    For use in the Etymology sections of words which consist of only a prefix and a suffix, or which were formed by
    simultaneous application of a prefix and a suffix to some other element(s).

    Params: (lang, prefix, confix root 1, confix root n..., suffix)
    """
    p = _positional(template)
    etys = []
    etys.append(
        Etymology(
            term=term,
            lang=lang,
            reltype=RelType.Confix.value,
            related_lang=str(p[0]),
            related_term=str(p[1]),
            position=0
        ))

    for i, root in enumerate(p[2:-1]):
        etys.append(
            Etymology(
                term=term,
                lang=lang,
                reltype=RelType.Confix.value,
                related_lang=str(p[0]),
                related_term=str(root),
                position=i+1
            ))

    etys.append(
        Etymology(
            term=term,
            lang=lang,
            reltype=RelType.Confix.value,
            related_lang=str(p[0]),
            related_term=str(p[-1]),
            position=len(p)-2
        ))
    return etys


def suffix(term: str, lang: str, template: Template):
    """
    This template shows the parts (morphemes) that make up a word.

    Params: (lang, root, suffix)
    """
    p = _positional(template)
    if len(p) < 3:
        return []
    suf = Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Suffix.value,
        related_lang=str(p[0]),
        related_term=str(p[2])
    )
    root = Etymology(
        term=term,
        lang=lang,
        reltype=RelType.SuffixRoot.value,
        related_lang=str(p[0]),
        related_term=str(p[1])
    )
    return [root, suf]


def compound(term: str, lang: str, template: Template):
    """
    This template is used in the etymology section to display etymologies for compound words: words that are made up of
    multiple parts.

    Params: (source lang, word part 1, word part n...)
    """
    p = _positional(template)
    etys = []
    for i, root in enumerate(p[1:]):
        etys.append(
            Etymology(
                term=term,
                lang=lang,
                reltype=RelType.Compound.value,
                related_lang=str(p[0]),
                related_term=str(root),
                position=i
            ))
    return etys


def blend(term: str, lang: str, template: Template):
    """
    A word or name that combines two words, typically starting with the start of one word and ending with the end of
    another, such as smog (from smoke and fog) or Wiktionary (from wiki and dictionary). Many blends are portmanteaus.

    Params: (lang, word part 1, word part n...)
    """
    p = _positional(template)
    etys = []
    for i, root in enumerate(p[1:]):
        etys.append(
            Etymology(
                term=term,
                lang=lang,
                reltype=RelType.Blend.value,
                related_lang=str(p[0]),
                related_term=str(root),
                position=i
            ))
    return etys


def clipping(term: str, lang: str, template: Template):
    """
    A shortening of a word, without changing meaning or part of speech.

    Params: (lang, source word)
    """
    p = _positional(template)
    if len(p) < 1:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Clipping.value,
        related_lang=str(p[0]),
        related_term=_src_term(p, 1, term)
    )


def abbreviation(term: str, lang: str, template: Template):
    """
    Abbreviations of another word. Differs from clipping in that
    abbreviations are based on written shortenings instead of spoken ones.

    Params: (lang, source word)
    """
    p = _positional(template)
    if len(p) < 1:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Abbreviation.value,
        related_lang=str(p[0]),
        related_term=_src_term(p, 1, term)
    )


def initialism(term: str, lang: str, template: Template):
    """
    Initialisms of another word/phrase

    Params: (lang, source word)
    """
    p = _positional(template)
    if len(p) < 1:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Initialism.value,
        related_lang=str(p[0]),
        related_term=_src_term(p, 1, term)
    )


def back_form(term: str, lang: str, template: Template):
    """
    A term formed by removing an apparent or real prefix or suffix from an older term; for example, the noun pea arose
    because the final /z/ sound in pease sounded like a plural suffix. Similarly, the verb edit is a back-formation from
    the earlier noun editor. Not to be confused with clipping, which just shortens a word without changing meaning or
    part of speech.

    Params: (lang, source word)
    """
    p = _positional(template)
    if len(p) < 1:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.BackForm.value,
        related_lang=str(p[0]),
        related_term=_src_term(p, 1, term)
    )


def doublet(term: str, lang: str, template: Template):
    """
    In etymology, two or more words in the same language are called doublets or etymological twins or twinlings
    (or possibly triplets, and so forth) when they have different phonological forms but the same etymological root.

    Params: (lang, word part 1, word part n...)
    """
    p = _positional(template)
    etys = []
    for i, doub in enumerate(p[1:]):
        etys.append(
            Etymology(
                term=term,
                lang=lang,
                reltype=RelType.Doublet.value,
                related_lang=str(p[0]),
                related_term=str(doub),
                position=i
            ))
    return etys


def onomatopoeic(term: str, lang: str, template: Template):
    """
    This templates indicates that a word is an onomatopoeia.

    Params: (lang)
    """
    p = _positional(template)
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Onomatopoeia.value,
        related_lang=str(p[0]),
        related_term=term
    )


def calque(term: str, lang: str, template: Template):
    """
    In linguistics, a calque or loan translation is a word or phrase borrowed from another language by literal,
    word-for-word or root-for-root translation.

    Params: (lang, source lang, source word)
    """
    p = _positional(template)
    if len(p) < 2:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Calque.value,
        related_lang=str(p[1]),
        related_term=_src_term(p, 2, term)
    )


def semantic_loan(term: str, lang: str, template: Template):
    """
    Semantic borrowing is a special case of calque or loan-translation, in which the word in the borrowing
    language already existed and simply had a new meaning added to it.

    Params: (lang, source lang, source word)
    """
    p = _positional(template)
    if len(p) < 2:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.SemanticLoan.value,
        related_lang=str(p[1]),
        related_term=_src_term(p, 2, term)
    )


def named_after(term: str, lang: str, template: Template):
    """
    Use this template in an etymology section of eponyms.

    Params: (lang, person's name)
    """
    p = _positional(template)
    if len(p) < 1:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.NamedAfter.value,
        related_lang=str(p[0]),
        related_term=_src_term(p, 1, term)
    )


def phono_semantic_matching(term: str, lang: str, template: Template):
    """
    Phono-semantic matching (PSM) is the incorporation of a word into one language from another, often creating
    a neologism, where the word's non-native quality is hidden by replacing it with phonetically and semantically
    similar words or roots from the adopting language. Thus, the approximate sound and meaning of the original
    expression in the source language are preserved, though the new expression (the PSM) in the target language may
    sound native.

    Params: (lang, source lang, source word)
    """
    p = _positional(template)
    if len(p) < 2:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.PhonoSemanticMatching.value,
        related_lang=str(p[1]),
        related_term=_src_term(p, 2, term)
    )


def mention(term: str, lang: str, template: Template):
    """
    Use this template when a particular term is mentioned within running English text.

    Params: (source lang, source word)
    """
    p = _positional(template)
    if len(p) < 1:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Mention.value,
        related_lang=str(p[0]),
        related_term=_src_term(p, 1, term)
    )


def cognate(term: str, lang: str, template: Template):
    """
    This template is used to indicate cognacy with terms in other languages that are not ancestors of the given term
    (hence none of {{inherited}}, {{borrowed}}, and {{derived}} are applicable).
    There is no consensus whether its use for etymologically related but borrowed terms is appropriate.

    Params: (source lang, source word)
    """
    p = _positional(template)
    if len(p) < 1:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Cognate.value,
        related_lang=str(p[0]),
        related_term=_src_term(p, 1, term)
    )


def non_cognate(term: str, lang: str, template: Template):
    """
    This template is used to format terms in other languages that are mentioned in etymology sections
    but are not cognate with the page's term.

    Params: (source lang, source word)
    """
    p = _positional(template)
    if len(p) < 1:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Mention.value,
        related_lang=str(p[0]),
        related_term=_src_term(p, 1, term)
    )


ETYMON_KEYWORD_RELTYPE = {
    "inh": RelType.Inherited.value,
    "inherited": RelType.Inherited.value,
    "der": RelType.Derived.value,
    "derived": RelType.Derived.value,
    "from": RelType.Derived.value,
    "uder": RelType.Derived.value,
    "bor": RelType.Borrowed.value,
    "borrowed": RelType.Borrowed.value,
    "lbor": RelType.LearnedBorrowing.value,
    "obor": RelType.OrthographicBorrowing.value,
    "slbor": RelType.SemiLearnedBorrowing.value,
    "slb": RelType.SemiLearnedBorrowing.value,
    "ubor": RelType.UnadaptedBorrowing.value,
    "calque": RelType.Calque.value,
    "cal": RelType.Calque.value,
    "clq": RelType.Calque.value,
    "partial calque": RelType.Calque.value,
    "pcal": RelType.Calque.value,
    "semantic loan": RelType.SemanticLoan.value,
    "sl": RelType.SemanticLoan.value,
    "psm": RelType.PhonoSemanticMatching.value,
    "phono-semantic matching": RelType.PhonoSemanticMatching.value,
    "influence": RelType.Derived.value,
    "af": RelType.Affix.value,
    "affix": RelType.Affix.value,
    "afeq": RelType.Affix.value,
    "blend": RelType.Blend.value,
    "univerbation": RelType.Derived.value,
    "univ": RelType.Derived.value,
    "vrd-af": RelType.Derived.value,
    "sa-af": RelType.Derived.value,
    "clipping": RelType.Clipping.value,
    "clip": RelType.Clipping.value,
    "ellipsis": RelType.Derived.value,
    "ellip": RelType.Derived.value,
    "back-formation": RelType.BackForm.value,
    "bf": RelType.BackForm.value,
    "nominalization": RelType.Derived.value,
    "nom": RelType.Derived.value,
    "transliteration": RelType.Derived.value,
    "translit": RelType.Derived.value,
    "vrd": RelType.Derived.value,
    "apheretic": RelType.Derived.value,
    "apheresis": RelType.Derived.value,
    "aphetic": RelType.Derived.value,
    "denominal": RelType.Derived.value,
    "denom": RelType.Derived.value,
    "deverbal": RelType.Derived.value,
    "reduplication": RelType.Derived.value,
    "redup": RelType.Derived.value,
    "abbreviation": RelType.Abbreviation.value,
    "abbr": RelType.Abbreviation.value,
    "abbrev": RelType.Abbreviation.value,
    "syllabic abbreviation": RelType.Abbreviation.value,
    "sylabbr": RelType.Abbreviation.value,
    "sylabbrev": RelType.Abbreviation.value,
    "acronym": RelType.Derived.value,
    "acro": RelType.Derived.value,
    "initialism": RelType.Initialism.value,
    "init": RelType.Initialism.value,
    "metathesis": RelType.Derived.value,
    "meta": RelType.Derived.value,
    "root": RelType.Root.value,
}

_LANG_PREFIX_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9._-]*):(.*)$")


def _keyword_base(param: str) -> str:
    s = param.strip()
    if s.startswith(":"):
        s = s[1:]
    if "<" in s:
        s = s.split("<", 1)[0]
    return s.strip()


def _parse_etymon_param(param: str, entry_lang_code: str):
    base = param.split("<", 1)[0].strip() if "<" in param else param.strip()
    if base in ("", "+", "-"):
        return None
    m = _LANG_PREFIX_RE.match(base)
    if m and m.group(1) in lang_dict():
        related_lang = m.group(1)
        related_term = m.group(2).strip()
    else:
        related_lang = entry_lang_code
        related_term = base
    if not related_term or related_term in ("+", "-"):
        return None
    return related_lang, related_term


def etymon(term: str, lang: str, template: Template):
    """
    Parses the {{etymon}} template (also invoked as {{ety}}), the modern unified
    etymology template. Positional params are the entry language code followed by
    alternating keyword (":inh", ":der", ":bor", ":af", ...) and etymon specs of
    the form `[langcode:]term<modifiers>`.

    Emits one Etymology row per etymon. Immediate etymons are sufficient since full
    chains are reconstructed across pages.
    """
    p = _positional(template)
    if not p:
        return []
    entry_lang_code = str(p[0]).strip()
    etys = []
    current_reltype = RelType.Derived.value
    position = 0
    for param in p[1:]:
        text = str(param).strip()
        if text.startswith(":"):
            base = _keyword_base(text)
            current_reltype = ETYMON_KEYWORD_RELTYPE.get(base, RelType.Derived.value)
            position = 0
            continue
        parsed = _parse_etymon_param(text, entry_lang_code)
        if not parsed:
            continue
        related_lang, related_term = parsed
        etys.append(Etymology(
            term=term,
            lang=lang,
            reltype=current_reltype,
            related_lang=related_lang,
            related_term=related_term,
            position=position,
        ))
        position += 1
    return etys


def derived_simple(term: str, lang: str, template: Template):
    """
    Modern single-language derivation templates such as {{deverbal}}, {{rdp}}.

    Params: (lang, source word)
    """
    p = _positional(template)
    if len(p) < 1:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Derived.value,
        related_lang=str(p[0]),
        related_term=_src_term(p, 1, term)
    )


def borrowed_simple(term: str, lang: str, template: Template):
    """
    Language-fixed borrowing templates such as {{io-bor}} whose params are
    (source lang, source word) with the entry language fixed by the template.

    Params: (source lang, source word)
    """
    p = _positional(template)
    if len(p) < 1:
        return []
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Borrowed.value,
        related_lang=str(p[0]),
        related_term=_src_term(p, 1, term)
    )


_SURF_KEYWORD_RELTYPE = {
    "suf": RelType.Suffix.value,
    "suffix": RelType.Suffix.value,
    "pre": RelType.Prefix.value,
    "prefix": RelType.Prefix.value,
    "af": RelType.Affix.value,
    "affix": RelType.Affix.value,
    "com": RelType.Compound.value,
    "compound": RelType.Compound.value,
    "blend": RelType.Blend.value,
    "clip": RelType.Clipping.value,
    "clipping": RelType.Clipping.value,
    "bf": RelType.BackForm.value,
    "back-formation": RelType.BackForm.value,
    "univ": RelType.Derived.value,
    "univerbation": RelType.Derived.value,
    "inh": RelType.Inherited.value,
    "inherited": RelType.Inherited.value,
}


def _strip_surf_keyword(s: str) -> str:
    s = str(s).strip()
    if s.startswith("+"):
        s = s[1:]
    if "<" in s:
        s = s.split("<", 1)[0]
    return s.strip().lower()


def derived_components(term: str, lang: str, template: Template):
    """
    Modern multi-component derivation templates such as {{surf}} and {{univerbation}}.

    Params: ([+type], lang, component 1, component n...) where an optional leading
    "+type" keyword (e.g. +suf, +pre, +af, +com, +univ) selects the relation kind.
    """
    p = _positional(template)
    if not p:
        return []
    idx = 0
    reltype = RelType.Derived.value
    if str(p[0]).strip().startswith("+"):
        kw = _strip_surf_keyword(p[0])
        reltype = _SURF_KEYWORD_RELTYPE.get(kw, RelType.Derived.value)
        idx = 1
    if idx >= len(p):
        return []
    related_lang = str(p[idx])
    comps = [str(c) for c in p[idx + 1:]]
    if not comps:
        return []
    if reltype == RelType.Suffix.value and len(comps) >= 2:
        root = Etymology(term=term, lang=lang, reltype=RelType.SuffixRoot.value,
                         related_lang=related_lang, related_term=comps[0])
        suf = Etymology(term=term, lang=lang, reltype=RelType.Suffix.value,
                        related_lang=related_lang, related_term=comps[-1])
        return [root, suf]
    if reltype == RelType.Prefix.value and len(comps) >= 2:
        pre = Etymology(term=term, lang=lang, reltype=RelType.Prefix.value,
                        related_lang=related_lang, related_term=comps[0])
        root = Etymology(term=term, lang=lang, reltype=RelType.PrefixRoot.value,
                         related_lang=related_lang, related_term=comps[-1])
        return [pre, root]
    etys = []
    for i, c in enumerate(comps):
        etys.append(
            Etymology(
                term=term,
                lang=lang,
                reltype=reltype,
                related_lang=related_lang,
                related_term=c,
                position=i
            ))
    return etys


def _fixed_lang(term: str, lang: str, template: Template, code: str, reltype: str):
    """
    Language-fixed etymology templates (e.g. {{ja-compound}}, {{vi-etym-sino}}) whose
    positional params are components/terms of a fixed source language.
    """
    p = _positional(template)
    etys = []
    for i, c in enumerate(p):
        c = str(c).strip()
        if c:
            etys.append(Etymology(
                term=term,
                lang=lang,
                reltype=reltype,
                related_lang=code,
                related_term=c,
                position=i
            ))
    return etys


def derived_parsed(term: str, lang: str, template: Template):
    """
    Same as derived, but a custom solution that automatically parses etyl templates in which the word is located
    outside of the template.

    Params: (lang, source lang, source word)
    """
    p = _positional(template)
    return Etymology(
        term=term,
        lang=lang,
        reltype=RelType.Derived.value,
        related_lang=str(p[1]),
        related_term=str(p[2])
    )


def unnest_template(term: str, lang: str, template: Template, reltype: RelType):
    """
    Builds etymologies out of nested templates, assigning the immediate parent to a given child
    in cases of deeply nested templates.
    """
    parent_index = 0
    parent_ety = Etymology(
        term=term,
        lang=lang,
        reltype=reltype.value,
        related_lang=None,
        related_term=None,
        group_tag=Etymology.generate_root_tag()
    )
    etys = [parent_ety]
    for p in template.params:
        for child_template in p.value.filter_templates(recursive=False):
            child_etys = parse_template(str(child_template.name), term, lang, child_template)
            for child_ety in child_etys:
                if child_ety.parent_tag:
                    # This means the template was at least doubly nested and a parent has already been assigned
                    # further up the stack
                    etys.append(child_ety)
                else:
                    parented_ety = Etymology.with_parent(child=child_ety, parent=parent_ety, position=parent_index)
                    etys.append(parented_ety)
            parent_index += 1
    return etys


def affix_parsed(term: str, lang: str, template: Template):
    """
    Same as affix, but a custom solution that parses plain text to find strings of "+" - separated terms.

    Child templates are extracted and linked hierarchically.
    Params: (Template 1, template n...)
    """
    return unnest_template(term=term, lang=lang, template=template, reltype=RelType.GroupAffix)


def from_parsed(term: str, lang: str, template: Template):
    """
    Custom solution that finds chains of derivation.

    Child templates are extracted and linked hierarchically.
    Params: (Template 1, template n...)
    """
    return unnest_template(term=term, lang=lang, template=template, reltype=RelType.GroupDerived)


def related_parsed(term: str, lang: str, template: Template):
    """
    Custom solution to find morphemes related to both each other and the original word.

    Child templates are extracted and linked hierarchically.
    Params: (Template 1, template n...)
    """
    return unnest_template(term=term, lang=lang, template=template, reltype=RelType.GroupMention)

