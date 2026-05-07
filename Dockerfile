# syntax=docker/dockerfile:1.7
# Base Image: Python 3.10 on Debian Bullseye (Slim)
# NVIDIA GPU support is provided via nvidia-container-toolkit on the host.
FROM python:3.10-slim-bullseye

# Metadata
LABEL maintainer="YT Automation Team"
LABEL version="3.1"
LABEL description="YouTube Shorts Automation - Headless container with NVENC, OCR, Face Tracking & RPA support"

# Prevent Python from writing .pyc files and buffer stdout
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DEBIAN_FRONTEND=noninteractive \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_ROOT_USER_ACTION=ignore \
    SMART_CROP=true \
    # Playwright: install browsers in /ms-playwright (non-root friendly path)
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    # OpenCV: headless mode (no display needed)
    DISPLAY=""

# ─── 1. System Dependencies ──────────────────────────────────────────────────
# ffmpeg           : Core video processing (NVENC via host driver passthrough)
# tesseract-ocr    : OCR engine for subtitle detection
# tesseract-ocr-eng: English language pack (OCR)
# tesseract-ocr-tur: Turkish language pack (OCR)
# libsm6 libxext6  : Required by opencv-python
# libgl1-mesa-glx  : Required by opencv-python (OpenGL)
# libglib2.0-0     : Required by opencv-python / mediapipe
# curl, git, wget  : Utilities
# chromium         : For Playwright RPA uploaders (lighter than full chromium)
RUN --mount=type=cache,target=/var/cache/apt \
    --mount=type=cache,target=/var/lib/apt/lists \
    apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    tesseract-ocr \
    tesseract-ocr-eng \
    tesseract-ocr-tur \
    libsm6 \
    libxext6 \
    libgl1-mesa-glx \
    libglib2.0-0 \
    curl \
    git \
    wget \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# ─── 2. Create non-root user ─────────────────────────────────────────────────
RUN groupadd --gid 1001 appuser && \
    useradd --uid 1001 --gid 1001 --no-create-home --shell /bin/bash appuser

# ─── 3. Work Directory ───────────────────────────────────────────────────────
WORKDIR /app

# ─── 4. Python Dependencies (cache-friendly layer) ───────────────────────────
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# ─── 5. Playwright Browser Installation ──────────────────────────────────────
# Install only Chromium (smallest browser, sufficient for RPA uploaders)
# Skip heavy deps that are already satisfied by system packages
RUN playwright install chromium --with-deps 2>/dev/null || \
    (playwright install-deps chromium && playwright install chromium)

# ─── 6. Application Code ─────────────────────────────────────────────────────
COPY --chown=appuser:appuser . .

# ─── 7. Runtime Directories (owned by appuser) ───────────────────────────────
RUN install -d -o appuser -g appuser data outputs logs config assets/music costs metrics dashboards && \
    chmod 755 /ms-playwright 2>/dev/null || true

# ─── 8. Switch to non-root user ──────────────────────────────────────────────
USER appuser

# ─── 9. Healthcheck ──────────────────────────────────────────────────────────
# Verify the Python environment loads correctly (config, imports)
HEALTHCHECK --interval=60s --timeout=30s --start-period=120s --retries=3 \
    CMD python -c "from config.settings import Settings; Settings()" || exit 1

# ─── 10. Entrypoint ──────────────────────────────────────────────────────────
CMD ["python", "main.py"]
