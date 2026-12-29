"""Command line: run S3 and write the question-based report.

    s3bib report scopus.csv -o report.html
    s3bib report scopus.csv --model specter --scopus --threshold 0.78
    s3bib compare-maps scopus.csv          which map to use, before the full analysis
    s3bib report scopus.csv --map hybrid   screen the hybrid maps, then run on the best one
    s3bib extract-triples scopus.csv --backend claude-code -o triples.csv
    s3bib report scopus.csv --triples triples.csv
    s3bib models
    s3bib questions

When run in a terminal without --model or --scopus/--no-scopus, it asks.
"""
from __future__ import annotations

import argparse
import getpass
import os
import sys


def _ask_model() -> str:
    from .models import EMBEDDING_MODELS
    keys = list(EMBEDDING_MODELS)
    print("\nWhich embedding model should S3 use?", file=sys.stderr)
    for k, key in enumerate(keys, 1):
        model, kind, _, desc = EMBEDDING_MODELS[key]
        print(f"  {k}. {key:<12} [{kind}] {desc}", file=sys.stderr)
    ans = input("Number or model name [1 = mpnet, the default]: ").strip()
    if not ans:
        return "mpnet"
    return keys[int(ans) - 1] if ans.isdigit() and 1 <= int(ans) <= len(keys) else ans


def _ask_scopus() -> bool:
    print("\nCitations are found by matching titles in the References text (approximate).\n"
          "With a Scopus API key S3 can fetch exact reference lists instead "
          "(needs your institution's network or an institutional token).", file=sys.stderr)
    return input("Use the Scopus API for exact citations? [y/N]: ").strip().lower() in ("y", "yes")


def _ask_usage() -> None:
    from .usage import WHAT_IS_SENT, count_usage
    if count_usage() is not None:
        return
    print("\nMay S3 count your finished runs, so its authors can show that it is used?\n" + WHAT_IS_SENT +
          "\nChange it any time: s3bib count-usage on|off", file=sys.stderr)
    ans = input("Count my runs? [y/N]: ").strip().lower() in ("y", "yes")
    try:
        count_usage(ans)
    except OSError as ex:  # the answer could not be saved: not counted
        print(f"Could not save the answer ({ex}); runs are not counted.", file=sys.stderr)


def progress_bar(stage: str, fraction: float, width: int = 28) -> None:
    """A one-line bar on stderr: [#########.........]  45%  stage"""
    done = int(round(width * max(0.0, min(1.0, fraction))))
    print(f"\r[{'#' * done}{'.' * (width - done)}] {fraction:4.0%}  {stage:<70.70}", end="", file=sys.stderr,
          flush=True)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="s3bib", description="S3 bibliometric analysis",
                                epilog="S3: https://github.com/AI-Growth-Lab/s3-bibliometric · guide: https://ai-growth-lab.github.io/s3-bibliometric/ · "
                                       "paper: https://doi.org/10.1016/j.jbusres.2026.116582 · "
                                       "")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("report", help="Run S3 on a Scopus export and write an HTML report")
    r.add_argument("csv")
    r.add_argument("-o", "--output", default="s3_report.html")
    r.add_argument("--start-year", type=int)
    r.add_argument("--end-year", type=int)
    r.add_argument("--title")
    r.add_argument("--model", help="Embedding model: mpnet (default), specter, minilm, multilingual, "
                                   "qwen3, clip, or any sentence-transformers model name")
    r.add_argument("--threshold", type=float, help="Fix the S3 threshold (e.g. 0.78) instead of choosing it by SII")
    r.add_argument("--method", choices=["leiden", "louvain"], default="leiden",
                   help="leiden = published method (default); louvain = S3 web app")
    r.add_argument("--no-dedupe", action="store_true", help="Keep duplicate records")
    sc = r.add_mutually_exclusive_group()
    sc.add_argument("--scopus", action="store_true", help="Exact citations from the Scopus API (SCOPUS_API_KEY)")
    sc.add_argument("--no-scopus", action="store_true", help="Don't ask about the Scopus API")
    r.add_argument("--seed", type=int, default=42)
    r.add_argument("--map", default="text",
                   help="Which relations build the map. text (default): S3 text similarity, the published "
                        "method. hybrid: screen the text map against text plus each citation relation at "
                        "5-40%% weight (as compare-maps does) and use the best hybrid if it raises both "
                        "silhouette and QI, else text. text+coupling, text+cocitation, text+direct "
                        "(75%%/25%%) or weights such as s3=0.8,coupling=0.2 fix a hybrid. Every result in "
                        "the report follows this choice.")
    r.add_argument("--strict-citations", action="store_true",
                   help="Short titles (e.g. 'Introduction') only count as cited when year and first author match")
    r.add_argument("--backbone", action="store_true",
                   help="Keep only significant coupling, co-citation and co-authorship ties (in the map "
                        "and in Q35-Q37): sharing one popular reference or author is not enough")
    r.add_argument("--prediction", action="store_true",
                   help="Add link prediction and GNN questions (Q24-Q34) to the report (same as --level 3)")
    r.add_argument("--level", type=int, choices=(1, 2, 3), default=2,
                   help="1 = the published S3 method; 2 = + two-mode networks and knowledge graph "
                        "(default); 3 = + prediction")
    r.add_argument("--layout", choices=("review", "questions"), default="review",
                   help="review (default): brief, theme cards, research agenda, methods appendix; "
                        "questions: every question in order")
    r.add_argument("--save", help="Also save the run to this folder (reload with S3Result.load)")
    r.add_argument("--triples", help="Knowledge-graph triples to add (CSV/Excel/JSON from extract-triples or "
                                     "your own): methods, data, theories, findings; answers Q39 and Q40")
    r.add_argument("--cache-dir", default="~/s3bib_runs/_cache",
                    help="Keep embeddings here, so compare-maps and report embed only once "
                         "(default ~/s3bib_runs/_cache; '' to switch off)")
    qp = sub.add_parser("questions", help="List the ranked research questions")
    qp.add_argument("--prediction", action="store_true", help="Also list the prediction questions (Q24-Q34)")
    qp.add_argument("--level", type=int, choices=(1, 2, 3), default=2,
                    help="1 = the published S3 method; 2 = + two-mode and knowledge graph; 3 = + prediction")
    cm = sub.add_parser("compare-maps", help="Compare the text map with text+coupling, text+cocitation and "
                                             "text+direct on this corpus and recommend one")
    cm.add_argument("csv")
    cm.add_argument("--model", default="mpnet", help="Embedding model (default mpnet)")
    cm.add_argument("--start-year", type=int)
    cm.add_argument("--end-year", type=int)
    cm.add_argument("--seed", type=int, default=42)
    cm.add_argument("--extended", action="store_true",
                    help="Also the 5-40%% grid without the text floor, to show the floor's effect")
    cm.add_argument("--holdout", type=float, default=0.2, help="Share of citation links hidden (default 0.2)")
    cm.add_argument("--strict-citations", action="store_true")
    cm.add_argument("-o", "--output", help="Also write the comparison table to this CSV file")
    cm.add_argument("--cache-dir", default="~/s3bib_runs/_cache",
                    help="Keep embeddings here, so compare-maps and report embed only once "
                         "(default ~/s3bib_runs/_cache; '' to switch off)")
    tx = sub.add_parser("extract-triples", help="Extract methods, data, theories, constructs, settings and "
                                                  "findings from titles and abstracts with Claude or ChatGPT")
    tx.add_argument("csv")
    tx.add_argument("-o", "--output", default="triples.csv")
    tx.add_argument("--backend", choices=["claude-code", "codex", "anthropic", "openai"], default="claude-code",
                    help="claude-code: your Claude plan via Claude Code; codex: your ChatGPT plan via Codex; "
                         "anthropic/openai: API keys in ANTHROPIC_API_KEY / OPENAI_API_KEY")
    tx.add_argument("--model", help="Model name (optional for claude-code, codex and anthropic)")
    tx.add_argument("--batch-size", type=int, default=15)
    tx.add_argument("--max-papers", type=int, help="Only the first N papers, e.g. to test")
    sub.add_parser("models", help="List the embedding models you can choose")
    dm = sub.add_parser("download-model", help="Download embedding models once (e.g. before using them "
                                               "from Claude Desktop), and check they load")
    dm.add_argument("models", nargs="*", default=["mpnet"],
                    help="Model keys (s3bib models) or sentence-transformers names; default mpnet")
    cu = sub.add_parser("count-usage", help="Say whether S3 may count your finished runs (off by default)")
    cu.add_argument("answer", nargs="?", choices=["on", "off"], help="Without it: show the current answer")
    a = p.parse_args(argv)

    if a.cmd == "count-usage":
        from .usage import WHAT_IS_SENT, count_usage
        now = count_usage({"on": True, "off": False}.get(a.answer))
        print({True: "On: your finished S3 runs are counted.", False: "Off: nothing is sent.",
               None: "Not decided, so off: nothing is sent."}[now])
        if a.answer == "on" and not now:
            print("DO_NOT_TRACK or S3BIB_COUNT_USAGE in your environment keeps it off.")
        print(WHAT_IS_SENT)
        return

    if a.cmd == "questions":
        from .questions import LEVELS, QUESTIONS, STAGES
        lv = 3 if a.prediction else a.level
        print(f"Level {lv}: {LEVELS[lv]}")
        for k, q in enumerate([q for q in QUESTIONS if q.level <= lv], 1):
            print(f"{k:>2}. {q.qid:<4} [L{q.level} {q.source} · {STAGES[q.stage]} · {q.priority}] {q.text}")
        return
    if a.cmd == "models":
        from .models import model_table
        for m in model_table():
            print(f"{m['key']:<12} {m['model']:<62} [{m['kind']}]{'  (default)' if m['default'] else ''}\n"
                  f"{'':<12} {m['description']}")
        return

    if a.cmd == "download-model":
        from .models import download_model, model_key
        for name in a.models:
            print(f"Downloading {model_key(name)} ...", flush=True)
            try:
                full = download_model(name)
            except RuntimeError as ex:
                sys.exit(str(ex))
            print(f"Ready: {full}. S3 (also in Claude Desktop) now loads it from this computer.")
        return

    if a.cmd == "extract-triples":
        from .pipeline import load_papers
        from .triples import ExtractionError, extract_triples
        papers = load_papers(a.csv, drop_empty=False)
        try:
            t = extract_triples(papers, a.backend, a.model, a.batch_size, a.max_papers, progress=progress_bar)
        except ExtractionError as e:
            print(file=sys.stderr)
            sys.exit(str(e))
        print(file=sys.stderr)
        t.to_csv(a.output, index=False)
        ok = t["evidence_found"].mean() if len(t) else 0
        print(f"{len(t)} triples from {t['paper_id'].nunique() if len(t) else 0} papers written to {a.output} "
              f"({ok:.0%} with evidence found in the abstract).")
        for e in t.attrs.get("errors", []):
            print(f"  failed {e}", file=sys.stderr)
        print(f"Next: s3bib report {a.csv} --triples {a.output}")
        return

    if a.cmd == "compare-maps":
        from .mapchoice import compare_maps
        from .pipeline import S3Config
        cfg = S3Config(model_name=a.model, start_year=a.start_year, end_year=a.end_year, seed=a.seed,
                       citation_match="strict" if a.strict_citations else "lenient",
                       cache_dir=a.cache_dir or None)
        bar = lambda s, x: print(f"\r{x:4.0%}  {s:<50}", end="", file=sys.stderr)
        ch = compare_maps(a.csv, cfg, extended=a.extended, holdout=a.holdout, progress=bar)
        print(file=sys.stderr)
        t = ch["table"].drop(columns=["weights", "significant ties"], errors="ignore")
        cols = ["map", "held-out citations gain", "TCI gain over random", "stability (ARI)", "coverage",
                "agreement with text (ARI)", "communities"]
        print(t[[c for c in cols if c in t]].round(3).to_string(index=False))
        print(f"\n{ch['n_heldout']} citation links hidden of {ch['n_links']}.")
        for s in ch["skipped"]:
            print(f"Not compared: {s['map']}, {s['reason']}.")
        print(f"\nRule: {ch['rule']}")
        print(f"\nRecommended map: {ch['recommended']}")
        for r in ch["reasons"]:
            print(f"  - {r}")
        if a.output:
            t.to_csv(a.output, index=False)
            print(f"Table written to {a.output}")
        return

    interactive = sys.stdin.isatty()
    model = a.model or (_ask_model() if interactive else "mpnet")
    use_scopus = a.scopus or (not a.no_scopus and interactive and _ask_scopus())
    if use_scopus and not os.environ.get("SCOPUS_API_KEY"):
        if not interactive:
            sys.exit("Set SCOPUS_API_KEY to use --scopus.")
        os.environ["SCOPUS_API_KEY"] = getpass.getpass("Scopus API key (not shown, not saved): ").strip()
    if interactive:
        _ask_usage()

    from .pipeline import S3Config, run_s3
    cfg = S3Config(model_name=model, start_year=a.start_year, end_year=a.end_year, threshold=a.threshold,
                   community_method=a.method, dedupe=not a.no_dedupe, seed=a.seed,
                   map_weights=a.map, citation_match="strict" if a.strict_citations else "lenient",
                   prediction=a.prediction or a.level == 3, backbone=a.backbone,
                   level=3 if a.prediction else a.level, cache_dir=a.cache_dir or None)
    bar = lambda s, x: print(f"\r{x:4.0%}  {s:<50}", end="", file=sys.stderr)
    res = run_s3(a.csv, cfg, progress=bar)
    print(file=sys.stderr)
    if len(res.removed):
        print(f"Removed {len(res.removed)} records: "
              + ", ".join(f"{v} {k}" for k, v in res.removed["reason"].value_counts().items()), file=sys.stderr)
    if use_scopus:
        from .scopus import enrich_citations
        stats = enrich_citations(res, progress=bar)
        print(f"\nScopus: {stats['citation_links_now']} exact citation links "
              f"(title matching found {stats['citation_links_before']}); {stats['failed']} papers failed.",
              file=sys.stderr)
        src = stats["coupling_reference_source"]
        print(f"Bibliographic coupling uses the Scopus reference IDs for {src['scopus_ids']} papers"
              f" and the References text for {src['text']}." + (" The map was rebuilt on the exact data."
                                                                 if stats["map_rebuilt"] else ""), file=sys.stderr)
    if a.triples:
        rep = res.add_triples(a.triples)
        print(f"Triples: {rep['triples']} matched to {rep['papers_with_triples']} papers"
              + (f"; {rep['unmatched_triples']} did not match a paper" if rep["unmatched_triples"] else ""),
              file=sys.stderr)
    if a.save:
        res.save(a.save)
    out = res.report(a.output, a.title, prediction=True if a.prediction else None,
                     level=3 if a.prediction else a.level, layout=a.layout)
    print(f"Report written to {out}")
    print("S3: https://github.com/AI-Growth-Lab/s3-bibliometric · paper: https://doi.org/10.1016/j.jbusres.2026.116582", file=sys.stderr)


if __name__ == "__main__":
    main()
