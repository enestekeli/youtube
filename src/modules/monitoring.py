"""
Monitoring and alerting system.
"""

from typing import Dict, Optional
from datetime import datetime
import asyncio
import json
import os

import httpx
from loguru import logger

from config.settings import settings


class AlertManager:
    """Send notifications for pipeline events."""

    def __init__(self):
        self.failure_log_path = settings.log_dir / "failures.log"
        if not self.failure_log_path.parent.exists():
            self.failure_log_path.parent.mkdir(parents=True, exist_ok=True)
        self._telegram_last_update_id = 0
        self._telegram_ready = False

    def alert_success(self, video_path: str, metadata: Dict):
        """Log success."""
        logger.success(f"Pipeline Success: Video created at {video_path}")

    def alert_failure(self, error: Exception, context: Optional[Dict] = None):
        """Log failure to failures.log."""
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        error_type = type(error).__name__

        log_entry = f"[{timestamp}] FAILURE ({error_type}): {str(error)}\n"
        if context:
            log_entry += f"Context: {context}\n"
        log_entry += "-" * 50 + "\n"

        try:
            with open(self.failure_log_path, "a", encoding="utf-8") as f:
                f.write(log_entry)
            logger.error(f"Failure details logged to {self.failure_log_path}")
        except Exception as e:
            logger.error(f"Failed to write to failure log: {e}")

        # Best-effort ops notification (non-blocking in async context).
        try:
            context_txt = f" | Context: {context}" if context else ""
            self.send_ops_alert(
                f"Pipeline failure: {error_type}: {str(error)}{context_txt}",
                severity="ERROR",
            )
        except Exception:
            pass

    def send_ops_alert(self, message: str, severity: str = "INFO") -> None:
        """
        Best-effort operational alert.
        - Always logs locally.
        - Sends Telegram text when configured.
        """
        sev = str(severity or "INFO").upper()
        text = f"[{sev}] {message}"
        logger.warning(text)
        if not self._telegram_enabled():
            return
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._send_telegram_text(text))
        except RuntimeError:
            try:
                asyncio.run(self._send_telegram_text(text))
            except Exception as e:
                logger.warning(f"Ops alert send failed: {e}")

    def _telegram_enabled(self) -> bool:
        return bool(settings.telegram_bot_token and settings.telegram_chat_id)

    @staticmethod
    async def _post(url: str, *, json_body=None, data=None, files=None, timeout: float = 10.0) -> httpx.Response:
        async with httpx.AsyncClient(timeout=timeout) as client:
            return await client.post(url, json=json_body, data=data, files=files)

    @staticmethod
    async def _get(url: str, *, params=None, timeout: float = 10.0) -> httpx.Response:
        async with httpx.AsyncClient(timeout=timeout) as client:
            return await client.get(url, params=params)

    async def _send_telegram_text(self, text: str) -> bool:
        if not self._telegram_enabled():
            return False

        url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
        payload = {"chat_id": settings.telegram_chat_id, "text": text}
        try:
            r = await self._post(url, json_body=payload, timeout=10.0)
            if r.status_code == 200:
                logger.debug("Telegram message sent successfully")
                return True
            logger.error(f"Failed to send Telegram message: {r.status_code} - {r.text}")
            return False
        except Exception as e:
            logger.error(f"Telegram connection error: {e}")
            return False

    async def _send_telegram_callback_answer(self, callback_query_id: str, text: str) -> None:
        if not self._telegram_enabled():
            return

        url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/answerCallbackQuery"
        payload = {"callback_query_id": callback_query_id, "text": text}
        try:
            await self._post(url, json_body=payload, timeout=5.0)
        except Exception as e:
            logger.warning(f"Failed to answer callback: {e}")

    async def _prepare_telegram_long_poll(self) -> bool:
        if not self._telegram_enabled():
            return False

        url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/deleteWebhook"
        try:
            await self._post(url, timeout=10.0)
            self._telegram_ready = True
            return True
        except Exception as e:
            logger.warning(f"Failed to clear webhook: {e}")
            return False

    async def _send_telegram_approval_buttons(self, text: str, run_id: str) -> bool:
        if not self._telegram_enabled():
            return False

        url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
        reply_markup = {
            "inline_keyboard": [[
                {"text": "Onayla", "callback_data": f"approve:{run_id}"},
                {"text": "Reddet", "callback_data": f"reject:{run_id}"},
            ]]
        }
        payload = {
            "chat_id": settings.telegram_chat_id,
            "text": text,
            "reply_markup": reply_markup,
        }

        try:
            r = await self._post(url, json_body=payload, timeout=10.0)
            return r.status_code == 200
        except Exception as e:
            logger.error(f"Failed to send approval buttons: {e}")
            return False

    def _compress_video_for_telegram(self, input_path: str) -> Optional[str]:
        import subprocess
        from pathlib import Path

        input_p = Path(input_path)
        output_path = input_p.parent / f"compressed_{input_p.name}"
        target_size_bytes = 48 * 1024 * 1024

        try:
            probe_cmd = [
                "ffprobe", "-v", "error", "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1", input_path,
            ]
            duration = float(subprocess.check_output(probe_cmd).decode().strip())

            total_bitrate = (target_size_bytes * 8) / duration
            audio_bitrate = 128000
            video_bitrate = int(total_bitrate - audio_bitrate)
            if video_bitrate < 500000:
                video_bitrate = 500000

            logger.info(
                f"Compressing video for Telegram: {input_path} "
                f"(Target: 48MB, Bitrate: {video_bitrate / 1000:.0f}k)"
            )

            compress_cmd = [
                "ffmpeg", "-y", "-i", input_path,
                "-c:v", "libx264", "-b:v", str(video_bitrate),
                "-preset", "fast", "-c:a", "aac", "-b:a", "128k",
                str(output_path),
            ]
            subprocess.run(compress_cmd, check=True, capture_output=True)

            if output_path.exists():
                new_size = os.path.getsize(output_path) / (1024 * 1024)
                logger.success(f"Compression complete: {new_size:.1f}MB")
                return str(output_path)
        except Exception as e:
            logger.error(f"Compression failed: {e}")

        return None

    async def _send_telegram_video(self, video_path: str, caption: str, run_id: str = "") -> bool:
        if not self._telegram_enabled():
            return False

        url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendVideo"
        file_size_mb = os.path.getsize(video_path) / (1024 * 1024)
        temp_compressed_path = None

        if file_size_mb > 49.0:
            logger.warning(f"Video too large for Telegram ({file_size_mb:.1f}MB > 50MB). Attempting compression...")
            compressed = await asyncio.to_thread(self._compress_video_for_telegram, video_path)
            if compressed:
                video_path = compressed
                temp_compressed_path = compressed
            else:
                logger.error("Compression failed, original file still too large. Skipping Telegram upload.")
                return False

        data = {"chat_id": settings.telegram_chat_id, "caption": caption}
        if run_id:
            reply_markup = {
                "inline_keyboard": [[
                    {"text": "Onayla", "callback_data": f"approve:{run_id}"},
                    {"text": "Reddet", "callback_data": f"reject:{run_id}"},
                ]]
            }
            data["reply_markup"] = json.dumps(reply_markup)

        try:
            with open(video_path, "rb") as f:
                files = {"video": f}
                r = await self._post(
                    url,
                    data=data,
                    files=files,
                    timeout=float(settings.telegram_upload_timeout_sec),
                )

            if temp_compressed_path and os.path.exists(temp_compressed_path):
                try:
                    os.remove(temp_compressed_path)
                except Exception:
                    pass

            if r.status_code == 200:
                logger.success(f"Video sent to Telegram: {os.path.basename(video_path)}")
                return True

            logger.error(f"Failed to send video: {r.status_code} - {r.text}")
            return False
        except Exception as e:
            logger.error(f"Telegram video upload error: {e}")
            return False

    async def _poll_telegram_approval(self, run_id: str, timeout_sec: int) -> Optional[bool]:
        if not self._telegram_enabled():
            return None

        await self._prepare_telegram_long_poll()
        logger.info(f"Telegram onayı bekleniyor (zaman aşımı={timeout_sec}s)...")
        loop = asyncio.get_running_loop()
        start_time = loop.time()

        while (loop.time() - start_time) < timeout_sec:
            try:
                remaining = timeout_sec - (loop.time() - start_time)
                if remaining < 1:
                    break
                poll_timeout = min(10, remaining)

                url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/getUpdates"
                params = {"timeout": int(poll_timeout), "allowed_updates": ["callback_query"]}
                if self._telegram_last_update_id:
                    params["offset"] = self._telegram_last_update_id + 1

                r = await self._get(url, params=params, timeout=float(poll_timeout + 5))
                if r.status_code == 200:
                    result = r.json().get("result", [])
                    for item in result:
                        update_id = item.get("update_id")
                        self._telegram_last_update_id = max(self._telegram_last_update_id, update_id)

                        cb = item.get("callback_query")
                        if not cb:
                            continue
                        cb_id = cb.get("id")
                        cb_data = cb.get("data", "")
                        if ":" not in cb_data:
                            continue
                        action, target_run_id = cb_data.split(":", 1)
                        if target_run_id != run_id:
                            continue

                        logger.info(f"Telegram kararı alındı: {action}")
                        await self._send_telegram_callback_answer(cb_id, f"Karar kaydedildi: {action}")
                        if action == "approve":
                            return True
                        if action == "reject":
                            return False

                await asyncio.sleep(1)
            except Exception as e:
                logger.warning(f"Telegram polling error: {e}")
                await asyncio.sleep(2)

        logger.warning("Telegram onayı zaman aşımına uğradı.")
        return None

    async def request_ocr_approval(
        self,
        run_id: str,
        video_path: str,
        detected_text: str = "",
    ) -> Optional[bool]:
        """OCR doğrulaması başarısız olduğunda Telegram'da onay iste ve kararı bekle."""
        if not self._telegram_enabled():
            return None

        message = (
            "OCR Doğrulaması Başarısız\n"
            f"Çalıştırma ID: {run_id}\n"
            f"Tespit Edilen Metin: {detected_text}\n\n"
            "Lütfen inceleyip onaylayın veya reddedin."
        )

        sent = False
        try:
            sent = await self._send_telegram_video(video_path, message, run_id=run_id)
        except Exception:
            sent = False

        if not sent:
            logger.warning("Video gönderilemedi, bunun yerine metin bildirimi gönderiliyor.")
            message += "\n\nVideo gönderimi başarısız oldu. Lütfen outputs klasörünü manuel kontrol edin."
            await self._send_telegram_approval_buttons(message, run_id)

        return await self._poll_telegram_approval(run_id, timeout_sec=300)
