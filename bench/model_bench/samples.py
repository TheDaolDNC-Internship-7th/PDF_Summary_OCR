"""정답(ground truth)을 알고 있는 한국어 테스트 문서 생성.

생성물 (bench/samples/)
- ko_report.pdf               : 2페이지 디지털 PDF (텍스트 레이어 있음) + ko_report.pdf.gt.txt
- ko_report_p1.png            : 1페이지를 깨끗하게 렌더한 이미지 + .gt.txt
- ko_report_p1_scan.jpg       : 기울기·흐림·노이즈·저화질 JPEG 로 '스캔본'을 흉내낸 이미지 + .gt.txt
- summary/ko_report.json      : 요약 테스트 케이스 (원문 + 정답 키워드)

실제 업무 문서로 테스트하려면 samples/ 에 파일을 넣고, 가능하면 `<파일명>.gt.txt` 정답을 함께 둔다.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import numpy as np
import pymupdf
from PIL import Image, ImageFilter, ImageEnhance

from .config import SAMPLES_DIR

TITLE = "2026년 사내 문서 디지털화 추진 계획"
PAGES = [
    [
        ("1. 추진 배경", 13),
        ("현재 사내에는 종이 문서와 스캔 PDF가 약 12만 건 보관되어 있으며, 이 중 절반 이상은 텍스트 검색이 "
         "불가능한 이미지 형태이다. 담당자가 필요한 문서를 찾는 데 평균 18분이 소요되고, 동일한 문서를 "
         "중복으로 요청하는 사례도 매월 300건 이상 발생하고 있다.", 11),
        ("2. 추진 목표", 13),
        ("첫째, 광학 문자 인식(OCR)을 적용하여 모든 보관 문서를 검색 가능한 텍스트로 변환한다. "
         "둘째, 생성형 AI를 활용하여 문서별 요약과 핵심 키워드를 자동으로 생성한다. "
         "셋째, 외부 클라우드를 사용하지 않고 사내 장비에서 동작하는 로컬 모델만 사용하여 보안 위험을 줄인다.", 11),
        ("3. 추진 일정", 13),
        ("1단계(3월~4월): 모델 선정 및 성능 검증. 2단계(5월~7월): 업로드, 텍스트 추출, 요약 기능 개발. "
         "3단계(8월~9월): 데이터베이스 연동과 검색 기능 개발 및 통합 테스트.", 11),
    ],
    [
        ("4. 기대 효과", 13),
        ("문서 검색 시간을 평균 18분에서 3분 이내로 단축하고, 중복 요청을 월 50건 이하로 줄이는 것을 "
         "목표로 한다. 또한 요약 결과를 텍스트 파일로 내려받을 수 있어 보고서 작성 시간도 줄어들 것으로 기대된다.", 11),
        ("5. 고려 사항", 13),
        ("사내 표준 장비는 그래픽 메모리 3GB 수준이므로 모델 크기를 4GB 이하로 제한한다. "
         "개인정보가 포함된 문서는 요약 결과에서도 주민등록번호와 연락처를 가린다. "
         "인식 오류가 많은 문서는 원본 이미지와 추출 텍스트를 나란히 보여주어 담당자가 직접 확인하도록 한다.", 11),
        ("작성 부서: 디지털혁신팀  |  문의: 내선 1234", 10),
    ],
]
KEYWORDS = ["OCR", "요약", "키워드", "로컬 모델", "검색", "보안"]


def page_text(i: int) -> str:
    lines = ([TITLE] if i == 0 else []) + [t for t, _ in PAGES[i]]
    return "\n".join(lines)


def full_text() -> str:
    return "\n".join(page_text(i) for i in range(len(PAGES)))


FONT_CANDIDATES = [
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",          # macOS
    "C:/Windows/Fonts/malgun.ttf",                          # Windows
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",      # Linux (fonts-nanum)
]


def _font_file() -> str | None:
    return next((f for f in FONT_CANDIDATES if Path(f).exists()), None)


def build_pdf() -> bytes:
    doc = pymupdf.open()
    font_file = _font_file()
    for i, blocks in enumerate(PAGES):
        page = doc.new_page(width=595, height=842)  # A4
        if font_file:
            page.insert_font(fontname="kr", fontfile=font_file)
        font = "kr" if font_file else "korea"   # 시스템 폰트가 없으면 PyMuPDF 내장 CJK 폰트(숫자·영문이 전각으로 보임)
        y = 60
        if i == 0:
            page.insert_textbox(pymupdf.Rect(50, y, 545, y + 40), TITLE, fontname=font, fontsize=18, align=1)
            y += 55
        for text, size in blocks:
            rect = pymupdf.Rect(50, y, 545, 800)
            rest = page.insert_textbox(rect, text, fontname=font, fontsize=size, lineheight=1.5)
            used = rect.height - rest if rest >= 0 else rect.height
            y += used + (8 if size > 11 else 14)
    data = doc.tobytes()
    doc.close()
    return data


def degrade(img: Image.Image, seed: int = 0) -> Image.Image:
    """스캔본 흉내: 기울기 + 흐림 + 대비 저하 + 노이즈."""
    rng = np.random.default_rng(seed)
    img = img.convert("L").rotate(1.5, expand=True, fillcolor=255, resample=Image.BICUBIC)
    img = img.filter(ImageFilter.GaussianBlur(0.9))
    img = ImageEnhance.Contrast(img).enhance(0.7)
    arr = np.asarray(img).astype(np.float32) + rng.normal(0, 14, (img.height, img.width))
    arr += np.linspace(-10, 25, img.width)[None, :]          # 조명 불균일
    return Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))


def generate(out_dir: Path = SAMPLES_DIR) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []

    def w(path: Path, data: bytes | str):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data) if isinstance(data, bytes) else path.write_text(data, encoding="utf-8")
        written.append(path)

    pdf = build_pdf()
    w(out_dir / "ko_report.pdf", pdf)
    w(out_dir / "ko_report.pdf.gt.txt", full_text())

    with pymupdf.open(stream=pdf, filetype="pdf") as doc:
        pix = doc[0].get_pixmap(dpi=150)
        img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    buf = io.BytesIO(); img.save(buf, "PNG")
    w(out_dir / "ko_report_p1.png", buf.getvalue())
    w(out_dir / "ko_report_p1.png.gt.txt", page_text(0))

    buf = io.BytesIO(); degrade(img).save(buf, "JPEG", quality=35)
    w(out_dir / "ko_report_p1_scan.jpg", buf.getvalue())
    w(out_dir / "ko_report_p1_scan.jpg.gt.txt", page_text(0))

    case = {"id": "ko_report", "title": TITLE, "text_file": "../ko_report.pdf.gt.txt", "keywords": KEYWORDS}
    w(out_dir / "summary" / "ko_report.json", json.dumps(case, ensure_ascii=False, indent=2))
    return written
