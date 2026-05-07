# =============================================================================
# Makefile — YT Automation Common Operations
#
# Kullanım:
#   make build          Docker image oluştur
#   make up             Container başlat (CPU, development)
#   make up-gpu         Container başlat (GPU, development)
#   make prod-up        Container başlat (CPU, production)
#   make prod-up-gpu    Container başlat (GPU, production)
#   make down           Container durdur
#   make logs           Canlı logları izle
#   make shell          Container içine gir
#   make run            Tek video üret (manuel tetikleme)
#   make run-count      5 video üret
#   make test           Bağımlılık/config testi
#   make backup         Veritabanlarını yedekle
#   make restore        Son yedeği geri yükle
#   make clean          Geçici dosyaları temizle
#   make push           Image'ı registry'e gönder
# =============================================================================

IMAGE_NAME   := yt-automation
IMAGE_TAG    ?= latest
REGISTRY     ?= # Örn: ghcr.io/kullanici veya hub.docker.com/kullanici
COMPOSE_FILE := docker-compose.yml
PROD_COMPOSE := docker-compose.yml -f docker-compose.prod.yml
BACKUP_DIR   := ./backups
HOST_PYTHON  ?= python3

.PHONY: help build up up-gpu prod-up prod-up-gpu down restart logs shell \
        run run-count schedule test analytics cleanup \
        backup restore push clean status init-files \
        preflight state-export state-import

# ── Varsayılan hedef: yardım göster ──────────────────────────────────────────
help:
	@echo ""
	@echo "╔══════════════════════════════════════════════════════════════╗"
	@echo "║         YT Automation — Makefile Komutları                  ║"
	@echo "╚══════════════════════════════════════════════════════════════╝"
	@echo ""
	@echo "  Geliştirme:"
	@echo "    make build         Docker image oluştur"
	@echo "    make up            CPU container başlat (dev)"
	@echo "    make up-gpu        GPU container başlat (dev)"
	@echo "    make down          Container durdur"
	@echo "    make restart       Container yeniden başlat"
	@echo "    make logs          Canlı logları izle"
	@echo "    make shell         Container shell'ine gir"
	@echo "    make status        Container durumunu göster"
	@echo ""
	@echo "  Production:"
	@echo "    make prod-up       CPU container başlat (prod)"
	@echo "    make prod-up-gpu   GPU container başlat (prod)"
	@echo ""
	@echo "  Pipeline:"
	@echo "    make run           Tek video üret"
	@echo "    make run-count     5 video üret"
	@echo "    make schedule      Zamanlayıcıyı başlat"
	@echo "    make test          Bağımlılık/config testi"
	@echo "    make analytics     Analitik panosu"
	@echo "    make cleanup       Geçici dosyaları temizle"
	@echo ""
	@echo "  Veritabanı:"
	@echo "    make backup        Veritabanlarını yedekle"
	@echo "    make restore       Son yedeği geri yükle"
	@echo ""
	@echo "  State Migration (sunucular arası):"
	@echo "    make state-export  Runtime state'i tar.gz'e aktar"
	@echo "    make state-import ARCHIVE=backups/xxx.tar.gz   Geri yükle"
	@echo "    make preflight     Deployment öncesi kontrol"
	@echo ""
	@echo "  Dağıtım:"
	@echo "    make init-files    Docker mount placeholder dosyalarını oluştur"
	@echo "    make deploy-copy SERVER=user@ip   Dosyaları sunucuya kopyala"
	@echo "    make push          Image'ı registry'e gönder"
	@echo "    make clean         Docker layer cache + geçici dosyaları sil"
	@echo ""

# ── Image Build ───────────────────────────────────────────────────────────────
build:
	@echo "🔨 Docker image oluşturuluyor: $(IMAGE_NAME):$(IMAGE_TAG)"
	DOCKER_BUILDKIT=1 docker build \
		--tag $(IMAGE_NAME):$(IMAGE_TAG) \
		--tag $(IMAGE_NAME):latest \
		--progress=plain \
		.

build-no-cache:
	@echo "🔨 Docker image (cache yok) oluşturuluyor..."
	DOCKER_BUILDKIT=1 docker build --no-cache --tag $(IMAGE_NAME):$(IMAGE_TAG) --tag $(IMAGE_NAME):latest .

# ── Host Dosyaları Ön Hazırlık ────────────────────────────────────────────────
# Docker file-mount'ları: host'ta dosya yoksa Docker dizin oluşturur, SQLite bozulur.
# up/prod-up hedefleri bu adımı otomatik çalıştırır.
init-files:
	@echo "📁 Host dosyaları kontrol ediliyor..."
	@touch automation_registry.db analytics.db
	@touch youtube_upload_token.json youtube_analytics_token.json
	@touch client_secret.json 2>/dev/null || true
	@mkdir -p data outputs logs config assets/music backups
	@echo "✓ Dosya kontrolleri tamamlandı"

# ── Container Başlatma — Development ─────────────────────────────────────────
up: init-files
	@echo "🚀 Container başlatılıyor (CPU, dev)..."
	docker compose -f $(COMPOSE_FILE) up -d yt-automation
	@echo "✓ Loglar için: make logs"

up-gpu: init-files
	@echo "🚀 Container başlatılıyor (GPU, dev)..."
	docker compose -f $(COMPOSE_FILE) --profile gpu up -d yt-automation-gpu
	@echo "✓ Loglar için: make logs"

# ── Container Başlatma — Production ──────────────────────────────────────────
prod-up: init-files
	@echo "🚀 Container başlatılıyor (CPU, PRODUCTION)..."
	IMAGE_TAG=$(IMAGE_TAG) docker compose -f $(PROD_COMPOSE) up -d yt-automation

prod-up-gpu: init-files
	@echo "🚀 Container başlatılıyor (GPU, PRODUCTION)..."
	IMAGE_TAG=$(IMAGE_TAG) docker compose -f $(PROD_COMPOSE) --profile gpu up -d yt-automation-gpu

# ── Container Durdurma ────────────────────────────────────────────────────────
down:
	@echo "🛑 Container durduruluyor..."
	docker compose -f $(COMPOSE_FILE) down

restart:
	@echo "🔄 Container yeniden başlatılıyor..."
	docker compose -f $(COMPOSE_FILE) restart

# ── Loglar & İzleme ──────────────────────────────────────────────────────────
logs:
	docker compose -f $(COMPOSE_FILE) logs -f --tail=100

logs-gpu:
	docker compose -f $(COMPOSE_FILE) --profile gpu logs -f --tail=100

status:
	@echo "── Container Durumu ─────────────────────────────────"
	docker compose -f $(COMPOSE_FILE) ps
	@echo ""
	@echo "── Disk Kullanımı ────────────────────────────────────"
	@du -sh outputs/ logs/ data/ 2>/dev/null || true
	@echo ""
	@echo "── Docker Images ─────────────────────────────────────"
	@docker images $(IMAGE_NAME)

# ── Container Shell ───────────────────────────────────────────────────────────
shell:
	docker exec -it yt-automation /bin/bash

shell-gpu:
	docker exec -it yt-automation-gpu /bin/bash

# ── Pipeline Komutları ────────────────────────────────────────────────────────
run:
	@echo "▶ Tek video üretiliyor..."
	docker exec -it yt-automation python main.py run

run-count:
	@echo "▶ 5 video üretiliyor..."
	docker exec -it yt-automation python main.py run --count 5

schedule:
	@echo "⏰ Zamanlayıcı başlatılıyor..."
	docker exec -it yt-automation python main.py schedule

test:
	@echo "🧪 Bağımlılık ve config testi..."
	docker exec -it yt-automation python main.py test

analytics:
	@echo "📊 Analitik panosu..."
	docker exec -it yt-automation python main.py analytics

cleanup:
	@echo "🧹 Geçici dosyalar temizleniyor..."
	docker exec -it yt-automation python main.py cleanup --temp

# ── Veritabanı Yedekleme ──────────────────────────────────────────────────────
backup:
	@mkdir -p $(BACKUP_DIR)
	@TIMESTAMP=$$(date +%Y%m%d_%H%M%S); \
	echo "💾 Veritabanları yedekleniyor: $(BACKUP_DIR)/backup_$$TIMESTAMP/"; \
	mkdir -p $(BACKUP_DIR)/backup_$$TIMESTAMP; \
	cp -v automation_registry.db $(BACKUP_DIR)/backup_$$TIMESTAMP/ 2>/dev/null || true; \
	cp -v analytics.db $(BACKUP_DIR)/backup_$$TIMESTAMP/ 2>/dev/null || true; \
	cp -v config/facebook_cookies.json $(BACKUP_DIR)/backup_$$TIMESTAMP/ 2>/dev/null || true; \
	cp -v config/instagram_cookies.json $(BACKUP_DIR)/backup_$$TIMESTAMP/ 2>/dev/null || true; \
	cp -v config/tiktok_cookies.json $(BACKUP_DIR)/backup_$$TIMESTAMP/ 2>/dev/null || true; \
	cp -v client_secret.json $(BACKUP_DIR)/backup_$$TIMESTAMP/ 2>/dev/null || true; \
	cp -v token.json $(BACKUP_DIR)/backup_$$TIMESTAMP/ 2>/dev/null || true; \
	echo "✓ Yedek tamamlandı: $(BACKUP_DIR)/backup_$$TIMESTAMP"

restore:
	@LATEST=$$(ls -td $(BACKUP_DIR)/backup_* 2>/dev/null | head -1); \
	if [[ -z "$$LATEST" ]]; then echo "✗ Yedek bulunamadı"; exit 1; fi; \
	echo "♻ Geri yükleniyor: $$LATEST"; \
	cp -v $$LATEST/*.db . 2>/dev/null || true; \
	cp -v $$LATEST/*.json . 2>/dev/null || true; \
	cp -v $$LATEST/*.json config/ 2>/dev/null || true; \
	echo "✓ Geri yükleme tamamlandı"

# ── Registry Push ────────────────────────────────────────────────────────────
push:
	@if [[ -z "$(REGISTRY)" ]]; then \
		echo "✗ REGISTRY değişkeni tanımlı değil. Kullanım: make push REGISTRY=ghcr.io/kullanici"; \
		exit 1; \
	fi
	docker tag $(IMAGE_NAME):$(IMAGE_TAG) $(REGISTRY)/$(IMAGE_NAME):$(IMAGE_TAG)
	docker tag $(IMAGE_NAME):$(IMAGE_TAG) $(REGISTRY)/$(IMAGE_NAME):latest
	docker push $(REGISTRY)/$(IMAGE_NAME):$(IMAGE_TAG)
	docker push $(REGISTRY)/$(IMAGE_NAME):latest
	@echo "✓ Image gönderildi: $(REGISTRY)/$(IMAGE_NAME):$(IMAGE_TAG)"

# ── Temizlik ─────────────────────────────────────────────────────────────────
clean:
	@echo "🧹 Docker cache ve geçici dosyalar temizleniyor..."
	docker system prune -f
	find . -type d -name __pycache__ -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	rm -rf .pytest_cache/ htmlcov/ .coverage 2>/dev/null || true
	@echo "✓ Temizlik tamamlandı"

# ── Sunucu Kopyalama Yardımcısı ───────────────────────────────────────────────
# Kullanım: make deploy-copy SERVER=user@192.168.1.100 REMOTE_DIR=/opt/yt-automation
deploy-copy:
	@if [[ -z "$(SERVER)" ]]; then echo "✗ SERVER tanımlı değil. Kullanım: make deploy-copy SERVER=user@ip"; exit 1; fi
	@REMOTE_DIR_VAL=$${REMOTE_DIR:-/opt/yt-automation}; \
	echo "📦 Dosyalar kopyalanıyor: $(SERVER):$$REMOTE_DIR_VAL"; \
	rsync -avz --progress \
		--exclude='.env' \
		--exclude='*.db' \
		--exclude='client_secret.json' \
		--exclude='token.json' \
		--exclude='outputs/' \
		--exclude='data/' \
		--exclude='logs/' \
		--exclude='.venv/' \
		--exclude='__pycache__/' \
		--exclude='config/tiktok_profile/' \
		--exclude='assets/music/' \
		--exclude='costs/' \
		--exclude='metrics/' \
		--exclude='dashboards/' \
		--exclude='artifacts/' \
		./ $(SERVER):$$REMOTE_DIR_VAL/; \
	echo "  ✓ Kopyalama tamamlandı"
	@echo ""
	@echo "Sonraki adım — sunucuda çalıştırın:"
	@echo "  ssh $(SERVER) 'cd $${REMOTE_DIR:-/opt/yt-automation} && make build && make prod-up'"

# Runtime preflight and state migration helpers
preflight:
	$(HOST_PYTHON) scripts/preflight_check.py --fix

state-export:
	$(HOST_PYTHON) scripts/export_runtime_state.py

# Usage: make state-import ARCHIVE=backups/runtime_state_YYYYMMDD_HHMMSS.tar.gz
state-import:
	@if [[ -z "$(ARCHIVE)" ]]; then echo "ARCHIVE not set"; exit 1; fi
	$(HOST_PYTHON) scripts/import_runtime_state.py "$(ARCHIVE)" --overwrite
