"""Background runs of the MCP server, through a real MCP client over stdio, on the real OpenAlex
sample. The server's embedding cache is filled with the sample's real mpnet embeddings, so no
model download is needed."""
import asyncio
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from s3bib import jobs
from s3bib.models import DEFAULT_MODEL, citation_note
from s3bib.pipeline import load_papers

DATA = Path(__file__).parent / "data"
CSV = DATA / "openalex_sample.csv"


@pytest.fixture
def home(tmp_path):
    z = np.load(DATA / "openalex_sample_mpnet.npz")
    lut = dict(zip(z["text"].tolist(), z["emb"]))
    df = load_papers(CSV, drop_empty=False)
    texts = df.loc[(df["title"] != "") | (df["abstract"] != ""), "text"].tolist()
    h = hashlib.sha1((DEFAULT_MODEL + "\x00" + "\x00".join(texts)).encode("utf-8")).hexdigest()
    (tmp_path / "_cache").mkdir()
    np.save(tmp_path / "_cache" / f"{h}_emb.npy", np.array([lut[t] for t in texts]))
    return tmp_path


def with_server(home, scenario, **extra_env):
    """Start the server as a chat app does and run scenario(call)."""
    async def main():
        env = {**os.environ, "S3BIB_HOME": str(home), "HF_HUB_OFFLINE": "1", **extra_env}
        params = StdioServerParameters(command=sys.executable, args=["-m", "s3bib.mcp_server"], env=env)
        async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
            await session.initialize()

            async def call(tool, on_progress=None, **args):
                res = await session.call_tool(tool, args, progress_callback=on_progress)
                text = res.content[0].text if res.content else ""
                failed = getattr(res, "is_error", None) or getattr(res, "isError", None)
                return {"tool_error": text} if failed else json.loads(text)
            return await scenario(call)
    return asyncio.run(main())


async def finish(call, job_id):
    for _ in range(20):
        s = await call("get_run_status", job_id=job_id, wait_seconds=30)
        if s["status"] not in jobs.ACTIVE:
            return s
    raise AssertionError(f"still {s}")


def test_background_run_gives_the_same_result_as_the_blocking_tool(home):
    async def scenario(call):
        t = time.time()
        job = await call("start_s3_run", csv_path=str(CSV))
        took = time.time() - t
        done = await finish(call, job["job_id"])
        latest = await call("get_run_status")
        again = await call("start_s3_run", csv_path=str(CSV))
        blocking = await call("run_s3_analysis", csv_path=str(CSV), rerun=True)
        first = await call("get_community", run_id=done["run_id"],
                           community_id=done["largest_communities"][0]["community"], max_papers=1)
        return job, took, done, latest, again, blocking, first

    job, took, done, latest, again, blocking, first = with_server(home, scenario)
    assert took < 5 and job["status"] in jobs.ACTIVE
    assert done["status"] == "completed" and done["progress_pct"] == 100
    assert latest["job_id"] == job["job_id"]
    assert again["already_saved"] and "job_id" not in again
    assert blocking["run_id"] == done["run_id"] == job["run_id"]
    assert done["settings"]["threshold"] == blocking["best_threshold"]["threshold"]
    assert done["quality"]["communities"] == blocking["n_communities"]
    assert done["papers"]["analysed"] == blocking["n_papers"]
    assert done["papers"]["records_read"] == done["papers"]["analysed"] + done["papers"]["removed"]
    assert [c["papers"] for c in done["largest_communities"]] == \
        [c["n_papers"] for c in blocking["communities"]][:10]
    assert "citation_independence_warning" not in done["settings"]
    assert len(json.dumps(done)) < 8000  # small enough for a chat
    f = first["citation_flows"]
    assert f["local_citations"] == f["within_citations"] + f["inward_citations"]


def test_cancel_queue_and_failure(home, tmp_path):
    bad = tmp_path / "no_abstract.csv"  # the real sample without its Abstract column
    import pandas as pd
    pd.read_csv(CSV).drop(columns=["Abstract"]).to_csv(bad, index=False)

    async def scenario(call):
        running = await call("start_s3_run", csv_path=str(CSV), map_relations="hybrid")
        same = await call("start_s3_run", csv_path=str(CSV), map_relations="hybrid")
        waiting = await call("start_s3_run", csv_path=str(CSV), seed=7)
        blocked = await call("run_s3_analysis", csv_path=str(CSV), seed=8)
        waiting = await call("cancel_run", job_id=waiting["job_id"])
        await call("cancel_run", job_id=running["job_id"])
        stopped = await finish(call, running["job_id"])
        failed = await finish(call, (await call("start_s3_run", csv_path=str(bad)))["job_id"])
        after = await finish(call, (await call("start_s3_run", csv_path=str(CSV)))["job_id"])
        unknown = await call("get_run_status", job_id="../run")
        return running, same, waiting, blocked, stopped, failed, after, unknown, await call("cancel_run", job_id=after["job_id"])

    running, same, waiting, blocked, stopped, failed, after, unknown, late = with_server(home, scenario)
    assert same["job_id"] == running["job_id"]  # a repeated start does not run twice
    assert waiting["status"] == "cancelled"
    assert "start_s3_run" in blocked["tool_error"]
    assert stopped["status"] == "cancelled" and stopped["progress_pct"] < 100
    assert not (home / stopped["run_id"] / "run.json").exists()
    assert failed["status"] == "failed" and "Abstract" in failed["error"]
    assert after["status"] == "completed"  # the worker goes on after a cancel and a failure
    assert "Unknown job_id" in unknown["tool_error"]
    assert late["status"] == "completed"


def test_run_of_a_server_that_was_closed_is_reported(home):
    async def scenario(call):  # the server is closed while the run is on
        return await call("start_s3_run", csv_path=str(CSV), map_relations="hybrid")
    job = with_server(home, scenario)
    f = home / "_jobs" / f"{job['job_id']}.json"
    state = json.loads(f.read_text())
    assert state["status"] in jobs.ACTIVE
    state["updated"] -= jobs.STALE_AFTER + 1  # as if a minute had passed
    f.write_text(json.dumps(state))
    seen = jobs.Jobs(home / "_jobs").get(job["job_id"])
    assert seen["status"] == "failed" and "server stopped" in seen["error"]


def test_progress_bar_and_live_progress(home):
    seen = []

    async def heard(progress, total, message):
        seen.append((progress, total, message))

    async def scenario(call):
        job = await call("start_s3_run", csv_path=str(CSV), map_relations="hybrid")
        now = await call("get_run_status", job_id=job["job_id"], wait_seconds=1)
        for _ in range(10):
            end = await call("get_run_status", on_progress=heard, job_id=job["job_id"], wait_seconds=30)
            if end["status"] not in jobs.ACTIVE:
                break
        return job, now, end
    job, now, end = with_server(home, scenario)
    assert job["progress_bar"].startswith("░" * 20 + " 0%")
    assert now["progress_bar"].endswith(now["stage"]) and f" {now['progress_pct']}%" in now["progress_bar"]
    assert end["status"] == "completed" and "progress_bar" not in end
    pct = [p for p, _, _ in seen]
    assert pct == sorted(set(pct)) and pct[-1] == 100 and all(t == 100 for _, t, _ in seen)
    assert jobs.bar(45, "x") == "█" * 9 + "░" * 11 + " 45% · x"


def test_map_comparison_and_citation_lookup_as_jobs(home):
    async def scenario(call):
        run = await finish(call, (await call("start_s3_run", csv_path=str(CSV)))["job_id"])
        rid = run["run_id"]
        await call("save_community_labels", run_id=rid, labels={"0": "Absorptive capacity"})
        out = await call("compare_maps", run_id=rid)
        if "job_id" in out:  # slower than the 20 seconds it waits
            out = (await finish(call, out["job_id"]))["result"]
        latest = await call("get_run_status")
        no_key = await call("enrich_citations", run_id=rid)
        labels = [c["label"] for c in await call_list(call, rid)]
        return out, latest, no_key, labels, await call("compare_maps", run_id="missing")

    async def call_list(call, rid):
        return [(await call("get_community", run_id=rid, community_id=0, max_papers=1))]
    out, latest, no_key, labels, missing = with_server(home, scenario, SCOPUS_API_KEY="")
    assert out["recommended"] and out["table"] and out["map_relations"]
    assert latest["kind"] == "compare_maps" and latest["result"] == out
    assert no_key["ok"] is False and "SCOPUS_API_KEY" in no_key["how_to_fix"]
    assert labels == ["Absorptive capacity"]
    assert "Unknown run_id" in missing["tool_error"]


def test_warning_for_models_trained_on_citations():
    assert "not fully independent" in citation_note("specter")
    assert citation_note("allenai/specter2_base")
    assert not citation_note("mpnet") and not citation_note("multilingual")


def test_claude_asks_about_the_usage_counter_until_it_is_answered(home):
    async def scenario(call):
        first = await call("start_s3_run", csv_path=str(CSV))
        assert not (home / "_usage.json").exists()  # not decided for the user
        answer = await call("set_usage_counting", allow=False)
        await finish(call, first["job_id"])
        return first, answer, await call("start_s3_run", csv_path=str(CSV), seed=5)
    first, answer, second = with_server(home, scenario, S3BIB_COUNT_USAGE="")
    assert first["usage_question"].startswith("May S3 count")
    assert answer["counting"] is False and "usage_question" not in second
    assert json.loads((home / "_usage.json").read_text())["count"] is False


def test_error_messages_reach_the_chat(home):
    async def scenario(call):
        return (await call("run_s3_analysis", csv_path=str(home / "missing.csv")),
                await call("start_s3_run", csv_path=str(home / "missing.csv")),
                await call("get_community", run_id="missing", community_id=0))
    a, b, c = with_server(home, scenario)
    assert "list_runs" in c["tool_error"]
    for r in (a, b):
        assert "File not found" in r["tool_error"]
