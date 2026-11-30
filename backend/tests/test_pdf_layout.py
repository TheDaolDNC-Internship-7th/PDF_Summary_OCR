"""PDF 쪽 구조 분석 (pdf_layout) — 띄어쓰기 복원, 빈 쪽, 그림 영역 OCR, 깨진 텍스트 레이어."""
from __future__ import annotations

import io

import pymupdf
from PIL import Image, ImageDraw

from app.services import extract, pdf_layout
from app.services.ai import FakeAI

KO_FONT = "/System/Library/Fonts/AppleSDGothicNeo.ttc"
BODY = "본문 텍스트 레이어가 충분히 있는 쪽입니다. 그래프 설명이 이어집니다."


def _png(w: int, h: int, color=(40, 90, 200)) -> bytes:
    im = Image.new("RGB", (w, h), "white")
    ImageDraw.Draw(im).rectangle([10, 10, w - 10, h - 10], fill=color)
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _page(doc, text=BODY):
    p = doc.new_page(width=595, height=842)
    if text:
        p.insert_textbox(pymupdf.Rect(50, 50, 545, 150), text, fontname="korea", fontsize=11)
    return p


def _plan(doc, i=0):
    st = pdf_layout.settings({}, image_ocr=True)
    return pdf_layout.plan_page(doc[i], pdf_layout.image_repeats(doc), st)


def test_spaces_restored_from_glyph_gaps():
    """rhwp 처럼 공백 문자 없이 글자를 좌표에 하나씩 찍은 PDF → 간격으로 띄어쓰기 복원."""
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_font(fontname="kr", fontfile=KO_FONT)
    x = 50
    for word in ["본", "자료는", "2025년", "기준"]:
        for ch in word:
            p.insert_text((x, 100), ch, fontname="kr", fontsize=13)
            x += 13 if ord(ch) > 127 else 7          # 단어 안: 글자 폭만큼
        x += 6                                       # 단어 사이: 약 6pt 간격 (rhwp 실측과 같은 크기)
    assert pdf_layout.page_text(p) == "본 자료는 2025년 기준"
    assert "본자료는" in p.get_text("text").replace("\n", "")   # 기본 추출은 띄어쓰기가 사라짐


def test_normal_pdf_spaces_not_doubled():
    doc = pymupdf.open()
    p = _page(doc, "띄어쓰기가 원래 있는 문장")
    assert pdf_layout.page_text(p) == "띄어쓰기가 원래 있는 문장"


def test_big_chart_image_is_ocr_region_but_logo_is_not():
    doc = pymupdf.open()
    p = _page(doc)
    p.insert_image(pymupdf.Rect(300, 200, 530, 330), stream=_png(430, 213))           # 그래프 (쪽의 ~6%)
    p.insert_image(pymupdf.Rect(60, 760, 120, 780), stream=_png(120, 40, (200, 0, 0)))  # 로고 (0.2%)
    plan = _plan(doc)
    assert plan.mode == "text" and len(plan.regions) == 1 and 200 <= plan.regions[0].y0 < 215   # 그래프만 (비율 유지로 y≈208)


def test_repeated_banner_skipped():
    doc = pymupdf.open()
    banner = _png(660, 40, (90, 90, 90))
    for _ in range(3):
        _page(doc).insert_image(pymupdf.Rect(57, 160, 539, 230), stream=banner)          # 3쪽에 반복
    assert _plan(doc).regions == []


def test_image_already_covered_by_text_is_skipped():
    doc = pymupdf.open()
    p = _page(doc)
    p.insert_image(pymupdf.Rect(50, 200, 545, 400), stream=_png(600, 240))
    p.insert_textbox(pymupdf.Rect(60, 210, 530, 390), "이미지 위에 이미 텍스트 레이어가 깔려 있는 경우 (OCR 된 스캔 PDF)",
                     fontname="korea", fontsize=12)
    assert _plan(doc).regions == []


def test_blank_page_is_not_ocr():
    doc = pymupdf.open()
    doc.new_page()
    plan = _plan(doc)
    assert plan.mode == "blank"


def test_image_only_page_is_full_page_ocr():
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_image(p.rect, stream=_png(600, 850))
    assert _plan(doc).mode == "ocr_page"


def test_broken_text_layer_goes_to_ocr():
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_font(fontname="kr", fontfile=KO_FONT)
    # 글꼴에 없는 글자는 \x00 으로 추출된다 (깨진 인코딩 PDF 와 같은 증상) — 20자 이상 중 10% 넘게 깨짐
    p.insert_text((50, 100), "정상 글자가 조금 섞인 문장 " + "\ue001\ue002\ue003\ue004\ue005\ufffd" * 3,
                  fontname="kr", fontsize=12)
    assert _plan(doc).mode == "ocr_page"


class CountingAI(FakeAI):
    def __init__(self):
        self.calls = 0          # OCR (Unlimited) 호출 수
        self.figs = 0           # 그림 읽기 (Gemma 비전) 호출 수

    def ocr(self, png):
        self.calls += 1
        return super().ocr(png)

    def figure(self, png):
        self.figs += 1
        return super().figure(png)


def test_extract_ocrs_only_regions_and_skips_blank():
    doc = pymupdf.open()
    _page(doc).insert_image(pymupdf.Rect(300, 200, 530, 330), stream=_png(430, 213))   # 1쪽: 글자 + 그래프
    doc.new_page()                                                                      # 2쪽: 빈 쪽
    _page(doc)                                                                          # 3쪽: 글자만
    ai = CountingAI()
    pages, ocr_model, _, _ = extract.extract(doc.tobytes(), "pdf", ai, {}, image_ocr=True)
    assert ai.calls == 0 and ai.figs == 1 and ocr_model == "fake-figure"     # 그래프 영역은 그림 읽기 모델로
    assert "[그림]\n제목: 가짜 그래프" in pages[0]["text"] and pages[0]["ocr_regions"] == 1
    assert pages[0]["source"] == "text_layer"
    assert pages[1]["blank"] and pages[1]["text"] == "" and "[그림" not in pages[2]["text"]


def test_image_ocr_off_by_default():
    doc = pymupdf.open()
    _page(doc).insert_image(pymupdf.Rect(300, 200, 530, 330), stream=_png(430, 213))
    ai = CountingAI()
    pages, *_ = extract.extract(doc.tobytes(), "pdf", ai, {})
    assert ai.calls == 0 and ai.figs == 0 and "[그림" not in pages[0]["text"]


def _chart_pdf() -> bytes:
    doc = pymupdf.open()
    _page(doc).insert_image(pymupdf.Rect(300, 200, 530, 330), stream=_png(430, 213))
    return doc.tobytes()


def test_upload_image_ocr_option(make_client):
    """업로드 폼의 image_ocr 로 문서마다 켬 — 생략하면 설정 기본값(끔)."""
    import sys
    upload = sys.modules["conftest"].upload
    with make_client() as c:
        off = upload(c, _chart_pdf(), "기본.pdf").json()
        assert off["ocr_used"] is False and c.get("/api/config").json()["image_ocr_default"] is False
        on = c.post("/api/documents", files={"file": ("켬.pdf", _chart_pdf(), "application/pdf")},
                    data={"image_ocr": "true"}).json()
        assert on["ocr_used"] is True and on["ocr_pages"] == [1]
        assert "[그림]" in c.get(f"/api/documents/{on['document_id']}").json()["text"]


# --- 그림 채우기: OCR 모델이 내용 없이 남긴 큰 image 블록 → 잘라서 그림 읽기 모델로 ---
NO_INK_FALLBACK = {"extract": {"figure_fill": {"uncovered_ink_ratio": 2}}}

def test_parse_blocks_handles_level_tags():
    raw = ("<PAGE><BLOCK>title<LEVEL1>[10, 20, 990, 60]<FORK>인구 현황\n"
           "<BLOCK>image[100, 300, 900, 700]<FORK>\n<BLOCK>text[0, 0, 5, 5]<FORK>본문")
    b = extract.parse_blocks(raw)
    assert [k for k, _, _ in b] == ["title", "image", "text"]
    assert b[1][1] == (100, 300, 900, 700) and b[1][2].strip() == ""
    assert extract.clean_ocr_text(raw) == "인구 현황\n\n본문"         # <LEVEL1> 이 본문에 새지 않음


def test_clean_figure_text_strips_markdown():
    table = "| 연령 | 값 |\n|---|---|\n| 19~29세 | 0.50명 |\n\\*평균 출생아수"
    assert extract.clean_figure_text(table) == "| 연령 | 값 |\n| 19~29세 | 0.50명 |\n*평균 출생아수"
    assert extract.clean_figure_text("**제목:** 그래프\n*   A: 10\n\n\n\n• B: 20") == "제목: 그래프\n- A: 10\n- B: 20"


def test_infographic_page_empty_image_blocks_are_filled():
    """글자 없는 인포그래픽 쪽 → 쪽 전체 OCR → 빈 image 블록 자리에 그림 읽기 결과."""
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_image(p.rect, stream=_png(600, 850))
    ai = CountingAI()
    pages, ocr_model, _, _ = extract.extract(doc.tobytes(), "pdf", ai, NO_INK_FALLBACK)
    assert ai.calls == 1 and ai.figs == 1 and ocr_model == "fake-ocr + fake-figure"
    assert pages[0]["source"] == "ocr" and "[그림]\n제목: 가짜 그래프" in pages[0]["text"]
    assert "\ue000" not in pages[0]["text"]


def test_figure_fill_can_be_disabled_and_failure_is_not_fatal():
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_image(p.rect, stream=_png(600, 850))
    off = CountingAI()
    pages, *_ = extract.extract(doc.tobytes(), "pdf", off, {"extract": {"figure_fill": {"enabled": False}}})
    assert off.figs == 0 and "[그림]" not in pages[0]["text"]

    from app.errors import AIUnavailable

    class Broken(CountingAI):
        def figure(self, png):
            raise AIUnavailable("그림 읽기 모델 없음")
    pages, ocr_model, _, _ = extract.extract(doc.tobytes(), "pdf", Broken(), {})
    assert ocr_model == "fake-ocr" and "[그림]" not in pages[0]["text"] and pages[0]["text"]


def test_image_file_empty_block_is_filled():
    ai = CountingAI()
    pages, *_ = extract.extract(_png(800, 600), "image", ai, NO_INK_FALLBACK)
    assert ai.figs == 1 and "[그림]" in pages[0]["text"]


class LayoutAI(CountingAI):
    """정해 둔 OCR 출력을 돌려주는 가짜."""
    def __init__(self, raw, fig="제목: 그래프\n- 19~29세: 없음 30.9%, 있음 69.1%"):
        super().__init__()
        self.raw, self.fig = raw, fig

    def ocr(self, png):
        self.calls += 1
        return self.raw, "fake-ocr"

    def figure(self, png):
        self.figs += 1
        return self.fig, "fake-figure"


def _chart_image() -> bytes:
    """왼쪽: 제목 글자 자리, 오른쪽 절반: 막대그래프 (잉크)."""
    im = Image.new("RGB", (1000, 400), "white")
    d = ImageDraw.Draw(im)
    d.rectangle([20, 20, 300, 60], fill=(30, 30, 30))
    for i in range(5):
        d.rectangle([550, 60 + i * 60, 550 + 80 * (i + 1) // 2 + 100, 90 + i * 60], fill=(30, 120, 170))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def test_empty_block_of_any_type_is_filled():
    """그래프를 image 가 아닌 다른 종류(chart·table 등)로 내용 없이 표시해도 그림 읽기로 채운다. <FORK> 가 빠진 블록도."""
    raw = "<PAGE><BLOCK>title[20, 50, 300, 150]<FORK>결혼 계획\n<BLOCK>chart[540, 100, 1000, 900]<FORK>\n<BLOCK>table[540, 100, 1000, 900]"
    ai = LayoutAI(raw)
    pages, *_ = extract.extract(_chart_image(), "image", ai, NO_INK_FALLBACK)
    assert ai.figs == 2 and pages[0]["text"].count("[그림]") == 2 and "결혼 계획" in pages[0]["text"]


def test_skipped_chart_triggers_full_page_figure_read():
    """OCR 이 오른쪽 그래프를 블록으로 표시조차 안 하면(블록 밖 잉크 많음) 쪽 전체를 그림 읽기로 한 번 더."""
    ai = LayoutAI("<PAGE><BLOCK>title[20, 50, 300, 150]<FORK>결혼 계획\n")
    pages, *_ = extract.extract(_chart_image(), "image", ai, {})
    assert ai.figs == 1 and "69.1%" in pages[0]["text"]
    covered = LayoutAI("<PAGE><BLOCK>title[20, 50, 300, 150]<FORK>결혼 계획\n<BLOCK>text[540, 100, 1000, 900]<FORK>19~29세 69.1%")
    extract.extract(_chart_image(), "image", covered, {})
    assert covered.figs == 0                                   # 블록이 그래프를 덮고 내용도 있으면 추가 읽기 없음


def test_figure_model_no_text_answer_is_dropped():
    """사진만 있는 블록에 그림 읽기 모델이 '글자 없음' 이라고 답하면 원문에 넣지 않는다."""
    raw = "<PAGE><BLOCK>title[20, 50, 300, 150]<FORK>결혼 계획\n<BLOCK>image[0, 0, 500, 1000]<FORK>\n"
    for answer in ["없음", "이미지에 텍스트나 숫자가 포함된 그래프, 도표, 인포그래픽이 보이지 않습니다. 제공된 이미지는 두 사람이 서 있는 사진입니다."]:
        pages, *_ = extract.extract(_chart_image(), "image", LayoutAI(raw, answer), NO_INK_FALLBACK)
        assert "[그림]" not in pages[0]["text"] and "보이지 않습니다" not in pages[0]["text"]
