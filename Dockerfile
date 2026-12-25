FROM python:3.13-slim
WORKDIR /app
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
COPY requirements.txt ./
COPY wheels/ /wheels/
RUN if [ -n "$(ls -A /wheels | grep -v '^\.gitkeep$')" ]; then \
        python -m pip install --no-cache-dir --no-index --find-links=/wheels -r requirements.txt; \
    else python -m pip install --no-cache-dir -r requirements.txt; fi
COPY common/ common/
COPY ipfs_node/ ipfs_node/
COPY uploader/ uploader/
COPY tests/ tests/
