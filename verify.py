import argparse
import sys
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--new", default="etymology.csv.gz")
    ap.add_argument("--ref", default="/tmp/opencode/reference/etymology.parquet")
    ap.add_argument("--log", default="etymology.log")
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
    if n_missing > 0:
        sample = ", ".join(missing.head(20).to_list())
        failures.append(f"{n_missing} reference term_ids missing from new output (sample: {sample})")

    # 4. aeppel present with inherited_from to Proto-West Germanic *applu
    ae = new.filter(pl.col("term_id") == AE_TERM_ID)
    print(f"[4a] aeppel rows: {ae.shape[0]}")
    if ae.shape[0] == 0:
        failures.append("Old English 'æppel' term_id missing")
    else:
        ae_inh = ae.filter(
            (pl.col("reltype") == "inherited_from")
            & (pl.col("related_lang") == "Proto-West Germanic")
            & (pl.col("related_term") == "*applu")
        )
        print(f"[4b] aeppel -> inherited_from Proto-West Germanic *applu: {ae_inh.shape[0]} edge(s)")
        if ae_inh.shape[0] == 0:
            failures.append("æppel missing inherited_from Proto-West Germanic *applu edge")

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

    # 6. full reconstructed chain: apple -> ... -> PIE *h2ebol via reconstruction pages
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

    # verify cross-page linking: each edge's related_term_id equals the next term's term_id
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

    # 7. no unhandled exception spam in the log
    log_path = Path(args.log)
    if log_path.exists():
        text = log_path.read_text(errors="ignore")
        n_errors = text.count("Error while parsing")
        n_index = text.count("IndexError")
        n_type = text.count("TypeError")
        print(f"[7] log: 'Error while parsing'={n_errors}, IndexError={n_index}, TypeError={n_type}")
        if n_errors > 100 or n_index > 100 or n_type > 100:
            failures.append(f"too many parsing errors in log (errors={n_errors}, IndexError={n_index}, TypeError={n_type})")
    else:
        print("[7] log file not found; skipping exception check")

    # 8. IPA spot-checks
    print("[8] IPA spot-checks")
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
