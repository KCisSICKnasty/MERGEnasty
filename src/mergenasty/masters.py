"""
Master dependency graph, cycle detection and deterministic load ordering.

Plugins are nodes; every MAST entry is a directed edge from the plugin to the
master it needs. The resolver reports missing masters, minimal cycles (as exact
paths such as ModA.esp -> ModB.esp -> ModA.esp), and plugins that appear before
one of their masters. The topological order uses Kahn's algorithm with a
lexicographic tie-break on the lowercase filename, so a given plugin set always
produces the same load_order_index values regardless of input order.
"""
from __future__ import annotations

import hashlib
import heapq
import os
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .esp import binary

PLUGIN_EXTS = (".esp", ".esm", ".esl")
CHUNK = 1024 * 1024
VANILLA_MASTERS = (
    "fallout4.esm",
    "dlcrobot.esm",
    "dlccoast.esm",
    "dlcworkshop01.esm",
    "dlcworkshop02.esm",
    "dlcworkshop03.esm",
)


@dataclass(frozen=True)
class PluginNode:
    filename: str
    masters: Tuple[str, ...] = ()
    sha256: str = ""
    size_bytes: int = 0
    source_path: str = ""
    flags: int = 0

    @property
    def is_esm(self) -> bool:
        return bool(self.flags & binary.FLAG_MASTER)

    @property
    def is_esl(self) -> bool:
        return bool(self.flags & binary.FLAG_LIGHT_MASTER)


@dataclass(frozen=True)
class MissingMaster:
    plugin: str
    master: str


@dataclass(frozen=True)
class Cycle:
    path: Tuple[str, ...]


@dataclass(frozen=True)
class OrderViolation:
    plugin: str
    master: str
    plugin_index: int
    master_index: int


@dataclass
class GraphReport:
    sorted_order: List[str] = field(default_factory=list)
    missing_masters: List[MissingMaster] = field(default_factory=list)
    cycles: List[Cycle] = field(default_factory=list)
    order_violations: List[OrderViolation] = field(default_factory=list)
    duplicate_plugins: List[str] = field(default_factory=list)
    plugins: Dict[str, PluginNode] = field(default_factory=dict)
    edges: List[Tuple[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.missing_masters and not self.cycles and not self.order_violations

    def as_dict(self) -> Dict:
        return {
            "sorted_order": list(self.sorted_order),
            "missing_masters": [{"plugin": item.plugin, "master": item.master}
                                for item in self.missing_masters],
            "cycles": [list(item.path) for item in self.cycles],
            "order_violations": [
                {"plugin": item.plugin, "master": item.master,
                 "plugin_index": item.plugin_index, "master_index": item.master_index}
                for item in self.order_violations
            ],
            "duplicate_plugins": list(self.duplicate_plugins),
            "load_order_index": {name: index for index, name in enumerate(self.sorted_order)},
            "edges": [list(edge) for edge in self.edges],
        }


def _key(name: str) -> Tuple[str, str]:
    return (name.lower(), name)


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while True:
            block = handle.read(CHUNK)
            if not block:
                break
            digest.update(block)
    return digest.hexdigest()


def read_plugin_node(path: str) -> PluginNode:
    with open(path, "rb") as handle:
        data = handle.read()
    plugin = binary.load_plugin(data, os.path.basename(path))
    return PluginNode(
        filename=os.path.basename(path),
        masters=tuple(plugin.masters),
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        source_path=os.path.abspath(path),
        flags=plugin.flags,
    )


def collect_plugins(target: str) -> List[PluginNode]:
    if os.path.isfile(target):
        return [read_plugin_node(target)]
    if not os.path.isdir(target):
        raise ValueError("not a file or folder: %s" % target)
    found: List[PluginNode] = []
    for dirpath, dirnames, filenames in os.walk(target):
        dirnames.sort()
        for name in sorted(filenames):
            if os.path.splitext(name)[1].lower() not in PLUGIN_EXTS:
                continue
            found.append(read_plugin_node(os.path.join(dirpath, name)))
    return dedupe(found)[0]


def dedupe(nodes: Iterable[PluginNode]) -> Tuple[List[PluginNode], List[str]]:
    seen: Dict[str, PluginNode] = {}
    duplicates: List[str] = []
    for node in nodes:
        key = node.filename.lower()
        if key in seen:
            duplicates.append(node.filename)
            continue
        seen[key] = node
    ordered = sorted(seen.values(), key=lambda item: _key(item.filename))
    return ordered, sorted(duplicates, key=str.lower)


def resolve(nodes: Sequence[PluginNode],
            baseline: Sequence[str] = VANILLA_MASTERS) -> GraphReport:
    ordered, duplicates = dedupe(nodes)
    by_key = {node.filename.lower(): node for node in ordered}
    baseline_keys = {name.lower() for name in baseline}
    report = GraphReport(plugins={node.filename: node for node in ordered},
                         duplicate_plugins=duplicates)
    missing: List[MissingMaster] = []
    edges: List[Tuple[str, str]] = []
    adjacency: Dict[str, List[str]] = {node.filename: [] for node in ordered}
    for node in ordered:
        for master in node.masters:
            key = master.lower()
            edges.append((node.filename, master))
            if key in by_key:
                adjacency[node.filename].append(by_key[key].filename)
            elif key not in baseline_keys:
                missing.append(MissingMaster(node.filename, master))
    report.missing_masters = sorted(missing, key=lambda item: (_key(item.plugin), _key(item.master)))
    report.edges = sorted(edges, key=lambda edge: (_key(edge[0]), _key(edge[1])))
    report.cycles = _cycles(adjacency, ordered)
    report.order_violations = _order_violations(ordered, by_key)
    report.sorted_order = _kahn(adjacency, ordered)
    return report


def _order_violations(ordered: Sequence[PluginNode],
                      by_key: Dict[str, PluginNode]) -> List[OrderViolation]:
    index = {}
    for position, node in enumerate(ordered):
        index[node.filename.lower()] = position
    violations: List[OrderViolation] = []
    for position, node in enumerate(ordered):
        for master in node.masters:
            master_position = index.get(master.lower())
            if master_position is None:
                continue
            if master_position > position:
                violations.append(OrderViolation(node.filename, master, position, master_position))
    return sorted(violations, key=lambda item: (_key(item.plugin), _key(item.master)))


def _kahn(adjacency: Dict[str, List[str]], ordered: Sequence[PluginNode]) -> List[str]:
    names = {node.filename.lower(): node.filename for node in ordered}
    indegree = {name: 0 for name in adjacency}
    children: Dict[str, List[str]] = {name: [] for name in adjacency}
    for child, parents in adjacency.items():
        for parent in parents:
            children.setdefault(parent, []).append(child)
            indegree[child] = indegree.get(child, 0) + 1
    ready = [(_key(name), name) for name, degree in indegree.items() if degree == 0]
    heapq.heapify(ready)
    result: List[str] = []
    while ready:
        _, name = heapq.heappop(ready)
        result.append(name)
        for child in sorted(children.get(name, []), key=_key):
            indegree[child] -= 1
            if indegree[child] == 0:
                heapq.heappush(ready, (_key(child), child))
    if len(result) != len(indegree):
        remaining = sorted((name for name in indegree if name not in set(result)), key=_key)
        result.extend(remaining)
    return result


def _tarjan(adjacency: Dict[str, List[str]]) -> List[List[str]]:
    index: Dict[str, int] = {}
    low: Dict[str, int] = {}
    on_stack: Dict[str, bool] = {}
    stack: List[str] = []
    components: List[List[str]] = []
    counter = [0]

    def visit(name: str) -> None:
        index[name] = counter[0]
        low[name] = counter[0]
        counter[0] += 1
        stack.append(name)
        on_stack[name] = True
        for child in sorted(adjacency.get(name, []), key=_key):
            if child not in index:
                visit(child)
                low[name] = min(low[name], low[child])
            elif on_stack.get(child):
                low[name] = min(low[name], index[child])
        if low[name] == index[name]:
            component: List[str] = []
            while True:
                item = stack.pop()
                on_stack[item] = False
                component.append(item)
                if item == name:
                    break
            components.append(sorted(component, key=_key))

    for name in sorted(adjacency, key=_key):
        if name not in index:
            visit(name)
    return components


def _cycles(adjacency: Dict[str, List[str]], ordered: Sequence[PluginNode]) -> List[Cycle]:
    cycles: List[Cycle] = []
    for component in _tarjan(adjacency):
        members = set(component)
        self_loop = len(component) == 1 and component[0] in adjacency.get(component[0], [])
        if len(component) == 1 and not self_loop:
            continue
        path = _smallest_cycle(component, members, adjacency)
        if path:
            cycles.append(Cycle(tuple(path)))
    return sorted(cycles, key=lambda item: tuple(_key(name) for name in item.path))


def _smallest_cycle(component: Sequence[str], members: set,
                    adjacency: Dict[str, List[str]]) -> List[str]:
    start = component[0]
    best: Optional[List[str]] = None
    stack: List[str] = [start]

    def walk(current: str) -> None:
        nonlocal best
        for child in sorted(adjacency.get(current, []), key=_key):
            if child not in members:
                continue
            if child == start:
                candidate = stack + [start]
                if best is None or [_key(name) for name in candidate] < [_key(name) for name in best]:
                    best = candidate
                continue
            if child in stack:
                continue
            stack.append(child)
            if best is None or len(stack) < len(best):
                walk(child)
            stack.pop()

    walk(start)
    return best or []


def to_mermaid(report: GraphReport) -> str:
    lines = ["graph LR"]
    for name in report.sorted_order:
        lines.append('    %s["%s"]' % (_identifier(name), name))
    for child, parent in report.edges:
        lines.append("    %s --> %s" % (_identifier(child), _identifier(parent)))
    return "\n".join(lines) + "\n"


def to_dot(report: GraphReport) -> str:
    lines = ["digraph masters {", '  rankdir="LR";']
    for name in report.sorted_order:
        lines.append('  "%s";' % name.replace('"', '\\"'))
    for child, parent in report.edges:
        lines.append('  "%s" -> "%s";' % (child.replace('"', '\\"'), parent.replace('"', '\\"')))
    lines.append("}")
    return "\n".join(lines) + "\n"


def _identifier(name: str) -> str:
    cleaned = "".join(char if char.isalnum() else "_" for char in name)
    if not cleaned or cleaned[0].isdigit():
        cleaned = "n_" + cleaned
    return cleaned
