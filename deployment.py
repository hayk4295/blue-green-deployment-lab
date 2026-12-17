"""Rehearse a blue-green cutover using three temporary loopback HTTP servers."""
import argparse
from contextlib import ExitStack, contextmanager
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import sys
from threading import Thread

HOST = "127.0.0.1"
FLAGS = ("green_ready", "green_post_cutover_ready", "green_serves")
VERSIONS = ("blue_version", "green_version")

def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key: {key}")
        result[key] = value
    return result

def read_plan(path):
    plan = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)
    if not isinstance(plan, dict) or set(plan) != set(FLAGS + VERSIONS):
        raise ValueError("plan must contain exactly the five example fields")
    if any(type(plan[key]) is not bool for key in FLAGS):
        raise ValueError("readiness and serving flags must be booleans")
    for key in VERSIONS:
        if not isinstance(plan[key], str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", plan[key]):
            raise ValueError(f"{key} must look like 1.2.3")
    if plan["blue_version"] == plan["green_version"]:
        raise ValueError("versions must differ")
    return plan

def request(port, path):
    conn = HTTPConnection(HOST, port, timeout=3)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        return response.status, json.loads(response.read())
    finally:
        conn.close()

@contextmanager
def server(route):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            code, payload = route(self.path)
            data = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", len(data))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer((HOST, 0), Handler) as listener:
        runner = Thread(target=listener.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        runner.start()
        try:
            yield listener.server_port
        finally:
            listener.shutdown()
            runner.join()

def rehearsal(plan):
    state = {"active": "blue", "green_ready": plan["green_ready"]}
    events = []
    def backend(color):
        version = plan[color + "_version"]
        def route(path):
            if path == "/ready":
                ready = color == "blue" or state["green_ready"]
                return (200 if ready else 503), {"color": color, "version": version, "ready": ready}
            if path == "/release":
                serves = color == "blue" or plan["green_serves"]
                return (200 if serves else 503), {"color": color, "version": version}
            return 404, {"error": "not found"}
        return route

    with ExitStack() as stack:
        ports = {color: stack.enter_context(server(backend(color))) for color in ("blue", "green")}
        def public(path):
            if path != "/release":
                return 404, {"error": "not found"}
            return request(ports[state["active"]], "/release")
        public_port = stack.enter_context(server(public))

        def probe(step, port, path):
            status, body = request(port, path)
            events.append({"step": step, "status": status, **body})
            return status == 200

        def switch(color):
            state["active"] = color
            events.append({"step": "switch", "color": color})

        if not probe("baseline", public_port, "/release"):
            raise RuntimeError("baseline probe failed")
        if not probe("candidate preflight", ports["green"], "/ready"):
            outcome = "blocked"
            probe("confirm blue retained", public_port, "/release")
        else:
            switch("green")
            serves = probe("green through front door", public_port, "/release")
            state["green_ready"] = plan["green_post_cutover_ready"]
            ready = probe("green after observation", ports["green"], "/ready")
            if serves and ready:
                outcome = "promoted"
            else:
                switch("blue")
                if not probe("verify rollback", public_port, "/release"):
                    raise RuntimeError("blue rollback verification failed")
                outcome = "rolled_back"
    return {"outcome": outcome, "active": state["active"], "events": events}

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, help="JSON scenario")
    parser.add_argument("--json", action="store_true", help="emit the full event trace as JSON")
    args = parser.parse_args(argv)
    try:
        result = rehearsal(read_plan(args.plan))
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        for event in result["events"]:
            if event["step"] == "switch":
                print(f"switch: traffic → {event['color']}")
            else:
                print(f"{event['step']}: HTTP {event['status']} {event['color']} {event['version']}")
        print(f"Outcome: {result['outcome']}; active: {result['active']}")
    return 0 if result["outcome"] == "promoted" else 1

if __name__ == "__main__":
    raise SystemExit(main())
