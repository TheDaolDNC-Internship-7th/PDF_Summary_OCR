"""LibreOffice 자동 설치 (DOCX·XLSX·PPTX → PDF 변환용).

앱 시작(lifespan)할 때 soffice 가 없으면 OS 별로 설치를 시도한다
(`uvicorn app.main:app`·`python -m app` 둘 다 됨. pytest 실행 중에는 건너뜀).
실패해도 예외를 내지 않고 (False, 사유) 를 돌려준다 — 서버는 Office 형식만
비활성화하고 정상 시작한다 (선택적 의존성).

권한: macOS 는 brew(루트 불필요), Linux 는 passwordless sudo 또는 루트,
Windows 는 winget(관리자 권장)이 있어야 자동 설치된다. 없으면 수동 설치 안내만 한다.
직접 실행도 가능: cd backend && uv run python -m app.libre_office_install
"""
from __future__ import annotations

import logging
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

log = logging.getLogger("pdfbrief.office_install")

from .policy import APT_UPDATE_TIMEOUT_S
from .policy import LIBREOFFICE_INSTALL_TIMEOUT_S as _INSTALL_TIMEOUT_S

INSTALL_TIMEOUT_S = _INSTALL_TIMEOUT_S  # 하위 호환 별칭 — 실제 기본값은 app.policy 가 소유
MAC_APP_BIN = "/Applications/LibreOffice.app/Contents/MacOS/soffice"


def _windows_candidates() -> list[Path]:
    """Windows 기본 설치 위치의 soffice.exe 후보 (Program Files · Program Files (x86)). Windows 가 아니면 빈 목록.

    Windows용 LibreOffice 설치 프로그램은 PATH 에 등록하지 않으므로 기본 위치를 직접 확인해야 한다.
    """
    if platform.system() != "Windows":
        return []
    roots = [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
             r"C:\Program Files", r"C:\Program Files (x86)"]
    out: list[Path] = []
    for root in roots:
        if root:
            p = Path(root) / "LibreOffice" / "program" / "soffice.exe"
            if p not in out:
                out.append(p)
    return out


def find_soffice() -> str | None:
    """soffice 실행 파일 경로. 없으면 None.

    순서: 환경변수(LIBREOFFICE_BIN·SOFFICE_BIN) → PATH → macOS 앱 → Windows 기본 설치 위치.
    """
    env = os.environ.get("LIBREOFFICE_BIN") or os.environ.get("SOFFICE_BIN")
    if env and Path(env).exists():
        return env
    for name in ("soffice", "soffice.bin"):
        p = shutil.which(name)
        if p:
            return p
    if Path(MAC_APP_BIN).exists():
        return MAC_APP_BIN
    for p in _windows_candidates():
        if p.is_file():
            return str(p)
    return None


def _run(cmd: list[str], timeout_s: int) -> tuple[bool, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return False, f"시간 초과 ({timeout_s}초): {' '.join(cmd)}"
    except OSError as e:
        return False, str(e)
    if r.returncode != 0:
        tail = (r.stderr or r.stdout or "").strip().splitlines()
        return False, tail[-1][:300] if tail else f"exit {r.returncode}"
    return True, ""


def _install_macos(timeout_s: int) -> tuple[bool, str]:
    if not shutil.which("brew"):
        return False, "Homebrew가 없습니다. brew 설치 후 'brew install --cask libreoffice' 실행"
    ok, err = _run(["brew", "install", "--cask", "libreoffice"], timeout_s)
    return (True, "") if ok else (False, f"brew 설치 실패: {err}")


def _install_linux(timeout_s: int) -> tuple[bool, str]:
    mgr = None
    for cand, args in (("apt-get", ["install", "-y", "libreoffice", "--no-install-recommends"]),
                       ("dnf", ["install", "-y", "libreoffice"])):
        if shutil.which(cand):
            mgr, args = cand, args
            break
    if mgr is None:
        return False, "apt-get/dnf가 없습니다. 수동으로 LibreOffice를 설치하세요"
    prefix: list[str] = []
    try:
        root = os.geteuid() == 0
    except AttributeError:
        root = False
    if not root:
        prefix = ["sudo", "-n"]                   # 비밀번호 물으면 즉시 실패 (서버 시작이 멈추지 않게)
    if mgr == "apt-get" and root:
        _run(["apt-get", "update"], min(timeout_s, APT_UPDATE_TIMEOUT_S))
    ok, err = _run([*prefix, mgr, *args], timeout_s)
    if ok:
        return True, ""
    if "password" in err.lower() or "sudo" in err.lower():
        return False, "sudo 권한이 없습니다. 관리자에게 'apt-get install -y libreoffice' 요청"
    return False, f"패키지 설치 실패: {err}"


def _install_windows(timeout_s: int) -> tuple[bool, str]:
    if not shutil.which("winget"):
        return False, "winget이 없습니다. LibreOffice를 수동 설치하세요"
    ok, err = _run(["winget", "install", "-e", "--id", "TheDocumentFoundation.LibreOffice",
                    "--accept-package-agreements", "--accept-source-agreements"], timeout_s)
    return (True, "") if ok else (False, f"winget 설치 실패: {err}")


def install(timeout_s: int = INSTALL_TIMEOUT_S) -> tuple[bool, str]:
    """OS 별 설치 시도. (성공 여부, 사유). 절대 예외를 내지 않는다."""
    try:
        system = platform.system()
        if system == "Darwin":
            return _install_macos(timeout_s)
        if system == "Linux":
            return _install_linux(timeout_s)
        if system == "Windows":
            return _install_windows(timeout_s)
        return False, f"지원하지 않는 OS: {system}"
    except Exception as e:                        # 설치 시도가 서버 시작을 막지 않게
        return False, f"설치 중 오류: {e}"


def ensure(timeout_s: int = INSTALL_TIMEOUT_S) -> tuple[bool, str]:
    """soffice 확인 → 없으면 설치 → 다시 확인. (사용 가능 여부, 경로 또는 사유)."""
    found = find_soffice()
    if found:
        return True, found
    log.info("LibreOffice가 없어 자동 설치를 시도합니다 (%s)", platform.system())
    ok, reason = install(timeout_s)
    if not ok:
        log.warning("LibreOffice 자동 설치 실패: %s (Office 문서는 비활성화)", reason)
        return False, reason
    found = find_soffice()
    if found:
        log.info("LibreOffice 설치 완료: %s", found)
        return True, found
    return False, "설치 후에도 soffice를 찾지 못함 (PATH 확인 필요)"


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    ok, detail = ensure()
    print(("사용 가능: " if ok else "사용 불가: ") + detail)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
