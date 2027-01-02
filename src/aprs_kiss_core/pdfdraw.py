"""Draws a part of a PDF page into a picture, for maps in PDF files (geopdf).

The phones and the Mac do it themselves, so the app carries nothing for it and there is no native module to build:

- macOS and iOS: CoreGraphics, through ctypes;
- Android: android.graphics.pdf.PdfRenderer (PDFium inside), through pyjnius;
- Windows and Linux (the Raspberry Pi too): PDFium (BSD licence), which the package pypdfium2 brings, through ctypes.
  (Not on Android: the package has no version for every kind of processor the app is built for there.)

None of them is needed for the app to run: without one, DrawError("nodraw") says so. The calls release Python's lock,
so the app goes on while a page is drawn.
"""

from __future__ import annotations

import contextlib
import ctypes
import importlib.util
import os
import shutil
import sys
import threading
from pathlib import Path
from typing import Any

from . import android_usb, pdfread

Matrix = tuple[float, float, float, float, float, float]  # as in PDF: x' = a·x + c·y + e, y' = b·x + d·y + f


class DrawError(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code  # "nodraw", "password", "read"


Box = tuple[float, float, float, float]  # left, bottom, right, top


def open_page(path: str | Path, number: int, box: Box, turn: int = 0, unit: float = 1.0):
    """The page (from 0) ready for draw(); close() it afterwards. box: the part of it that is shown (/CropBox), turn:
    /Rotate in quarters, unit: /UserUnit.

    draw(width, height, parts) gives rows of pixels from the top, on white, four bytes each in the order `raw` says.
    parts: (left, top, right, bottom) in pixels and the matrix from the page's own coordinates to pixels (y down) used
    inside it."""
    if sys.platform in ("darwin", "ios"):
        return _ApplePage(Path(path), number)
    kind = _AndroidPage if android_usb.available() else _PdfiumPage
    return kind(Path(path), number, box, turn, unit)


def _from_shown(box: Box, turn: int, width: float, height: float) -> Matrix:
    """PDFium's matrices start from the page as shown: turned, its upper left corner at 0, y down, width × height.
    This one leads from there to the page's own coordinates."""
    left, bottom, right, top = box
    shown: Matrix = ((1, 0, 0, -1, -left, top), (0, 1, 1, 0, -bottom, -left),
                     (-1, 0, 0, 1, right, -bottom), (0, -1, -1, 0, top, right))[turn % 4]
    across, down = (right - left, top - bottom) if turn % 2 == 0 else (top - bottom, right - left)
    return invert(multiply(shown, (width / across, 0, 0, height / down, 0, 0)))


def multiply(m: Matrix, n: Matrix) -> Matrix:
    """First m, then n."""
    return (m[0] * n[0] + m[1] * n[2], m[0] * n[1] + m[1] * n[3], m[2] * n[0] + m[3] * n[2], m[2] * n[1] + m[3] * n[3],
            m[4] * n[0] + m[5] * n[2] + n[4], m[4] * n[1] + m[5] * n[3] + n[5])


def invert(m: Matrix) -> Matrix:
    det = m[0] * m[3] - m[1] * m[2]  # ZeroDivisionError: everything on one line
    a, b, c, d = m[3] / det, -m[1] / det, -m[2] / det, m[0] / det
    return a, b, c, d, -(m[4] * a + m[5] * c), -(m[4] * b + m[5] * d)


# ─── layers ──────────────────────────────────────────────────────────────────

# CoreGraphics leaves out a layer that is switched off (US Topo: the aerial photo), but not pictures that belong to one
# by themselves, nor combinations of layers. So it gets a copy of the file in which these are spelled out.
NEEDS_LAYERS = sys.platform in ("darwin", "ios")


def _combination_shown(pdf: pdfread.Pdf, given: dict, off: set[int], depth: int = 0) -> bool:
    """Whether what belongs to this layer combination (/OCMD) is drawn."""
    def shown(ref: Any) -> bool:
        if isinstance(ref, pdfread.Ref) and ref.number in off:
            return False
        inner = pdf.get(ref)
        if isinstance(inner, list) and inner and depth < 20:  # /VE: [/And …], [/Or …], [/Not …]
            return _expression(inner)
        return True

    def _expression(items: list) -> bool:
        nonlocal depth
        depth += 1
        values = [shown(v) for v in items[1:]]
        return {"And": all(values), "Or": any(values), "Not": not all(values)}.get(str(pdf.get(items[0])), True)

    expression = pdf.get(given.get("VE"))
    if isinstance(expression, list) and expression:
        return _expression(expression)
    layers = given.get("OCGs")
    if not isinstance(layers, list):
        found = pdf.get(layers)
        layers = found if isinstance(found, list) else [layers]
    values = [shown(v) for v in layers if pdf.get(v) is not None]
    if not values:
        return True
    return {"AllOn": all(values), "AnyOff": not all(values), "AllOff": not any(values)}.get(
        str(pdf.get(given.get("P"))), any(values))


def hidden_layers(pdf: pdfread.Pdf, number: int) -> bytes:
    """What to append to the file (pdfread.update) so that everything the page hides is hidden in simple words:
    hidden pictures become empty, hidden combinations plain layers that are switched off. b"": nothing to do."""
    catalog = pdf.catalog
    settings = pdf.get(catalog.get("OCProperties"))
    standard = pdf.get(settings.get("D")) if isinstance(settings, dict) else None
    if not isinstance(standard, dict):
        return b""

    def numbers(value: Any) -> set[int]:
        return {v.number for v in pdf.get(value) or () if isinstance(v, pdfread.Ref)}

    off = numbers(standard.get("OFF"))
    if pdf.get(standard.get("BaseState")) == "OFF":
        off |= numbers(settings.get("OCGs")) - numbers(standard.get("ON"))
    if not off:
        return b""

    def hidden(ref: Any) -> bool:
        if isinstance(ref, pdfread.Ref) and ref.number in off:
            return True
        layer = pdf.get(ref)
        return isinstance(layer, dict) and layer.get("Type") == "OCMD" and not _combination_shown(pdf, layer, off)

    objects: dict[int, bytes] = {}
    plain: list[pdfread.Ref] = []
    seen: set[int] = set()
    todo = [pdf.pages()[number].get("Resources")]
    while todo and len(seen) < 50_000:
        resources = pdf.get(todo.pop())
        if not isinstance(resources, dict):
            continue
        for ref in (pdf.get(resources.get("Properties")) or {}).values():
            if (isinstance(ref, pdfread.Ref) and ref.number not in off and ref.number not in objects and hidden(ref)):
                objects[ref.number] = pdfread.written({"Type": pdfread.Name("OCG"), "Name": b"hidden"})
                plain.append(ref)
        for ref in (pdf.get(resources.get("XObject")) or {}).values():
            if not isinstance(ref, pdfread.Ref) or ref.number in seen:
                continue
            seen.add(ref.number)
            found = pdf.get(ref)
            if not isinstance(found, pdfread.Stream):
                continue
            if "OC" in found.info and hidden(found.info["OC"]):
                objects[ref.number] = (b"<</Type/XObject/Subtype/Form/BBox[0 0 0 0]/Length 0>>stream\n\nendstream")
            elif found.info.get("Subtype") == "Form":
                todo.append(found.info.get("Resources"))
    if plain:
        known = pdf.get(settings.get("OCGs"))
        changed = {**settings, "OCGs": [*(known if isinstance(known, list) else []), *plain],
                   "D": {**standard, "OFF": [*(pdf.get(standard.get("OFF")) or []), *plain]}}
        root = pdf.trailer["Root"]
        objects[root.number] = pdfread.written({**catalog, "OCProperties": changed})
    return pdfread.update(pdf, objects) if objects else b""


def with_update(source: Path, target: Path, update: bytes) -> None:
    shutil.copyfile(source, target)
    with open(target, "ab") as out:
        out.write(update)


# ─── macOS, iOS ──────────────────────────────────────────────────────────────


class _CGRect(ctypes.Structure):
    _fields_ = [(name, ctypes.c_double) for name in ("x", "y", "width", "height")]


class _CGAffine(ctypes.Structure):
    _fields_ = [(name, ctypes.c_double) for name in "abcdef"]


_apple = None


def _coregraphics():
    global _apple
    if _apple is None:
        p, size, c_bool = ctypes.c_void_p, ctypes.c_size_t, ctypes.c_bool
        try:
            lib = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
            for name, result, *args in (
                    ("CGDataProviderCreateWithFilename", p, ctypes.c_char_p),
                    ("CGPDFDocumentCreateWithProvider", p, p),
                    ("CGPDFDocumentIsUnlocked", c_bool, p),
                    ("CGPDFDocumentGetPage", p, p, size),
                    ("CGPDFDocumentRelease", None, p),
                    ("CGDataProviderRelease", None, p),
                    ("CGColorSpaceCreateDeviceRGB", p),
                    ("CGColorSpaceRelease", None, p),
                    ("CGBitmapContextCreate", p, p, size, size, size, size, p, ctypes.c_uint32),
                    ("CGContextRelease", None, p),
                    ("CGContextSetRGBFillColor", None, p, *[ctypes.c_double] * 4),
                    ("CGContextFillRect", None, p, _CGRect),
                    ("CGContextClipToRect", None, p, _CGRect),
                    ("CGContextConcatCTM", None, p, _CGAffine),
                    ("CGContextSetInterpolationQuality", None, p, ctypes.c_int),
                    ("CGContextDrawPDFPage", None, p, p)):
                function = getattr(lib, name)
                function.restype, function.argtypes = result, args
        except (OSError, AttributeError) as err:
            raise DrawError("nodraw", str(err)) from err
        _apple = lib
    return _apple


class _ApplePage:
    raw = "BGRX"

    def __init__(self, path: Path, number: int) -> None:
        self.cg = cg = _coregraphics()
        self.document = None
        provider = cg.CGDataProviderCreateWithFilename(os.fsencode(path))
        if not provider:
            raise DrawError("read", "cannot be opened")
        self.document = cg.CGPDFDocumentCreateWithProvider(provider)
        cg.CGDataProviderRelease(provider)  # the document keeps it
        if not self.document:
            raise DrawError("read", "not a PDF")
        if not cg.CGPDFDocumentIsUnlocked(self.document):
            self.close()
            raise DrawError("password")
        self.page = cg.CGPDFDocumentGetPage(self.document, number + 1)  # lives with the document
        if not self.page:
            self.close()
            raise DrawError("read", f"no page {number + 1}")

    def draw(self, width: int, height: int, parts: list[tuple[tuple[int, int, int, int], Matrix]]) -> bytearray:
        cg, pixels = self.cg, bytearray(width * height * 4)
        space = cg.CGColorSpaceCreateDeviceRGB()
        try:
            for (left, top, right, bottom), m in parts:
                # a context for each part: nothing of the one before is left in it
                context = cg.CGBitmapContextCreate((ctypes.c_char * len(pixels)).from_buffer(pixels), width, height, 8,
                                                   width * 4, space, 6 | 2 << 12)  # no alpha, skipped first; 32 little
                if not context:
                    raise DrawError("read", "no memory for the picture")
                try:  # CoreGraphics counts rows from the bottom
                    cg.CGContextClipToRect(context, _CGRect(left, height - bottom, right - left, bottom - top))
                    cg.CGContextSetRGBFillColor(context, 1, 1, 1, 1)
                    cg.CGContextFillRect(context, _CGRect(0, 0, width, height))
                    cg.CGContextSetInterpolationQuality(context, 3)  # high
                    cg.CGContextConcatCTM(context, _CGAffine(m[0], -m[1], m[2], -m[3], m[4], height - m[5]))
                    cg.CGContextDrawPDFPage(context, self.page)
                finally:
                    cg.CGContextRelease(context)
        finally:
            cg.CGColorSpaceRelease(space)
        return pixels

    def close(self) -> None:
        if self.document:
            self.cg.CGPDFDocumentRelease(self.document)
            self.document = self.page = None


# ─── PDFium ──────────────────────────────────────────────────────────────────

_pdfium_lock = threading.RLock()  # PDFium must not be used from two threads at once
_pdfium_lib = None


class _FSMatrix(ctypes.Structure):
    _fields_ = [(name, ctypes.c_float) for name in "abcdef"]


class _FSRect(ctypes.Structure):
    _fields_ = [(name, ctypes.c_float) for name in ("left", "top", "right", "bottom")]


def _pdfium_file() -> str:
    spec = importlib.util.find_spec("pypdfium2_raw")
    name = {"win32": "pdfium.dll", "darwin": "libpdfium.dylib"}.get(sys.platform, "libpdfium.so")
    for folder in (spec.submodule_search_locations or ()) if spec else ():
        if (Path(folder) / name).is_file():
            return str(Path(folder) / name)
    raise DrawError("nodraw", "pypdfium2 is not installed")


def _pdfium():
    global _pdfium_lib
    with _pdfium_lock:
        if _pdfium_lib is None:
            p, i, f = ctypes.c_void_p, ctypes.c_int, ctypes.c_float
            try:
                lib = ctypes.CDLL(_pdfium_file())
                for name, result, *args in (
                        ("FPDF_InitLibrary", None),
                        ("FPDF_LoadDocument", p, ctypes.c_char_p, ctypes.c_char_p),
                        ("FPDF_GetLastError", ctypes.c_ulong),
                        ("FPDF_CloseDocument", None, p),
                        ("FPDF_LoadPage", p, p, i),
                        ("FPDF_ClosePage", None, p),
                        ("FPDF_GetPageWidthF", f, p),
                        ("FPDF_GetPageHeightF", f, p),
                        ("FPDFBitmap_CreateEx", p, i, i, i, p, i),
                        ("FPDFBitmap_FillRect", i, p, i, i, i, i, ctypes.c_ulong),
                        ("FPDFBitmap_Destroy", None, p),
                        ("FPDF_RenderPageBitmapWithMatrix", None, p, p, ctypes.POINTER(_FSMatrix),
                         ctypes.POINTER(_FSRect), i)):
                    function = getattr(lib, name)
                    function.restype, function.argtypes = result, args
            except (OSError, AttributeError) as err:
                raise DrawError("nodraw", str(err)) from err
            lib.FPDF_InitLibrary()
            _pdfium_lib = lib
    return _pdfium_lib


class _PdfiumPage:
    raw = "BGRX"

    def __init__(self, path: Path, number: int, box: Box, turn: int, _unit: float) -> None:
        self.lib = lib = _pdfium()
        self.document = self.page = None
        self.number = number
        with _pdfium_lock:
            self.document = lib.FPDF_LoadDocument(str(path).encode(), None)
            if not self.document:
                raise DrawError("password" if lib.FPDF_GetLastError() == 4 else "read", "PDFium cannot open it")
            try:
                self._load()
                self.from_shown = _from_shown(box, turn, lib.FPDF_GetPageWidthF(self.page),
                                              lib.FPDF_GetPageHeightF(self.page))
            except BaseException:
                self.close()
                raise

    def _load(self) -> None:
        self.page = self.lib.FPDF_LoadPage(self.document, self.number)
        if not self.page:
            raise DrawError("read", f"no page {self.number + 1}")

    def draw(self, width: int, height: int, parts: list[tuple[tuple[int, int, int, int], Matrix]]) -> bytearray:
        lib, pixels = self.lib, bytearray(width * height * 4)
        with _pdfium_lock:
            if self.page is None:
                self._load()
            bitmap = lib.FPDFBitmap_CreateEx(width, height, 3, (ctypes.c_char * len(pixels)).from_buffer(pixels),
                                             width * 4)  # BGRx
            if not bitmap:
                raise DrawError("read", "no memory for the picture")
            try:
                lib.FPDFBitmap_FillRect(bitmap, 0, 0, width, height, 0xFFFFFFFF)
                for (left, top, right, bottom), m in parts:
                    lib.FPDF_RenderPageBitmapWithMatrix(
                        bitmap, self.page, ctypes.byref(_FSMatrix(*multiply(self.from_shown, m))),
                        ctypes.byref(_FSRect(left, top, right, bottom)), 0)
            finally:
                lib.FPDFBitmap_Destroy(bitmap)
                # the page keeps every picture it has unpacked (700 MB for a US Topo sheet): opened anew each time
                lib.FPDF_ClosePage(self.page)
                self.page = None
        return pixels

    def close(self) -> None:
        with _pdfium_lock:
            if self.page:
                self.lib.FPDF_ClosePage(self.page)
            if self.document:
                self.lib.FPDF_CloseDocument(self.document)
            self.page = self.document = None


# ─── Android ─────────────────────────────────────────────────────────────────


class _AndroidPage:
    raw = "RGBX"

    def __init__(self, path: Path, number: int, box: Box, turn: int, unit: float) -> None:
        self.path, self.number, self.file, self.renderer = path, number, None, None
        self.box, self.turn, self.unit, self.from_shown = box, turn, unit, None
        try:
            import jnius  # noqa: PLC0415 - only on Android

            self.java = java = {name.rsplit(".", 1)[-1]: jnius.autoclass(name) for name in (
                "android.graphics.Bitmap", "android.graphics.Bitmap$Config", "android.graphics.Canvas",
                "android.graphics.Matrix", "android.graphics.Rect", "android.graphics.pdf.PdfRenderer",
                "android.os.ParcelFileDescriptor", "java.io.File", "java.io.FileOutputStream", "java.nio.ByteBuffer")}
        except Exception as err:  # noqa: BLE001 - whatever pyjnius says
            raise DrawError("nodraw", str(err)) from err
        try:
            self.file = java["ParcelFileDescriptor"].open(java["File"](str(path)),
                                                          java["ParcelFileDescriptor"].MODE_READ_ONLY)
            self.renderer = java["PdfRenderer"](self.file)
            if number >= self.renderer.getPageCount():
                raise DrawError("read", f"no page {number + 1}")
        except DrawError:
            self.close()
            raise
        except Exception as err:  # noqa: BLE001
            self.close()
            raise DrawError("password" if "SecurityException" in str(err) else "read", str(err)[:200]) from err

    def draw(self, width: int, height: int, parts: list[tuple[tuple[int, int, int, int], Matrix]]) -> bytearray:
        java, page, bitmap = self.java, None, None
        raw = self.path.with_name(self.path.name + ".pixels.part")
        try:
            page = self.renderer.openPage(self.number)  # anew each time: it keeps every picture it has unpacked
            if self.from_shown is None:
                across = self.box[2] - self.box[0] if self.turn % 2 == 0 else self.box[3] - self.box[1]
                down = self.box[3] - self.box[1] if self.turn % 2 == 0 else self.box[2] - self.box[0]
                # its size is given in whole points only: this tells whether /UserUnit is in it
                unit = self.unit if abs(page.getWidth() - across * self.unit) < 2 else 1.0
                self.from_shown = _from_shown(self.box, self.turn, across * unit, down * unit)
            bitmap = java["Bitmap"].createBitmap(width, height, java["Bitmap$Config"].ARGB_8888)
            # not Bitmap.eraseColor: there are two of them, and pyjnius takes the one for another kind of colour
            java["Canvas"](bitmap).drawRGB(255, 255, 255)
            for (left, top, right, bottom), m in parts:
                a, b, c, d, e, f = multiply(self.from_shown, m)
                matrix = java["Matrix"]()
                matrix.setValues([a, c, e, b, d, f, 0.0, 0.0, 1.0])
                page.render(bitmap, java["Rect"](left, top, right, bottom), matrix, 1)  # RENDER_MODE_FOR_DISPLAY
            # the pixels by way of a file: pyjnius would make a Python number of each byte
            buffer = java["ByteBuffer"].allocate(width * height * 4)
            bitmap.copyPixelsToBuffer(buffer)
            buffer.rewind()
            out = java["FileOutputStream"](str(raw))
            try:
                out.getChannel().write(buffer)
            finally:
                out.close()
            return bytearray(raw.read_bytes())
        except DrawError:
            raise
        except Exception as err:  # noqa: BLE001
            raise DrawError("read", str(err)[:200]) from err
        finally:
            if page is not None:
                page.close()
            if bitmap is not None:
                bitmap.recycle()
            raw.unlink(missing_ok=True)

    def close(self) -> None:
        for thing in (self.renderer, self.file):
            if thing is not None:
                with contextlib.suppress(Exception):
                    thing.close()
        self.renderer = self.file = None
