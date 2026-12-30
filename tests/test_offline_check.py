"""离线自检（scripts/offline_check.py）单测：精准豁免 bootstrap_contest.sh，其余外网 URL 仍被拦截。"""
from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_offline_check():
    spec = importlib.util.spec_from_file_location("offline_check", ROOT / "scripts" / "offline_check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_min_repo(tmp_path: Path) -> Path:
    """构造一个满足静态文件完整性要求的最小仓库骨架。"""
    for rel in (
        "web/index.html",
        "agent/loop.py",
        "agent/tools.py",
        "agent/kb.py",
        "server.py",
        "start.sh",
        "kb/01-demo.md",
    ):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# demo\n", encoding="utf-8")
    return tmp_path


def test_bootstrap_contest_sh_is_exempt(tmp_path, monkeypatch):
    oc = _load_offline_check()
    root = _make_min_repo(tmp_path)
    boot = root / "scripts" / "bootstrap_contest.sh"
    boot.parent.mkdir(parents=True, exist_ok=True)
    boot.write_text(
        "REPO_URL=\"${REPO_URL:-https://github.com/example/LocalAgentDeck.git}\"\n"
        "echo \"默认 https://github.com/example/LocalAgentDeck.git\"\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(oc, "ROOT", root)
    assert boot not in list(oc.iter_scan_files())
    assert oc.check_static() == []


def test_other_files_external_urls_still_blocked(tmp_path, monkeypatch):
    oc = _load_offline_check()
    root = _make_min_repo(tmp_path)
    boot = root / "scripts" / "bootstrap_contest.sh"
    boot.parent.mkdir(parents=True, exist_ok=True)
    boot.write_text("REPO_URL='https://github.com/example/LocalAgentDeck.git'\n", encoding="utf-8")
    (root / "scripts" / "other.sh").write_text("curl https://example.com/x.sh\n", encoding="utf-8")
    (root / "tools_extra.py").write_text("API = 'https://api.example.com/v1'\n", encoding="utf-8")
    (root / "web" / "extra.html").write_text("<a href=\"https://example.org/doc\">doc</a>\n", encoding="utf-8")

    monkeypatch.setattr(oc, "ROOT", root)
    errors = oc.check_static()
    joined = "\n".join(errors)
    assert "bootstrap_contest.sh" not in joined
    assert "other.sh" in joined
    assert "tools_extra.py" in joined
    assert "extra.html" in joined
    assert len(errors) == 3


def test_external_ref_in_index_html_still_blocked(tmp_path, monkeypatch):
    oc = _load_offline_check()
    root = _make_min_repo(tmp_path)
    (root / "web" / "index.html").write_text(
        '<html><head><script src="https://cdn.example.com/app.js"></script></head></html>',
        encoding="utf-8",
    )
    monkeypatch.setattr(oc, "ROOT", root)
    errors = oc.check_static()
    assert any("index.html" in e for e in errors)


def test_local_urls_allowed(tmp_path, monkeypatch):
    oc = _load_offline_check()
    root = _make_min_repo(tmp_path)
    (root / "server.py").write_text("URL = 'http://127.0.0.1:8080/api/health'\n", encoding="utf-8")
    monkeypatch.setattr(oc, "ROOT", root)
    assert oc.check_static() == []