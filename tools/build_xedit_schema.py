import json
import re
import sys
from pathlib import Path

TOK = re.compile(r"""
 (?P<ws>\s+)|(?P<lc>//[^\n]*)|(?P<bc>\{[^}]*\})|(?P<pc>\(\*.*?\*\))|
 (?P<str>(?:'(?:[^']|'')*'|\#\$?[0-9A-Fa-f]+)+)|
 (?P<num>\$[0-9A-Fa-f]+|\d+\.\d+(?:[eE][+-]?\d+)?|\d+(?:[eE][+-]?\d+)?)|
 (?P<id>&?[A-Za-z_][A-Za-z0-9_]*)|
 (?P<op>:=|<=|>=|<>|\.\.|[-+*/=<>()\[\],;:.@^])
""", re.X | re.S)

BLOCK_OPEN = {"begin", "case", "try", "record", "asm"}


def tokenize(text):
    out = []
    pos = 0
    n = len(text)
    while pos < n:
        m = TOK.match(text, pos)
        if not m:
            pos += 1
            continue
        pos = m.end()
        k = m.lastgroup
        if k in ("ws", "lc", "bc", "pc"):
            continue
        v = m.group(k)
        if k == "id":
            v = v.lstrip("&")
            out.append(("id", v, v.lower()))
        elif k == "str":
            s = ""
            for part in re.findall(r"'(?:[^']|'')*'|\#\$?[0-9A-Fa-f]+", v):
                if part.startswith("'"):
                    s += part[1:-1].replace("''", "'")
                else:
                    num = part[1:]
                    s += chr(int(num[1:], 16) if num.startswith("$") else int(num))
            out.append(("str", s, s))
        elif k == "num":
            if v.startswith("$"):
                val = int(v[1:], 16)
            elif "." in v or "e" in v.lower():
                val = float(v)
            else:
                val = int(v)
            out.append(("num", val, v))
        else:
            out.append(("op", v, v))
    out.append(("eof", None, None))
    return out


class Unknown:
    def __init__(self, why=""):
        self.why = why

    def __repr__(self):
        return f"Unknown({self.why})"


UNK = Unknown()


class Sig(str):
    pass


class IntType:
    def __init__(self, name, size):
        self.name = name
        self.size = size


class Def:
    def __init__(self, kind, sig=None, **kw):
        self.kind = kind
        self.sig = sig
        self.kw = kw

    def with_sig(self, sig):
        d = Def(self.kind, sig, **self.kw)
        return d

    def __repr__(self):
        return f"Def({self.kind},{self.sig})"


class Routine:
    def __init__(self, name, params, body, is_func):
        self.name = name
        self.params = params
        self.body = body
        self.is_func = is_func


class Parser:
    def __init__(self, toks, i=0):
        self.t = toks
        self.i = i

    def peek(self, k=0):
        return self.t[self.i + k]

    def low(self, k=0):
        return self.t[self.i + k][2]

    def next(self):
        tok = self.t[self.i]
        self.i += 1
        return tok

    def accept(self, v):
        if self.low() == v:
            self.i += 1
            return True
        return False

    def expect(self, v):
        if self.low() != v:
            raise SyntaxError(f"expected {v} got {self.peek()} at {self.i}")
        self.i += 1

    def expr(self):
        return self.rel()

    def rel(self):
        a = self.add()
        while self.low() in ("=", "<>", "<", ">", "<=", ">=", "in", "is", "as"):
            op = self.next()[2]
            b = self.add()
            a = ("bin", op, a, b)
        return a

    def add(self):
        a = self.mul()
        while self.low() in ("+", "-", "or", "xor"):
            op = self.next()[2]
            b = self.mul()
            a = ("bin", op, a, b)
        return a

    def mul(self):
        a = self.unary()
        while self.low() in ("*", "/", "div", "mod", "and", "shl", "shr"):
            op = self.next()[2]
            b = self.unary()
            a = ("bin", op, a, b)
        return a

    def unary(self):
        if self.low() in ("not", "-", "+", "@"):
            op = self.next()[2]
            return ("un", op, self.unary())
        return self.postfix()

    def args(self, close):
        items = []
        if self.low() == close:
            self.next()
            return items
        while True:
            e = self.expr()
            if self.low() == "..":
                self.next()
                e2 = self.expr()
                e = ("range", e, e2)
            if self.low() == ":":
                self.next()
                self.expr()
                if self.low() == ":":
                    self.next()
                    self.expr()
            items.append(e)
            if self.accept(","):
                continue
            self.expect(close)
            return items

    def postfix(self):
        a = self.primary()
        while True:
            lw = self.low()
            if lw == "(":
                self.next()
                a = ("call", a, self.args(")"))
            elif lw == ".":
                self.next()
                name = self.next()[2]
                a = ("dot", a, name)
            elif lw == "[":
                self.next()
                a = ("index", a, self.args("]"))
            elif lw == "^":
                self.next()
            else:
                return a

    def primary(self):
        k, v, lw = self.next()
        if k == "id" and lw in ("function", "procedure"):
            depth = 0
            while True:
                tk = self.peek()
                if tk[1] == "(":
                    depth += 1
                elif tk[1] == ")":
                    depth -= 1
                elif depth == 0 and tk[0] == "id" and tk[2] in ("begin", "var"):
                    break
                self.next()
            while self.low() != "begin":
                self.next()
            self.i = match_block_end(self.t, self.i) + 1
            return ("anon",)
        if k == "num":
            return ("num", v)
        if k == "str":
            return ("str", v)
        if k == "id":
            return ("id", v, lw)
        if v == "(":
            e = self.expr()
            self.expect(")")
            return e
        if v == "[":
            return ("list", self.args("]"))
        raise SyntaxError(f"bad primary {v} at {self.i}")


def match_block_end(toks, i):
    depth = 0
    while True:
        lw = toks[i][2]
        if toks[i][0] == "id" and lw in BLOCK_OPEN:
            depth += 1
        elif toks[i][0] == "id" and lw == "end":
            depth -= 1
            if depth == 0:
                return i
        elif toks[i][0] == "eof":
            return i
        i += 1


DIRECTIVES = {"overload", "inline", "forward", "external", "stdcall", "cdecl", "register", "static",
              "virtual", "override", "reintroduce", "abstract", "assembler", "deprecated", "platform"}


def parse_routines(toks, i, routines):
    while toks[i][0] != "eof":
        lw = toks[i][2]
        if toks[i][0] == "id" and lw in ("procedure", "function"):
            i = parse_routine(toks, i, routines)
        elif toks[i][0] == "id" and lw in ("begin", "initialization"):
            if lw == "initialization":
                return i
            i = match_block_end(toks, i) + 1
        else:
            i += 1
    return i


def parse_routine(toks, i, routines):
    is_func = toks[i][2] == "function"
    i += 1
    name = toks[i][2]
    i += 1
    while toks[i][1] == ".":
        name = name + "." + toks[i + 1][2]
        i += 2
    params = []
    if toks[i][1] == "(":
        depth = 0
        group = []
        default = False
        i += 1
        seg = []
        while True:
            tk = toks[i]
            if tk[1] == "(":
                depth += 1
            elif tk[1] == ")":
                if depth == 0:
                    break
                depth -= 1
            seg.append(tk)
            i += 1
        i += 1
        groups = []
        cur = []
        for tk in seg:
            if tk[1] == ";":
                groups.append(cur)
                cur = []
            else:
                cur.append(tk)
        if cur:
            groups.append(cur)
        for g in groups:
            names = []
            for tk in g:
                if tk[1] == ":":
                    break
                if tk[0] == "id" and tk[2] not in ("const", "var", "out"):
                    names.append(tk[2])
            params.extend(names)
    if toks[i][1] == ":":
        while toks[i][1] != ";":
            i += 1
    if toks[i][1] == ";":
        i += 1
    no_body = False
    while toks[i][0] == "id" and toks[i][2] in DIRECTIVES:
        if toks[i][2] in ("forward", "external"):
            no_body = True
        i += 1
        if toks[i][1] == ";":
            i += 1
    if no_body:
        return i
    while True:
        lw = toks[i][2]
        if toks[i][0] == "id" and lw in ("procedure", "function"):
            i = parse_routine(toks, i, routines)
        elif toks[i][0] == "id" and lw in ("var", "const", "type", "label"):
            i += 1
            while not (toks[i][0] == "id" and toks[i][2] in ("procedure", "function", "begin", "var", "const", "type")):
                if toks[i][0] == "id" and toks[i][2] in ("record", "case"):
                    i = match_block_end(toks, i) + 1
                else:
                    i += 1
        elif toks[i][0] == "id" and lw == "begin":
            end = match_block_end(toks, i)
            routines.setdefault(name, []).append(Routine(name, params, (i + 1, end), is_func))
            i = end + 1
            if toks[i][1] == ";":
                i += 1
            return i
        elif toks[i][0] == "eof":
            return i
        else:
            return i


INT_TYPES = {"it0": 0, "itu8": 1, "its8": 1, "itu16": 2, "its16": 2, "itu32": 4, "its32": 4,
             "itu64": 8, "its64": 8, "itu24": 3, "itu6to30": None}
GAME_MODES = ["gmtes3", "gmtes4", "gmfo3", "gmfnv", "gmtes5", "gmenderal", "gmfo4", "gmsse", "gmtes5vr",
              "gmenderalse", "gmfo4vr", "gmfo76", "gmsf1"]


class Halt(Exception):
    pass


class Interp:
    def __init__(self, toks_by_file, sigs):
        self.files = toks_by_file
        self.sigs = sigs
        self.routines = {}
        self.globals = {}
        self.records = {}
        self.depth = 0
        self.unknown_calls = {}

    def lookup_routine(self, name):
        for toks, routines in self.files:
            if name in routines:
                return toks, routines[name]
        return None, None

    def resolve_id(self, lw, orig, env):
        if lw in env:
            return env[lw]
        if lw in self.globals:
            return self.globals[lw]
        if lw in self.sigs:
            return Sig(self.sigs[lw])
        if lw in INT_TYPES:
            return IntType(lw, INT_TYPES[lw])
        if lw in ("true",):
            return True
        if lw in ("false",):
            return False
        if lw == "nil":
            return None
        if lw == "wbsimplerecords":
            return False
        if lw == "wbgamemode":
            return "gmfo4"
        if lw in GAME_MODES:
            return lw
        if lw == "wbisfallout4":
            return True
        if lw.startswith("wbis") and lw in ("wbisfallout76", "wbisstarfield", "wbisskyrim", "wbisoblivion",
                                            "wbisfallout3", "wbisfalloutnv", "wbisenderal", "wbismorrowind"):
            return False
        if lw.startswith("cp") or lw.startswith("df") or lw.startswith("wbcollapse"):
            return ("flag", lw)
        toks, rs = self.lookup_routine(lw)
        if rs is not None:
            r = [x for x in rs if x.is_func]
            if r and any(len(x.params) == 0 for x in r):
                return self.call_user(lw, [], env)
            return ("routine", lw)
        if lw in BUILTIN_NAMES:
            return self.call_builtin(lw, [], env)
        return Unknown(lw)

    def ev(self, node, env):
        k = node[0]
        if k == "num":
            return node[1]
        if k == "str":
            s = node[1]
            if len(s) == 4 and s.isupper():
                return Sig(s)
            return s
        if k == "id":
            return self.resolve_id(node[2], node[1], env)
        if k == "list":
            out = []
            for it in node[1]:
                if it[0] == "range":
                    continue
                out.append(self.ev(it, env))
            return out
        if k == "call":
            f = node[1]
            args = [self.ev(a, env) for a in node[2]]
            if f[0] == "id":
                return self.call(f[2], args, env)
            if f[0] == "dot":
                base = self.ev(f[1], env)
                return base if isinstance(base, Def) else UNK
            return UNK
        if k == "dot":
            base = self.ev(node[1], env)
            return base if isinstance(base, Def) else UNK
        if k == "index":
            return UNK
        if k == "un":
            v = self.ev(node[2], env)
            if node[1] == "not":
                return (not v) if isinstance(v, bool) else UNK
            if node[1] == "-":
                return -v if isinstance(v, (int, float)) and not isinstance(v, bool) else UNK
            return v
        if k == "bin":
            op = node[1]
            a = self.ev(node[2], env)
            b = self.ev(node[3], env)
            if op == "in":
                if isinstance(a, str) and a in GAME_MODES and isinstance(b, list):
                    return a in b
                return UNK
            if op in ("=", "<>", "<", ">", "<=", ">="):
                if isinstance(a, str) and a in GAME_MODES and isinstance(b, str) and b in GAME_MODES:
                    ia, ib = GAME_MODES.index(a), GAME_MODES.index(b)
                    return {"=": ia == ib, "<>": ia != ib, "<": ia < ib, ">": ia > ib,
                            "<=": ia <= ib, ">=": ia >= ib}[op]
                if isinstance(a, (int, float, str)) and isinstance(b, type(a)) and not isinstance(a, bool):
                    return {"=": a == b, "<>": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
                return UNK
            if op in ("and", "or"):
                if isinstance(a, bool) and isinstance(b, bool):
                    return (a and b) if op == "and" else (a or b)
                if op == "and" and (a is False or b is False):
                    return False
                if op == "or" and (a is True or b is True):
                    return True
                return UNK
            if op == "+":
                if isinstance(a, list) and isinstance(b, list):
                    return a + b
                if isinstance(a, str) and isinstance(b, str):
                    return a + b
                if isinstance(a, int) and isinstance(b, int):
                    return a + b
                return UNK
            if op in ("-", "*", "div", "shl", "or"):
                if isinstance(a, int) and isinstance(b, int):
                    return {"-": a - b, "*": a * b, "div": a // b if b else 0, "shl": a << b}[op]
            return UNK
        if k == "range":
            return UNK
        return UNK

    def call(self, name, args, env):
        if name in BUILTIN_NAMES:
            return self.call_builtin(name, args, env)
        toks, rs = self.lookup_routine(name)
        if rs is not None:
            return self.call_user(name, args, env)
        self.unknown_calls[name] = self.unknown_calls.get(name, 0) + 1
        return Unknown(name)

    def pick_overload(self, rs, args):
        cands = [r for r in rs if len(r.params) >= len(args)]
        if not cands:
            cands = rs
        first_sig = bool(args) and isinstance(args[0], Sig)
        best = None
        for r in cands:
            psig = bool(r.params) and "signature" in r.params[0]
            if psig == first_sig:
                if best is None or len(r.params) < len(best.params):
                    best = r
        return best or cands[0]

    def call_user(self, name, args, env):
        toks, rs = self.lookup_routine(name)
        r = self.pick_overload(rs, args)
        if self.depth > 40:
            return Unknown("depth")
        local = {}
        for i, p in enumerate(r.params):
            local[p] = args[i] if i < len(args) else None
        local["result"] = Unknown(name + "()")
        local[name] = local["result"]
        self.depth += 1
        try:
            self.exec_block(toks, r.body[0], r.body[1], local)
        except Halt:
            pass
        finally:
            self.depth -= 1
        res = local.get("result")
        if isinstance(res, Unknown) and not isinstance(local.get(name), Unknown):
            res = local.get(name)
        return res

    def exec_block(self, toks, i, end, env):
        while i < end:
            i = self.stmt(toks, i, end, env)

    def skip_stmt(self, toks, i, end):
        depth = 0
        while i < end:
            tk = toks[i]
            lw = tk[2]
            if tk[0] == "op" and lw in ("(", "["):
                depth += 1
            elif tk[0] == "op" and lw in (")", "]"):
                depth -= 1
            elif tk[0] == "id" and lw in BLOCK_OPEN:
                j = match_block_end(toks, i)
                i = j + 1
                continue
            elif depth == 0 and tk[0] == "op" and lw == ";":
                return i + 1
            elif depth == 0 and tk[0] == "id" and lw in ("else", "end", "until", "except", "finally"):
                return i
            i += 1
        return i

    def stmt(self, toks, i, end, env):
        tk = toks[i]
        lw = tk[2]
        if tk[0] == "op" and lw == ";":
            return i + 1
        if tk[0] == "id" and lw == "begin":
            j = match_block_end(toks, i)
            self.exec_block(toks, i + 1, j, env)
            i = j + 1
            if toks[i][1] == ";":
                i += 1
            return i
        if tk[0] == "id" and lw == "if":
            p = Parser(toks, i + 1)
            try:
                cond = self.ev(p.expr(), env)
            except SyntaxError:
                return self.skip_stmt(toks, i, end)
            p.expect("then")
            j = p.i
            then_start = j
            j_after_then = self.skip_branch(toks, then_start, end)
            else_start = None
            k = j_after_then
            if toks[k][2] == "else":
                else_start = k + 1
                k = self.skip_branch(toks, else_start, end)
            if cond is True:
                self.stmt(toks, then_start, end, env)
            elif cond is False:
                if else_start is not None:
                    self.stmt(toks, else_start, end, env)
            if toks[k][1] == ";":
                k += 1
            return k
        if tk[0] == "id" and lw in ("for", "while", "repeat", "case", "with", "try", "raise", "exit", "asm", "inc", "dec"):
            if lw == "exit":
                raise Halt()
            return self.skip_stmt(toks, i, end)
        if tk[0] == "id" and lw in ("end", "else", "until", "except", "finally"):
            return i + 1
        p = Parser(toks, i)
        try:
            target = p.postfix()
            if p.low() == ":=":
                p.next()
                rhs = p.expr()
                val = self.ev(rhs, env)
                if target[0] == "id":
                    name = target[2]
                    if name in env:
                        env[name] = val
                    else:
                        self.globals[name] = val
                j = p.i
            else:
                if target[0] == "id":
                    self.call(target[2], [], env)
                else:
                    self.ev(target, env)
                j = p.i
        except (SyntaxError, IndexError, RecursionError):
            return self.skip_stmt(toks, i, end)
        if toks[j][1] == ";":
            j += 1
        return j

    def skip_branch(self, toks, i, end):
        tk = toks[i]
        if tk[0] == "id" and tk[2] == "begin":
            return match_block_end(toks, i) + 1
        if tk[0] == "id" and tk[2] == "if":
            p = Parser(toks, i + 1)
            p.expr()
            p.expect("then")
            k = self.skip_branch(toks, p.i, end)
            if toks[k][2] == "else":
                k = self.skip_branch(toks, k + 1, end)
            return k
        depth = 0
        while i < end:
            tk = toks[i]
            lw = tk[2]
            if tk[0] == "op" and lw in ("(", "["):
                depth += 1
            elif tk[0] == "op" and lw in (")", "]"):
                depth -= 1
            elif tk[0] == "id" and lw in BLOCK_OPEN:
                i = match_block_end(toks, i) + 1
                continue
            elif depth == 0 and ((tk[0] == "op" and lw == ";") or (tk[0] == "id" and lw in ("else", "end"))):
                return i
            i += 1
        return i

    def call_builtin(self, name, args, env):
        return BUILTINS[name](self, args)


def split_sig(args):
    if args and isinstance(args[0], Sig):
        return args[0], args[1:]
    return None, args


def first_def_list(args):
    for a in args:
        if isinstance(a, list) and any(isinstance(x, (Def, Unknown)) for x in a):
            return a
    for a in args:
        if isinstance(a, list) and len(a) == 0:
            return a
    return None


def mk(kind, sig=None, **kw):
    return Def(kind, sig, **kw)


def b_formid(it, args):
    sig, rest = split_sig(args)
    return mk("fid", sig)


def b_integer(it, args):
    sig, rest = split_sig(args)
    for a in rest:
        if isinstance(a, IntType):
            if a.size is None:
                return mk("unk", sig)
            return mk("n", sig, s=a.size)
    return mk("unk", sig)


def b_float(it, args):
    sig, rest = split_sig(args)
    return mk("n", sig, s=4)


def b_bytes(it, args):
    sig, rest = split_sig(args)
    size = 0
    if len(rest) >= 2:
        v = rest[1]
        if isinstance(v, bool):
            size = 0
        elif isinstance(v, int):
            size = v
        else:
            return mk("unk", sig)
    if size > 0:
        return mk("n", sig, s=size)
    if size == 0:
        return mk("rest", sig)
    if size == -255:
        return mk("n", sig, s=0)
    if size in (-1, -2, -4):
        return mk("pb", sig, p={-1: 4, -2: 2, -4: 1}[size])
    return mk("unk", sig)


def b_unknown(it, args):
    sig, rest = split_sig(args)
    if sig is None and rest and isinstance(rest[0], int) and not isinstance(rest[0], bool):
        return mk("n", None, s=rest[0])
    return mk("rest", sig)


def b_unused(it, args):
    sig, rest = split_sig(args)
    if rest and isinstance(rest[0], int) and not isinstance(rest[0], bool):
        return mk("n", sig, s=rest[0]) if rest[0] > 0 else mk("rest", sig)
    return mk("rest", sig)


def b_empty(it, args):
    sig, rest = split_sig(args)
    return mk("n", sig, s=0)


def b_string(it, args):
    sig, rest = split_sig(args)
    if rest and isinstance(rest[0], bool):
        rest = rest[1:]
    size = 0
    if len(rest) >= 2 and isinstance(rest[1], int) and not isinstance(rest[1], bool):
        size = rest[1]
    if size > 0:
        return mk("n", sig, s=size)
    return mk("zs", sig)


def b_lstring(it, args):
    sig, rest = split_sig(args)
    return mk("lstr", sig)


def b_lenstring(it, args):
    sig, rest = split_sig(args)
    p = 4
    if len(rest) >= 2 and isinstance(rest[1], int) and not isinstance(rest[1], bool):
        p = rest[1]
    return mk("ls", sig, p=p)


def clean_members(lst):
    out = []
    for x in lst:
        if x is None:
            continue
        if isinstance(x, Def):
            out.append(x)
        else:
            out.append(mk("unk"))
    return out


def b_struct(it, args):
    sig, rest = split_sig(args)
    lst = first_def_list(rest)
    if lst is None:
        return mk("unk", sig)
    return mk("struct", sig, m=clean_members(lst))


def b_union(it, args):
    sig, rest = split_sig(args)
    lst = first_def_list(rest)
    if lst is None:
        return mk("unk", sig)
    return mk("union", sig, m=clean_members(lst))


def b_array(it, args):
    sig, rest = split_sig(args)
    el = None
    idx = None
    for i, a in enumerate(rest):
        if isinstance(a, Def):
            el, idx = a, i
            break
        if isinstance(a, Unknown) and i >= 1:
            el, idx = mk("unk"), i
            break
    if el is None:
        return mk("unk", sig)
    count = 0
    if idx + 1 < len(rest):
        c = rest[idx + 1]
        if isinstance(c, bool):
            count = 0
        elif isinstance(c, int):
            count = c
        elif isinstance(c, list) and all(isinstance(x, str) for x in c):
            count = len(c)
        elif c is None:
            count = 0
        elif isinstance(c, tuple) and c[0] == "routine":
            count = "cb"
        elif isinstance(c, Unknown):
            count = "cb"
        elif isinstance(c, tuple) and c[0] == "flag":
            count = 0
    return mk("arr", sig, e=el, c=count)


def b_subrecord(it, args):
    sig, rest = split_sig(args)
    for a in rest:
        if isinstance(a, Def):
            return a.with_sig(sig) if sig is not None else a
    return mk("unk", sig)


def b_arraypt(it, args):
    sig, rest = split_sig(args)
    return mk("unk", sig)


def b_rstruct(it, args):
    lst = first_def_list(args)
    if lst is None:
        return mk("unk")
    return mk("rs", None, m=clean_members(lst))


def b_rarray(it, args):
    for a in args[1:]:
        if isinstance(a, Def):
            return mk("ra", None, e=a)
    return mk("unk")


def b_runion(it, args):
    lst = first_def_list(args)
    if lst is None:
        return mk("unk")
    return mk("ru", None, m=clean_members(lst))


def b_record(it, args):
    sig, rest = split_sig(args)
    if sig is None:
        return UNK
    lst = first_def_list(rest)
    if lst is None:
        return UNK
    d = mk("rec", sig, m=clean_members(lst))
    it.records[str(sig)] = d
    return d


def b_fromversion(it, args):
    sig = None
    inner = None
    for a in args[1:]:
        if isinstance(a, Sig) and sig is None:
            sig = a
        elif isinstance(a, Def):
            inner = a
    if inner is None:
        return UNK
    if sig is not None:
        inner = inner.with_sig(sig)
    if inner.sig is not None:
        return inner
    return mk("opt", None, e=inner)


def b_ifthen(it, args):
    if len(args) < 3:
        return UNK
    c, a, b = args[0], args[1], args[2]
    if c is True:
        return a
    if c is False:
        return b
    if isinstance(a, Def) and isinstance(b, Def) and a.sig is None and b.sig is None:
        return mk("union", None, m=[a, b])
    if isinstance(a, Def) and b is None:
        return mk("opt", None, e=a) if a.sig is None else a
    return UNK


def b_char4(it, args):
    return mk("n", None, s=4)


def b_unknownval(it, args):
    sig, rest = split_sig(args)
    return mk("unk", sig)


def b_length(it, args):
    if args and isinstance(args[0], (list, str)):
        return len(args[0])
    return UNK


def b_passthru(it, args):
    return UNK


def b_combine(it, args):
    if len(args) == 2 and isinstance(args[0], list) and isinstance(args[1], list):
        return args[0] + args[1]
    return UNK


def b_make(it, args):
    if len(args) == 1 and isinstance(args[0], list):
        return args[0]
    return UNK


BUILTINS = {
    "wbformid": b_formid, "wbformidck": b_formid, "wbformidcknoreach": b_formid, "wbformidnoreach": b_formid,
    "wbrefid": b_formid, "wbinteger": b_integer, "wbintegert": b_integer, "wbfloat": b_float,
    "wbfloatt": b_float, "wbfloatangle": b_float, "wbbytearray": b_bytes, "wbbytearrayt": b_bytes,
    "wbunknown": b_unknown, "wbunused": b_unused, "wbempty": b_empty, "wbstring": b_string,
    "wbstringkc": b_string, "wbstringlc": b_string, "wbstringt": b_string, "wbstringforward": b_string,
    "wbstringmgefcode": b_string, "wblstring": b_lstring, "wblstringkc": b_lstring, "wblenstring": b_lenstring,
    "wblenstringt": b_lenstring, "wbstruct": b_struct, "wbstructsk": b_struct, "wbstructexsk": b_struct,
    "wbunion": b_union, "wbarray": b_array, "wbarrays": b_array, "wbarraypt": b_arraypt,
    "wbrstruct": b_rstruct, "wbrstructsk": b_rstruct, "wbrstructexsk": b_rstruct, "wbrstructs": b_unknownval,
    "wbstructs": b_unknownval, "wbrarray": b_rarray, "wbrarrays": b_rarray, "wbrunion": b_runion,
    "wbrecord": b_record, "wbrefrecord": b_record, "wbfromversion": b_fromversion, "wbfromsize": b_fromversion,
    "wbbelowversion": b_fromversion, "ifthen": b_ifthen, "wbchar4": b_char4, "wbrecursive": b_unknownval,
    "wbreflection": b_unknownval, "length": b_length, "combinevarrecs": b_combine, "makevarrecs": b_make,
    "wbaddgrouporder": b_passthru, "wbsubrecord": b_subrecord,
}
BUILTIN_NAMES = set(BUILTINS)


def load_sigs(path):
    sigs = {}
    for m in re.finditer(r"\b([A-Za-z_0-9]+)\s*:\s*TwbSignature\s*=\s*'([^']{4})'", path.read_text(encoding="latin1")):
        sigs[m.group(1).lower()] = m.group(2)
    return sigs


def ser(d, seen=None):
    if d is None:
        return {"t": "unk"}
    k = d.kind
    if k == "fid":
        return {"t": "fid"}
    if k == "n":
        return {"t": "n", "s": d.kw["s"]}
    if k in ("zs", "rest", "lstr", "unk"):
        return {"t": k}
    if k == "ls":
        return {"t": "ls", "p": d.kw["p"]}
    if k == "pb":
        return {"t": "pb", "p": d.kw["p"]}
    if k == "struct":
        return {"t": "struct", "m": [ser(x) for x in d.kw["m"]]}
    if k == "union":
        return {"t": "union", "m": [ser(x) for x in d.kw["m"]]}
    if k == "arr":
        return {"t": "arr", "e": ser(d.kw["e"]), "c": d.kw["c"]}
    if k == "opt":
        return {"t": "opt", "e": ser(d.kw["e"])}
    return {"t": "unk"}


def collect(d, out, depth=0):
    if depth > 60 or d is None:
        return
    k = d.kind
    if k in ("rs", "ru", "rec"):
        for x in d.kw["m"]:
            collect(x, out, depth + 1)
        return
    if k == "ra":
        collect(d.kw["e"], out, depth + 1)
        return
    if d.sig is not None:
        out.setdefault(str(d.sig), [])
        s = ser(d)
        if s not in out[str(d.sig)]:
            out[str(d.sig)].append(s)


def has_fid(s):
    t = s["t"]
    if t == "fid":
        return True
    if t in ("struct", "union"):
        return any(has_fid(x) for x in s["m"])
    if t in ("arr", "opt"):
        return has_fid(s["e"])
    return False


def has_unk(s):
    t = s["t"]
    if t == "unk":
        return True
    if t in ("struct", "union"):
        return any(has_unk(x) for x in s["m"])
    if t in ("arr", "opt"):
        return has_unk(s["e"])
    return False


def main():
    core = Path(sys.argv[1])
    out_path = Path(sys.argv[2])
    sigs = load_sigs(core / "wbDefinitionsSignatures.pas")
    files = []
    for name in ("wbDefinitionsFO4.pas", "wbDefinitionsCommon.pas"):
        text = (core / name).read_text(encoding="latin1")
        toks = tokenize(text)
        start = next(i for i, t in enumerate(toks) if t[0] == "id" and t[2] == "implementation")
        routines = {}
        parse_routines(toks, start + 1, routines)
        files.append((toks, routines))
    sys.setrecursionlimit(20000)
    it = Interp(files, sigs)
    it.call_user("definefo4", [], {})
    schema = {}
    for rsig, d in sorted(it.records.items()):
        subs = {}
        collect(d, subs)
        if subs:
            schema[rsig] = subs
    n_sub = sum(len(v) for v in schema.values())
    n_fid = sum(1 for v in schema.values() for defs in v.values() if any(has_fid(x) for x in defs))
    n_unk = sum(1 for v in schema.values() for defs in v.values() if all(has_unk(x) for x in defs))
    meta = {"source": "xEdit 4.1.5f Core/wbDefinitionsFO4.pas + wbDefinitionsCommon.pas (MPL 2.0, layout facts only)",
            "records": len(schema), "subrecords": n_sub, "with_formids": n_fid, "unresolved": n_unk}
    out_path.write_text(json.dumps({"meta": meta, "records": schema}, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    print(json.dumps(meta))
    top = sorted(it.unknown_calls.items(), key=lambda kv: -kv[1])[:40]
    print("unknown calls:", top)


if __name__ == "__main__":
    main()
