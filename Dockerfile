# 方向二（推理优化）才强制要求 Dockerfile；方向一保留此文件作为离线交付参考。
# 赛期需替换为 AMD 官方提供的 SGLang 镜像及其 digest（见赛事群 / zero-to-sglang 第七章）。
FROM <AMD 官方 SGLang 镜像>:<tag>
WORKDIR /app
COPY . /app
ENV SGLANG_PORT=30000 \
    WEB_PORT=8080 \
    NO_LLM=1 \
    SGLANG_MODEL_PATH=/models/Qwen4-35B-AWQ
EXPOSE 8080
CMD ["bash", "start.sh"]