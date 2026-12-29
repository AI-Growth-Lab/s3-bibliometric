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


def with_server(home, scenario):
    """Start the server as a chat app does and run scenario(call)."""
    async def main():
        env = {**os.environ, "S3BIB_HOME": str(home), "HF_HUB_OFFLINE": "1"}
        params = StdioServerParameters(command=sys.executable, args=["-m", "s3bib.mcp_server"], env=env)
        async with stdio_client(params) as (r, w), ClientSession(r, w) as session:
            await session.initialize()

            async def call(tool, **args):
                res = await session.call_tool(tool, args)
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


def test_warning_for_models_trained_on_citations():
    assert "not fully independent" in citation_note("specter")
    assert citation_note("allenai/specter2_base")
    assert not citation_note("mpnet") and not citation_note("multilingual")


def test_error_messages_reach_the_chat(home):
    async def scenario(call):
        return (await call("run_s3_analysis", csv_path=str(home / "missing.csv")),
                await call("start_s3_run", csv_path=str(home / "missing.csv")),
                await call("get_community", run_id="missing", community_id=0))
    a, b, c = with_server(home, scenario)
    assert "list_runs" in c["tool_error"]
    for r in (a, b):
        assert "File not found" in r["tool_error"]
