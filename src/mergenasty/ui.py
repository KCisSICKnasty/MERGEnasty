"""
Local read-only dashboard for MERGEnasty manifests.

The server binds to loopback, serves one self-contained page and exposes JSON
views of a validated merge-manifest.json: merge summary, ESL gate bar, FormID
remaps, Papyrus collisions, asset rewrites, fallbacks, rollback state and an
optional master dependency graph. Mutating commands stay disabled unless the
caller explicitly enables actions and the request carries confirm=true.
"""
from __future__ import annotations

import json
import os
import threading
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

from . import manifest as manifest_mod
from . import masters as masters_mod

TOOL_NAME = "MERGEnasty"
DEFAULT_PORT = 8765
SECTIONS = ("remaps", "papyrus", "assets", "fallbacks", "rollback")


def _hex(value) -> str:
    try:
        return "0x%08X" % (int(str(value), 16) & 0xFFFFFFFF)
    except (TypeError, ValueError):
        return str(value)


def _esl_view(data: Dict) -> Dict:
    esl = data.get("esl_validation", {}) or {}
    count = int(esl.get("new_record_count", 0))
    limit = 2048
    return {
        "flag_requested": bool(esl.get("flag_requested")),
        "flag_applied": bool(esl.get("flag_applied")),
        "eligible": bool(esl.get("eligible")),
        "new_record_count": count,
        "limit": limit,
        "usage": round(min(1.0, count / limit), 4),
        "min_new_formid": esl.get("min_new_formid", "0x00000000"),
        "max_new_formid": esl.get("max_new_formid", "0x00000000"),
        "out_of_bounds_formids": list(esl.get("out_of_bounds_formids", []) or []),
        "xedit_error_count": int(esl.get("xedit_error_count", 0)),
        "state": "applied" if esl.get("flag_applied") else (
            "blocked" if esl.get("flag_requested") else "full"),
    }


def _sections(data: Dict) -> Dict[str, List[Dict]]:
    return {
        "remaps": [{
            "source_plugin": item.get("source_plugin", ""),
            "old_formid": item.get("old_formid", ""),
            "new_formid": item.get("new_formid", ""),
            "record_type": item.get("record_type", ""),
            "editor_id": item.get("editor_id", ""),
            "reason": item.get("reason", ""),
        } for item in data.get("formid_remaps", []) or []],
        "papyrus": [{
            "script_name": item.get("script_name", ""),
            "status": item.get("status", ""),
            "source_plugins": list(item.get("source_plugins", []) or []),
            "hardcoded_formids": list(item.get("hardcoded_formids", []) or []),
        } for item in data.get("papyrus_collisions", []) or []],
        "assets": [{
            "asset_type": item.get("asset_type", ""),
            "old_path": item.get("old_path", ""),
            "new_path": item.get("new_path", ""),
            "source_sha256": item.get("source_sha256", ""),
            "dest_sha256": item.get("dest_sha256", ""),
        } for item in data.get("asset_rewrites", []) or []],
        "fallbacks": [{
            "system": item.get("system", ""),
            "output_file": item.get("output_file", ""),
            "sha256": item.get("sha256", ""),
            "reason": item.get("reason", ""),
        } for item in data.get("fallbacks", []) or []],
        "rollback": [],
    }


def _rollback_view(data: Dict) -> Dict:
    block = data.get("rollback", {}) or {}
    return {
        "enabled": bool(block.get("enabled")),
        "backup_dir": block.get("backup_dir"),
        "state": block.get("state", ""),
        "restored_at_utc": block.get("restored_at_utc"),
        "entries": [{
            "action": item.get("action", ""),
            "original_path": item.get("original_path", ""),
            "original_sha256": item.get("original_sha256", ""),
            "backup_path": item.get("backup_path"),
        } for item in block.get("entries", []) or []],
    }


def _graph_view(plugin_dir: Optional[str]) -> Dict:
    if not plugin_dir:
        return {"available": False, "reason": "no plugin folder supplied",
                "sorted_order": [], "missing_masters": [], "cycles": [], "mermaid": ""}
    if not os.path.isdir(plugin_dir):
        return {"available": False, "reason": "not a folder: %s" % plugin_dir,
                "sorted_order": [], "missing_masters": [], "cycles": [], "mermaid": ""}
    try:
        nodes = masters_mod.collect_plugins(plugin_dir)
        report = masters_mod.resolve(nodes)
    except (OSError, ValueError) as exc:
        return {"available": False, "reason": str(exc), "sorted_order": [],
                "missing_masters": [], "cycles": [], "mermaid": ""}
    payload = report.as_dict()
    return {
        "available": True,
        "reason": "",
        "sorted_order": payload["sorted_order"],
        "missing_masters": payload["missing_masters"],
        "cycles": payload["cycles"],
        "order_violations": payload["order_violations"],
        "mermaid": masters_mod.to_mermaid(report),
        "ok": report.ok,
    }


def build_state(manifest_path: str, plugin_dir: Optional[str] = None,
                allow_actions: bool = False) -> Dict:
    data: Dict = {}
    errors: List[str] = []
    try:
        data = manifest_mod.load_manifest(manifest_path)
    except (OSError, ValueError) as exc:
        errors = list(getattr(exc, "errors", [str(exc)]))
    if data:
        plugin = data.get("output_plugin", {}) or {}
        state = {
            "ok": True,
            "errors": [],
            "manifest_path": os.path.abspath(manifest_path),
            "allow_actions": bool(allow_actions),
            "summary": {
                "merge_id": data.get("merge_id", ""),
                "output_plugin": plugin.get("filename", ""),
                "tool_version": data.get("tool_version", ""),
                "mode": data.get("mode", ""),
                "inputs": len(data.get("inputs", []) or []),
                "masters": list(plugin.get("masters", []) or []),
                "flags": plugin.get("flags", {}),
            },
            "esl": _esl_view(data),
            "sections": _sections(data),
            "rollback": _rollback_view(data),
            "graph": _graph_view(plugin_dir),
        }
        return state
    return {
        "ok": False,
        "errors": errors or ["unknown manifest error"],
        "manifest_path": os.path.abspath(manifest_path),
        "allow_actions": False,
        "summary": {},
        "esl": {},
        "sections": {name: [] for name in SECTIONS},
        "rollback": {},
        "graph": {"available": False, "reason": "manifest invalid",
                  "sorted_order": [], "missing_masters": [], "cycles": [], "mermaid": ""},
    }


HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MERGEnasty</title>
<style>
:root{--bg:#0f1216;--panel:#171c23;--line:#252d38;--ink:#e6edf3;--muted:#8b98a9;--ok:#3fb950;--warn:#d29922;--bad:#f85149;--accent:#58a6ff}
*{box-sizing:border-box}
body{margin:0;font:14px/1.45 "Segoe UI",system-ui,sans-serif;background:var(--bg);color:var(--ink)}
header{display:flex;align-items:center;gap:16px;padding:14px 20px;border-bottom:1px solid var(--line);background:var(--panel)}
header h1{font-size:16px;margin:0;letter-spacing:.4px}
header .path{color:var(--muted);font-size:12px;margin-left:auto;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
main{padding:18px 20px 40px;max-width:1400px;margin:0 auto}
.card{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:14px 16px;margin-bottom:16px}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}
.metric .label{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.6px}
.metric .value{font-size:18px;font-weight:600;margin-top:4px;word-break:break-all}
.pill{display:inline-block;padding:2px 9px;border-radius:999px;font-size:11px;font-weight:600;border:1px solid var(--line)}
.pill.ok{color:var(--ok);border-color:#1f4d2b;background:#132218}
.pill.warn{color:var(--warn);border-color:#4d3a11;background:#221c0d}
.pill.bad{color:var(--bad);border-color:#4d1d1b;background:#220f0e}
.pill.info{color:var(--accent);border-color:#1d3b5c;background:#0f1b28}
.bar{height:10px;border-radius:6px;background:#0b0e12;border:1px solid var(--line);overflow:hidden;margin:8px 0 4px}
.bar>span{display:block;height:100%;background:linear-gradient(90deg,#2ea043,#58a6ff);width:0}
.tabs{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:12px}
.tabs button{background:#11161c;color:var(--muted);border:1px solid var(--line);border-radius:8px;padding:7px 12px;cursor:pointer}
.tabs button.active{color:var(--ink);border-color:#2f81f7;background:#132033}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.5px}
td.mono,.mono{font-family:Consolas,"Cascadia Mono",monospace}
tr:hover td{background:#141a21}
.empty{color:var(--muted);padding:10px 2px}
.toolbar{display:flex;gap:8px;align-items:center;margin-bottom:10px}
input[type=search]{flex:1;background:#0b0e12;border:1px solid var(--line);border-radius:8px;color:var(--ink);padding:8px 10px}
button.action{background:#132033;color:var(--ink);border:1px solid #2f81f7;border-radius:8px;padding:8px 12px;cursor:pointer}
button.action:disabled{opacity:.4;cursor:not-allowed;border-color:var(--line)}
pre.log{background:#0b0e12;border:1px solid var(--line);border-radius:8px;padding:10px;min-height:60px;max-height:220px;overflow:auto;font-size:12px;white-space:pre-wrap}
.small{color:var(--muted);font-size:12px}
.error{color:var(--bad)}
.rows{max-height:420px;overflow:auto}
</style>
</head>
<body>
<header>
  <h1>MERGEnasty</h1>
  <span id="badge" class="pill info">loading</span>
  <span class="path" id="path"></span>
</header>
<main>
  <div id="errors" class="card error" hidden></div>
  <section class="card">
    <div class="grid" id="summary"></div>
  </section>
  <section class="card">
    <div class="toolbar">
      <strong>ESL &amp; FormID gate</strong>
      <span id="esl-state" class="pill info">-</span>
      <span class="small" id="esl-note"></span>
    </div>
    <div class="bar"><span id="esl-bar"></span></div>
    <div class="small" id="esl-count"></div>
  </section>
  <nav class="tabs" id="tabs"></nav>
  <section class="card">
    <div class="toolbar">
      <input id="filter" type="search" placeholder="filter rows">
      <button class="action" id="gates" disabled>run gates</button>
      <button class="action" id="rollback" disabled>rollback</button>
    </div>
    <div class="rows" id="view"></div>
    <pre class="log" id="log">actions are read-only until enabled on the server</pre>
  </section>
</main>
<script id="state" type="application/json">__STATE__</script>
<script>
const state = JSON.parse(document.getElementById("state").textContent);
const views = ["remaps","papyrus","assets","fallbacks","rollback","graph"];
let active = "remaps";
let query = "";

function el(id){return document.getElementById(id)}
function text(value){return value === null || value === undefined ? "" : String(value)}
function esc(value){return text(value).replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;","\\"":"&quot;"}[c]))}
function pill(value, kind){return '<span class="pill '+kind+'">'+esc(value)+'</span>'}

function metric(label, value){
  return '<div class="metric"><div class="label">'+esc(label)+'</div><div class="value">'+esc(value)+'</div></div>'
}

function renderSummary(){
  const s = state.summary || {};
  el("path").textContent = state.manifest_path || "";
  const flags = s.flags || {};
  el("summary").innerHTML = [
    metric("output plugin", s.output_plugin),
    metric("merge mode", s.mode),
    metric("tool version", s.tool_version),
    metric("inputs", s.inputs),
    metric("masters", (s.masters || []).length),
    metric("esl flag", flags.esl ? "yes" : "no"),
    metric("locale", flags.localized ? "yes" : "no"),
    metric("merge id", (s.merge_id || "").slice(0, 16))
  ].join("");
  const ok = state.ok;
  el("badge").className = "pill " + (ok ? "ok" : "bad");
  el("badge").textContent = ok ? "manifest valid" : "manifest invalid";
  if(!ok){
    const box = el("errors");
    box.hidden = false;
    box.innerHTML = (state.errors || []).map(esc).join("<br>");
  }
}

function renderEsl(){
  const e = state.esl || {};
  el("esl-state").className = "pill " + (e.out_of_bounds_formids && e.out_of_bounds_formids.length ? "bad" : (e.flag_applied ? "ok" : "warn"));
  el("esl-state").textContent = e.state || "-";
  el("esl-bar").style.width = ((e.usage || 0) * 100).toFixed(2) + "%";
  el("esl-count").textContent = (e.new_record_count || 0) + " / " + (e.limit || 2048) + " new records, " + esc(e.min_new_formid) + " - " + esc(e.max_new_formid);
  const problems = (e.out_of_bounds_formids || []).concat(e.xedit_error_count ? ["xedit errors: " + e.xedit_error_count] : []);
  el("esl-note").textContent = problems.length ? problems.join(", ") : "all new FormIDs inside 0x00000800-0x00000FFF";
}

function rowsFor(name){
  if(name === "rollback"){
    const r = state.rollback || {};
    const rows = [{action:r.state, original_path:r.backup_dir, original_sha256:"", backup_path:r.restored_at_utc}];
    return rows.concat(r.entries || []);
  }
  if(name === "graph"){
    const g = state.graph || {};
    const rows = [];
    (g.sorted_order || []).forEach((name, index) => rows.push({order:index, plugin:name, kind:"order"}));
    (g.missing_masters || []).forEach(item => rows.push({plugin:item.plugin, kind:"missing master", detail:item.master}));
    (g.cycles || []).forEach(path => rows.push({plugin:(path || []).join(" -> "), kind:"cycle"}));
    (g.order_violations || []).forEach(item => rows.push({plugin:item.plugin, kind:"order violation", detail:item.master}));
    if(!rows.length && g.reason) rows.push({plugin:g.reason, kind:"unavailable"});
    return rows;
  }
  return (state.sections || {})[name] || [];
}

function columns(rows){
  const known = ["source_plugin","old_formid","new_formid","record_type","editor_id","reason","script_name","status","source_plugins","hardcoded_formids","asset_type","old_path","new_path","dest_sha256","system","output_file","action","original_path","backup_path","order","plugin","kind","detail"];
  const seen = new Set();
  rows.forEach(row => Object.keys(row).forEach(key => seen.add(key)));
  return known.filter(key => seen.has(key));
}

function renderView(){
  const rows = rowsFor(active).filter(row => {
    if(!query) return true;
    return Object.values(row).some(value => text(value).toLowerCase().includes(query));
  });
  const cols = columns(rows);
  if(!rows.length){ el("view").innerHTML = '<div class="empty">no rows</div>'; return }
  const head = "<tr>" + cols.map(c => "<th>"+esc(c)+"</th>").join("") + "</tr>";
  const body = rows.map(row => "<tr>" + cols.map(c => {
    const value = Array.isArray(row[c]) ? row[c].join(", ") : row[c];
    return '<td class="mono">'+esc(value)+"</td>";
  }).join("") + "</tr>").join("");
  el("view").innerHTML = "<table>" + head + body + "</table>";
}

function renderTabs(){
  el("tabs").innerHTML = views.map(name => '<button data-view="'+name+'" class="'+(name===active?"active":"")+'">'+name+'</button>').join("");
  el("tabs").querySelectorAll("button").forEach(button => button.onclick = () => {active = button.dataset.view; renderTabs(); renderView()});
}

async function run(command){
  el("log").textContent = "running " + command + "...";
  const response = await fetch("/api/run", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({command:command, confirm:true})});
  const payload = await response.json();
  el("log").textContent = JSON.stringify(payload, null, 2);
}

function wireActions(){
  const allowed = !!state.allow_actions;
  el("gates").disabled = !allowed;
  el("rollback").disabled = !allowed;
  el("gates").onclick = () => run("gates");
  el("rollback").onclick = () => run("rollback");
  if(!allowed){ el("log").textContent = "read-only mode: start the server with --allow-actions to enable gates and rollback"; }
}

renderSummary();
renderEsl();
renderTabs();
renderView();
wireActions();
el("filter").oninput = event => {query = event.target.value.toLowerCase(); renderView()};
</script>
</body>
</html>
"""


def render_html(state: Dict) -> str:
    payload = json.dumps(state, sort_keys=True, ensure_ascii=False).replace("</", "<\\/")
    return HTML.replace("__STATE__", payload)


def make_handler(state_factory: Callable[[], Dict],
                 action_runner: Optional[Callable[[str], Dict]] = None):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send(self, status: int, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, status: int, payload: Dict) -> None:
            self._send(status, json.dumps(payload, sort_keys=True).encode("utf-8"),
                       "application/json; charset=utf-8")

        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                self._send(HTTPStatus.OK, render_html(state_factory()).encode("utf-8"),
                           "text/html; charset=utf-8")
                return
            if parsed.path == "/api/manifest":
                self._json(HTTPStatus.OK, state_factory())
                return
            if parsed.path == "/api/graph":
                self._json(HTTPStatus.OK, (state_factory().get("graph") or {}))
                return
            self._json(HTTPStatus.NOT_FOUND, {"ok": False, "errors": ["not found"]})

        def do_POST(self):
            parsed = urlparse(self.path)
            if parsed.path != "/api/run":
                self._json(HTTPStatus.NOT_FOUND, {"ok": False, "errors": ["not found"]})
                return
            length = int(self.headers.get("Content-Length", "0") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            try:
                payload = json.loads(raw.decode("utf-8"))
            except ValueError:
                self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "errors": ["invalid JSON"]})
                return
            if action_runner is None:
                self._json(HTTPStatus.FORBIDDEN, {"ok": False, "errors": ["read-only server"]})
                return
            if payload.get("confirm") is not True:
                self._json(HTTPStatus.BAD_REQUEST, {"ok": False, "errors": ["confirm=true is required"]})
                return
            try:
                result = action_runner(str(payload.get("command", "")))
            except Exception as exc:
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"ok": False, "errors": [str(exc)]})
                return
            self._json(HTTPStatus.OK, result)

    return Handler


def make_server(manifest_path: str, plugin_dir: Optional[str] = None,
                allow_actions: bool = False, host: str = "127.0.0.1", port: int = DEFAULT_PORT,
                action_runner: Optional[Callable[[str], Dict]] = None) -> ThreadingHTTPServer:
    def state_factory() -> Dict:
        return build_state(manifest_path, plugin_dir, allow_actions)

    server = ThreadingHTTPServer((host, port), make_handler(state_factory, action_runner))
    server.daemon_threads = True
    return server


def serve(manifest_path: str, plugin_dir: Optional[str] = None, allow_actions: bool = False,
          host: str = "127.0.0.1", port: int = DEFAULT_PORT, open_browser: bool = True,
          action_runner: Optional[Callable[[str], Dict]] = None) -> int:
    server = make_server(manifest_path, plugin_dir, allow_actions, host, port, action_runner)
    url = "http://%s:%d/" % (host, server.server_port)
    print("MERGEnasty UI %s" % url)
    if open_browser:
        threading.Thread(target=webbrowser.open, args=(url,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
