"""Remote smoke check. Never put keys in URLs, argv or terminal output."""
import http.client
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

url = urlsplit(os.getenv("TY_URL", "http://127.0.0.1:18761"))
if url.scheme not in ("http", "https") or url.username or url.path not in ("", "/"):
    raise SystemExit("invalid gateway origin")
key = (Path(os.getenv("TY_HOME", Path.home() / ".ty-gateway")) / "gateway.key").read_text().strip()
client = http.client.HTTPSConnection if url.scheme == "https" else http.client.HTTPConnection


def call(command, **params):
    conn = client(url.hostname, url.port, timeout=180)
    conn.request("POST", "/v1/command", json.dumps(dict(command=command, **params)),
                 {"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    response = conn.getresponse()
    data = json.load(response)
    conn.close()
    print(command, response.status, data.get("status", "ERROR"))
    if response.status != 200 or data.get("status") not in ("SUCCESS", "PARTIAL"):
        raise SystemExit(1)
    return data


call("status")
call("run recent", limit=1)
if os.getenv("TY_QUERY"):
    discovery = call("discover", query=os.environ["TY_QUERY"])
    shown = call("run show", run_id=discovery["run_id"])
    for artifact in shown["artifacts"]:
        for item in artifact.get("preview", []):
            print("Ref", item["ref"])
if os.getenv("TY_REF"):
    ref = {"from": os.environ["TY_REF"]}
    call("item show", **ref)
    call("can", **ref)
    call("collect", time_context="last_30m", **ref)
