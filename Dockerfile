# 方向一（应用/Agent 主赛道）：不提交本文件。
# 方向二（推理优化，可选）：草案，必须在 1/4 获取 AMD 官方统一镜像的真实 tag@digest 后回填
# （FROM 行当前是占位符，未回填前不可构建；规则见 zero-to-sglang 第七章 / 赛事群《开赛教学》）。
# 说明：
#   - 官方镜像已自带 SGLang / torch / ROCm 运行时与固定 Qwen4-35B Q4 权重；本文件只叠加应用代码
#   - 断网可构建：构建阶段不访问外网、不 COPY 模型权重；权重/模型目录由官方实例挂载到 SGLANG_MODEL_PATH
#   - 运行时启动：start.sh 自动探测模型目录并选可用镜像内 python；本文件 ENV 只给默认值，可用 SGLANG_EXTRA_ARGS 覆盖
FROM <方向二待回填: AMD官方SGLang统一镜像tag@digest>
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
    SGLANG_HOST=0.0.0.0 \
    WEB_HOST=0.0.0.0 \
    SGLANG_MODEL_PATH=/models/Qwen4-35B-Q4 \
    SGLANG_EXTRA_ARGS="--mem-fraction-static 0.85 --enable-metrics --enable-cache-report"
# 容器内需监听 0.0.0.0 才能被端口映射访问；对外暴露时务必同时设置 WEB_AUTH_TOKEN（控制台 /api/* 访问令牌）
EXPOSE 8080
CMD ["bash", "start.sh"]