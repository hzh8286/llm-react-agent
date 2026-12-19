FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_INDEX_URL=https://mirrors.huaweicloud.com/repository/pypi/simple

WORKDIR /app

# 系统依赖（pypdf/python-docx 为纯 Python，无需额外编译库；保留 curl 用于健康检查）
RUN apt-get update && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8001

# 首次启动自动建表、写入种子数据并导入示例文档（内容哈希去重，重复启动不会重复入库）
CMD ["sh", "-c", "python init_db.py && uvicorn app.main:app --host 0.0.0.0 --port 8001"]
