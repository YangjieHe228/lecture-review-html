#!/usr/bin/env python3
"""
零依赖轻量 LaTeX -> 原生 MathML 转换器（用于 build_review.py 构建期渲染公式）。
若环境已安装 latex2mathml 则优先调用；否则使用内置递归下降转换器，支持课程常见数学公式。
"""
import html as html_mod
import re

try:
    from latex2mathml.converter import convert as _ext_convert  # type: ignore
except ImportError:
    _ext_convert = None


_GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ϵ",
    "varepsilon": "ε", "zeta": "ζ", "eta": "η", "theta": "θ", "vartheta": "ϑ",
    "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν",
    "xi": "ξ", "pi": "π", "varpi": "ϖ", "rho": "ρ", "varrho": "ϱ",
    "sigma": "σ", "varsigma": "ς", "tau": "τ", "upsilon": "υ", "phi": "ϕ",
    "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ",
    "Pi": "Π", "Sigma": "Σ", "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ",
    "Omega": "Ω", "ell": "ℓ", "hbar": "ℏ", "imath": "ı", "jmath": "ȷ",
}

_OPS = {
    "cdot": "·", "times": "×", "div": "÷", "pm": "±", "mp": "∓",
    "ast": "∗", "star": "⋆", "circ": "∘", "bullet": "•",
    "le": "≤", "leq": "≤", "ge": "≥", "geq": "≥", "neq": "≠", "ne": "≠",
    "approx": "≈", "equiv": "≡", "sim": "∼", "simeq": "≃", "cong": "≅",
    "propto": "∝", "ll": "≪", "gg": "≫",
    "to": "→", "rightarrow": "→", "leftarrow": "←", "leftrightarrow": "↔",
    "Rightarrow": "⇒", "Leftarrow": "⇐", "Leftrightarrow": "⇔",
    "implies": "⟹", "iff": "⟺", "mapsto": "↦",
    "infty": "∞", "partial": "∂", "nabla": "∇", "emptyset": "∅", "varnothing": "∅",
    "in": "∈", "notin": "∉", "ni": "∋",
    "subset": "⊂", "subseteq": "⊆", "supset": "⊃", "supseteq": "⊇",
    "cup": "∪", "cap": "∩", "setminus": "∖",
    "forall": "∀", "exists": "∃", "nexists": "∄", "neg": "¬",
    "land": "∧", "lor": "∨", "wedge": "∧", "vee": "∨",
    "ldots": "…", "dots": "…", "cdots": "⋯", "vdots": "⋮", "ddots": "⋱",
    "prime": "′", "angle": "∠", "perp": "⊥", "parallel": "∥",
    "lvert": "|", "rvert": "|", "lVert": "‖", "rVert": "‖",
    "langle": "⟨", "rangle": "⟩", "lceil": "⌈", "rceil": "⌉",
    "lfloor": "⌊", "rfloor": "⌋",
    "%": "%", "$": "$", "&": "&", "#": "#", "_": "_",
    "{": "{", "}": "}", "|": "‖",
    ",": "\u2009", ":": "\u2005", ";": "\u2004", " ": "\u00a0",
    "quad": "\u2003", "qquad": "\u2003\u2003", "!": "",
}

_LARGE_OPS = {
    "sum": "∑", "prod": "∏", "coprod": "∐",
    "int": "∫", "iint": "∬", "iiint": "∭", "oint": "∮",
    "bigcup": "⋃", "bigcap": "⋂", "bigoplus": "⨁", "bigotimes": "⨂",
}

_LIMIT_FUNCS = {
    "lim", "limsup", "liminf", "sup", "inf", "max", "min", "argmax", "argmin",
}

_STD_FUNCS = {
    "sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan",
    "sinh", "cosh", "tanh", "log", "ln", "exp", "det", "dim", "ker",
    "rank", "tr", "Pr", "Var", "Cov", "Corr", "E", "NPV", "IRR", "WACC",
}

_BLACKBOARD = {
    "E": "𝔼", "R": "ℝ", "N": "ℕ", "Z": "ℤ", "Q": "ℚ", "C": "ℂ", "P": "ℙ", "F": "𝔽", "1": "𝟙",
}

_ACCENTS = {
    "bar": "¯", "overline": "¯", "hat": "^", "widehat": "^",
    "tilde": "~", "widetilde": "~", "vec": "→", "dot": "˙", "ddot": "¨",
}

_TEXT_CMDS = {"text", "textrm", "textbf", "textit", "mbox", "hbox"}
_UPRIGHT_CMDS = {"mathrm", "operatorname", "mathbf", "boldsymbol"}


def _esc(s: str) -> str:
    return html_mod.escape(s, quote=False)


class _Parser:
    def __init__(self, src: str):
        self.src = src
        self.n = len(src)
        self.i = 0

    def _skip_ws(self) -> None:
        while self.i < self.n and self.src[self.i].isspace():
            self.i += 1

    def _read_braced_raw(self) -> str:
        """读取 {...} 内的原始文本（用于 \\text 等）。"""
        self._skip_ws()
        if self.i >= self.n:
            return ""
        if self.src[self.i] != "{":
            ch = self.src[self.i]
            self.i += 1
            return ch
        self.i += 1
        depth = 1
        start = self.i
        while self.i < self.n and depth > 0:
            ch = self.src[self.i]
            if ch == "\\" and self.i + 1 < self.n:
                self.i += 2
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    out = self.src[start:self.i]
                    self.i += 1
                    return out
            self.i += 1
        return self.src[start:]

    def _read_optional_bracket(self) -> str | None:
        self._skip_ws()
        if self.i < self.n and self.src[self.i] == "[":
            self.i += 1
            depth = 1
            start = self.i
            while self.i < self.n and depth > 0:
                if self.src[self.i] == "[":
                    depth += 1
                elif self.src[self.i] == "]":
                    depth -= 1
                    if depth == 0:
                        raw = self.src[start:self.i]
                        self.i += 1
                        return raw
                self.i += 1
            return self.src[start:]
        return None

    def _read_cmd_name(self) -> str:
        # assumes self.src[self.i] == '\\'
        self.i += 1
        if self.i >= self.n:
            return ""
        if self.src[self.i].isalpha():
            start = self.i
            while self.i < self.n and self.src[self.i].isalpha():
                self.i += 1
            return self.src[start:self.i]
        ch = self.src[self.i]
        self.i += 1
        return ch

    def parse_seq(self, stop_char: str | None = None, stop_right: bool = False) -> list[str]:
        nodes: list[str] = []
        while self.i < self.n:
            self._skip_ws()
            if self.i >= self.n:
                break
            ch = self.src[self.i]
            if stop_char and ch == stop_char:
                self.i += 1
                break
            if stop_right and self.src.startswith("\\right", self.i):
                # 仅在后面不是字母时触发
                after = self.i + 6
                if after >= self.n or not self.src[after].isalpha():
                    break
            node = self.parse_scripted()
            if node:
                nodes.append(node)
        return nodes

    def parse_group(self) -> str:
        self._skip_ws()
        if self.i >= self.n:
            return "<mrow></mrow>"
        if self.src[self.i] == "{":
            self.i += 1
            inner = self.parse_seq(stop_char="}")
            if len(inner) == 1:
                return inner[0]
            return f"<mrow>{''.join(inner)}</mrow>"
        node, _ = self.parse_atom()
        return node or "<mrow></mrow>"

    def parse_scripted(self) -> str:
        base, is_large = self.parse_atom()
        if not base:
            return ""
        sub = None
        sup = None
        while True:
            self._skip_ws()
            if self.i >= self.n:
                break
            ch = self.src[self.i]
            if ch == "_" and sub is None:
                self.i += 1
                sub = self.parse_group()
            elif ch == "^" and sup is None:
                self.i += 1
                sup = self.parse_group()
            else:
                break
        if sub is not None and sup is not None:
            tag = "munderover" if is_large else "msubsup"
            return f"<{tag}>{base}{sub}{sup}</{tag}>"
        if sub is not None:
            tag = "munder" if is_large else "msub"
            return f"<{tag}>{base}{sub}</{tag}>"
        if sup is not None:
            tag = "mover" if is_large else "msup"
            return f"<{tag}>{base}{sup}</{tag}>"
        return base

    def parse_atom(self) -> tuple[str, bool]:
        """返回 (mathml_str, is_large_op)。"""
        self._skip_ws()
        if self.i >= self.n:
            return "", False
        ch = self.src[self.i]

        if ch == "{":
            self.i += 1
            inner = self.parse_seq(stop_char="}")
            if len(inner) == 1:
                return inner[0], False
            return f"<mrow>{''.join(inner)}</mrow>", False

        if ch == "\\":
            cmd = self._read_cmd_name()
            if cmd in ("", "\\"):
                return "<mspace linebreak=\"newline\"/>", False
            if cmd == "begin":
                env = self._read_braced_raw().strip()
                return self._parse_env(env), False
            if cmd == "left":
                delim = self._read_delim()
                inner = self.parse_seq(stop_right=True)
                right_delim = ""
                if self.src.startswith("\\right", self.i):
                    self.i += 6
                    right_delim = self._read_delim()
                parts = []
                if delim:
                    parts.append(f"<mo>{_esc(delim)}</mo>")
                parts.extend(inner)
                if right_delim:
                    parts.append(f"<mo>{_esc(right_delim)}</mo>")
                return f"<mrow>{''.join(parts)}</mrow>", False
            if cmd in ("frac", "dfrac", "tfrac"):
                num = self.parse_group()
                den = self.parse_group()
                return f"<mfrac>{num}{den}</mfrac>", False
            if cmd == "binom":
                num = self.parse_group()
                den = self.parse_group()
                return f'<mrow><mo>(</mo><mfrac linethickness="0">{num}{den}</mfrac><mo>)</mo></mrow>', False
            if cmd == "sqrt":
                idx = self._read_optional_bracket()
                body = self.parse_group()
                if idx is not None:
                    idx_ml = f"<mrow>{''.join(_Parser(idx).parse_seq())}</mrow>"
                    return f"<mroot>{body}{idx_ml}</mroot>", False
                return f"<msqrt>{body}</msqrt>", False
            if cmd in _TEXT_CMDS:
                raw = self._read_braced_raw()
                return f"<mtext>{_esc(raw)}</mtext>", False
            if cmd in _UPRIGHT_CMDS:
                raw = self._read_braced_raw()
                mv = "bold" if cmd in ("mathbf", "boldsymbol") else "normal"
                return f'<mi mathvariant="{mv}">{_esc(raw)}</mi>', False
            if cmd == "mathbb":
                raw = self._read_braced_raw().strip()
                mapped = "".join(_BLACKBOARD.get(c, c) for c in raw)
                if all(c in _BLACKBOARD for c in raw) and raw:
                    return f"<mi>{_esc(mapped)}</mi>", False
                return f'<mi mathvariant="double-struck">{_esc(raw)}</mi>', False
            if cmd in _ACCENTS:
                body = self.parse_group()
                sym = _ACCENTS[cmd]
                return f'<mover accent="true">{body}<mo>{_esc(sym)}</mo></mover>', False
            if cmd in _LARGE_OPS:
                return f'<mo largeop="true">{_esc(_LARGE_OPS[cmd])}</mo>', True
            if cmd in _LIMIT_FUNCS:
                return f'<mo movablelimits="true">{_esc(cmd)}</mo>', True
            if cmd in _STD_FUNCS:
                return f'<mi mathvariant="normal">{_esc(cmd)}</mi>', False
            if cmd in _GREEK:
                return f"<mi>{_esc(_GREEK[cmd])}</mi>", False
            if cmd in _OPS:
                val = _OPS[cmd]
                if not val:
                    return "", False
                if cmd in (",", ":", ";", " ", "quad", "qquad"):
                    return f"<mtext>{val}</mtext>", False
                return f"<mo>{_esc(val)}</mo>", False
            # 未知命令按普通函数/标识符保留
            return f"<mi>{_esc(cmd)}</mi>", False

        # 数字
        if ch.isdigit():
            start = self.i
            while self.i < self.n and (self.src[self.i].isdigit() or self.src[self.i] == "."):
                self.i += 1
            return f"<mn>{_esc(self.src[start:self.i])}</mn>", False

        # 字母
        if ch.isalpha():
            self.i += 1
            return f"<mi>{_esc(ch)}</mi>", False

        # 运算符与标点
        self.i += 1
        if ch == "'":
            return "<mo>′</mo>", False
        return f"<mo>{_esc(ch)}</mo>", False

    def _read_delim(self) -> str:
        self._skip_ws()
        if self.i >= self.n:
            return ""
        ch = self.src[self.i]
        if ch == ".":
            self.i += 1
            return ""
        if ch == "\\":
            cmd = self._read_cmd_name()
            return _OPS.get(cmd, cmd)
        self.i += 1
        return ch

    def _parse_env(self, env: str) -> str:
        end_tag = f"\\end{{{env}}}"
        idx = self.src.find(end_tag, self.i)
        if idx == -1:
            body = self.src[self.i:]
            self.i = self.n
        else:
            body = self.src[self.i:idx]
            self.i = idx + len(end_tag)

        rows = []
        for row_raw in re.split(r"\\\\", body):
            row_raw = row_raw.strip()
            if not row_raw:
                continue
            cols = [
                f"<mtd><mrow>{''.join(_Parser(col.strip()).parse_seq())}</mrow></mtd>"
                for col in row_raw.split("&")
            ]
            rows.append(f"<mtr>{''.join(cols)}</mtr>")

        tbl = f"<mtable>{''.join(rows)}</mtable>"
        delims = {
            "cases": ("{", ""),
            "pmatrix": ("(", ")"),
            "bmatrix": ("[", "]"),
            "vmatrix": ("|", "|"),
            "Vmatrix": ("‖", "‖"),
        }
        if env in delims:
            left_d, right_d = delims[env]
            parts = []
            if left_d:
                parts.append(f"<mo>{_esc(left_d)}</mo>")
            parts.append(tbl)
            if right_d:
                parts.append(f"<mo>{_esc(right_d)}</mo>")
            return f"<mrow>{''.join(parts)}</mrow>"
        return tbl


def latex_to_mathml(tex: str) -> str:
    """将 LaTeX 公式字符串转为块级原生 <math> HTML。"""
    s = str(tex).strip()
    if s.startswith("$$") and s.endswith("$$") and len(s) >= 4:
        s = s[2:-2].strip()
    elif s.startswith("$") and s.endswith("$") and len(s) >= 2:
        s = s[1:-1].strip()

    if _ext_convert is not None:
        try:
            out = _ext_convert(s)
            if 'display="block"' not in out:
                out = re.sub(r"^<math\b", '<math display="block"', out, count=1)
            return out
        except Exception:
            pass

    nodes = _Parser(s).parse_seq()
    return f'<math xmlns="http://www.w3.org/1998/Math/MathML" display="block"><mrow>{"".join(nodes)}</mrow></math>'
