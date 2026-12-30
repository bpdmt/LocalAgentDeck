# 方向二（推理优化）才强制要求 Dockerfile；方向一保留此文件作为离线交付参考。
# 赛期需替换为 AMD 官方提供的 SGLang 镜像及其 digest（见赛事群 / zero-to-sglang 第七章）。
# 说明：
#   - 镜像已自带 SGLang / torch / ROCm 运行时，本文件只叠加应用代码（requirements 里的 fastapi/uvicorn 官方镜像通常已带，如缺失则用镜像内 pip 离线安装）
#   - 断网可构建：构建阶段不访问外网（不 COPY 模型权重；权重由宿主机挂载到 SGLANG_MODEL_PATH）
#   - 运行时启动：start.sh 检测不到 /root/sglang-ht/venv 时 SGLANG_EXTRA_ARGS 自动留空（使用 AMD 镜像默认后端）
FROM <AMD 官方 SGLang 镜像>:<tag>@<digest 赛期回填>
WORKDIR /app
COPY agent/ /app/agent/
COPY kb/ /app/kb/
COPY results/prefix_bench.json results/prefix_bench.md results/prefix_multiturn.json results/prefix_multiturn.md results/prefix_bench_35b.json results/prefix_bench_35b.md results/prefix_multiturn_35b.json results/prefix_multiturn_35b.md results/concurrency_check.json results/concurrency_check.md /app/results/
COPY web/ /app/web/
COPY scripts/ /app/scripts/
COPY tests/ /app/tests/
COPY server.py run_demo.py bench_prefix.py start.sh requirements.txt README.md SUBMISSION.md BASELINE.md LICENSE /app/
ENV SGLANG_PORT=30000 \
    WEB_PORT=8080 \
    SGLANG_MODEL_PATH=/models/Qwen4-35B-AWQ \
    SGLANG_EXTRA_ARGS="--mem-fraction-static 0.85 --enable-metrics --enable-cache-report"
EXPOSE 8080
CMD ["bash", "start.sh"]