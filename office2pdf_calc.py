"""엑셀 → PDF 변환 (LibreOffice 내장 Python으로 실행).

office2pdf.ps1 이 호출한다. 직접 실행할 때:
  "C:\\Program Files\\LibreOffice\\program\\python.exe" office2pdf_calc.py <soffice.exe> <파일목록.txt>

시트마다 사용 영역의 열 너비 합이 세로 방향 인쇄 폭을 넘으면
그 시트의 페이지 스타일을 '가로 방향 + 너비 1페이지에 맞춤(높이는 자유)'으로 바꾼 뒤 PDF로 내보낸다.
문서는 메모리에서만 바꾸고 저장하지 않으므로 원본 엑셀 파일은 그대로다.
"""
import os
import socket
import subprocess
import sys
import tempfile
import time

import uno
from com.sun.star.beans import PropertyValue


def props(**kw):
    out = []
    for k, v in kw.items():
        p = PropertyValue()
        p.Name, p.Value = k, v
        out.append(p)
    return tuple(out)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_office(soffice):
    port = free_port()
    profile = os.path.join(tempfile.gettempdir(), "office2pdf_calc_profile")
    proc = subprocess.Popen([
        soffice,
        "-env:UserInstallation=" + uno.systemPathToFileUrl(profile),
        "--headless", "--invisible", "--norestore", "--nologo", "--nodefault",
        "--accept=socket,host=127.0.0.1,port=%d;urp;" % port,
    ])
    local = uno.getComponentContext()
    resolver = local.ServiceManager.createInstanceWithContext(
        "com.sun.star.bridge.UnoUrlResolver", local)
    url = "uno:socket,host=127.0.0.1,port=%d;urp;StarOffice.ComponentContext" % port
    for _ in range(60):  # 최대 30초 대기
        try:
            ctx = resolver.resolve(url)
            desktop = ctx.ServiceManager.createInstanceWithContext(
                "com.sun.star.frame.Desktop", ctx)
            return proc, desktop
        except Exception:
            time.sleep(0.5)
    proc.kill()
    raise RuntimeError("LibreOffice 연결 실패")


def used_width(sheet):
    """사용 영역(숨김 열 제외)의 열 너비 합, 1/100 mm."""
    cur = sheet.createCursor()
    cur.gotoEndOfUsedArea(False)
    last_col = cur.RangeAddress.EndColumn
    cols = sheet.Columns
    return sum(cols.getByIndex(i).Width
               for i in range(last_col + 1) if cols.getByIndex(i).IsVisible)


def fit_wide_sheets(doc):
    """넓은 시트의 페이지 스타일을 가로 + 너비 1페이지 맞춤으로. 바꾼 시트 이름 목록을 돌려준다."""
    styles = doc.StyleFamilies.getByName("PageStyles")
    changed, done_styles = [], set()
    for i in range(doc.Sheets.Count):
        sheet = doc.Sheets.getByIndex(i)
        ps = styles.getByName(sheet.PageStyle)
        short, long_ = sorted((ps.Width, ps.Height))
        portrait_printable = short - ps.LeftMargin - ps.RightMargin
        if used_width(sheet) <= portrait_printable:
            continue
        changed.append(sheet.Name)
        if sheet.PageStyle in done_styles:  # 같은 페이지 스타일을 쓰는 시트는 한 번만 바꾼다
            continue
        done_styles.add(sheet.PageStyle)
        ps.IsLandscape = True
        ps.Width, ps.Height = long_, short
        ps.ScaleToPagesX = 1   # 너비 1페이지
        ps.ScaleToPagesY = 0   # 높이는 제한 없음 (행이 많으면 아래로 여러 쪽)
    return changed


def convert(desktop, path):
    url = uno.systemPathToFileUrl(os.path.abspath(path))
    doc = desktop.loadComponentFromURL(url, "_blank", 0, props(Hidden=True, ReadOnly=True))
    if doc is None:
        raise RuntimeError("파일을 열 수 없음")
    try:
        changed = fit_wide_sheets(doc)
        pdf = os.path.splitext(os.path.abspath(path))[0] + ".pdf"
        doc.storeToURL(uno.systemPathToFileUrl(pdf), props(FilterName="calc_pdf_Export"))
        return changed
    finally:
        doc.close(True)


def main():
    soffice, list_file = sys.argv[1], sys.argv[2]
    with open(list_file, encoding="utf-8-sig") as f:
        files = [line.strip() for line in f if line.strip()]
    if not files:
        return 0
    proc, desktop = start_office(soffice)
    failed = 0
    try:
        for path in files:
            name = os.path.basename(path)
            try:
                changed = convert(desktop, path)
                note = " (가로+너비 맞춤: %s)" % ", ".join(changed) if changed else ""
                print("  엑셀 변환: %s%s" % (name, note), flush=True)
            except Exception as e:
                failed += 1
                print("  엑셀 실패: %s — %s" % (name, e), flush=True)
    finally:
        try:
            desktop.terminate()
        except Exception:
            pass  # terminate 중 연결이 끊기는 것은 정상
        try:
            proc.wait(timeout=30)
        except Exception:
            proc.kill()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
