"""前缀复用基准测试（用 Fake stream_chat，不依赖推理服务）：多会话共享前缀 / 多轮会话复用两种基准的汇总逻辑。"""
from __future__ import annotations

import bench_prefix


def test_multiturn_benchmark_summary_with_fake_stream(monkeypatch, tmp_path):
    kb = tmp_path / "kb"
    kb.mkdir()
    (kb / "a.md").write_text("# 手册\nALM-2003 显存不足处理步骤。", encoding="utf-8")

    def fake_stream(base_url, model, messages, max_tokens=16, timeout=180):
        sys = messages[0]["content"]
        prompt = 1000 + len(messages) * 100
        if "[turn:" in sys:  # 无复用方案：每轮前缀不同，基本不命中
            cached, ttft = 20, 0.5
        elif len(messages) == 2:  # 会话方案首轮（冷启动）
            cached, ttft = 10, 0.4
        else:  # 会话方案后续轮次：历史全部命中
            cached, ttft = prompt - 60, 0.05
        return {"ttft_s": ttft, "total_s": ttft + 0.01, "prompt_tokens": prompt,
                "cached_tokens": cached, "hit_rate": round(cached / prompt, 4), "text": "答" * 5}

    monkeypatch.setattr(bench_prefix, "stream_chat", fake_stream)
    res = bench_prefix.run_multiturn_benchmark("http://x/v1", "m", kb, sessions=2, turns=3)
    s, recs = res["summary"], res["records"]
    assert s["kind"] == "multiturn" and s["sessions"] == 2 and s["turns"] == 3
    assert len(recs["stateless"]) == 6 and len(recs["session"]) == 6
    # stateless 热轮 0.5s vs session 热轮 0.05s → 10 倍
    assert s["speedup_ttft_stateless_over_session_warm"] == 10.0
    assert s["session_warm"]["new_prefill_tokens_mean"] == 60
    assert s["prefill_tokens_saved_per_warm_turn"] > 0
    md = bench_prefix.render_multiturn_markdown(res)
    assert "多轮会话复用" in md and "A 无复用" in md and "B 会话复用" in md


def test_prefix_benchmark_summary_with_fake_stream(monkeypatch, tmp_path):
    kb = tmp_path / "kb"
    kb.mkdir()
    (kb / "a.md").write_text("# 手册\n内容", encoding="utf-8")

    def fake_stream(base_url, model, messages, max_tokens=16, timeout=180):
        sys = messages[0]["content"]
        if "专属知识库" in sys:  # A 独立前缀
            return {"ttft_s": 0.2, "total_s": 0.21, "prompt_tokens": 1000, "cached_tokens": 10, "hit_rate": 0.01, "text": "a"}
        # B 共享前缀：首次冷启动，后续热命中
        cold = "[kb-set:" in sys and not getattr(fake_stream, "_seen", False)
        if cold:
            fake_stream._seen = True
            return {"ttft_s": 0.2, "total_s": 0.21, "prompt_tokens": 1000, "cached_tokens": 0, "hit_rate": 0.0, "text": "b"}
        return {"ttft_s": 0.02, "total_s": 0.03, "prompt_tokens": 1000, "cached_tokens": 990, "hit_rate": 0.99, "text": "c"}

    monkeypatch.setattr(bench_prefix, "stream_chat", fake_stream)
    res = bench_prefix.run_benchmark("http://x/v1", "m", kb, sessions=4, repeat=1)
    s = res["summary"]
    assert s["speedup_ttft_isolated_over_shared_warm"] == 10.0
    assert s["shared"]["warm_hit_rate_mean"] == 0.99
    md = bench_prefix.render_markdown(res)
    assert "前缀复用对比" in md and "逐会话明细" in md