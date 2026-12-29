"""pytest 公共配置：把项目根目录加入 sys.path，提供临时 workspace / 知识库 fixture。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.kb import KnowledgeBase  # noqa: E402
from agent.tools import Workspace  # noqa: E402


@pytest.fixture()
def ws(tmp_path):
    return Workspace(tmp_path / "workspace")


@pytest.fixture()
def kb():
    return KnowledgeBase(ROOT / "kb")


@pytest.fixture()
def kb_ws(ws, kb):
    ws.kb = kb
    return ws