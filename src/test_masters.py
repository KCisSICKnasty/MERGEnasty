import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mergenasty import masters

BASE = ["Fallout4.esm", "DLCrobot.esm"]


def node(name, deps, flags=0):
    return masters.PluginNode(filename=name, masters=tuple(deps), flags=flags)


def test_linear_and_diamond_order_is_deterministic():
    nodes = [
        node("Patch.esp", ["ModA.esp", "ModB.esp", "Fallout4.esm"]),
        node("ModB.esp", ["Fallout4.esm"]),
        node("ModA.esp", ["Fallout4.esm"]),
        node("Fallout4.esm", []),
    ]
    report = masters.resolve(nodes, BASE)
    assert report.sorted_order == ["Fallout4.esm", "ModA.esp", "ModB.esp", "Patch.esp"]
    assert report.ok is True
    flipped = list(reversed(nodes))
    assert masters.resolve(flipped, BASE).sorted_order == report.sorted_order


def test_two_node_cycle_reports_minimal_path():
    report = masters.resolve([node("ModA.esp", ["ModB.esp"]), node("ModB.esp", ["ModA.esp"])], BASE)
    assert report.cycles, "cycle must be detected"
    assert report.cycles[0].path == ("ModA.esp", "ModB.esp", "ModA.esp")
    assert report.ok is False


def test_three_node_cycle_reports_start_and_close():
    nodes = [
        node("A.esp", ["B.esp"]),
        node("B.esp", ["C.esp"]),
        node("C.esp", ["A.esp"]),
    ]
    report = masters.resolve(nodes, BASE)
    assert [list(cycle.path) for cycle in report.cycles] == [["A.esp", "B.esp", "C.esp", "A.esp"]]


def test_missing_master_names_referencing_plugin():
    report = masters.resolve([node("ModA.esp", ["Fallout4.esm", "Absent.esm"])], BASE)
    assert [(item.plugin, item.master) for item in report.missing_masters] == [("ModA.esp", "Absent.esm")]
    assert report.ok is False


def test_order_violation_detected():
    report = masters.resolve([node("Child.esp", ["Parent.esp"]), node("Parent.esp", [])], BASE)
    assert [(item.plugin, item.master) for item in report.order_violations] == [("Child.esp", "Parent.esp")]


def test_self_loop_and_duplicate_names():
    report = masters.resolve([node("Loop.esp", ["Loop.esp"]), node("loop.esp", [])], BASE)
    assert report.cycles[0].path == ("Loop.esp", "Loop.esp")
    assert report.duplicate_plugins == ["loop.esp"]


def test_graph_export_formats():
    report = masters.resolve([node("ModA.esp", ["Fallout4.esm"]), node("Fallout4.esm", [])], BASE)
    mermaid = masters.to_mermaid(report)
    dot = masters.to_dot(report)
    assert mermaid.startswith("graph LR\n")
    assert "ModA_esp --> Fallout4_esm" in mermaid
    assert dot.startswith("digraph masters {")
    assert '"ModA.esp" -> "Fallout4.esm";' in dot


def test_plugin_header_roundtrip_from_binary():
    here = os.path.dirname(os.path.abspath(__file__))
    fixture = None
    for name in os.listdir(os.path.join(os.path.dirname(here), "tests", "fixtures")):
        if name.lower().endswith(".esp"):
            fixture = os.path.join(os.path.dirname(here), "tests", "fixtures", name)
            break
    if fixture is None:
        print("skip binary fixture test")
        return
    parsed = masters.read_plugin_node(fixture)
    assert parsed.filename.lower().endswith(".esp")
    assert len(parsed.sha256) == 64
    assert parsed.size_bytes > 0
    assert isinstance(parsed.masters, tuple)


def main():
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print("ok", test.__name__)
    print("ALL MASTER TESTS PASSED", len(tests))


if __name__ == "__main__":
    main()
