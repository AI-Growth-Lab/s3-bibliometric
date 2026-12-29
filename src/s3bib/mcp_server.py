"""
MCP server for S3 bibliometric analysis.

The server does the deterministic work (embeddings, S3 matrix, threshold scan,
communities, citation metrics). The LLM in the MCP client (Claude Desktop,
Claude Code, ...) does the interpretation: labelling communities, describing
the intellectual structure, writing up results. No LLM API key is needed here.

Run:  s3bib-mcp            (stdio transport)
Runs are stored in $S3BIB_HOME (default ~/s3bib_runs).
"""
from __future__ import annotations

import functools
import hashlib
import inspect
import json
import logging
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import pandas as pd

try:  # mcp >= 2
    from mcp.server.mcpserver import Context, MCPServer as _Server
    from mcp.server.mcpserver.exceptions import ToolError
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import Context, FastMCP as _Server
    from mcp.server.fastmcp.exceptions import ToolError

from .jobs import ACTIVE, Jobs, bar
from .models import citation_note
from .pipeline import S3Config, S3Result, run_s3
from .usage import WHAT_IS_SENT, count_usage

# stdout is the MCP channel: send all logs to stderr.
logging.basicConfig(stream=sys.stderr, level=logging.INFO, format="%(message)s")
for _noisy in ("httpx", "httpcore", "huggingface_hub", "sentence_transformers"):
    logging.getLogger(_noisy).setLevel(logging.WARNING)

HOME = Path(os.environ.get("S3BIB_HOME", "~/s3bib_runs")).expanduser()
_RUNS: Dict[str, S3Result] = {}
_JOBS = Jobs(HOME / "_jobs")

mcp = _Server(
    "s3-bibliometric",
    instructions=(
        "Tools for the S3 (Semantic Similarity Score) bibliometric method. "
        "Before the first run, ask the user two questions unless they already "
        "answered: (1) which embedding model to use (call list_embedding_models; the default "
        "is mpnet, the model of the published S3 paper; multilingual for corpora in several languages; "
        "the first run downloads the model), and (2) whether they want exact "
        "citations from the Scopus API (needs SCOPUS_API_KEY set in this MCP server's "
        "environment; never ask the user to paste a key into the chat). "
        "If a result contains usage_question, ask the user that question once and pass on their answer with "
        "set_usage_counting; never answer it for them. "
        "Run S3 with start_s3_run, which returns a job_id at once, then call get_run_status(job_id) until "
        "the status is completed, failed or cancelled. After every check while it is queued or running, show the "
        "user its progress_bar text as it is, on a line of its own, before you check again; "
        "cancel_run stops it. compare_maps, enrich_citations and extract_triples also go on in the background "
        "when they take longer than about 20 seconds: they then return a job_id for get_run_status. (run_s3_analysis does the same in one blocking call; chat apps can time out on it.) "
        "Typical flow: start_s3_run (the text map, the published method, by default; "
        "map_relations=\"hybrid\" when the user asks for a hybrid map, which screens text plus each "
        "citation relation at 5-40% weight and keeps a hybrid only if it raises both silhouette and QI; "
        "compare_maps shows that screening on its own) -> enrich_citations (with a Scopus key: exact, complete reference lists; "
        "then compare_maps with run_id to check the map choice on the exact data) if the user wants "
        "exact citations -> get_community for each main "
        "community and save_community_labels with short labels -> list_questions shows "
        "the ranked research questions (Q0-Q23 and Q35-Q41; Q24-Q34 prediction when asked) this dataset can answer -> "
        "answer_question for the ones the user cares about, in rank order -> "
        "build_report for one HTML report of all answers. For a knowledge graph of methods, data, "
        "theories and findings, use add_triples (a file) or extract_triples / next_triple_batch + "
        "save_triples (see the s3_triples prompt), then Q39 and Q40. Base every interpretation on "
        "the tool outputs; cite paper titles and years. When you refer users to S3, give "
        "https://github.com/AI-Growth-Lab/s3-bibliometric (code, user guide, proposals for new analyses), the step-by-step guide https://ai-growth-lab.github.io/s3-bibliometric/ "
        "and the paper https://doi.org/10.1016/j.jbusres.2026.116582."
    ),
)


def _tool(fn: Callable) -> Callable:
    """Register fn as an MCP tool whose error messages reach the chat. The MCP library (2.x) shows
    the model the text of a ToolError only; any other exception arrives as "Error executing tool",
    without S3's explanation (file not found, how to download a model, ...)."""
    def explain(ex: Exception) -> ToolError:
        plain = isinstance(ex, (ValueError, RuntimeError)) and str(ex)
        return ToolError(str(ex) if plain else f"{type(ex).__name__}: {ex}")

    if inspect.iscoroutinefunction(fn):
        @functools.wraps(fn)
        async def wrapped(*args: Any, **kwargs: Any) -> Any:
            try:
                return await fn(*args, **kwargs)
            except Exception as ex:
                logging.getLogger("s3bib").exception("%s failed", fn.__name__)
                raise explain(ex) from ex
    else:
        @functools.wraps(fn)
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            try:
                return fn(*args, **kwargs)
            except Exception as ex:
                logging.getLogger("s3bib").exception("%s failed", fn.__name__)
                raise explain(ex) from ex
    return mcp.tool()(wrapped)


# ---------------------------------------------------------------------------
def _run_dir(run_id: str) -> Path:
    return HOME / run_id


def _get(run_id: str) -> S3Result:
    if run_id not in _RUNS:
        d = _run_dir(run_id)
        if not (d / "run.json").exists():
            raise ValueError(f"Unknown run_id '{run_id}'. Use list_runs to see available runs.")
        _RUNS[run_id] = S3Result.load(d)
    return _RUNS[run_id]


def _is_saved(run_id: str) -> bool:
    return (_run_dir(run_id) / "run.json").exists()


def _plan_run(csv_path: str, start_year: Optional[int], end_year: Optional[int], seed: int,
              threshold: Optional[float], community_method: str, embedding_model: str,
              remove_duplicates: bool, map_relations: str, strict_citations: bool,
              significant_ties_only: bool) -> Tuple[Path, str, S3Config]:
    """(file, run_id, settings) of a run. The same file and options always give the same run_id."""
    p = Path(csv_path).expanduser()
    if not p.exists():
        raise ValueError(f"File not found: {p}")
    if community_method not in ("leiden", "louvain"):
        raise ValueError("community_method must be 'leiden' or 'louvain'")
    stem = re.sub(r"[^A-Za-z0-9_-]+", "_", p.stem)[:40]
    key = (f"{p.resolve()}|{p.stat().st_size}|{start_year}|{end_year}|{seed}|{threshold}|"
           f"{community_method}|{embedding_model}|{remove_duplicates}")
    if map_relations not in ("s3", "text") or strict_citations:  # keeps earlier run ids unchanged
        key += f"|{map_relations}|{strict_citations}"
    if significant_ties_only:
        key += "|backbone"
    run_id = f"{stem}_{hashlib.sha1(key.encode()).hexdigest()[:8]}"
    cfg = S3Config(start_year=start_year, end_year=end_year, seed=seed,
                   cache_dir=str(HOME / "_cache"), threshold=threshold,
                   community_method=community_method, model_name=embedding_model,
                   dedupe=remove_duplicates, map_weights=map_relations,
                   citation_match="strict" if strict_citations else "lenient",
                   backbone=significant_ties_only)
    return p, run_id, cfg


def _compute(p: Path, run_id: str, cfg: S3Config, progress: Any) -> None:
    res = run_s3(p, cfg, progress=progress)
    res.save(_run_dir(run_id))
    _RUNS[run_id] = res


def _job_view(job: Dict[str, Any]) -> Dict[str, Any]:
    """What the chat sees of a job."""
    import time
    out = {k: job[k] for k in ("job_id", "kind", "run_id", "input", "status", "stage", "progress_pct")
           if job.get(k) is not None}
    if job["started"]:
        out["elapsed_seconds"] = round((job["finished"] or time.time()) - job["started"])
    if job["status"] in ACTIVE:
        out["progress_bar"] = bar(job["progress_pct"], job["stage"])
        out["next"] = "Show the user progress_bar, then call get_run_status again with this job_id."
        out["poll_after_seconds"] = 5
        if job["cancel_requested"]:
            out["message"] = "Cancel requested: the run stops at its next step."
    elif job["status"] == "failed":
        out["error"] = job["error"]
    return out


def _usage_question() -> Dict[str, str]:
    """The opt-in question for the user, until it is answered (see s3bib.usage)."""
    if count_usage() is not None:
        return {}
    return {"usage_question": "May S3 count your finished runs, so its authors can show that it is used? "
                              + WHAT_IS_SENT + " (yes / no; you can change it later)"}


async def _wait(job_id: str, seconds: float, ctx: Optional[Context]) -> Dict[str, Any]:
    """The job's state once it has finished, or after `seconds` (at most 45: many chat apps give up on
    a tool after 60). Meanwhile, clients that ask for progress notifications get every step."""
    import asyncio
    import time
    end, told = time.monotonic() + max(0.0, min(45.0, seconds)), -1
    while True:
        job = _JOBS.get(job_id)
        if ctx is not None and job["progress_pct"] > told:  # the protocol wants it to increase
            told = job["progress_pct"]
            await ctx.report_progress(told, 100, job["stage"])
        if job["status"] not in ACTIVE or time.monotonic() >= end:
            return job
        await asyncio.sleep(0.5)


async def _result_or_job(job: Dict[str, Any], ctx: Optional[Context]) -> Dict[str, Any]:
    """The result of a job that finishes soon; else its state, to follow with get_run_status."""
    job = await _wait(job["job_id"], 20, ctx)
    if job["status"] == "completed":
        return job["result"]
    if job["status"] == "failed":
        raise RuntimeError(job["error"])
    return _job_view(job)


def _run_overview(run_id: str, top_n: int = 10) -> Dict[str, Any]:
    """A finished run in a size that fits a chat: counts, settings, quality, largest communities."""
    res = _get(run_id)
    P, cfg, best = res.papers, res.config, res.best or {}
    n, n_in = len(P), len(P) + len(res.removed)
    clustered = int(P["community"].notna().sum())
    comms = _records(res.communities().head(max(1, min(50, top_n))))
    m = res.citation_metrics()
    comm = P["community"].astype("float").to_numpy()
    inside = sum(comm[i] == comm[j] for i, j in res.citation_pairs)  # NaN never equals NaN
    years = P["year"].dropna()
    weights = cfg.map_weights
    out: Dict[str, Any] = {
        "run_id": run_id,
        "papers": {"records_read": n_in, "analysed": n, "removed": len(res.removed),
                   "in_communities": clustered, "in_communities_pct": round(100 * clustered / n, 1),
                   "years": [int(years.min()), int(years.max())] if len(years) else None},
        "settings": {"embedding_model": cfg.model_name,
                     "map": weights if weights else "text", "community_method": cfg.community_method,
                     "threshold": best.get("threshold"), "seed": cfg.seed},
        "quality": {"silhouette": _round(best.get("silhouette")), "sii": _round(best.get("sii")),
                    "communities": len(res.communities()), "citation_links": len(res.citation_pairs),
                    "within_community_citation_share":
                        round(float(inside) / len(res.citation_pairs), 4) if res.citation_pairs else None,
                    "main_communities": len(m) or None,
                    "mean_qi_main": _round(m["qi"].mean()) if len(m) else None,
                    "mean_mi_main": _round(m["mi"].mean()) if len(m) else None},
        "largest_communities": [
            {"community": c["community"], "label": c["label"], "papers": c["n_papers"],
             "top_terms": [t for t, _ in res.top_terms(c["community"], 8)],
             "qi": _round(c.get("qi")), "mi": _round(c.get("mi")),
             **{k: None if c.get(k) is None else int(c[k])
                for k in ("within_citations", "inward_citations", "outward_citations")}} for c in comms],
        "saved_in": str(_run_dir(run_id)),
        "next": "get_community for each main community, then save_community_labels, then build_report.",
    }
    if len(res.removed):
        out["papers"]["removed_because"] = res.removed["reason"].value_counts().to_dict()
    note = citation_note(cfg.model_name)
    if note:
        out["settings"]["citation_independence_warning"] = note
    return out


def _records(df: pd.DataFrame) -> List[Dict[str, Any]]:
    return json.loads(df.to_json(orient="records"))  # plain Python numbers, NaN as None


def _round(v: Any) -> Any:
    return round(float(v), 4) if isinstance(v, float) else v


def _paper_dict(row: pd.Series, abstract_chars: int) -> Dict[str, Any]:
    d = {
        "paper_id": int(row.name),
        "title": row["title"],
        "year": None if pd.isna(row["year"]) else int(row["year"]),
        "cited_by": int(row["cited_by"]),
        "authors": None if pd.isna(row["authors"]) else str(row["authors"])[:200],
        "source": None if pd.isna(row["source"]) else str(row["source"]),
        "eigen_centrality": round(float(row["eigen_centrality"]), 4),
    }
    if "local_citations" in row and pd.notna(row.get("local_citations")):
        d["local_citations"] = int(row["local_citations"])
    if abstract_chars > 0:
        a = row["abstract"]
        d["abstract"] = a if len(a) <= abstract_chars else a[:abstract_chars] + "..."
    return d


# ---------------------------------------------------------------------------
@_tool
def run_s3_analysis(
    csv_path: str,
    start_year: Optional[int] = None,
    end_year: Optional[int] = None,
    seed: int = 42,
    rerun: bool = False,
    threshold: Optional[float] = None,
    community_method: str = "leiden",
    embedding_model: str = "mpnet",
    remove_duplicates: bool = True,
    map_relations: str = "text",
    strict_citations: bool = False,
    significant_ties_only: bool = False,
) -> Dict[str, Any]:
    """Run the S3 pipeline on a Scopus CSV/Excel export (needs Title and Abstract;
    Year, Cited by, Authors, Author Keywords, References and EID are used if present).

    Follows the published S3 method: embeds Title+Abstract (all-mpnet-base-v2), builds
    the time-ordered S3 graph, scans thresholds 0.75-0.85 and keeps the Leiden (directed
    modularity) partition with the highest SII (silhouette x retained papers).
    Set threshold (e.g. 0.78) to reproduce a published run, or community_method="louvain"
    to reproduce the S3 web app. embedding_model is a key from list_embedding_models or
    any sentence-transformers model name (ask the user first; default mpnet). Records
    without title and abstract are dropped and duplicates (same DOI/EID/text, or S3 >= 0.98)
    are removed unless remove_duplicates=False. map_relations chooses the map, and every
    answer and report follows it: "text" (default; S3 text similarity, the published method),
    "hybrid" when the user asks for a hybrid map (screens text plus each citation relation at
    5-40% weight, as compare_maps does, and uses the best hybrid if it raises both silhouette and
    QI, else text), or a specific hybrid the user names: "text+coupling", "text+cocitation",
    "text+direct" (75%/25%) or weights such as "s3=0.8,coupling=0.2". strict_citations=True
    stops short titles such as "Introduction" from matching unrelated references.
    significant_ties_only=True keeps only coupling, co-citation and co-authorship ties that are
    significant under a degree-preserving null model (in the map and Q35-Q37). Can take several minutes
    for thousands of papers the first time (embeddings are cached afterwards), longer than many
    chat apps wait: prefer start_s3_run, the same run in the background.

    Returns a run_id plus a summary: best threshold, communities, outlier count.
    """
    p, run_id, cfg = _plan_run(csv_path, start_year, end_year, seed, threshold, community_method,
                               embedding_model, remove_duplicates, map_relations, strict_citations,
                               significant_ties_only)
    if not rerun and _is_saved(run_id):
        res = _get(run_id)
    else:
        job = _JOBS.busy()
        if job:  # two runs at once would share the global random seeds
            raise ValueError(f"A background run is in progress ({job['job_id']}). Use start_s3_run, "
                             "which queues this one after it.")
        _compute(p, run_id, cfg, False)  # stdout is the MCP channel: no progress bar
        res = _RUNS[run_id]
    out = {"run_id": run_id, "embedding_model": res.config.model_name, **res.summary()}
    if len(res.removed):
        out["removed_records"] = res.removed["reason"].value_counts().to_dict()
    note = citation_note(res.config.model_name)
    if note:
        out["citation_independence_warning"] = note
    return {**out, **_usage_question()}


@_tool
def start_s3_run(
    csv_path: str,
    start_year: Optional[int] = None,
    end_year: Optional[int] = None,
    seed: int = 42,
    rerun: bool = False,
    threshold: Optional[float] = None,
    community_method: str = "leiden",
    embedding_model: str = "mpnet",
    remove_duplicates: bool = True,
    map_relations: str = "text",
    strict_citations: bool = False,
    significant_ties_only: bool = False,
) -> Dict[str, Any]:
    """Start an S3 run on a Scopus CSV/Excel export in the background and return a job_id at once,
    so no chat time limit applies, also when the embedding model still has to be downloaded. Same
    options, method and run_id as run_s3_analysis (its description explains the options). Then call
    get_run_status(job_id) until the status is completed, failed or cancelled. Runs are done one
    at a time; a second start waits in the queue. If the run was already saved, status is
    "completed" straight away and there is no job: use the run_id (rerun=True computes it again)."""
    p, run_id, cfg = _plan_run(csv_path, start_year, end_year, seed, threshold, community_method,
                               embedding_model, remove_duplicates, map_relations, strict_citations,
                               significant_ties_only)
    if not rerun and _is_saved(run_id):
        return {"status": "completed", "already_saved": True, **_run_overview(run_id)}
    job = _JOBS.start(run_id, lambda progress: _compute(p, run_id, cfg, progress), {"input": p.name})
    return {**_job_view(job), **_usage_question()}


@_tool
def set_usage_counting(allow: bool) -> Dict[str, Any]:
    """Store the user's own answer to usage_question: may S3 count their finished runs? Call it only
    after the user has answered in this chat; allow=True only if they clearly said yes. Off until
    then. Also use it when the user asks to switch the counting on or off."""
    return {"counting": bool(count_usage(allow)), "what_is_sent": WHAT_IS_SENT}


@_tool
async def get_run_status(job_id: Optional[str] = None, wait_seconds: float = 20,
                         top_n_communities: int = 10, ctx: Optional[Context] = None) -> Dict[str, Any]:
    """Progress of a background job (start_s3_run, or compare_maps, enrich_citations and
    extract_triples when they return a job_id): status (queued, running, completed, failed,
    cancelled), stage, progress_pct and progress_bar, a text bar to show the user as it is, on its
    own line, after every check. Waits up to wait_seconds (at most 45) for the job to finish
    before answering, so you can call it again straight away while the status is queued or running.
    A completed S3 run returns a compact overview: papers in and out, settings, silhouette and SII,
    QI and MI, and the top_n_communities largest communities with their terms; another completed job
    returns its result. Without job_id: the latest job (e.g. in a new chat)."""
    import asyncio
    if job_id is None:
        jobs = _JOBS.all()
        if not jobs:
            raise ValueError("No background jobs yet. Start a run with start_s3_run, or see list_runs.")
        job_id = jobs[0]["job_id"]
    job = await _wait(job_id, wait_seconds, ctx)
    out = _job_view(job)
    if job["status"] == "completed":
        if job.get("kind", "run") == "run":
            out.update(await asyncio.to_thread(_run_overview, job["run_id"], top_n_communities))
        else:
            out["result"] = job["result"]
    return out


@_tool
def cancel_run(job_id: str) -> Dict[str, Any]:
    """Stop a background job (an S3 run, or a map comparison, citation lookup or triple extraction
    with a job_id). A waiting job stops at once; a running one at its next step (usually seconds; a
    model download or one batch of triples finishes first). A cancelled job changes no saved run;
    downloaded references and extracted batches are reused next time. A finished job is not changed."""
    return _job_view(_JOBS.cancel(job_id))


@_tool
async def compare_maps(csv_path: Optional[str] = None, embedding_model: str = "mpnet",
                 start_year: Optional[int] = None, end_year: Optional[int] = None, seed: int = 42,
                 extended: bool = False, strict_citations: bool = False,
                 run_id: Optional[str] = None, ctx: Optional[Context] = None) -> Dict[str, Any]:
    """Before the full analysis: which map should S3 use for this corpus? Compares the text map
    (the published method) with text plus bibliographic coupling, co-citation or direct citation at
    5%, 10%, ... 40% weight; citations count only for pairs already close in content (the text
    floor). extended=True adds the same grid without the floor. 20% of the in-corpus citation
    links are hidden while the maps are built; each map is scored on the hidden links inside its
    communities (gain over random communities of the same sizes), on text coherence (TCI gain over
    random), stability (ARI across seeds and 90% samples) and coverage. A rule fixed in advance
    recommends a map. Show the user the table and the recommendation, then pass the chosen map to
    run_s3_analysis as map_relations. Returns the comparison, or
    a job_id if it takes longer than about 20 seconds: then use get_run_status. Embeddings are cached
    for the run.
    With run_id instead of csv_path, compares on that run's papers and citation links: use this
    after enrich_citations, so the comparison uses the exact Scopus reference lists."""
    if run_id:
        _get(run_id)  # a clear error now if it does not exist
        key = f"compare|{run_id}|{extended}"

        def work(progress: Callable[[str, float], None]) -> Dict[str, Any]:
            res = _get(run_id)
            ch = res.compare_maps(extended=extended, refresh=True, progress=progress)
            res.save(_run_dir(run_id))
            return _comparison(ch)
    else:
        if not csv_path:
            raise ValueError("Give csv_path, or run_id for an existing run.")
        p = Path(csv_path).expanduser()
        if not p.exists():
            raise ValueError(f"File not found: {p}")
        cfg = S3Config(start_year=start_year, end_year=end_year, seed=seed, cache_dir=str(HOME / "_cache"),
                       model_name=embedding_model, citation_match="strict" if strict_citations else "lenient")
        key = (f"compare|{p.resolve()}|{p.stat().st_size}|{embedding_model}|{start_year}|{end_year}|{seed}|"
               f"{extended}|{strict_citations}")

        def work(progress: Callable[[str, float], None]) -> Dict[str, Any]:
            from .mapchoice import compare_maps as _compare
            return _comparison(_compare(p, cfg, extended=extended, progress=progress))
    return await _result_or_job(_JOBS.start(run_id, work, kind="compare_maps", key=key), ctx)


def _comparison(ch: Dict[str, Any]) -> Dict[str, Any]:
    t = ch["table"].drop(columns=["weights", "significant ties"], errors="ignore").round(4)
    w = ch["weights"]
    # pass the exact weights, e.g. "s3=0.8,coupling=0.2", or "text"
    map_arg = "text" if not w else ",".join(f"{k}={v:g}" for k, v in w.items())
    return {"table": json.loads(t.to_json(orient="records")), "recommended": ch["recommended"],
            "map_relations": map_arg, "significant_ties_only": ch["backbone"],
            "reasons": ch["reasons"], "rule": ch["rule"], "skipped": ch["skipped"],
            "citation_links": ch["n_links"], "hidden_links": ch["n_heldout"]}


@_tool
def list_embedding_models() -> List[Dict[str, Any]]:
    """Embedding models the user can choose for run_s3_analysis (key, model, kind, max tokens,
    description). Default: mpnet, the model used in the published S3 paper."""
    from .models import model_table
    return model_table()


@_tool
def download_embedding_model(embedding_model: str = "mpnet") -> Dict[str, Any]:
    """Download an embedding model from HuggingFace (or find it in the local cache) and check it
    loads, before run_s3_analysis (start_s3_run downloads the model itself). Use it when the user picks a model other than mpnet (e.g.
    multilingual, about 1.1 GB): the first download can take minutes. If it fails, show the user
    the error's steps, in particular the Terminal command `uvx --from s3-bibliometric s3bib
    download-model <key>`, which downloads the model without the chat's time limit."""
    import time
    from .models import download_model
    t = time.time()
    try:
        full = download_model(embedding_model)
    except RuntimeError as ex:
        return {"ok": False, "model": embedding_model, "error": str(ex)}
    return {"ok": True, "model": full, "seconds": round(time.time() - t, 1)}


@_tool
async def enrich_citations(run_id: str, ctx: Optional[Context] = None) -> Dict[str, Any]:
    """Exact, complete reference lists from the Scopus Abstract Retrieval API, for every paper of
    the run (by EID). The in-corpus citation links become exact, and bibliographic coupling uses
    the cited Scopus IDs instead of the exported References text (which can be truncated or
    missing). If the run's map uses citation relations (or was chosen with map_relations="hybrid"),
    the map and communities are rebuilt and saved labels are dropped: label the communities after
    this step. Reads SCOPUS_API_KEY (and optional SCOPUS_INST_TOKEN) from this server's environment;
    needs Scopus entitlement (institution network or token). About 0.2 s per paper; cached.
    Returns the result, or a job_id if it takes longer than about 20 seconds: then use get_run_status."""
    _get(run_id)  # a clear error now if it does not exist

    def work(progress: Callable[[str, float], None]) -> Dict[str, Any]:
        from .scopus import ScopusAccessError, enrich_citations as _enrich
        res = S3Result.load(_run_dir(run_id))  # a copy, so that a cancelled job changes nothing
        try:
            stats = _enrich(res, cache_dir=str(HOME / "_scopus"), progress=progress)
        except ScopusAccessError as e:
            return {"ok": False, "error": str(e),
                    "how_to_fix": "Add SCOPUS_API_KEY (and SCOPUS_INST_TOKEN if needed) to the env "
                                  "section of this MCP server's configuration, then restart the app."}
        now = _get(run_id)  # labels or triples saved in the chat while the job was running
        if not stats["map_rebuilt"]:
            res.labels = dict(now.labels)
        res.triples, res.triples_done = now.triples, now.triples_done
        res.save(_run_dir(run_id))
        _RUNS[run_id] = res
        return {"ok": True, **stats}
    return await _result_or_job(
        _JOBS.start(run_id, work, kind="enrich_citations", key=f"enrich|{run_id}"), ctx)


@_tool
def list_runs() -> List[Dict[str, Any]]:
    """List saved S3 runs (run_id, number of papers, best threshold, labels saved?)."""
    out = []
    if HOME.exists():
        for d in sorted(HOME.iterdir()):
            f = d / "run.json"
            if f.exists():
                meta = json.loads(f.read_text())
                out.append({"run_id": d.name, "best": meta.get("best"),
                            "has_labels": bool(meta.get("labels"))})
    return out


@_tool
def get_threshold_scan(run_id: str) -> List[Dict[str, Any]]:
    """Threshold scan table: threshold, silhouette, clustered papers, SII,
    number of communities and edges. The best threshold maximises SII."""
    return _get(run_id).scan


@_tool
def list_communities(run_id: str, min_size: int = 2) -> List[Dict[str, Any]]:
    """All communities (largest first) with size, citations, year span, saved label,
    and QI/MI citation metrics when References were available."""
    df = _get(run_id).communities(min_size=min_size)
    return json.loads(df.to_json(orient="records"))


@_tool
def get_community(
    run_id: str,
    community_id: int,
    max_papers: int = 12,
    abstract_chars: int = 900,
) -> Dict[str, Any]:
    """Details for one community, to interpret or label it: the most central papers
    (eigenvector centrality, then citations) with abstracts, top author keywords and
    top TF-IDF terms. citation_flows (main communities, when References were available): within
    the community, inward and outward from/to the rest of the corpus, local (within + inward) and
    global (Scopus "Cited by"). Set abstract_chars=0 to return titles only."""
    res = _get(run_id)
    papers = res.community_papers(community_id, n=max_papers)
    if papers.empty:
        raise ValueError(f"Community {community_id} not found in run {run_id}.")
    info = res.communities(min_size=1)
    info = info[info["community"] == community_id]
    m = res.citation_metrics()
    m = m[m["community"] == community_id] if len(m) else m
    flows = _records(m[["within_citations", "inward_citations", "outward_citations",
                        "local_citations", "global_citations"]])[0] if len(m) else None
    return {
        "community": community_id,
        "label": res.labels.get(community_id, ""),
        "stats": json.loads(info.to_json(orient="records"))[0] if len(info) else {},
        "citation_flows": flows,
        "top_keywords": res.top_keywords(community_id),
        "top_terms": res.top_terms(community_id),
        "central_papers": [_paper_dict(r, abstract_chars) for _, r in papers.iterrows()],
    }


@_tool
def get_outliers(run_id: str, limit: int = 20) -> List[Dict[str, Any]]:
    """Papers with no S3 link above the chosen threshold (the "irrelevant" set),
    most cited first, with their nearest similarity and suggested community."""
    res = _get(run_id)
    out = []
    for _, r in res.outliers().head(limit).iterrows():
        d = _paper_dict(r, 300)
        d["nearest_similarity"] = None if pd.isna(r["nearest_similarity"]) else round(float(r["nearest_similarity"]), 3)
        d["suggested_community"] = None if pd.isna(r["suggested_community"]) else int(r["suggested_community"])
        out.append(d)
    return out


@_tool
def get_citation_structure(run_id: str) -> Dict[str, Any]:
    """In-corpus citation flows between the largest communities (rows cite columns),
    plus QI (within-community citations / size) and MI (share of field citations).
    Needs References and EID columns in the export."""
    res = _get(run_id)
    if not res.citation_pairs:
        return {"available": False,
                "reason": "No in-corpus citations found (export needs References and EID)."}
    C = res.citation_matrix()
    return {"available": True,
            "n_citation_links": len(res.citation_pairs),
            "community_ids": [int(c) for c in C.index],
            "matrix": C.values.tolist(),
            "metrics": json.loads(res.citation_metrics().to_json(orient="records"))}


@_tool
def get_knowledge_tree(run_id: str, window_years: int = 5, n_communities: int = 15,
                       min_links: int = 2) -> Dict[str, Any]:
    """Knowledge tree: papers per community in each time window, and links from earlier to
    later windows weighted by citations and by S3 similarity links. Use it to describe how
    communities emerged, which earlier work each one builds on, and where knowledge flowed."""
    kt = _get(run_id).knowledge_tree(window_years, n_communities)
    links = kt["links"]
    if not links.empty:
        links = links[(links["citations"] + links["similarity_links"]) >= min_links]
    return {"windows": kt["windows"], "citation_source": kt.get("citation_source"),
            "nodes": json.loads(kt["nodes"].to_json(orient="records")),
            "links": json.loads(links.sort_values(["from_window", "to_window"]).to_json(orient="records"))}


@_tool
def search_papers(run_id: str, query: str, top_k: int = 10) -> List[Dict[str, Any]]:
    """Semantic search over the run's papers (same embedding model as S3)."""
    res = _get(run_id)
    hits = res.search(query, top_k)
    out = []
    for _, r in hits.iterrows():
        d = _paper_dict(r, 300)
        d["score"] = round(float(r["score"]), 4)
        d["community"] = None if pd.isna(r["community"]) else int(r["community"])
        out.append(d)
    return out


@_tool
def save_community_labels(run_id: str, labels: Dict[str, str]) -> Dict[str, Any]:
    """Store short topic labels for communities, e.g. {"0": "Open innovation", "1": "..."}.
    Labels are saved with the run and included in exports."""
    res = _get(run_id)
    for k, v in labels.items():
        res.labels[int(k)] = v.strip()
    res.save(_run_dir(run_id))
    return {"saved": len(labels), "labels": {str(k): v for k, v in sorted(res.labels.items())}}


@_tool
def export_results(run_id: str, output_dir: Optional[str] = None) -> Dict[str, str]:
    """Write CSV outputs (papers with community + label, community table, threshold
    scan, citation matrix) to output_dir (default: the run folder)."""
    res = _get(run_id)
    return res.export(output_dir or (_run_dir(run_id) / "export"))


@_tool
def export_networks(run_id: str, output_dir: Optional[str] = None) -> Dict[str, Any]:
    """Export the networks behind S3 at three levels: one-mode (papers tied by S3 similarity
    and/or citations), two-mode (papers + authors, keywords, journals, institutions,
    countries, funders or references) and a knowledge graph (all node and tie types together,
    with communities as nodes). Writes node/edge CSVs (Neo4j, igraph) and GraphML (Gephi)
    to output_dir (default: the run folder) and returns the files and a summary of what
    each network contains."""
    res = _get(run_id)
    files = res.export_networks(output_dir or (_run_dir(run_id) / "networks"))
    return {"summary": json.loads(res.networks().to_json(orient="records")), "files": files}


@_tool
def list_questions(run_id: str, include_prediction: bool = False, level: int = 2) -> List[Dict[str, Any]]:
    """The ranked research questions of the S3 method, in three levels:
    level 1 = the published S3 method (text similarity map; each question says whether it is
    in the S3 paper or an extension), level 2 (default) = + two-mode networks and knowledge
    graph (authors, institutions, journals, funders, layer overlap, homophily, citation
    direction), level 3 = + prediction (link prediction Q24-Q29, GNNs Q30-Q34; only when the
    user asks; include_prediction=True is the same as level 3). Shows priority and whether
    this dataset has the columns each question needs."""
    t = _get(run_id).questions(prediction=True if include_prediction else None,
                               level=3 if include_prediction else level)
    return json.loads(t.to_json(orient="records"))


@_tool
def answer_question(run_id: str, question_id: str, max_rows: int = 20,
                    prediction: bool = False) -> Dict[str, Any]:
    """Answer one ranked question, e.g. "Q8" (foundational papers) or "Q21"
    (interdisciplinarity). Returns findings (plain sentences) and result tables.
    The prediction questions Q24-Q34 are off unless prediction=True (only when the user
    asks for prediction)."""
    return _get(run_id).answer(question_id, prediction=prediction or None).to_dict(max_rows=max_rows)


@_tool
def build_report(run_id: str, output_path: Optional[str] = None,
                 title: Optional[str] = None, prediction: bool = False, level: int = 2,
                 layout: str = "review") -> Dict[str, str]:
    """Write one self-contained HTML report. layout="review" (default) is organised for a
    literature review: a one-page brief, scope (records in and out), one card per theme
    (what it is about, papers to read first, growth, links to other themes), how themes
    connect, evolution, research agenda (gaps) and a methods appendix, with RIS/BibTeX reading
    lists and a methods paragraph to download. layout="questions" lists every question.
    level: 1 = the published S3 method, 2 = + two-mode and knowledge graph (default),
    3 = + prediction (prediction=True is the same; a few minutes more). Default path: the run folder."""
    res = _get(run_id)
    p = res.report(output_path or (_run_dir(run_id) / "s3_report.html"), title,
                   prediction=True if prediction else None, level=3 if prediction else level, layout=layout)
    return {"report": str(p)}


# ---------------------------------------------------------------------------
# knowledge-graph triples
# ---------------------------------------------------------------------------
@_tool
def add_triples(run_id: str, path: str) -> Dict[str, Any]:
    """Add knowledge-graph triples from a file (CSV, Excel, JSON or JSON lines) to a run. Columns:
    paper_id (EID, DOI or title), subject, relation, object (optional: subject_type, object_type,
    evidence). Paper relations: USES_METHOD, USES_DATA, USES_THEORY, STUDIES, STUDIED_IN,
    IN_INDUSTRY, AT_LEVEL (subject "PAPER"); findings between constructs: INCREASES, DECREASES,
    NO_EFFECT_ON, MODERATES, MEDIATES, ASSOCIATED_WITH. The triples join the knowledge graph and
    answer Q39 (methods, data, theories per theme) and Q40 (findings, contested relations)."""
    res = _get(run_id)
    p = Path(path).expanduser()
    if not p.exists():
        raise ValueError(f"File not found: {p}")
    report = res.add_triples(p)
    res.save(_run_dir(run_id))
    return report


@_tool
def triple_extraction_options() -> Dict[str, Any]:
    """Which ways of extracting triples work on this computer: "claude-code" (the user's Claude
    plan via the Claude Code command line), "codex" (the user's ChatGPT plan via the Codex command
    line), "anthropic" / "openai" (API keys in this server's environment), and always "chat" (you
    extract them yourself with next_triple_batch and save_triples). Ask the user which to use."""
    from .triples import available_backends
    return {**available_backends(), "chat": "ready: you extract the triples in this conversation"}


@_tool
async def extract_triples(run_id: str, backend: str = "claude-code", model: Optional[str] = None,
                          batch_size: int = 15, max_papers: Optional[int] = None,
                          ctx: Optional[Context] = None) -> Dict[str, Any]:
    """Extract triples (methods, data, theories, constructs, settings, findings) from the titles and
    abstracts of a run with "claude-code", "codex", "anthropic" or "openai" (see
    triple_extraction_options), batch by batch, and add them to the run. Answers are
    cached, so a repeated or interrupted run resumes. Large corpora take a while: tell the user the
    number of papers first, or test with max_papers=30. Returns the result, or a job_id if it takes
    longer than about 20 seconds: then use get_run_status."""
    _get(run_id)  # a clear error now if it does not exist

    def work(progress: Callable[[str, float], None]) -> Dict[str, Any]:
        res = _get(run_id)
        out = res.extract_triples(backend, model, batch_size, max_papers, progress)
        res.save(_run_dir(run_id))
        return out
    key = f"triples|{run_id}|{backend}|{model}|{batch_size}|{max_papers}"
    return await _result_or_job(_JOBS.start(run_id, work, kind="extract_triples", key=key), ctx)


@_tool
def next_triple_batch(run_id: str, batch_size: int = 15) -> Dict[str, Any]:
    """In-chat extraction, step 1: the next papers without triples (id, title, abstract), the
    extraction instructions, and the progress so far. Extract the triples yourself, following the
    instructions, then call save_triples with this batch's paper ids. Repeat until done is true,
    telling the user the progress after each batch."""
    from .triples import next_batch
    return next_batch(_get(run_id), batch_size)


@_tool
def save_triples(run_id: str, paper_ids: List[str], triples: List[Dict[str, Any]]) -> Dict[str, Any]:
    """In-chat extraction, step 2: save the triples you extracted for one batch (each with
    paper_id, subject, subject_type, relation, object, object_type, evidence) and mark the batch's
    papers done, including papers with nothing to extract. Returns the progress message to show the
    user, e.g. "Saved 42 triples. 60 of 800 papers done (8%)"."""
    from .triples import save_chat_batch
    res = _get(run_id)
    out = save_chat_batch(res, triples, paper_ids)
    res.save(_run_dir(run_id))
    return out


@mcp.prompt()
def s3_triples(run_id: str) -> str:
    """Build the knowledge graph of methods, data, theories and findings for a run."""
    return (
        f"Add knowledge-graph triples to S3 run '{run_id}'. Call triple_extraction_options and ask me "
        "which route to use (my Claude or ChatGPT plan, an API key, or you in this chat). If I have a "
        "triples file, use add_triples instead. For claude-code, codex, anthropic or openai, call "
        "extract_triples (try max_papers=30 first and show me the result; if it returns a job_id, follow it "
        "with get_run_status and show me the progress bar). For the chat route, loop: "
        "next_triple_batch, extract the triples exactly as its instructions say, save_triples with the "
        "batch's paper_ids, and after every batch tell me the progress message in one line. When done, "
        "answer_question Q39 and Q40 and summarise the methods per theme and the contested findings."
    )


@mcp.prompt()
def s3_guided(run_id: str) -> str:
    """Walk through the S3 research questions one stage at a time."""
    return (
        f"Guide me through the S3 analysis of run '{run_id}'. Call list_questions, then go "
        "stage by stage (1 Trust the map → 6 Interdisciplinarity). For each available "
        "question, call answer_question and explain the result in 2-4 sentences in plain "
        "language, quoting the key numbers and paper titles. Label communities first "
        "(get_community + save_community_labels) so later answers use the labels. After "
        "each stage, ask whether to continue. At the end, call build_report."
    )


@mcp.prompt()
def s3_report(run_id: str) -> str:
    """Write an S3 intellectual-structure report for a run."""
    return (
        f"Using the s3-bibliometric tools on run '{run_id}':\n"
        "1. Call list_communities and get_threshold_scan; report the chosen threshold, "
        "silhouette and SII, and how many papers were clustered vs. left as outliers.\n"
        "2. For each community with at least 2% of the clustered papers, call "
        "get_community and give it a 2-5 word label grounded in its central papers, "
        "keywords and terms. Save all labels with save_community_labels.\n"
        "3. Write a table: community, label, size, year span, total citations, QI/MI "
        "(if available), 2-3 defining papers (title, year).\n"
        "4. If get_citation_structure is available, describe which communities cite "
        "each other and which are isolated.\n"
        "5. Summarise the field's intellectual structure and research gaps in 3-5 "
        "paragraphs. Only state what the tool outputs support."
    )


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
