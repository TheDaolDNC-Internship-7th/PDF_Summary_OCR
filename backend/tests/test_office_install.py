"""LibreOffice 자동 설치 — 실제 설치 없이 명령 선택·탐지만 검증."""
import subprocess

from app import libre_office_install as loi


def test_find_soffice_prefers_env(monkeypatch, tmp_path):
    fake = tmp_path / "soffice"
    fake.write_text("x")
    monkeypatch.setenv("LIBREOFFICE_BIN", str(fake))
    assert loi.find_soffice() == str(fake)


def test_find_soffice_none_when_missing(monkeypatch):
    monkeypatch.delenv("LIBREOFFICE_BIN", raising=False)
    monkeypatch.delenv("SOFFICE_BIN", raising=False)
    monkeypatch.setattr("shutil.which", lambda *a, **k: None)
    monkeypatch.setattr("app.libre_office_install.MAC_APP_BIN", "/nonexistent/soffice")
    assert loi.find_soffice() is None


def test_install_macos_uses_brew_cask(monkeypatch):
    monkeypatch.setattr("platform.system", lambda: "Darwin")
    monkeypatch.setattr("shutil.which", lambda n: "/opt/homebrew/bin/brew" if n == "brew" else None)
    calls = []
    monkeypatch.setattr("subprocess.run", lambda cmd, **k: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0))
    assert loi.install()[0] is True
    assert calls == [["brew", "install", "--cask", "libreoffice"]]


def test_install_macos_no_brew_fails_with_reason(monkeypatch):
    monkeypatch.setattr("platform.system", lambda: "Darwin")
    monkeypatch.setattr("shutil.which", lambda *a, **k: None)
    ok, reason = loi.install()
    assert ok is False and "Homebrew" in reason


def test_install_linux_apt_with_sudo(monkeypatch):
    monkeypatch.setattr("platform.system", lambda: "Linux")
    monkeypatch.setattr("shutil.which", lambda n: "/usr/bin/apt-get" if n == "apt-get" else None)
    monkeypatch.setattr("os.geteuid", lambda: 1000)
    calls = []
    monkeypatch.setattr("subprocess.run", lambda cmd, **k: calls.append(cmd) or subprocess.CompletedProcess(cmd, 0))
    assert loi.install()[0] is True
    assert calls[0][:3] == ["sudo", "-n", "apt-get"]


def test_install_never_raises(monkeypatch):
    monkeypatch.setattr("platform.system", lambda: (_ for _ in ()).throw(RuntimeError("boom")))
    assert loi.install()[0] is False


def test_ensure_skips_install_when_present(monkeypatch):
    monkeypatch.setattr(loi, "find_soffice", lambda: "/usr/bin/soffice")
    monkeypatch.setattr(loi, "install", lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not install")))
    assert loi.ensure() == (True, "/usr/bin/soffice")
