"""The opt-in usage counter: nothing is sent without a yes, one request per finished run with it.
A local web server stands in for GitHub, so the public number is not touched."""
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import numpy as np
import pytest

import s3bib
from s3bib import cli, pipeline, usage

DATA = Path(__file__).parent / "data"
CSV = DATA / "openalex_sample.csv"


@pytest.fixture
def requests_seen(monkeypatch, tmp_path):
    """The requests S3 makes; a new user (own empty folder, no answer yet)."""
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            seen.append((self.path, dict(self.headers)))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *args):
            pass
    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(usage, "COUNTER_URL", f"http://127.0.0.1:{server.server_port}/run.txt")
    monkeypatch.setenv("S3BIB_HOME", str(tmp_path / "home"))
    monkeypatch.delenv("S3BIB_COUNT_USAGE", raising=False)
    monkeypatch.delenv("DO_NOT_TRACK", raising=False)
    z = np.load(DATA / "openalex_sample_mpnet.npz")
    lut = dict(zip(z["text"].tolist(), z["emb"]))
    monkeypatch.setattr(pipeline, "embed_texts", lambda texts, *a, **k: np.array([lut[t] for t in texts]))
    yield seen
    server.shutdown()


def run(**kw):
    s3bib.run_s3(CSV, **{"progress": False, **kw})
    for t in threading.enumerate():
        if t.name == "s3bib-usage":
            t.join(10)


def test_nothing_is_sent_without_a_yes(requests_seen, monkeypatch):
    assert s3bib.count_usage() is None
    run()
    assert s3bib.count_usage(False) is False
    run()
    s3bib.count_usage(True)
    monkeypatch.setenv("DO_NOT_TRACK", "1")
    assert s3bib.count_usage() is False
    run()
    assert requests_seen == []


def test_one_request_per_finished_run_and_nothing_about_it(requests_seen):
    assert s3bib.count_usage(True) is True
    run()
    run()
    with pytest.raises(ZeroDivisionError):  # an unfinished run is not counted
        run(progress=lambda stage, fraction: 1 / 0)
    assert [path for path, _ in requests_seen] == ["/run.txt"] * 2
    headers = requests_seen[0][1]
    assert headers["User-Agent"] == "s3-bibliometric"
    assert set(headers) <= {"User-Agent", "Host", "Connection", "Accept-Encoding"}


def test_unreachable_counter_does_not_matter(requests_seen, monkeypatch):
    s3bib.count_usage(True)
    monkeypatch.setattr(usage, "COUNTER_URL", "http://127.0.0.1:9/run.txt")
    run()


def test_python_users_are_told_once(requests_seen, capsys):
    run(progress=None)
    run(progress=None)
    err = capsys.readouterr().err
    assert err.count("s3bib.count_usage(True)") == 1 and "s3_count_usage(TRUE)" in err
    assert requests_seen == []


def test_terminal_asks_once_and_enter_means_no(requests_seen, monkeypatch, capsys):
    asked = []
    monkeypatch.setattr("builtins.input", lambda q: asked.append(q) or "")
    cli._ask_usage()
    cli._ask_usage()
    assert len(asked) == 1 and s3bib.count_usage() is False
    cli.main(["count-usage", "on"])
    assert "On:" in capsys.readouterr().out and s3bib.count_usage() is True
    cli.main(["count-usage", "off"])
    assert s3bib.count_usage() is False
