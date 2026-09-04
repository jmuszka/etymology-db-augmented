import argparse
import sys
import unicodedata
from pathlib import Path

import polars as pl

APPLE_CHAIN = [
    ("Middle English", "appel"),
    ("Old English", "æppel"),
    ("Proto-West Germanic", "*applu"),
    ("Proto-Germanic", "*aplaz"),
    ("Proto-Indo-European", "*h₂ébōl"),
]

AE_TERM_ID = "RBZCYc-VXKW99JzZscDTMg"

REF_ROWS = 4_222_599

# Extra chain/spot checks covering the specific regressions reported.
SPOT_CHECKS = [
    # (term, lang, reltype, related_lang, related_term)  -- related_term matched after
    # stripping combining marks so accented forms (орда́, قَهْوَة) link to lemmas.
    ("ketchup", "English", "derived_from", "Hokkien", "膎汁"),
    ("ketchup", "English", "borrowed_from", "Malay", "kecap"),
    ("coffee", "English", "derived_from", "Arabic", "قهوة"),
    ("coffee", "English", "derived_from", "Ottoman Turkish", "قهوه"),
    ("coffee", "English", "has_root", "Arabic", "ق ه ي"),
    ("caution", "English", "inherited_from", "Middle English", "caucioun"),
    ("caution", "English", "derived_from", "Old French", "caution"),
    ("caution", "English", "derived_from", "Latin", "cautiō"),
    ("horde", "English", "derived_from", "Russian", "орда"),
    ("horde", "English", "cognate_of", "Mongolian", "орд"),
    ("horde", "English", "derived_from", "Proto-Turkic", "*ordu"),
    ("Bluetooth", "English", "calque_of", "Old Norse", "Blátǫnn"),
    ("Bluetooth", "English", "has_affix", "English", "blue"),
    ("Bluetooth", "English", "has_affix", "English", "tooth"),
    ("Bluetooth", "English", "named_after", "English", "the king"),
    ("chocolate", "English", "borrowed_from", "Spanish", "chocolate"),
    ("chocolate", "English", "derived_from", "Classical Nahuatl", "chocolātl"),
    ("orangutan", "English", "derived_from", "Malay", "orang utan"),
    ("orangutan", "English", "borrowed_from", "Dutch", "orang-oetan"),
    ("abduction", "English", "has_suffix", "English", "-ion"),
    ("abduction", "English", "has_prefix_with_root", "English", "abduct"),
]

# Cross-page links that must resolve (edge's related_term_id == next term's term_id).
CROSS_PAGE_LINKS = [
    (("horde", "English", "derived_from", "Russian", "орда"), ("Russian", "орда")),
    (("coffee", "English", "derived_from", "Arabic", "قهوة"), ("Arabic", "قهوة")),
    (("orangutan", "English", "derived_from", "Malay", "orang utan"), ("Malay", "orang utan")),
]


def _fold_term(s):
    return "".join(c for c in s if not unicodedata.combining(c))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--new", default="etymology.csv.gz")
    ap.add_argument("--ref", default="/tmp/opencode/reference/etymology.parquet")
    ap.add_argument("--log", default="etymology.log")
    ap.add_argument("--max-missing", type=int, default=40000,
                    help="regression-guard ceiling on truly-absent reference term_ids "
                         "(terms genuinely deleted/merged on Wiktionary since 2023)")
    args = ap.parse_args()

    failures = []

    new = pl.read_csv(args.new)
    ref = pl.read_parquet(args.ref)

    # 1. Row count
    n_rows = new.shape[0]
    print(f"[1] new row count: {n_rows} (reference: {ref.shape[0]}, min required: {REF_ROWS})")
    if n_rows < REF_ROWS:
        failures.append(f"row count {n_rows} < {REF_ROWS}")

    # 2. reltype coverage
    ref_reltypes = set(ref["reltype"].unique().to_list())
    new_reltypes = set(new["reltype"].unique().to_list())
    missing_reltypes = ref_reltypes - new_reltypes
    print(f"[2] reltypes: reference={len(ref_reltypes)}, new={len(new_reltypes)}, missing={sorted(missing_reltypes)}")
    if missing_reltypes:
        failures.append(f"missing reltypes: {sorted(missing_reltypes)}")

    # 3. term_id superset
    ref_term_ids = ref["term_id"].unique()
    new_term_ids = set(new["term_id"].unique().to_list())
    missing = ref_term_ids.filter(~ref_term_ids.is_in(new["term_id"]))
    n_missing = missing.shape[0]
    print(f"[3] term_id superset: reference={ref_term_ids.shape[0]}, missing={n_missing}")

    # Split missing into (a) term present but id mismatch, (b) truly absent.
    missing_rows = ref.filter(pl.col("term_id").is_in(missing)).select(["lang", "term", "term_id"]).unique()
    new_lt = set(zip(new["lang"].to_list(), new["term"].to_list()))
    mismatch = 0
    truly_absent = 0
    for lang, term, tid in missing_rows.iter_rows():
        if (lang, term) in new_lt:
            mismatch += 1
        else:
            truly_absent += 1
    print(f"    term_id mismatch (parser bug): {mismatch}")
    print(f"    truly absent (deleted/renamed on Wiktionary): {truly_absent}")
    if mismatch > 0:
        sample = ", ".join(missing_rows.head(10)["term"].to_list())
        failures.append(f"{mismatch} term_id mismatches (parser bug) (sample terms: {sample})")
    if truly_absent > args.max_missing:
        failures.append(f"{truly_absent} truly-absent term_ids exceeds ceiling {args.max_missing}")

    # 4. aeppel
    ae = new.filter(pl.col("term_id") == AE_TERM_ID)
    print(f"[4] aeppel rows: {ae.shape[0]}")
    if ae.shape[0] == 0:
        failures.append("Old English 'æppel' term_id missing")

    # 5. apple full chain
    apple = new.filter((pl.col("term") == "apple") & (pl.col("lang") == "English"))
    print(f"[5] apple (English) rows: {apple.shape[0]}")
    for related_lang, related_term in APPLE_CHAIN:
        edge = apple.filter(
            (pl.col("reltype") == "inherited_from")
            & (pl.col("related_lang") == related_lang)
            & (pl.col("related_term") == related_term)
        )
        ok = edge.shape[0] > 0
        print(f"    apple -> inherited_from {related_lang} {related_term}: {'OK' if ok else 'MISSING'}")
        if not ok:
            failures.append(f"apple missing inherited_from {related_lang} {related_term}")

    # 6. full reconstructed chain (cross-page, proto-language pages)
    print("[6] reconstructed chain (apple -> ... -> Proto-Indo-European)")
    chain = [
        ("apple", "English", "Middle English", "appel"),
        ("apple", "English", "Old English", "æppel"),
        ("apple", "English", "Proto-West Germanic", "*applu"),
        ("*applu", "Proto-West Germanic", "Proto-Germanic", "*aplaz"),
        ("*aplaz", "Proto-Germanic", "Proto-Indo-European", "*h₂ébōl"),
    ]
    tid = {}
    for term, lang, rel_lang, rel_term in chain:
        edge = new.filter(
            (pl.col("term") == term) & (pl.col("lang") == lang)
            & (pl.col("reltype") == "inherited_from")
            & (pl.col("related_lang") == rel_lang) & (pl.col("related_term") == rel_term)
        )
        ok = edge.shape[0] > 0
        print(f"    {term} -> inherited_from {rel_lang} {rel_term}: {'OK' if ok else 'MISSING'}")
        if not ok:
            failures.append(f"chain edge missing: {term} -> {rel_lang} {rel_term}")
        if edge.shape[0]:
            tid[term] = edge["related_term_id"].unique().to_list()[0]

    for src, (dst, dst_lang) in [
        ("apple", ("*applu", "Proto-West Germanic")),
        ("*applu", ("*aplaz", "Proto-Germanic")),
        ("*aplaz", ("*h₂ébōl", "Proto-Indo-European")),
    ]:
        dst_rows = new.filter((pl.col("term") == dst) & (pl.col("lang") == dst_lang))
        dst_tid = dst_rows["term_id"].unique().to_list()
        linked = dst_tid and tid.get(src) in dst_tid
        print(f"    link {src} -> {dst}: {'OK' if linked else 'BROKEN'}")
        if not linked:
            failures.append(f"broken cross-page link: {src} -> {dst}")

    # 7. spot checks for reported regressions
    new_rt_folded = new.with_columns(
        pl.col("related_term").fill_null("").map_elements(_fold_term, return_dtype=pl.String).alias("rt_folded")
    )
    print("[7] spot checks")
    for term, lang, reltype, rel_lang, rel_term in SPOT_CHECKS:
        edge = new_rt_folded.filter(
            (pl.col("term") == term) & (pl.col("lang") == lang)
            & (pl.col("reltype") == reltype)
            & (pl.col("related_lang") == rel_lang) & (pl.col("rt_folded") == _fold_term(rel_term))
        )
        ok = edge.shape[0] > 0
        print(f"    {term} ({lang}) {reltype} {rel_lang} {rel_term}: {'OK' if ok else 'MISSING'}")
        if not ok:
            failures.append(f"spot check missing: {term} {reltype} {rel_lang} {rel_term}")

    # 8. cross-page link resolution (accent-folded / renamed langs)
    print("[8] cross-page link resolution")
    for (term, lang, reltype, rel_lang, rel_term), (dst_lang, dst_term) in CROSS_PAGE_LINKS:
        edge = new_rt_folded.filter(
            (pl.col("term") == term) & (pl.col("lang") == lang)
            & (pl.col("reltype") == reltype)
            & (pl.col("related_lang") == rel_lang)
            & (pl.col("rt_folded") == _fold_term(dst_term))
        )
        rtids = edge["related_term_id"].unique().to_list() if edge.shape[0] else []
        dst_rows = new.filter((pl.col("lang") == dst_lang) & (pl.col("term") == dst_term))
        dst_tids = dst_rows["term_id"].unique().to_list()
        linked = bool(rtids) and bool(dst_tids) and rtids[0] in dst_tids
        print(f"    {term} -> {rel_lang} {rel_term}: {'OK' if linked else 'BROKEN'} (edge={bool(rtids)}, dst_entry={bool(dst_tids)})")
        if not linked:
            failures.append(f"broken cross-page link: {term} -> {rel_lang} {rel_term}")

    # 9. no unhandled exception spam in the log
    log_path = Path(args.log)
    if log_path.exists():
        text = log_path.read_text(errors="ignore")
        n_errors = text.count("Error while parsing")
        n_index = text.count("IndexError")
        n_type = text.count("TypeError")
        print(f"[9] log: 'Error while parsing'={n_errors}, IndexError={n_index}, TypeError={n_type}")
        if n_errors > 100 or n_index > 100 or n_type > 100:
            failures.append(f"too many parsing errors in log (errors={n_errors}, IndexError={n_index}, TypeError={n_type})")
    else:
        print("[9] log file not found; skipping exception check")

    # 10. IPA spot-checks
    print("[10] IPA spot-checks")
    ipa_checks = [("apple", "English", "ˈæpəl"), ("Apfel", "German", "ˈapfəl"), ("pomme", "French", "pɔm")]
    for term, lang, expected in ipa_checks:
        got = new.filter((pl.col("term") == term) & (pl.col("lang") == lang))["ipa"].drop_nulls().unique().to_list()
        ok = expected in got
        print(f"    {term} ({lang}) ipa={expected}: {'OK' if ok else 'MISSING (got %s)' % got}")
        if not ok:
            failures.append(f"ipa missing for {term} ({lang})")

    print()
    if failures:
        print("FAIL")
        for f in failures:
            print(f"  - {f}")
        sys.exit(1)
    print("PASS")
    sys.exit(0)


if __name__ == "__main__":
    main()
