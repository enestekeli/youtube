#!/usr/bin/env bash
# =============================================================================
# server_setup.sh — New Server Bootstrap Script
#
# Bu script sıfırdan bir Ubuntu/Debian sunucusunu hazırlar:
#   1. Sistem güncellemesi
#   2. Docker Engine kurulumu
#   3. NVIDIA Container Toolkit kurulumu (GPU varsa)
#   4. Proje dizini + izin kurulumu
#   5. .env şablonu kurulumu
#   6. Docker image build + container başlatma
#
# Kullanım:
#   bash server_setup.sh [--no-gpu] [--project-dir /opt/yt-automation]
#
# Gereksinimler:
#   - Ubuntu 20.04 / 22.04 / 24.04 veya Debian 11/12
#   - root veya sudo yetkisi
# =============================================================================
set -euo pipefail

# ── Renk Kodları ─────────────────────────────────────────────────────────────
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

log()  { echo -e "${GREEN}[✓]${NC} $*"; }
warn() { echo -e "${YELLOW}[!]${NC} $*"; }
err()  { echo -e "${RED}[✗]${NC} $*"; exit 1; }
info() { echo -e "${BLUE}[i]${NC} $*"; }

# ── Argümanlar ────────────────────────────────────────────────────────────────
ENABLE_GPU=true
PROJECT_DIR="/opt/yt-automation"

while [[ $# -gt 0 ]]; do
    case "$1" in
        --no-gpu)        ENABLE_GPU=false; shift ;;
        --project-dir)   PROJECT_DIR="$2"; shift 2 ;;
        *) err "Bilinmeyen argüman: $1" ;;
    esac
done

echo ""
echo "╔══════════════════════════════════════════════════════════════╗"
echo "║       YT Automation — Sunucu Kurulum Scripti                ║"
echo "╚══════════════════════════════════════════════════════════════╝"
echo ""
info "Proje dizini : $PROJECT_DIR"
info "GPU desteği  : $ENABLE_GPU"
echo ""

# ── Root kontrolü ─────────────────────────────────────────────────────────────
if [[ $EUID -ne 0 ]]; then
    err "Bu script root olarak çalıştırılmalı. Kullanım: sudo bash $0"
fi

# ── Sistem Güncellemesi ───────────────────────────────────────────────────────
log "Sistem paketleri güncelleniyor..."
apt-get update -qq
apt-get upgrade -y -qq
apt-get install -y -qq \
    curl \
    wget \
    git \
    ca-certificates \
    gnupg \
    lsb-release \
    apt-transport-https \
    software-properties-common \
    jq \
    htop \
    unzip

# ── Docker Engine Kurulumu ────────────────────────────────────────────────────
if command -v docker &>/dev/null; then
    log "Docker zaten kurulu: $(docker --version)"
else
    log "Docker Engine kuruluyor..."
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg | \
        gpg --dearmor -o /etc/apt/keyrings/docker.gpg
    chmod a+r /etc/apt/keyrings/docker.gpg

    echo \
        "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
        https://download.docker.com/linux/ubuntu \
        $(lsb_release -cs) stable" | \
        tee /etc/apt/sources.list.d/docker.list > /dev/null

    apt-get update -qq
    apt-get install -y -qq \
        docker-ce \
        docker-ce-cli \
        containerd.io \
        docker-buildx-plugin \
        docker-compose-plugin

    systemctl enable --now docker
    log "Docker kuruldu: $(docker --version)"
fi

# ── Mevcut kullanıcıyı docker grubuna ekle ────────────────────────────────────
DEPLOY_USER="${SUDO_USER:-ubuntu}"
if id "$DEPLOY_USER" &>/dev/null; then
    usermod -aG docker "$DEPLOY_USER"
    log "$DEPLOY_USER kullanıcısı docker grubuna eklendi"
fi

# ── NVIDIA Container Toolkit (GPU varsa) ──────────────────────────────────────
if [[ "$ENABLE_GPU" == "true" ]]; then
    if command -v nvidia-smi &>/dev/null; then
        log "NVIDIA GPU tespit edildi: $(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)"

        if dpkg -l | grep -q nvidia-container-toolkit 2>/dev/null; then
            log "NVIDIA Container Toolkit zaten kurulu"
        else
            log "NVIDIA Container Toolkit kuruluyor..."
            curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | \
                gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg

            curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list | \
                sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' | \
                tee /etc/apt/sources.list.d/nvidia-container-toolkit.list

            apt-get update -qq
            apt-get install -y -qq nvidia-container-toolkit
            nvidia-ctk runtime configure --runtime=docker
            systemctl restart docker
            log "NVIDIA Container Toolkit kuruldu"
        fi
    else
        warn "NVIDIA GPU tespit edilemedi. CPU modunda devam ediliyor."
        ENABLE_GPU=false
    fi
else
    info "GPU desteği atlandı (--no-gpu)"
fi

# ── yt-dlp Kurulumu ───────────────────────────────────────────────────────────
log "yt-dlp kuruluyor (en güncel versiyon)..."
wget -q -O /usr/local/bin/yt-dlp \
    "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp"
chmod a+rx /usr/local/bin/yt-dlp
log "yt-dlp kuruldu: $(yt-dlp --version)"

# ── Proje Dizini ─────────────────────────────────────────────────────────────
log "Proje dizini hazırlanıyor: $PROJECT_DIR"
mkdir -p "$PROJECT_DIR"
mkdir -p "$PROJECT_DIR"/{data,outputs,logs,config,assets/music,backups}

# ── Docker File Bind-Mount Placeholder'ları ───────────────────────────────────
# KRITIK: Bu dosyalar host'ta dosya olarak VAR OLMAK ZORUNDA.
# Yoksa Docker dizin oluşturur → SQLite ve JSON parse hataları oluşur.
log "Docker mount placeholder dosyaları oluşturuluyor..."
for f in \
    automation_registry.db \
    analytics.db \
    youtube_upload_token.json \
    youtube_analytics_token.json \
    client_secret.json; do
    TARGET="$PROJECT_DIR/$f"
    if [[ -d "$TARGET" ]]; then
        warn "$f dizin olarak mevcuttu (Docker mount sorunu). Yedekleniyor ve dosyaya dönüştürülüyor..."
        mv "$TARGET" "${TARGET}.dir_bak"
    fi
    if [[ ! -f "$TARGET" ]]; then
        if [[ "$f" == *.json ]]; then
            echo "{}" > "$TARGET"
        else
            touch "$TARGET"
        fi
        log "Oluşturuldu: $f"
    fi
done

# .env yoksa örnek dosyayı kopyala
if [[ ! -f "$PROJECT_DIR/.env" ]]; then
    if [[ -f "$PROJECT_DIR/.env.example" ]]; then
        cp "$PROJECT_DIR/.env.example" "$PROJECT_DIR/.env"
        warn ".env dosyası .env.example'dan oluşturuldu."
        warn "!!! LÜTFEN $PROJECT_DIR/.env dosyasını API anahtarlarınızla doldurun !!!"
    else
        warn ".env.example bulunamadı. Lütfen .env dosyasını manuel olarak oluşturun."
    fi
else
    log ".env dosyası zaten mevcut"
fi

# İzinler
chown -R "$DEPLOY_USER:$DEPLOY_USER" "$PROJECT_DIR" 2>/dev/null || true

# ── Firewall (UFW varsa) ──────────────────────────────────────────────────────
if command -v ufw &>/dev/null; then
    if ufw status | grep -q "Status: active"; then
        ufw allow ssh
        log "UFW: SSH portu açık bırakıldı"
    fi
fi

# ── Özet ─────────────────────────────────────────────────────────────────────
echo ""
echo "╔══════════════════════════════════════════════════════════════╗"
echo "║                    Kurulum Tamamlandı!                      ║"
echo "╚══════════════════════════════════════════════════════════════╝"
echo ""
log "Proje dizini  : $PROJECT_DIR"
log "Docker        : $(docker --version)"
log "Docker Compose: $(docker compose version)"
log "yt-dlp        : $(yt-dlp --version)"
[[ "$ENABLE_GPU" == "true" ]] && log "GPU           : NVIDIA Container Toolkit aktif"

echo ""
echo "── Sonraki Adımlar ─────────────────────────────────────────────"
echo ""
echo "  1. Proje dosyalarını sunucuya kopyalayın:"
echo "       rsync -av --exclude='.env' --exclude='*.db' \\"
echo "         ./ user@sunucu-ip:$PROJECT_DIR/"
echo ""
echo "  2. API anahtarlarını ayarlayın:"
echo "       nano $PROJECT_DIR/.env"
echo ""
echo "  3. YouTube OAuth credentials dosyasını yükleyin:"
echo "       scp client_secret.json user@sunucu-ip:$PROJECT_DIR/"
echo ""
echo "  4. Docker image build edin ve başlatın:"
echo "       cd $PROJECT_DIR"
echo "       make build          # Image oluştur"
echo "       make prod-up        # Production başlat (CPU)"
echo "       make prod-up-gpu    # Production başlat (GPU)"
echo ""
echo "  5. Logları izleyin:"
echo "       make logs"
echo ""
