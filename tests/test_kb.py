"""知识库检索测试：分词、BM25 命中真实手册章节、渲染格式。"""
from __future__ import annotations

from agent.kb import KnowledgeBase, tokenize


def test_tokenize_ascii_lower_and_cjk_bigram():
    toks = tokenize("ALM-2003 显存不足")
    assert "alm-2003" in toks
    assert "显存" in toks and "存不" in toks and "不足" in toks


def test_tokenize_single_cjk_char_kept():
    assert "猫" in tokenize("猫")


def test_kb_loads_demo_docs(kb):
    docs = {p.doc for p in kb.passages}
    assert {"01-告警处理手册.md", "02-发布与回滚规范.md", "03-值班交接制度.md", "04-常见故障案例.md"} <= docs
    assert len(kb.passages) >= 10


def test_kb_alm2003_hits_handbook_section(kb):
    hits = kb.search("ALM-2003 推理服务 显存不足 报警 处理步骤", top_k=4)
    assert hits, "检索不应为空"
    top = hits[0]
    assert top["source"] == "01-告警处理手册.md"
    assert top["lines"] == "L15-L24"
    assert "--mem-fraction-static" in top["text"]
    assert top["score"] > 0


def test_kb_release_query_hits_checklist_and_canary(kb):
    hits = kb.search("发布前检查清单 灰度比例 回滚流程", top_k=4)
    sources_and_lines = {(h["source"], h["lines"]) for h in hits}
    assert ("02-发布与回滚规范.md", "L9-L15") in sources_and_lines
    assert ("02-发布与回滚规范.md", "L16-L22") in sources_and_lines


def test_kb_handover_query_hits_four_elements(kb):
    hits = kb.search("值班交接制度 交接内容四要素 升级路径", top_k=4)
    assert hits[0]["source"] == "03-值班交接制度.md"
    assert "交接" in hits[0]["text"]


def test_kb_empty_query_or_no_match(kb):
    assert kb.search("", top_k=3) == []
    assert kb.search("zzzzqqqxxxx", top_k=3) == []


def test_kb_missing_dir_is_empty(tmp_path):
    k = KnowledgeBase(tmp_path / "not-exist")
    assert k.passages == [] and k.search("x") == []


def test_kb_render_format_and_truncate(kb):
    hits = kb.search("ALM-2003 显存不足", top_k=2)
    out = kb.render(hits, max_chars=50)
    assert out.startswith("[1] 来源：")
    assert "L" in out and "score=" in out
    assert "…" in out  # 超过 max_chars 截断
    assert kb.render([]) == "知识库中没有找到相关内容。"