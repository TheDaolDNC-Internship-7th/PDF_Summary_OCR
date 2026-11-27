"""입력 문서 로딩: PDF(기본) / PNG·JPEG 등 이미지 → 페이지 이미지 + 정답 텍스트."""
from __future__ import annotations

import io
from dataclasses import dataclass
from pathlib import Path

import pymupdf
from PIL import Image, ImageOps

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}
SUPPORTED_EXTS = IMAGE_EXTS | {".pdf"}


@dataclass
class Page:
    index: int
    png: bytes              # 모델에 보낼 이미지
    text_layer: str = ""    # PDF 텍스트 레이어 (디지털 PDF면 OCR 없이도 추출 가능)
    width: int = 0
    height: int = 0


def _fit(img: Image.Image, max_side: int) -> Image.Image:
    img = ImageOps.exif_transpose(img).convert("RGB")
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    return img


def _to_png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def load_pages(path: str | Path | None = None, *, data: bytes | None = None, filename: str | None = None,
               dpi: int = 150, max_side: int = 1600, max_pages: int | None = None) -> list[Page]:
    """파일 경로 또는 (data, filename) 으로 페이지 목록 생성."""
    if path is not None:
        path = Path(path)
        data, filename = path.read_bytes(), path.name
    assert data is not None and filename
    ext = Path(filename).suffix.lower()
    if ext not in SUPPORTED_EXTS:
        raise ValueError(f"지원하지 않는 형식: {ext} (지원: {sorted(SUPPORTED_EXTS)})")

    if ext == ".pdf":
        pages = []
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            for i, p in enumerate(doc):
                if max_pages and i >= max_pages:
                    break
                pix = p.get_pixmap(dpi=dpi)
                img = _fit(Image.frombytes("RGB", (pix.width, pix.height), pix.samples), max_side)
                pages.append(Page(i, _to_png(img), p.get_text().strip(), *img.size))
        return pages
    img = _fit(Image.open(io.BytesIO(data)), max_side)
    return [Page(0, _to_png(img), "", *img.size)]


def ground_truth(path: str | Path, pages: list[Page] | None = None) -> tuple[str | None, str | None]:
    """정답 텍스트와 출처.

    1) ``<파일명>.gt.txt`` 사이드카가 있으면 그것을 사용 (사람이 검수한 정답)
    2) PDF 텍스트 레이어가 있으면 그것을 유사 정답으로 사용 (디지털 PDF)
    """
    path = Path(path)
    for cand in (path.with_name(path.name + ".gt.txt"), path.with_suffix(".gt.txt")):
        if cand.exists():
            return cand.read_text(encoding="utf-8"), "sidecar"
    if pages and any(p.text_layer for p in pages):
        return "\n".join(p.text_layer for p in pages), "pdf_text_layer"
    return None, None
