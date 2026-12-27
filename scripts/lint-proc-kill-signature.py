#!/usr/bin/env python3
"""Detector de 'verde falso' proceso <-> firma en scripts shell.

Problema que caza (origen: el bug del portal del kit evil-twin, 2026-09-13):
un script lanza un proceso en SEGUNDO PLANO con un nombre de fichero RELATIVO
(tipicamente tras un `cd`), de modo que su cmdline real NO contiene la ruta;
pero luego el `stop` lo mata/verifica con `pkill -f` / `pgrep -f` usando una
FIRMA que SI lleva ruta (p.ej. "evil-twin/portal.py"). La firma no casa la
cmdline -> el proceso queda huerfano y el stop declara "limpio" en falso.

  MAL :  ( cd "$DIR" && python3 portal.py & )      # cmdline: python3 portal.py
         pkill -f "evil-twin/portal.py"            # NO casa -> huerfano
  BIEN:  python3 "$DIR/portal.py" &                # cmdline: python3 /.../portal.py
         pkill -f "evil-twin/portal.py"            # casa

Niveles:
  ERROR  (exit 1): el mismatch anterior (lanzamiento relativo <-> firma con ruta).
  WARN   (exit 0): olores fragiles -- `cd DIR && daemon &` (aunque el arg sea
         absoluto); `stop` que mata por PID-file sin verificacion posterior; y
         firma pkill/pgrep -f SIN ancla '^' que cita un script/config -> SELF-MATCH
         (casa CUALQUIER proceso que CITE ese texto: un grep/editor, una
         verificacion, el propio shell que lanza el patron inline, el test del
         guard). E-16 (THM, 3-oct) / E-73 (investing, 23-ago): si dispara
         kill/senales el dano es real -> anclar con '^' o identificar por PID.

Uso:
  lint-proc-kill-signature.py [FILE ...]      # sin args: git ls-files '*.sh'
  lint-proc-kill-signature.py --label NAME F  # reporta F con el nombre NAME (hook)

Supresion: una linea que contenga  # proc-kill-lint: disable-file  exime al
fichero entero (lo usan los tests, que incluyen fixtures del anti-patron aposta).
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

# Interpretes cuyo primer argumento no-flag es el script a ejecutar.
INTERPRETERS = r"python3?|node|nodejs|ruby|php|perl|bash|sh"
# Extensiones de "script/config" cuyo basename tiene sentido rastrear en una firma.
SCRIPT_EXT = r"py|js|mjs|cjs|rb|php|pl|sh|bash|conf|cfg|ini|ya?ml|toml"

DISABLE_MARK = "proc-kill-lint: disable-file"

# '&' de segundo plano: un '&' que NO forma parte de '&&', '2>&1', '>&' ni '&>'.
BG_RE = re.compile(r"(?<![>&])&(?![&>])")

# Invocacion de interprete + primer argumento no-flag (el script objetivo).
LAUNCH_RE = re.compile(
    r"\b(?:" + INTERPRETERS + r")\b\s+(?:-\S+\s+)*"
    r"(?P<q>[\"']?)(?P<arg>[^\s\"';|&()]+)"
)

# Firma de pkill/pgrep: primer argumento entrecomillado tras una opcion con 'f'.
SIG_RE = re.compile(
    r"\b(?:pkill|pgrep)\b[^\n]*?-[a-zA-Z]*f[a-zA-Z]*\s+"
    r"(?P<q>[\"'])(?P<pat>.+?)(?P=q)"
)

# Self-match: firma pkill/pgrep -...f... con patron ENTRECOMILLADO o PELADO (sin
# comillas), para cazar tambien `pkill -f /ruta/x.py` sin comillas (caso E-16).
SELF_SIG_RE = re.compile(
    r"\b(?:pkill|pgrep)\b[^\n]*?-[a-zA-Z]*f[a-zA-Z]*\s+"
    r"(?:(?P<q>[\"'])(?P<qpat>.+?)(?P=q)|(?P<bpat>[^\s\"'|&;()]+))"
)
# El patron CITA un fichero script/config (su basename aparece en muchas cmdlines).
SELF_SCRIPT_RE = re.compile(r"\.(?:" + SCRIPT_EXT + r")\b", re.IGNORECASE)

# Pipeline pgrep/pkill -> kill por TEXTO: el patron no necesita citar un script; el
# propio shell que lanza el pipeline lleva el texto en su cmdline y se mata a si mismo
# (E-16, capstone 2026-12-05: `pgrep -af "openvpn|xfreedp..." | ... | sudo kill`).
PIPE_KILL_RE = re.compile(
    r"\b(?:pgrep|pkill)\b[^\n]*\|[^\n]*\b(?:kill|xargs\s+(?:-\S+\s+)*kill)\b"
)

SCRIPT_EXT_RE = re.compile(r"\.(?:" + SCRIPT_EXT + r")$", re.IGNORECASE)
CD_BG_RE = re.compile(r"\bcd\s+\S+.*&&")
KILL_PID_RE = re.compile(r"kill\b[^\n]*(?:\$\(\s*cat\b|\.pid\b)")
VERIFY_RE = re.compile(r"\bpgrep\b|\bkill\s+-0\b|\bpidof\b|ss\s+-\S*tlnp|ss\s+-\S*lntp")

ERROR = "ERROR"
WARN = "WARN"


def join_continuations(lines):
    """Une lineas terminadas en '\\' en una sola linea logica.

    Devuelve lista de (numero_de_linea_inicial, texto_logico)."""
    logical = []
    buf = ""
    start = 1
    for i, raw in enumerate(lines, 1):
        line = raw.rstrip("\n")
        if buf == "":
            start = i
        stripped = line.rstrip()
        if stripped.endswith("\\") and not stripped.endswith("\\\\"):
            buf += stripped[:-1] + " "
            continue
        buf += line
        logical.append((start, buf))
        buf = ""
    if buf:
        logical.append((start, buf))
    return logical


def strip_comment(s):
    """Quita un comentario '#' de fin de linea (heuristica: '#' fuera de comillas
    y precedido de espacio o inicio de linea)."""
    in_s = in_d = False
    for i, c in enumerate(s):
        if c == "'" and not in_d:
            in_s = not in_s
        elif c == '"' and not in_s:
            in_d = not in_d
        elif c == "#" and not in_s and not in_d and (i == 0 or s[i - 1] in " \t"):
            return s[:i]
    return s


def is_relative(token):
    """True si el token es un nombre de fichero RELATIVO (sin ruta) -> su basename
    aparecera pelado en la cmdline."""
    if not token:
        return False
    if token[0] in "/$~-":
        return False
    if token.startswith(("./", "../")):
        return False
    return "/" not in token


def analyze(text):
    """Devuelve lista de hallazgos (numlinea, nivel, mensaje) para un script."""
    if DISABLE_MARK in text:
        return []

    logical = join_continuations(text.splitlines())

    # 1. Firmas pkill/pgrep CON ruta (path-qualified).
    signatures = []  # (numlinea, patron)
    for ln, lg in logical:
        code = strip_comment(lg)
        for m in SIG_RE.finditer(code):
            pat = m.group("pat")
            if "/" in pat:
                signatures.append((ln, pat))

    # 2. Lanzamientos en segundo plano: scripts relativos + olor de 'cd &&'.
    rel_launches = []  # (numlinea, stem, token)
    cd_bg_lines = []  # numlinea
    for ln, lg in logical:
        code = strip_comment(lg)
        if not BG_RE.search(code):
            continue
        if CD_BG_RE.search(code):
            cd_bg_lines.append(ln)
        for m in LAUNCH_RE.finditer(code):
            tok = m.group("arg")
            if is_relative(tok) and SCRIPT_EXT_RE.search(tok):
                stem = SCRIPT_EXT_RE.sub("", tok)
                if len(stem) >= 3:
                    rel_launches.append((ln, stem, tok))

    findings = []

    # 3. ERROR: lanzamiento relativo cuyo stem aparece, CON ruta, en una firma.
    orphan_hits = set()  # patrones ya cubiertos por un ERROR (no duplicar como self-match)
    for ln, stem, tok in rel_launches:
        stem_path_re = re.compile(r"/[^/\s]*" + re.escape(stem))
        hits = [s for sln, s in signatures if stem_path_re.search(s)]
        if hits:
            orphan_hits.update(hits)
            findings.append(
                (
                    ln,
                    ERROR,
                    f"proceso lanzado en segundo plano con nombre RELATIVO "
                    f"('{tok}'): su cmdline no contendra la ruta, pero la firma "
                    f"pkill/pgrep -f '{hits[0]}' SI la exige -> el stop no lo mata "
                    f"(verde falso). Lanzalo con ruta absoluta en argv "
                    f"(p.ej. \"$DIR/{tok}\"), sin 'cd'.",
                )
            )

    # 3b. WARN self-match: firma pkill/pgrep -f SIN ancla '^' que cita un script/config
    # -> casa cualquier proceso que mencione ese texto (E-16/E-73).
    sm_lines = set()
    for ln, lg in logical:
        code = strip_comment(lg)
        pipe_kill = bool(PIPE_KILL_RE.search(code))
        for m in SELF_SIG_RE.finditer(code):
            pat = m.group("qpat") if m.group("qpat") is not None else m.group("bpat")
            if not pat:
                continue
            p = pat.strip()
            if p.startswith("^"):               # anclado al inicio de la cmdline -> seguro
                continue
            if p in orphan_hits:                 # ya reportado como ERROR de huerfano
                continue
            # El pipeline pgrep|kill mata por TEXTO aunque el patron no cite un
            # script: el shell que lo lanza lleva ese texto en su cmdline (E-16).
            if not SELF_SCRIPT_RE.search(p) and not pipe_kill:
                continue
            if ln in sm_lines:                   # una vez por linea
                continue
            sm_lines.add(ln)
            if pipe_kill:
                findings.append(
                    (
                        ln,
                        WARN,
                        f"pipeline pgrep/pkill|kill con patron '{pat}' SIN ancla '^': "
                        "mata CUALQUIER proceso cuya cmdline cite el texto, incluido "
                        "el PROPIO shell que lanza el pipeline (E-16, capstone "
                        "2026-12-05: exit 143). Mata por PID resuelto en otra "
                        "llamada, con 'pgrep -x <nombre>', o ancla el patron con '^'.",
                    )
                )
                continue
            findings.append(
                (
                    ln,
                    WARN,
                    f"firma pkill/pgrep -f '{pat}' SIN ancla '^': casa CUALQUIER "
                    f"proceso cuya cmdline CITE ese texto (un grep/editor, una "
                    f"verificacion, el propio shell que lanza el patron inline, el "
                    f"test del guard) -> self-match (E-16/E-73). Si dispara "
                    f"kill/senales el dano es real. Anclala al inicio con '^' "
                    f"(p.ej. '^(/usr/bin/)?python3? .*/script\\.py'), o identifica "
                    f"por PID/pidfile/cgroup, no por texto libre.",
                )
            )

    # 4. WARN: 'cd DIR && <daemon> &' (fragil aunque el arg sea absoluto).
    err_lines = {ln for ln, lvl, _ in findings if lvl == ERROR}
    for ln in cd_bg_lines:
        if ln in err_lines:
            continue  # ya reportado como ERROR, no dupliques
        findings.append(
            (
                ln,
                WARN,
                "lanzamiento en segundo plano tras 'cd DIR &&': fragil. Pasa la "
                "ruta absoluta en argv y evita el 'cd', para que la cmdline case "
                "la firma del stop.",
            )
        )

    # 5. WARN: mata por PID-file y NO verifica (pgrep/kill -0/pidof/ss) despues.
    if (
        rel_launches
        or cd_bg_lines
        or any(BG_RE.search(strip_comment(lg)) for _, lg in logical)
    ):
        if not VERIFY_RE.search(text):
            for ln, lg in logical:
                if KILL_PID_RE.search(strip_comment(lg)):
                    findings.append(
                        (
                            ln,
                            WARN,
                            "mata por PID-file pero el script no verifica "
                            "(pgrep/kill -0) que el proceso murio -> posible "
                            "'verde falso' si el PID-file falta o no coincide.",
                        )
                    )
                    break

    findings.sort(key=lambda t: (t[0], 0 if t[1] == ERROR else 1))
    return findings


def iter_default_files():
    """Sin argumentos: todos los .sh versionados (git ls-files)."""
    try:
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        out = subprocess.run(
            ["git", "-C", top, "ls-files", "-z", "*.sh"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
        return [os.path.join(top, p) for p in out.split("\0") if p]
    except (subprocess.CalledProcessError, FileNotFoundError):
        hits = []
        for root, dirs, files in os.walk("."):
            dirs[:] = [d for d in dirs if d != ".git"]
            hits += [os.path.join(root, f) for f in files if f.endswith(".sh")]
        return hits


def main(argv=None):
    ap = argparse.ArgumentParser(description="Detector verde-falso proceso<->firma.")
    ap.add_argument(
        "files", nargs="*", help="scripts a revisar (def: git ls-files '*.sh')"
    )
    ap.add_argument(
        "--label", help="nombre a mostrar (solo con un unico FILE; para el hook)"
    )
    args = ap.parse_args(argv)

    files = args.files or iter_default_files()
    if args.label and len(args.files) != 1:
        ap.error("--label requiere exactamente un FILE")

    n_err = n_warn = 0
    for path in files:
        label = args.label if (args.label and len(files) == 1) else path
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError as e:
            print(f"{path}: no se pudo leer: {e}", file=sys.stderr)
            continue
        for ln, level, msg in analyze(text):
            print(f"{label}:{ln}: {level}: {msg}", file=sys.stderr)
            if level == ERROR:
                n_err += 1
            else:
                n_warn += 1

    if n_err or n_warn:
        print(
            f"proc-kill-lint: {n_err} ERROR, {n_warn} WARN en {len(files)} fichero(s).",
            file=sys.stderr,
        )
    return 1 if n_err else 0


if __name__ == "__main__":
    sys.exit(main())
