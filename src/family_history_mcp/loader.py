"""Load a GEDCOM 5.5.1 or GEDCOM 7 file into one normalized tree.

Strategy (chosen after testing the libraries, see README "Parser choice"):

* Encoding: ``ged4py.parser.guess_codec`` (handles BOMs, the HEAD.CHAR record
  and ANSEL, which ged4py registers as the ``gedcom`` codec).
* GEDCOM 7.x: parsed with the ``gedcom7`` library, which is generated from the
  FamilySearch specification grammar. If the file is not strictly compliant,
  ``gedcom7`` raises; we then fall back to the lenient line parser below and
  record a warning so the user knows.
* GEDCOM 5.x: parsed with the lenient line parser below. We do not use
  ``gedcom7`` here because in testing it silently dropped 5.5.1 ``CONC``
  continuation text. We do not use ged4py's record objects because they
  replace raw NAME and DATE text with parsed tuples/objects.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from pathlib import Path

import gedcom7
from ged4py.parser import guess_codec

_LINE_RE = re.compile(r"^\s*(\d+)\s+(?:(@[^@\s]+@)\s+)?([A-Za-z0-9_]+)(?: (.*))?$")
_POINTER_RE = re.compile(r"^@[^@#\s][^@]*@$")
MAX_WARNINGS = 200


@dataclass
class Node:
    tag: str
    xref: str | None = None
    value: str | None = None
    pointer: str | None = None
    children: list["Node"] = field(default_factory=list)
    line: int | None = None

    def first(self, tag: str) -> "Node | None":
        for c in self.children:
            if c.tag == tag:
                return c
        return None

    def all(self, tag: str) -> list["Node"]:
        return [c for c in self.children if c.tag == tag]

    def text(self, tag: str) -> str | None:
        n = self.first(tag)
        return n.value if n is not None and n.value not in (None, "") else None


@dataclass
class LoadResult:
    path: str
    version: str | None
    parser: str
    encoding: str
    records: list[Node]
    warnings: list[str]


def _unescape(value: str, major: int) -> str:
    if major >= 7:
        return "@" + value[2:] if value.startswith("@@") else value
    return value.replace("@@", "@")


def parse_lenient(text: str, major: int, warnings: list[str]) -> list[Node]:
    """Line-based parser tolerant of common real-world deviations."""
    roots: list[Node] = []
    stack: list[Node] = []  # stack[i] is the current node at level i
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        if not raw_line.strip():
            continue
        m = _LINE_RE.match(raw_line)
        if not m:
            _warn(warnings, f"line {lineno}: not valid GEDCOM syntax, skipped: {raw_line[:80]!r}")
            continue
        level = int(m.group(1))
        xref, tag, value = m.group(2), m.group(3).upper(), m.group(4)

        if tag in ("CONT", "CONC") and level > 0 and len(stack) >= level:
            parent = stack[level - 1]
            if major >= 7 and tag == "CONC":
                _warn(warnings, f"line {lineno}: CONC is not allowed in GEDCOM 7; joined to previous line")
            add = value or ""
            add = _unescape(add, major) if add else add
            parent.value = (parent.value or "") + ("\n" if tag == "CONT" else "") + add
            continue

        if level > len(stack):
            _warn(warnings, f"line {lineno}: level {level} skips a level; attached to nearest parent")
            level = len(stack)

        node = Node(tag=tag, xref=xref, line=lineno)
        if value is not None and value != "":
            if _POINTER_RE.match(value):
                node.pointer = value
            else:
                node.value = _unescape(value, major)
        if level == 0:
            roots.append(node)
        else:
            stack[level - 1].children.append(node)
        del stack[level:]
        stack.append(node)
    return roots


def _from_gedcom7(s, warnings: list[str]) -> Node:
    n = Node(tag=s.tag, xref=s.xref or None, value=s.text or None, pointer=s.pointer or None)
    for c in s.children:
        if c.tag == "CONC":
            # Not legal in GEDCOM 7; gedcom7 keeps it as a child. Join it so no text is lost.
            n.value = (n.value or "") + (c.text or "")
            _warn(warnings, f"{s.tag} {n.xref or ''}: CONC is not allowed in GEDCOM 7; joined to previous line")
            continue
        n.children.append(_from_gedcom7(c, warnings))
    return n


def _warn(warnings: list[str], msg: str) -> None:
    if len(warnings) < MAX_WARNINGS:
        warnings.append(msg)
    elif len(warnings) == MAX_WARNINGS:
        warnings.append("further warnings suppressed")


def _detect_version(records: list[Node]) -> str | None:
    head = next((r for r in records if r.tag == "HEAD"), None)
    if head is None:
        return None
    gedc = head.first("GEDC")
    return gedc.text("VERS") if gedc else None


def _header_bytes(body: bytes) -> bytes:
    """Bytes of the HEAD record only (up to the next level-0 line)."""
    m = re.search(rb"[\r\n]\s*0\s", body[1:])
    return body[: m.start() + 1] if m else body[:65536]


def load_gedcom(path: str | Path) -> LoadResult:
    path = Path(path).expanduser()
    data = path.read_bytes()
    warnings: list[str] = []

    codec, bom = guess_codec(io.BytesIO(data), warn=False)
    body = data[bom:]

    # Read the header with a byte-transparent decoding to learn the version and
    # whether a CHAR record exists before choosing the real encoding.
    head_records = parse_lenient(_header_bytes(body).decode("latin-1"), major=5, warnings=[])
    version = _detect_version(head_records)
    head = next((r for r in head_records if r.tag == "HEAD"), None)
    has_char = head is not None and head.first("CHAR") is not None

    if version and version.split(".")[0].isdigit() and int(version.split(".")[0]) >= 7:
        # GEDCOM 7 is always UTF-8 and has no CHAR record (spec section 1.2).
        codec = "utf-8"
    elif not has_char and bom == 0:
        try:
            body.decode("utf-8")
            codec = "utf-8"
            _warn(warnings, "header has no CHAR record; file is valid UTF-8, so read as UTF-8")
        except UnicodeDecodeError:
            _warn(warnings, f"header has no CHAR record and file is not UTF-8; read as {codec}")
    try:
        text = body.decode(codec)
    except UnicodeDecodeError as exc:
        text = body.decode(codec, errors="replace")
        _warn(warnings, f"file is not valid {codec} ({exc}); undecodable bytes shown as U+FFFD")
    try:
        major = int((version or "").split(".")[0])
    except ValueError:
        major = 0

    if major >= 7:
        try:
            records7 = gedcom7.loads(text)
            records = [_from_gedcom7(r, warnings) for r in records7]
            parser = f"gedcom7 {getattr(gedcom7, '__version__', '')}".strip()
            try:
                for err in gedcom7.validate(records7)[:50]:
                    _warn(warnings, f"GEDCOM 7 validator ({err.severity}): {err.path}: {err.message}")
            except Exception as exc:  # validator problems must not block reading
                _warn(warnings, f"GEDCOM 7 validator could not run: {exc}")
        except Exception as exc:
            _warn(warnings, f"file declares GEDCOM {version} but is not strictly compliant "
                            f"({type(exc).__name__}: {exc}); read with the lenient parser instead")
            records = parse_lenient(text, major=7, warnings=warnings)
            parser = "lenient (GEDCOM 7 rules)"
    else:
        if version is None:
            _warn(warnings, "no HEAD.GEDC.VERS found; assuming GEDCOM 5.5.1 rules")
        records = parse_lenient(text, major=5, warnings=warnings)
        parser = "ged4py codec detection + lenient line parser (GEDCOM 5.x rules)"

    return LoadResult(str(path), version, parser, codec, records, warnings)
