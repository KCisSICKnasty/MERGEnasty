"""
Zero-comment lint for KC's repositories.

Scans source files for comment tokens using each language's own string rules,
so a comment-like sequence inside a string literal is not reported.

Usage:
    py tools\\check_no_comments.py
    py tools\\check_no_comments.py --path D:\\Claude\\MERGEnasty --json
    py tools\\check_no_comments.py --exclude "vendor/*" --exclude "legacy/*"

Exit code 0 means no comments were found; 1 means at least one violation.
"""
from __future__ import annotations

import argparse
import bisect
import fnmatch
import io
import json
import os
import sys
import tokenize
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

SKIP_DIRS = {".git", "node_modules", "bin", "obj", "__pycache__", "dist", ".venv", "venv", "vendor", "build", "tests/tmp", "tests\\tmp"}
TARGET_EXTS = {".py", ".ps1", ".cs", ".js", ".ts", ".cpp", ".h", ".hpp", ".java", ".pas", ".psc"}
C_LIKE = {".cs", ".js", ".ts", ".cpp", ".h", ".hpp", ".java"}

Violation = Dict[str, object]


def read_text(path: str) -> str:
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", "replace")
    if raw.startswith(b"\xff\xfe"):
        return raw[2:].decode("utf-16-le", "replace")
    if raw.startswith(b"\xfe\xff"):
        return raw[2:].decode("utf-16-be", "replace")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", "replace")


def line_starts(text: str) -> List[int]:
    starts = [0]
    for index, char in enumerate(text):
        if char == "\n":
            starts.append(index + 1)
    return starts


def position(starts: Sequence[int], offset: int) -> Tuple[int, int]:
    line = bisect.bisect_right(starts, offset) - 1
    return line + 1, offset - starts[line] + 1


def add(violations: List[Violation], path: str, root: str, text: str, starts: Sequence[int],
        offset: int, token_type: str) -> None:
    line, col = position(starts, offset)
    snippet = text[offset:offset + 80].split("\n", 1)[0]
    violations.append({
        "file": os.path.relpath(path, root).replace("\\", "/"),
        "line": line,
        "col": col,
        "token_type": token_type,
        "text": snippet,
    })


def scan_python(path: str, root: str, violations: List[Violation]) -> None:
    try:
        with open(path, "rb") as fh:
            tokens = tokenize.tokenize(fh.readline)
            for token in tokens:
                if token.type == tokenize.COMMENT:
                    violations.append({
                        "file": os.path.relpath(path, root).replace("\\", "/"),
                        "line": token.start[0],
                        "col": token.start[1] + 1,
                        "token_type": "COMMENT",
                        "text": token.string.strip()[:80],
                    })
    except (tokenize.TokenError, IndentationError, SyntaxError) as exc:
        violations.append({
            "file": os.path.relpath(path, root).replace("\\", "/"),
            "line": 1,
            "col": 1,
            "token_type": "TOKENIZE_ERROR",
            "text": str(exc)[:80],
        })


def scan_c_like(text: str, path: str, root: str, violations: List[Violation]) -> None:
    starts = line_starts(text)
    index = 0
    length = len(text)
    state = "code"
    quote = ""
    escaped = False
    while index < length:
        char = text[index]
        nxt = text[index + 1] if index + 1 < length else ""
        if state == "code":
            if char == "/" and nxt == "/":
                add(violations, path, root, text, starts, index, "line-comment")
                state = "line"
                index += 2
                continue
            if char == "/" and nxt == "*":
                add(violations, path, root, text, starts, index, "block-comment")
                state = "block"
                index += 2
                continue
            if char in ("'", '"', "`"):
                state = "string"
                quote = char
                escaped = False
                index += 1
                continue
            index += 1
            continue
        if state == "line":
            if char == "\n":
                state = "code"
            index += 1
            continue
        if state == "block":
            if char == "*" and nxt == "/":
                state = "code"
                index += 2
                continue
            index += 1
            continue
        if state == "string":
            if escaped:
                escaped = False
                index += 1
                continue
            if char == "\\":
                escaped = True
                index += 1
                continue
            if char == quote:
                state = "code"
            index += 1
            continue


def scan_pascal(text: str, path: str, root: str, violations: List[Violation]) -> None:
    starts = line_starts(text)
    index = 0
    length = len(text)
    state = "code"
    while index < length:
        char = text[index]
        nxt = text[index + 1] if index + 1 < length else ""
        if state == "code":
            if char == "/" and nxt == "/":
                add(violations, path, root, text, starts, index, "line-comment")
                state = "line"
                index += 2
                continue
            if char == "{":
                add(violations, path, root, text, starts, index, "brace-comment")
                state = "brace"
                index += 1
                continue
            if char == "(" and nxt == "*":
                add(violations, path, root, text, starts, index, "paren-comment")
                state = "paren"
                index += 2
                continue
            if char == "'":
                state = "string"
                index += 1
                continue
            index += 1
            continue
        if state == "line":
            if char == "\n":
                state = "code"
            index += 1
            continue
        if state == "brace":
            if char == "}":
                state = "code"
            index += 1
            continue
        if state == "paren":
            if char == "*" and nxt == ")":
                state = "code"
                index += 2
                continue
            index += 1
            continue
        if state == "string":
            if char == "'":
                if nxt == "'":
                    index += 2
                    continue
                state = "code"
            index += 1
            continue


def scan_papyrus(text: str, path: str, root: str, violations: List[Violation]) -> None:
    starts = line_starts(text)
    index = 0
    length = len(text)
    state = "code"
    escaped = False
    while index < length:
        char = text[index]
        nxt = text[index + 1] if index + 1 < length else ""
        if state == "code":
            if char == ";":
                add(violations, path, root, text, starts, index, "line-comment")
                state = "line"
                index += 1
                continue
            if char == "{" and nxt == "/":
                add(violations, path, root, text, starts, index, "block-comment")
                state = "slash-block"
                index += 2
                continue
            if char == "{":
                add(violations, path, root, text, starts, index, "brace-comment")
                state = "brace"
                index += 1
                continue
            if char in ("'", '"'):
                state = "string"
                quote = char
                escaped = False
                index += 1
                continue
            index += 1
            continue
        if state == "line":
            if char == "\n":
                state = "code"
            index += 1
            continue
        if state == "brace":
            if char == "}":
                state = "code"
            index += 1
            continue
        if state == "slash-block":
            if char == "/" and nxt == "}":
                state = "code"
                index += 2
                continue
            index += 1
            continue
        if state == "string":
            if escaped:
                escaped = False
                index += 1
                continue
            if char == "\\":
                escaped = True
                index += 1
                continue
            if char == quote:
                state = "code"
            index += 1
            continue


def scan_powershell(text: str, path: str, root: str, violations: List[Violation]) -> None:
    starts = line_starts(text)
    index = 0
    length = len(text)
    state = "code"
    quote = ""
    escaped = False
    while index < length:
        char = text[index]
        nxt = text[index + 1] if index + 1 < length else ""
        if state == "code":
            if char == "#":
                add(violations, path, root, text, starts, index, "line-comment")
                state = "line"
                index += 1
                continue
            if char == "<" and nxt == "#":
                add(violations, path, root, text, starts, index, "block-comment")
                state = "block"
                index += 2
                continue
            if char == "@" and nxt in ("'", '"'):
                line_end = text.find("\n", index)
                if line_end == -1:
                    line_end = length
                remainder = text[index + 2:line_end].strip()
                if remainder == "":
                    state = "here"
                    quote = nxt
                    index = line_end + 1
                    continue
            if char in ("'", '"'):
                state = "string"
                quote = char
                escaped = False
                index += 1
                continue
            index += 1
            continue
        if state == "line":
            if char == "\n":
                state = "code"
            index += 1
            continue
        if state == "block":
            if char == "#" and nxt == ">":
                state = "code"
                index += 2
                continue
            index += 1
            continue
        if state == "string":
            if quote == '"' and char == "`":
                index += 2
                continue
            if char == quote:
                if quote == "'" and nxt == "'":
                    index += 2
                    continue
                state = "code"
            index += 1
            continue
        if state == "here":
            if index == 0 or text[index - 1] == "\n":
                if char == quote and nxt == "@":
                    state = "code"
                    index += 2
                    continue
            index += 1
            continue


def scan_file(path: str, root: str) -> List[Violation]:
    violations: List[Violation] = []
    ext = os.path.splitext(path)[1].lower()
    if ext == ".py":
        scan_python(path, root, violations)
        return violations
    text = read_text(path)
    if ext == ".ps1":
        scan_powershell(text, path, root, violations)
    elif ext == ".pas":
        scan_pascal(text, path, root, violations)
    elif ext == ".psc":
        scan_papyrus(text, path, root, violations)
    elif ext in C_LIKE:
        scan_c_like(text, path, root, violations)
    return violations


def iter_targets(root: str, excludes: Sequence[str]) -> Iterable[str]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if name not in SKIP_DIRS)
        for filename in sorted(filenames):
            if os.path.splitext(filename)[1].lower() not in TARGET_EXTS:
                continue
            full = os.path.join(dirpath, filename)
            rel = os.path.relpath(full, root).replace("\\", "/")
            if any(fnmatch.fnmatch(rel, pattern) or rel.startswith(pattern.rstrip("/*")) for pattern in excludes):
                continue
            yield full


def run(root: str, excludes: Sequence[str]) -> Dict[str, object]:
    violations: List[Violation] = []
    scanned = 0
    for path in iter_targets(root, excludes):
        scanned += 1
        violations.extend(scan_file(path, root))
    by_ext: Dict[str, int] = {}
    for item in violations:
        ext = os.path.splitext(str(item["file"]))[1].lower() or "(none)"
        by_ext[ext] = by_ext.get(ext, 0) + 1
    return {
        "root": os.path.abspath(root),
        "scanned": scanned,
        "count": len(violations),
        "by_extension": dict(sorted(by_ext.items())),
        "violations": violations,
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Report comments in source files.")
    parser.add_argument("--path", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    parser.add_argument("--exclude", action="append", default=[])
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = os.path.abspath(args.path)
    if not os.path.isdir(root):
        print(f"not a folder: {root}", file=sys.stderr)
        return 1
    result = run(root, args.exclude)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        for item in result["violations"]:
            print(f"{item['file']}:{item['line']}:{item['col']} {item['token_type']}")
        print(f"scanned {result['scanned']} file(s); {result['count']} comment violation(s)")
        if result["by_extension"]:
            parts = ", ".join(f"{ext} {count}" for ext, count in result["by_extension"].items())
            print(f"by extension: {parts}")
    return 0 if result["count"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
