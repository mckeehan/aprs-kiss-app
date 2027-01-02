"""Reads the objects of a PDF file: as much as is needed to find the position data of a map (geopdf) and its layers.

Nothing is drawn here (pdfdraw does that). A PDF comes from anywhere, so everything is limited: how deep, how many,
how large once unpacked; whatever does not fit raises PdfError, nothing else.

Objects become Python ones: a name is a Name, a dictionary a dict (its keys plain strings), a string bytes, a reference
to another object a Ref (get() follows it), a stream a Stream.
"""

from __future__ import annotations

import contextlib
import mmap
import re
import zlib
from pathlib import Path
from typing import Any, NamedTuple


class PdfError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code  # "read", "password"


class Name(str):
    __slots__ = ()


class Ref(NamedTuple):
    number: int
    generation: int


class Stream(NamedTuple):
    info: dict
    start: int  # of its data in the file


MAX_UNPACKED = 64 << 20  # bytes of one stream
MAX_OBJECTS = 2_000_000
MAX_ITEMS = 4_000_000  # of one array or dictionary, all levels together
MAX_DEPTH = 60
MAX_PAGES = 5000

_SPACE = rb"[\x00\t\n\x0c\r ]"
_SKIP = re.compile(rb"(?:" + _SPACE + rb"+|%[^\r\n]*)*")
_WORD = re.compile(rb"[^\x00\t\n\x0c\r ()<>\[\]{}/%]+")
_NUMBER = re.compile(rb"[+-]?(?:\d+\.?\d*|\.\d+)$")
_REF = re.compile(rb"(\d{1,10})" + _SPACE + rb"+(\d{1,5})" + _SPACE + rb"+R(?![^\x00\t\n\x0c\r ()<>\[\]{}/%])")
_OBJ = re.compile(rb"(\d{1,10})" + _SPACE + rb"+(\d{1,5})" + _SPACE + rb"+obj")
_ESCAPES = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}


class _End(Exception):
    pass


class _Parser:
    def __init__(self, data, pos: int = 0) -> None:
        self.data, self.pos, self.items = data, pos, 0

    def value(self, depth: int = 0) -> Any:
        data = self.data
        self.pos = _SKIP.match(data, self.pos).end()
        self.items += 1
        if depth > MAX_DEPTH or self.items > MAX_ITEMS:
            raise PdfError("read", "nested too deep or too long")
        two = data[self.pos:self.pos + 2]
        one = two[:1]
        if not one:
            raise PdfError("read", "cut short")
        if two == b"<<":
            self.pos += 2
            out = {}
            while True:
                try:
                    key = self.value(depth + 1)
                except _End:
                    return out
                if not isinstance(key, Name):
                    raise PdfError("read", "a dictionary key is not a name")
                try:
                    out[str(key)] = self.value(depth + 1)
                except _End:
                    return out
        if two == b">>":
            self.pos += 2
            raise _End
        if one == b"[":
            self.pos += 1
            items = []
            while True:
                try:
                    items.append(self.value(depth + 1))
                except _End:
                    return items
        if one == b"]":
            self.pos += 1
            raise _End
        if one == b"/":
            self.pos += 1
            m = _WORD.match(data, self.pos)
            if not m:
                return Name("")
            self.pos = m.end()
            return Name(re.sub(rb"#([0-9A-Fa-f]{2})", lambda h: bytes([int(h[1], 16)]), m[0]).decode("latin-1"))
        if one == b"(":
            return self._string()
        if one == b"<":
            end = data.find(b">", self.pos)
            if end < 0:
                raise PdfError("read", "a string without an end")
            digits = re.sub(rb"[^0-9A-Fa-f]", b"", data[self.pos:end])
            self.pos = end + 1
            return bytes.fromhex((digits + b"0" * (len(digits) % 2)).decode())
        m = _REF.match(data, self.pos)
        if m:
            self.pos = m.end()
            return Ref(int(m[1]), int(m[2]))
        m = _WORD.match(data, self.pos)
        if not m:
            raise PdfError("read", f"unexpected {one!r}")
        self.pos = m.end()
        word = m[0]
        if _NUMBER.match(word):
            if len(word) > 400:
                raise PdfError("read", "a number too long")
            return float(word) if b"." in word else int(word)
        return {b"true": True, b"false": False, b"null": None}.get(word, Name(word.decode("latin-1")))

    def _string(self) -> bytes:
        data, pos, level, out = self.data, self.pos + 1, 1, bytearray()
        special = re.compile(rb"[()\\]")
        while True:
            m = special.search(data, pos)
            if not m or len(out) > MAX_UNPACKED:
                raise PdfError("read", "a string without an end")
            out += data[pos:m.start()]
            pos = m.end()
            if m[0] == b"\\":
                octal = re.compile(rb"[0-7]{1,3}").match(data, pos)
                if octal:
                    out.append(int(octal[0], 8) & 255)
                    pos = octal.end()
                    continue
                c = data[pos:pos + 1]
                pos += 2 if data[pos:pos + 2] == b"\r\n" else 1
                if c not in (b"\n", b"\r"):
                    out += _ESCAPES.get(c, c)
                continue
            level += 1 if m[0] == b"(" else -1
            if level == 0:
                self.pos = pos
                return bytes(out)
            out += m[0]


def _predicted(data: bytes, parms: dict) -> bytes:
    """Undo the PNG predictors (TIFF's is not used for what is read here)."""
    if parms.get("Predictor", 1) < 10:
        return data
    step = max(1, parms.get("Colors", 1) * parms.get("BitsPerComponent", 8) // 8)
    width = (parms.get("Columns", 1) * parms.get("Colors", 1) * parms.get("BitsPerComponent", 8) + 7) // 8
    if not 0 < width <= 1 << 20:
        raise PdfError("read", "predictor")
    out, last = bytearray(), bytearray(width)
    for at in range(0, len(data), width + 1):
        kind, row = data[at], bytearray(data[at + 1:at + 1 + width])
        row += bytes(width - len(row))
        for i in range(width) if kind else ():
            left = row[i - step] if i >= step else 0
            if kind == 1:
                add = left
            elif kind == 2:
                add = last[i]
            elif kind == 3:
                add = (left + last[i]) // 2
            else:
                up, corner = last[i], last[i - step] if i >= step else 0
                p = left + up - corner
                add = min((left, up, corner), key=lambda v: abs(p - v))  # the first of equals, as PNG asks
            row[i] = (row[i] + add) & 255
        out += row
        last = row
    return bytes(out)


class Pdf:
    """Close it after use (or `with`)."""

    def __init__(self, path: str | Path) -> None:
        self.file = open(path, "rb")  # noqa: SIM115 - kept open until close()
        self.data: Any = b""
        try:
            try:
                self.data = mmap.mmap(self.file.fileno(), 0, access=mmap.ACCESS_READ)
            except ValueError as err:  # an empty file
                raise PdfError("read", "empty") from err
            self.where: dict[int, tuple[int, int, int]] = {}  # number -> (1, offset, generation) or (2, stream, index)
            self.trailer: dict = {}
            self.last_xref = 0
            self.xref_stream = False  # the newest table is a stream (an update has to be written the same way)
            self._objects: dict[int, Any] = {}
            self._packed: dict[int, list] = {}
            self._busy: set[int] = set()
            if b"%PDF-" not in self.data[:1024]:
                raise PdfError("read", "not a PDF")
            try:
                self._tables()
                if not isinstance(self.get(self.trailer.get("Root")), dict):
                    raise PdfError("read", "no catalog")
            except (PdfError, ValueError, TypeError, IndexError, AttributeError, OverflowError):
                self._search()
            if self.trailer.get("Encrypt") is not None:
                raise PdfError("password")
        except BaseException:
            self.close()
            raise

    def __enter__(self) -> Pdf:
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def close(self) -> None:
        if isinstance(self.data, mmap.mmap):
            self.data.close()
        self.file.close()

    # ─── where the objects are ───────────────────────────────────────────────

    def _tables(self) -> None:
        tail = self.data[-2048:]
        found = re.findall(rb"startxref\s+(\d+)", tail)
        if not found:
            raise PdfError("read", "no startxref")
        todo, seen = [int(found[-1])], set()
        self.last_xref = todo[0]
        while todo:
            at = todo.pop(0)
            if at in seen or not 0 <= at < len(self.data):
                continue
            seen.add(at)
            if len(seen) > 1000:
                raise PdfError("read", "too many tables")
            at = _SKIP.match(self.data, at).end()
            if self.data[at:at + 4] == b"xref":
                trailer = self._plain_table(at + 4)
            else:
                trailer = self._stream_table(at)
                self.xref_stream = self.xref_stream or len(seen) == 1
            for key, value in trailer.items():
                self.trailer.setdefault(key, value)  # the newest one counts
            for key in ("XRefStm", "Prev"):
                if isinstance(trailer.get(key), int):
                    todo.append(trailer[key])

    def _put(self, number: int, entry: tuple[int, int, int]) -> None:
        if len(self.where) >= MAX_OBJECTS:
            raise PdfError("read", "too many objects")
        self.where.setdefault(number, entry)

    def _plain_table(self, pos: int) -> dict:
        head = re.compile(rb"\s*(\d+)\s+(\d+)\s*")
        row = re.compile(rb"\s*(\d{1,10})\s+(\d{1,5})\s+([nf])")
        while True:
            m = head.match(self.data, pos)
            if not m:
                break
            first, count, pos = int(m[1]), int(m[2]), m.end()
            for number in range(first, first + min(count, MAX_OBJECTS + 1)):
                m = row.match(self.data, pos)
                if not m:
                    raise PdfError("read", "table of objects")
                pos = m.end()
                self._put(number, (1, int(m[1]), int(m[2])) if m[3] == b"n" else (0, 0, 0))
        pos = self.data.find(b"trailer", pos, pos + 100)
        if pos < 0:
            raise PdfError("read", "no trailer")
        trailer = _Parser(self.data, pos + 7).value()
        if not isinstance(trailer, dict):
            raise PdfError("read", "no trailer")
        return trailer

    def _stream_table(self, pos: int) -> dict:
        stream = self._object_at(pos, None)
        if not isinstance(stream, Stream):
            raise PdfError("read", "table of objects")
        info, data = stream.info, self.unpacked(stream)
        widths = info["W"]
        if len(widths) != 3 or not all(isinstance(w, int) and 0 <= w <= 8 for w in widths) or not sum(widths):
            raise PdfError("read", "table of objects")
        a, b, c = widths
        index = info.get("Index") or [0, info["Size"]]
        at = 0
        for first, count in zip(index[::2], index[1::2]):
            for number in range(first, first + count):
                row = data[at:at + a + b + c]
                if len(row) < a + b + c:
                    return info
                at += a + b + c
                kind = int.from_bytes(row[:a], "big") if a else 1
                self._put(number, (kind, int.from_bytes(row[a:a + b], "big"), int.from_bytes(row[a + b:], "big")))
        return info

    def _search(self) -> None:
        """The tables are damaged: every "N G obj" in the file, the last one of each number."""
        self.where, self.trailer = {}, {}
        self._objects.clear()
        self._packed.clear()
        streams = []
        for m in _OBJ.finditer(self.data):
            if len(self.where) >= MAX_OBJECTS:
                break
            self.where[int(m[1])] = (1, m.start(), int(m[2]))
            head = self.data[m.end():m.end() + 400]
            if re.search(rb"/Type\s*/ObjStm", head):
                streams.append(int(m[1]))
            if re.search(rb"/Type\s*/Catalog", head):
                self.trailer["Root"] = Ref(int(m[1]), int(m[2]))
        for number in streams:
            with contextlib.suppress(PdfError):
                for i, (inner, _offset) in enumerate(self._pack(number)[0]):
                    self.where.setdefault(inner, (2, number, i))
        for m in re.finditer(rb"trailer", self.data):
            with contextlib.suppress(PdfError, _End):
                trailer = _Parser(self.data, m.end()).value()
                if isinstance(trailer, dict):
                    self.trailer.update(trailer)
        if re.search(rb"/Encrypt\s*(?:\d+\s+\d+\s+R|<<)", self.data):
            self.trailer["Encrypt"] = True
        if "Root" not in self.trailer:
            for number in list(self.where):
                with contextlib.suppress(PdfError):
                    found = self.get(Ref(number, 0))
                    if isinstance(found, dict) and found.get("Type") == "Catalog":
                        self.trailer["Root"] = Ref(number, 0)

    # ─── objects ─────────────────────────────────────────────────────────────

    def _object_at(self, pos: int, number: int | None) -> Any:
        m = _OBJ.match(self.data, _SKIP.match(self.data, pos).end())
        if not m or number is not None and int(m[1]) != number:
            raise PdfError("read", f"object {number} is not where the file says")
        parser = _Parser(self.data, m.end())
        try:
            value = parser.value()
        except _End:
            raise PdfError("read", f"object {number}") from None
        if isinstance(value, dict):
            pos = _SKIP.match(self.data, parser.pos).end()
            if self.data[pos:pos + 6] == b"stream":
                pos += 6
                pos += 2 if self.data[pos:pos + 2] == b"\r\n" else 1
                return Stream(value, pos)
        return value

    def get(self, value: Any) -> Any:
        """What a reference leads to; anything else as it is."""
        for _step in range(20):
            if not isinstance(value, Ref):
                return value
            number = value.number
            if number in self._objects:
                value = self._objects[number]
                continue
            kind, a, b = self.where.get(number, (0, 0, 0))
            if kind == 1:
                value = self._object_at(a, number)
            elif kind == 2:
                value = self._from_pack(a, b, number)
            else:
                value = None
            if len(self._objects) > 20_000:
                self._objects.clear()
            self._objects[number] = value
        raise PdfError("read", "references in a circle")

    def _pack(self, number: int) -> tuple[list[tuple[int, int]], bytes]:
        if number not in self._packed:
            if number in self._busy or self.where.get(number, (0,))[0] != 1:
                raise PdfError("read", "packed objects")
            self._busy.add(number)
            try:
                stream = self._object_at(self.where[number][1], number)
                if not isinstance(stream, Stream):
                    raise PdfError("read", "packed objects")
                data = self.unpacked(stream)
            finally:
                self._busy.discard(number)
            first = self.get(stream.info.get("First"))
            try:
                numbers = [int(v) for v in data[:first].split()]
                heads = [(n, first + offset) for n, offset in zip(numbers[::2], numbers[1::2])]
            except (ValueError, TypeError) as err:
                raise PdfError("read", "packed objects") from err
            if len(self._packed) > 8:
                self._packed.clear()
            self._packed[number] = heads, data
        return self._packed[number]

    def _from_pack(self, pack: int, index: int, number: int) -> Any:
        heads, data = self._pack(pack)
        if index >= len(heads) or heads[index][0] != number:
            index = next((i for i, (n, _o) in enumerate(heads) if n == number), -1)
            if index < 0:
                return None
        try:
            return _Parser(data, heads[index][1]).value()
        except _End:
            raise PdfError("read", f"object {number}") from None

    def unpacked(self, stream: Stream) -> bytes:
        info = stream.info
        length = self.get(info.get("Length"))
        if not isinstance(length, int) or not 0 <= length <= len(self.data) - stream.start:
            length = self.data.find(b"endstream", stream.start) - stream.start
            if length < 0:
                raise PdfError("read", "a stream without an end")
        data = self.data[stream.start:stream.start + length]
        filters, parms = self.get(info.get("Filter")), self.get(info.get("DecodeParms"))
        filters = filters if isinstance(filters, list) else [filters] if filters else []
        parms = parms if isinstance(parms, list) else [parms]
        for i, name in enumerate(filters):
            if self.get(name) not in ("FlateDecode", "Fl"):
                raise PdfError("read", f"filter {name}")
            unpack = zlib.decompressobj()
            try:
                data = unpack.decompress(data, MAX_UNPACKED)
            except zlib.error as err:
                raise PdfError("read", str(err)) from err
            if unpack.unconsumed_tail:
                raise PdfError("read", "a stream too large")
            parm = self.get(parms[i]) if i < len(parms) else None
            if isinstance(parm, dict):
                data = _predicted(data, {k: v for k, v in parm.items() if isinstance(v, int)})
        return data

    # ─── pages ───────────────────────────────────────────────────────────────

    @property
    def catalog(self) -> dict:
        found = self.get(self.trailer.get("Root"))
        if not isinstance(found, dict):
            raise PdfError("read", "no catalog")
        return found

    def pages(self) -> list[dict]:
        """The pages in order, each with what it inherits."""
        out: list[dict] = []
        seen: set = set()

        def walk(node: Any, inherited: dict, depth: int) -> None:
            if isinstance(node, Ref):
                if node in seen:
                    return
                seen.add(node)
            node = self.get(node)
            if not isinstance(node, dict) or depth > MAX_DEPTH or len(out) >= MAX_PAGES:
                return
            own = {k: node[k] for k in ("MediaBox", "CropBox", "Rotate", "Resources") if k in node}
            kids = self.get(node.get("Kids"))
            if isinstance(kids, list):
                for kid in kids:
                    walk(kid, {**inherited, **own}, depth + 1)
            else:
                out.append({**inherited, **node})

        walk(self.catalog.get("Pages"), {}, 0)
        return out


# ─── writing: a few objects anew at the end of a copy of the file ────────────


def written(value: Any) -> bytes:
    if isinstance(value, Ref):
        return b"%d %d R" % value
    if isinstance(value, Name):
        return b"/" + re.sub(rb"[^A-Za-z0-9_.+-]", lambda m: b"#%02X" % m[0][0], value.encode("latin-1"))
    if value is None:
        return b"null"
    if isinstance(value, bool):
        return b"true" if value else b"false"
    if isinstance(value, int):
        return b"%d" % value
    if isinstance(value, float):
        return f"{value:.10f}".encode()
    if isinstance(value, bytes):
        return b"<" + value.hex().encode() + b">"
    if isinstance(value, list):
        return b"[" + b" ".join(written(v) for v in value) + b"]"
    if isinstance(value, dict):
        return b"<<" + b"".join(written(Name(k)) + b" " + written(v) for k, v in value.items()) + b">>"
    raise TypeError(type(value))


def update(pdf: Pdf, objects: dict[int, bytes]) -> bytes:
    """What to append to the file so that these objects take the place of the old ones (an incremental update)."""
    at, out, places = len(pdf.data), bytearray(b"\n"), {}
    for number, body in objects.items():
        places[number] = at + len(out)
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    trailer = {k: pdf.trailer[k] for k in ("Root", "Info", "ID", "Size") if k in pdf.trailer}
    trailer["Prev"] = pdf.last_xref
    start = at + len(out)
    if pdf.xref_stream:  # a table of the same kind as the one before it
        number = max(*pdf.where, *objects) + 1
        places[number] = start
        rows = b"".join(b"\x01" + places[n].to_bytes(8, "big") + b"\0\0" for n in sorted(places))
        trailer |= {"Type": Name("XRef"), "W": [1, 8, 2], "Size": number + 1, "Length": len(rows),
                    "Index": [v for n in sorted(places) for v in (n, 1)]}
        out += b"%d 0 obj\n" % number + written(trailer) + b"stream\n" + rows + b"\nendstream\nendobj\n"
    else:
        out += b"xref\n" + b"".join(b"%d 1\n%010d 00000 n \n" % (n, places[n]) for n in sorted(places))
        out += b"trailer\n" + written(trailer) + b"\n"
    return bytes(out + b"startxref\n%d\n%%%%EOF\n" % start)
