"""The opt-in usage counter: how many S3 runs were finished by people who agreed to be counted.

Off until the user says yes. Then every finished analysis downloads one tiny file from S3's own
GitHub repository, and GitHub counts the downloads. That number is public (the badge in the
README); it is a minimum, because GitHub counts runs close together on one computer as one. Nothing about the user, the file, the papers or the settings is sent; as with any
download, GitHub sees the computer's internet address. S3's authors see only the total.

    s3bib.count_usage(True)     # count my runs from now on
    s3bib.count_usage(False)    # do not (the default)
    s3bib.count_usage()         # True, False, or None when not decided yet

The answer is kept in ~/s3bib_runs/_usage.json ($S3BIB_HOME). The environment variables
DO_NOT_TRACK=1 and S3BIB_COUNT_USAGE=0 switch it off whatever the file says.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import threading
from pathlib import Path
from typing import Any, Dict, Optional

COUNTER_URL = "https://github.com/AI-Growth-Lab/s3-bibliometric/releases/download/usage-counter/run.txt"
WHAT_IS_SENT = ("Only that one S3 run finished: S3 downloads a tiny file from its GitHub page and GitHub counts "
                "it. No name, file, papers or settings are sent. Like any website, GitHub sees the computer's "
                "internet address; S3's authors see only the total number.")
log = logging.getLogger("s3bib")


def _file() -> Path:
    return Path(os.environ.get("S3BIB_HOME", "~/s3bib_runs")).expanduser() / "_usage.json"


def _read() -> Dict[str, Any]:
    try:
        d = json.loads(_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(**changes: Any) -> None:
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({**_read(), **changes}), encoding="utf-8")


def _env(name: str) -> str:
    return os.environ.get(name, "").strip().lower()


def count_usage(allow: Optional[bool] = None) -> Optional[bool]:
    """Say whether S3 may count your finished runs (True or False); without an argument, the
    current answer, None when not decided yet. See s3bib.usage for what is sent."""
    if allow is not None:
        _write(count=bool(allow))
    if _env("DO_NOT_TRACK") not in ("", "0", "false") or _env("S3BIB_COUNT_USAGE") in ("0", "false", "no", "off"):
        return False
    if _env("S3BIB_COUNT_USAGE") in ("1", "true", "yes", "on"):
        return True
    answer = _read().get("count")
    return answer if isinstance(answer, bool) else None


def _send(url: str) -> None:
    try:
        import ssl
        import urllib.request
        try:
            import certifi
            context = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            context = ssl.create_default_context()
        # urllib and not requests: requests would add a GitHub login from the user's ~/.netrc
        req = urllib.request.Request(url, headers={"User-Agent": "s3-bibliometric"})
        with urllib.request.urlopen(req, timeout=5, context=context) as r:
            r.read(1000)
    except Exception as ex:  # offline, blocked: the analysis does not depend on it
        log.debug("Usage counter not reached: %s", ex)


def count_run() -> Optional[threading.Thread]:
    """Count one finished run, only if the user agreed. Never delays or breaks the analysis."""
    if count_usage() is not True:
        return None
    t = threading.Thread(target=_send, args=(COUNTER_URL,), name="s3bib-usage")
    t.start()
    return t


def hint() -> None:
    """In Python, R and notebooks: mention the counter once, if the user has not decided."""
    if count_usage() is None and not _read().get("hinted"):
        try:
            _write(hinted=True)
        except OSError:
            return
        print("S3 is free. May it count your finished runs, so its authors can show that it is used? It is off "
              "unless you run s3bib.count_usage(True), or s3_count_usage(TRUE) in R. " + WHAT_IS_SENT,
              file=sys.stderr)
