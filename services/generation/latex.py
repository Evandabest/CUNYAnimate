"""CA-716: typeset study notes with LaTeX (Tectonic), diagrams drawn in TikZ.

The model writes only the document body; the preamble is fixed here, so the packages are the
ones cached on this device. Compilation runs offline (--only-cached), with Tectonic's
--untrusted mode (no shell escape) and inside a macOS sandbox that denies the network,
reads under /Users except the TeX cache and the job folder, and writes outside the job
folder. A body that tries to reach files or redefine the engine is rejected before that.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

MAX_BODY_CHARS = 40_000
MAX_PDF_BYTES = 10 * 1024 * 1024
COMPILE_SECONDS = 90

PACKAGES = (
    "amsmath, amssymb, amsthm, mathtools, enumitem, booktabs, array, xcolor, tikz (libraries: automata, "
    "positioning, arrows.meta, shapes, calc, trees, matrix, fit, backgrounds), forest, pgfplots, tcolorbox, "
    "algorithm2e")

_PREAMBLE = r"""\documentclass[11pt]{article}
\usepackage[margin=0.9in]{geometry}
\usepackage[T1]{fontenc}
\usepackage{lmodern}
\usepackage{amsmath,amssymb,amsthm,mathtools}
\usepackage{enumitem,booktabs,array,xcolor,microtype}
\usepackage{tikz}
\usetikzlibrary{automata,positioning,arrows.meta,shapes,calc,trees,matrix,fit,backgrounds}
\usepackage{forest}
\usepackage{algorithm2e}
\usepackage{tcolorbox}
\usepackage{pgfplots}
\pgfplotsset{compat=1.18}
\setlength{\parindent}{0pt}
\setlength{\parskip}{0.55em}
\definecolor{cunyblue}{HTML}{0033A1}
"""

# Anything that reads or writes files, loads code or changes how TeX reads its input.
_FORBIDDEN = re.compile(
    r"\\(input|include|includeonly|InputIfFileExists|IfFileExists|openin|openout|read|readline|write|immediate|"
    r"newread|newwrite|usepackage|RequirePackage|documentclass|usetikzlibrary|catcode|special|directlua|latelua|"
    r"csname|expandafter|scantokens|includegraphics|lstinputlisting|verbatiminput|pgfplotstableread|"
    r"tcbuselibrary|makeatletter|endinput|end\s*\{document\}|begin\s*\{document\})(?![A-Za-z])"
    r"|\^\^")

_PROFILE = """(version 1)
(allow default)
(deny network*)
(deny file-read* (subpath "/Users") (subpath "/Volumes") (subpath "/private/tmp") (subpath "/private/var/root"))
(allow file-read* (subpath (param "CACHE")) (subpath (param "WORK")))
(allow file-read-metadata)
(deny file-write*)
(allow file-write* (subpath (param "WORK")) (literal "/dev/null"))
"""


class LatexRejected(ValueError):
    """The body uses a command the notes may not use."""


def escape_text(text: str) -> str:
    """Plain text (the notes title) as LaTeX."""
    table = {"\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "$": r"\$", "&": r"\&", "#": r"\#",
             "%": r"\%", "_": r"\_", "^": r"\^{}", "~": r"\~{}"}
    return "".join(table.get(ch, ch) for ch in text)


def document(title: str, body: str) -> str:
    """The whole .tex file for a notes body; raises LatexRejected for a body it will not compile."""
    if not body.strip() or len(body) > MAX_BODY_CHARS or _FORBIDDEN.search(body):
        raise LatexRejected("forbidden")
    return (f"{_PREAMBLE}\\title{{{escape_text(title)}}}\n\\date{{}}\n\\begin{{document}}\n\\maketitle\n"
            f"{body.strip()}\n\\end{{document}}\n")


def _errors(log: str) -> str:
    """The first TeX error lines, without paths, for a repair request."""
    lines = [re.sub(r"/[^\s:]+/", "", line).strip() for line in log.splitlines()
             if line.startswith("error:") or line.startswith("!") or line.startswith("l.")]
    return "\n".join(lines[:8])[:1500]


@dataclass
class Typesetter:
    tectonic: Path
    cache: Path

    @classmethod
    def from_env(cls, env=os.environ) -> "Typesetter | None":
        """None when this device cannot typeset (not macOS, or Tectonic or its package cache missing)."""
        if sys.platform != "darwin" or not Path("/usr/bin/sandbox-exec").is_file():
            return None
        found = env.get("CUNYANIMATE_TECTONIC") or shutil.which("tectonic") or "/opt/homebrew/bin/tectonic"
        cache = Path(env.get("TECTONIC_CACHE_DIR") or Path.home() / "Library/Caches/TectonicProject.Tectonic")
        if not Path(found).is_file() or not cache.is_dir():
            return None
        return cls(Path(found).resolve(), cache.resolve())

    def compile(self, source: str) -> tuple[bytes | None, str]:
        """(pdf, "") on success, else (None, error lines for a repair request)."""
        work = Path(tempfile.mkdtemp(prefix="cunyanimate-notes-")).resolve()
        try:
            (work / "notes.tex").write_text(source, encoding="utf-8")
            try:
                run = subprocess.run(
                    ["/usr/bin/sandbox-exec", "-D", f"WORK={work}", "-D", f"CACHE={self.cache}", "-p", _PROFILE,
                     str(self.tectonic), "-X", "compile", "--only-cached", "--untrusted", "--outdir", str(work), "notes.tex"],
                    cwd=work, capture_output=True, text=True, timeout=COMPILE_SECONDS,
                    env={"PATH": "/usr/bin:/bin", "HOME": str(Path.home()), "TECTONIC_CACHE_DIR": str(self.cache)},
                )
            except subprocess.TimeoutExpired:
                return None, "error: compilation took too long; simplify the diagrams"
            pdf = work / "notes.pdf"
            if run.returncode != 0 or not pdf.is_file():
                return None, _errors(run.stdout + "\n" + run.stderr) or "error: the document did not compile"
            data = pdf.read_bytes()
            if len(data) > MAX_PDF_BYTES or not data.startswith(b"%PDF"):
                return None, "error: the PDF is too large"
            return data, ""
        finally:
            shutil.rmtree(work, ignore_errors=True)


WARMUP_BODY = r"""
\section*{Sizes and styles}
{\tiny a}{\scriptsize a}{\footnotesize a}{\small a}{\normalsize a}{\large a}{\Large a}{\LARGE a}{\huge a}{\Huge a}
\textbf{bold} \textit{italic} \emph{emph} \textsc{Caps} \texttt{mono} \textsf{sans} \textbf{\textit{bi}} \textsl{slanted}
\texttt{\textbf{bt}} \textsf{\textbf{bs}} \textsf{\textit{is}} \underline{u} \S 1 \dag
\subsection*{Math} $x_1^2 \le \alpha, \beta, \Sigma, \delta(q_0, a) \to q_1, \mathbb{N}, \mathcal{L}, \mathfrak{A}, \mathrm{rm}, \mathbf{v}, \boldsymbol{\delta}$
\[ \sum_{i=1}^{n} i = \frac{n(n+1)}{2}, \quad \binom{n}{k}, \quad \begin{pmatrix}1&0\\0&1\end{pmatrix}, \quad \lfloor x \rfloor \bmod 3 \equiv 0 \pmod 3 \]
\begin{align*} f(x) &= \int_0^1 x\,dx \\ &\approx \sqrt{2} \end{align*}
\begin{itemize}\item a \begin{enumerate}[label=(\alph*)]\item b\end{enumerate}\end{itemize}
\begin{tabular}{@{}ll@{}}\toprule A & B\\\midrule 1 & 2\\\bottomrule\end{tabular}
\begin{tikzpicture}[->,>=Stealth,node distance=2cm,auto]
\node[state,initial,accepting] (a) {$q_0$}; \node[state,right=of a] (b) {$q_1$}; \node[draw,rectangle,rounded corners,below=of a] (c) {\small box};
\path (a) edge[bend left] node {1} (b) (b) edge[loop above] node {0} (b) (b) edge[bend left] node[swap] {\textbf{1}} (a);
\end{tikzpicture}
\begin{forest} [root [left] [right]] \end{forest}
\begin{tikzpicture}\begin{axis}[width=5cm,xlabel={$n$}]\addplot {x^2};\end{axis}\end{tikzpicture}
\begin{tcolorbox}[title=Note]Box\end{tcolorbox}
\begin{algorithm}[H]\caption{Steps}\KwIn{x}\For{$i$}{\If{a}{b}}\Return{y}\end{algorithm}
"""


def warm(tectonic: str = "tectonic") -> int:
    """Download the packages and fonts the notes use, once, with the network (no sandbox)."""
    work = Path(tempfile.mkdtemp(prefix="cunyanimate-warm-")).resolve()
    try:
        (work / "warm.tex").write_text(document("Warm up: Fall 2026", WARMUP_BODY), encoding="utf-8")
        return subprocess.run([tectonic, "-X", "compile", "--untrusted", "warm.tex"], cwd=work).returncode
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(warm(sys.argv[1] if len(sys.argv) > 1 else shutil.which("tectonic") or "/opt/homebrew/bin/tectonic"))
