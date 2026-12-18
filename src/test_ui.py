import json
import os
import sys
import threading
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mergenasty import ui

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "sample-merge-manifest.json")


def fetch(url, payload=None):
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8")


def test_state_loads_sample_manifest():
    state = ui.build_state(FIXTURE)
    assert state["ok"] is True, state["errors"]
    assert state["summary"]["output_plugin"] == "MERGEnasty.Sample.esp"
    assert state["esl"]["new_record_count"] == 1
    assert state["esl"]["usage"] > 0
    assert len(state["sections"]["remaps"]) == 1
    assert state["sections"]["remaps"][0]["reason"] == "compact_esl"
    assert state["sections"]["papyrus"][0]["status"] == "identical"
    assert state["sections"]["fallbacks"][0]["system"] == "robco"
    assert state["rollback"]["state"] == "pending"
    assert state["graph"]["available"] is False


def test_invalid_manifest_reports_errors():
    state = ui.build_state(os.path.join(ROOT, "tests", "fixtures", "missing.json"))
    assert state["ok"] is False
    assert state["errors"]


def test_server_serves_dashboard_and_api():
    server = ui.make_server(FIXTURE, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = "http://127.0.0.1:%d" % server.server_port
    try:
        status, body = fetch(base + "/")
        assert status == 200
        assert "MERGEnasty" in body
        assert "ESL" in body
        assert "remaps" in body and "rollback" in body
        status, body = fetch(base + "/api/manifest")
        assert status == 200
        payload = json.loads(body)
        assert payload["ok"] is True
        assert payload["esl"]["limit"] == 2048
        status, body = fetch(base + "/api/run", {"command": "gates", "confirm": True})
        assert status == 403
        assert "read-only" in body
        status, body = fetch(base + "/api/missing")
        assert status == 404
    finally:
        server.shutdown()
        server.server_close()


def test_action_runner_requires_confirm():
    calls = []

    def runner(command):
        calls.append(command)
        return {"ok": True, "command": command, "exit_code": 0}

    server = ui.make_server(FIXTURE, port=0, allow_actions=True, action_runner=runner)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = "http://127.0.0.1:%d" % server.server_port
    try:
        status, body = fetch(base + "/api/run", {"command": "gates", "confirm": False})
        assert status == 400
        assert calls == []
        status, body = fetch(base + "/api/run", {"command": "gates", "confirm": True})
        assert status == 200
        assert calls == ["gates"]
        assert json.loads(body)["exit_code"] == 0
    finally:
        server.shutdown()
        server.server_close()


def main():
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print("ok", test.__name__)
    print("ALL UI TESTS PASSED", len(tests))


if __name__ == "__main__":
    main()
