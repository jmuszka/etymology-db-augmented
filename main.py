import bz2
import gzip
import csv
import logging
import re
from multiprocessing import Manager, Pool, freeze_support
from multiprocessing.util import Finalize
from datetime import datetime, timedelta
from dataclasses import replace
from pathlib import Path
from typing import Generator, List, Tuple

import mwparserfromhell as mwp
import requests
from lxml import etree
from mwparserfromhell.nodes.extras import Parameter
from mwparserfromhell.nodes.template import Template
from mwparserfromhell.nodes.text import Text
from mwparserfromhell.nodes.wikilink import Wikilink
from mwparserfromhell.wikicode import Wikicode

from elements import Etymology, normalize_lang
from templates import parse_template
import templates as templates_mod

NAMESPACE = "{http://www.mediawiki.org/xml/export-0.10/}"

WIKI_FILENAME = "enwiktionary-latest-pages-articles.xml.bz2"
WIKTIONARY_URLS = [
    "https://dumps.wikimedia.org/enwiktionary/latest/{}".format(WIKI_FILENAME),
    "https://dumps.wikimedia.your.org/enwiktionary/latest/{}".format(WIKI_FILENAME),
]


DOWNLOAD_PATH = Path("/tmp").joinpath(WIKI_FILENAME)
OUTPUT_DIR = Path.cwd()
ETYMOLOGY_PATH = OUTPUT_DIR.joinpath("etymology.csv.gz")


def tag(s: str):
    return NAMESPACE + s


def download(urls: list) -> None:
    """
    Downloads the file at the first reachable URL to `DOWNLOAD_PATH`, streaming to disk.
    """
    if DOWNLOAD_PATH.exists():
        logging.info("File already exists, skipping download.")
        return

    for url in urls:
        try:
            logging.info("Downloading {}".format(url))
            with requests.get(url, stream=True, timeout=60) as r:
                r.raise_for_status()
                with open(DOWNLOAD_PATH, 'wb') as f:
                    for chunk in r.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            f.write(chunk)
            logging.info("Downloaded {}".format(url))
            return
        except Exception as e:
            logging.warning("Failed to download {}: {}".format(url, e))
    raise RuntimeError("All download URLs failed.")

def init_worker(shared_unparsed):
    templates_mod.unparsed_templates = shared_unparsed
    Finalize(None, templates_mod.flush_unparsed, exitpriority=16)


def write_all():
    manager = Manager()
    shared_unparsed = manager.dict()
    with gzip.open(ETYMOLOGY_PATH, "wt") as f_out:
        writer = csv.writer(f_out)
        writer.writerow(Etymology.header())
        entries_parsed = 0
        time = datetime.now()
        pool = Pool(initializer=init_worker, initargs=(shared_unparsed,))
        try:
            for etys in pool.imap_unordered(parse_wikitext, stream_terms()):
                if not etys:
                    continue
                rows = [e.to_row() for e in etys]
                entries_parsed += len(rows)
                writer.writerows(rows)
                elapsed = (datetime.now() - time)
                if elapsed.total_seconds() > 1:
                    elapsed -= timedelta(microseconds=elapsed.microseconds)
                if entries_parsed % 1000 == 0:
                    print(f"Entries parsed: {entries_parsed} Time elapsed: {elapsed} "
                          f"Entries per second: {entries_parsed // elapsed.total_seconds()}{' ' * 10}", end="\r", flush=True)
        finally:
            pool.close()
            pool.join()
    print()
    print("Unparsed templates (top 50):")
    print(dict(sorted(shared_unparsed.items(), key=lambda x: x[1], reverse=True)[:50]))
    manager.shutdown()


def stream_terms() -> Generator[Tuple[str, str], None, None]:
    with bz2.open(DOWNLOAD_PATH, "rb") as f_in:
        for event, elem in etree.iterparse(f_in, huge_tree=True):
            if not isinstance(elem.tag, str) or not elem.tag.endswith("text"):
                continue
            page = elem.getparent().getparent()
            ns = page.find("{*}ns")
            if ns is None or ns.text not in ("0", "118"):
                page.clear()
                continue
            title = page.find("{*}title")
            if title is None or title.text is None:
                page.clear()
                continue
            if ns.text == "0":
                yield title.text, elem.text
            else:
                # Reconstruction namespace (118): title is "Reconstruction:<Lang>/<term>".
                # The reconstructed term is the page name prefixed with the conventional
                # asterisk, e.g. "Reconstruction:Proto-West_Germanic/applu" -> "*applu".
                name = title.text.rsplit("/", 1)[-1]
                yield "*" + name, elem.text
            page.clear()


HEADING_RE = re.compile(r"^(={2,6})[ \t]*(.*?)[ \t]*\1[ \t]*$", re.MULTILINE)


def _split_headings(raw: str) -> List[Tuple[int, str, int, int]]:
    """
    Split raw wikitext into a flat list of (level, title, heading_start, content_start)
    tuples in document order. Robust to the malformed templates that confuse
    mwparserfromhell's own section detection.
    """
    return [
        (len(m.group(1)), m.group(2).strip(), m.start(), m.end())
        for m in HEADING_RE.finditer(raw)
    ]


def extract_default_ipa(pronunciation_text: str) -> str:
    """
    Returns the default (broad/standard) IPA by taking the first pronunciation of
    the first {{IPA}} template found in the given Pronunciation-section text.
    """
    try:
        psec = mwp.parse(pronunciation_text)
    except Exception:
        return None
    for tmpl in psec.ifilter_templates(recursive=False):
        if str(tmpl.name).strip() == "IPA":
            pos = [str(p.value).strip() for p in tmpl.params if str(p.name).strip().isdigit()]
            prons = pos[1:]
            if prons:
                ipa = prons[0].strip()
                if len(ipa) >= 2 and ipa[0] in "/[" and ipa[-1] in "/]":
                    ipa = ipa[1:-1]
                return ipa
    return None


def parse_etymology_text(content: str, term: str, lang: str) -> List[Etymology]:
    try:
        e = mwp.parse(content)
    except Exception:
        return []
    clean_wikicode(e)
    section_etys = []
    for n in e.ifilter_templates(recursive=False):
        name = str(n.name)
        parsed = parse_template(name, term, lang, n)
        section_etys.extend([x for x in parsed if x.is_valid()])
    return section_etys


def parse_wikitext(unparsed_data: Tuple[str, str]) -> List[Etymology]:
    term, unparsed_wikitext = unparsed_data
    headings = _split_headings(unparsed_wikitext)
    parsed_etys = []
    for i, (level, title, _start, content_start) in enumerate(headings):
        if level != 2:
            continue
        lang = normalize_lang(title)
        span_end = len(unparsed_wikitext)
        for j in range(i + 1, len(headings)):
            if headings[j][0] == 2:
                span_end = headings[j][2]
                break
        ipa = None
        section_etys = []
        for j in range(i + 1, len(headings)):
            if headings[j][2] >= span_end:
                break
            sub_title = headings[j][1]
            sub_content = unparsed_wikitext[headings[j][3]:(
                headings[j + 1][2] if j + 1 < len(headings) else span_end)]
            if "pronunciation" in sub_title.lower():
                if ipa is None:
                    ipa = extract_default_ipa(sub_content)
            elif "etymology" in sub_title.lower():
                section_etys.extend(parse_etymology_text(sub_content, term, lang))
        if ipa:
            section_etys = [replace(x, ipa=ipa) for x in section_etys]
        parsed_etys.extend(section_etys)
    return [e for e in parsed_etys if e.is_valid()]


def clean_wikicode(wc: Wikicode):
    """
    Performs operations on each etymology section that get rid of extraneous nodes
    and create new templates based on natural-language parsing.
    """
    cleaner = lambda x: ((not isinstance(x, (Text, Wikilink, Template))) or
                         (isinstance(x, Text) and not bool(x.value.strip())))
    for node in wc.filter(recursive=False, matches=cleaner):
        wc.remove(node)

    merge_etyl_templates(wc)
    get_plus_combos(wc)
    get_comma_combos(wc)
    get_from_chains(wc)
    remove_links(wc)


def combine_template_chains(wc: Wikicode, new_template_name: str,
                            template_indices: List[int], text_indices: List[int]) -> None:
    """
    Helper function for combining templates that are linked via free text into
    a structured template hierarchy.
    """
    index_combos = []

    index_combo = []
    combine = False
    for i in template_indices:
        if (i+1 in text_indices) or (i-2 in index_combo and combine):
            index_combo.append(i)

        combine = i+1 in text_indices
        if not combine:
            if len(index_combo) > 1:
                index_combos.append(index_combo)
            index_combo = []

    if len(index_combo) > 1:
        index_combos.append(index_combo)

    combo_nodes = [[wc.nodes[i] for i in chain] for chain in index_combos]

    for combo in combo_nodes:
        params = [Parameter(str(i+1), t, showkey=False) for i, t in enumerate(combo)]
        new_template = Template(new_template_name, params=params)
        wc.insert_before(combo[0], new_template, recursive=False)
        for node in combo:
            wc.remove(node, recursive=False)


def merge_etyl_templates(wc: Wikicode) -> Wikicode:
    """
    Given a chunk of wikicode, finds instances where the deprecated `etyl` template is immediately followed by
    either a word in free text, a linked word, or a generic `mention`/`link`/`langname-mention` template.
    It replaces this pattern with a new `derived-parsed` template -- meaning the same thing as the `derived` template
    but namespaced to differentiate. For cases where the `mention` language is different from the `etyl` language,
    we use the former. The template is removed if we can't parse it effectively.
    """
    etyl_indices = [i for i, node in enumerate(wc.nodes)
                    if isinstance(node, Template) and node.name == "etyl" and i < len(wc.nodes) - 1]

    nodes_to_remove = []
    for i in etyl_indices:
        make_new_template = False
        etyl: Template = wc.nodes[i]
        related_language = etyl.params[0]
        if len(etyl.params) == 1:
            language = "en"
        else:
            language = etyl.params[1]
        node = wc.nodes[i+1]
        if isinstance(node, Text):
            val = re.split(",| |", node.value.strip())[0]
            if val:
                make_new_template = True
        elif isinstance(node, Wikilink):
            val = node.text or node.title
            val = re.split(",| |", val.strip())[0]
            if val:
                make_new_template = True
        elif isinstance(node, Template):
            if node.name in ("m", "mention", "m+", "langname-mention", "l", "link"):
                related_language = node.params[0]
                if len(node.params) > 1:
                    val = node.params[1].value
                    make_new_template = True
                    nodes_to_remove.append(node)

        if make_new_template:
            params = [Parameter(str(i+1), str(param), showkey=False)
                      for i, param in enumerate([language, related_language, val])]
            new_template = Template("derived-parsed", params=params)
            wc.replace(etyl, new_template, recursive=False)
        else:
            nodes_to_remove.append(etyl)

    for node in nodes_to_remove:
        wc.remove(node, recursive=False)
    return wc


def get_comma_combos(wc: Wikicode) -> None:
    """
    Given a chunk of wikicode, finds templates separated by the symbol ",", which indicates morphemes
    related to both each other and the original word. It combines them into a single nested template, `related-parsed`.
    """
    template_indices = [i for i, node in enumerate(wc.nodes) if isinstance(node, Template)]
    text_indices = [i for i, node in enumerate(wc.nodes) if isinstance(node, Text) and str(node).strip() == ","]

    combine_template_chains(wc, new_template_name="related-parsed", template_indices=template_indices,
                            text_indices=text_indices)


def get_plus_combos(wc: Wikicode) -> None:
    """
    Given a chunk of wikicode, finds templates separated by the symbol "+", which indicates multiple
    morphemes that affix to make a single etymological relation. It combines these templates into a single nested
    `affix-parsed` template -- meaning the same thing as the `affix` template, but namespaced to differentiate.
    """
    template_indices = [i for i, node in enumerate(wc.nodes) if isinstance(node, Template)]
    text_indices = [i for i, node in enumerate(wc.nodes) if isinstance(node, Text) and str(node).strip() == "+"]

    combine_template_chains(wc, new_template_name="affix-parsed", template_indices=template_indices,
                            text_indices=text_indices)


def get_from_chains(wc: Wikicode) -> None:
    """
    Given a chunk of wikicode, finds templates separated by either "from" or "<", indicating an ordered chain
    of inheritance. It combines these templates into a single nested `from-parsed` template.
    """
    is_inheritance_str = lambda x: str(x).strip() == "<" or re.sub("[^a-z]+", "", str(x).lower()) == "from"

    template_indices = [i for i, node in enumerate(wc.nodes) if isinstance(node, Template)]
    text_indices = [i for i, node in enumerate(wc.nodes)
                    if isinstance(node, Text) and is_inheritance_str(node)]

    combine_template_chains(wc, new_template_name="from-parsed", template_indices=template_indices,
                            text_indices=text_indices)


def remove_links(wc: Wikicode) -> None:
    """
    Given a chunk of wikicode, replaces all inner links with their text representation
    """
    for link in wc.filter_wikilinks():
        wc.replace(link, link.text)


def inherited(t: Template) -> Generator[List[str], None, None]:
    language = t.params[0]
    related_language = t.params[1]
    if len(t.params) > 2:
        related_word = t.params[2]
    else:
        related_word = None
    yield (language, related_language, related_word)


if __name__ == "__main__":
    logging.basicConfig(
        level="INFO",
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[
            logging.FileHandler("etymology.log", mode="w"),
            logging.StreamHandler(),
        ],
    )
    download(WIKTIONARY_URLS)
    write_all()
