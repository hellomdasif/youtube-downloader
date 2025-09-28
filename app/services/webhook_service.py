"""Webhook notification service."""

import json
import urllib.request
import urllib.error
from typing import Tuple, Dict, Any

from app.utils.logger import get_logger

logger = get_logger('webhook')


class WebhookService:
    """Service for webhook notifications."""

    def __init__(self):
        self.timeout = 15
        self.user_agent = "YouTube-Downloader-Bot/1.0"

    def send_notification(
        self,
        webhook_url: str,
        payload: Dict[str, Any],
        timeout: int = None
    ) -> Tuple[bool, str]:
        """
        Send webhook notification.

        Args:
            webhook_url: The webhook URL to POST to
            payload: Data to send as JSON
            timeout: Request timeout in seconds

        Returns:
            Tuple of (success, message)
        """
        if not webhook_url:
            return False, "No webhook URL provided"

        if not webhook_url.strip():
            return False, "Empty webhook URL"

        try:
            timeout = timeout or self.timeout

            logger.info(f"Sending webhook notification to {webhook_url}")

            # Prepare request
            data = json.dumps(payload).encode('utf-8')
            headers = {
                'Content-Type': 'application/json',
                'User-Agent': self.user_agent,
                'Content-Length': str(len(data))
            }

            request = urllib.request.Request(
                webhook_url,
                data=data,
                headers=headers,
                method='POST'
            )

            # Send request
            with urllib.request.urlopen(request, timeout=timeout) as response:
                status_code = response.getcode()
                response_body = response.read().decode('utf-8', errors='ignore')

            # Log response
            logger.info(f"Webhook response: {status_code} - {response_body[:200]}")

            if 200 <= status_code < 300:
                return True, f"Webhook sent successfully (HTTP {status_code})"
            else:
                return False, f"Webhook failed with HTTP {status_code}: {response_body[:100]}"

        except urllib.error.HTTPError as e:
            error_msg = f"HTTP error {e.code}: {e.reason}"
            try:
                error_body = e.read().decode('utf-8', errors='ignore')[:100]
                error_msg += f" - {error_body}"
            except Exception:
                pass

            logger.error(f"Webhook HTTP error: {error_msg}")
            return False, error_msg

        except urllib.error.URLError as e:
            error_msg = f"URL error: {e.reason}"
            logger.error(f"Webhook URL error: {error_msg}")
            return False, error_msg

        except json.JSONEncodeError as e:
            error_msg = f"JSON encoding error: {str(e)}"
            logger.error(f"Webhook JSON error: {error_msg}")
            return False, error_msg

        except Exception as e:
            error_msg = f"Unexpected error: {str(e)}"
            logger.exception("Webhook unexpected error")
            return False, error_msg

    def send_video_notification(
        self,
        webhook_url: str,
        video_title: str,
        video_id: str,
        filename: str,
        channel_name: str = None,
        status: str = "downloaded"
    ) -> Tuple[bool, str]:
        """
        Send video download notification.

        Args:
            webhook_url: Webhook URL
            video_title: Title of the video
            video_id: YouTube video ID
            filename: Local filename
            channel_name: Name of the channel (optional)
            status: Video status (downloaded, uploaded, failed)

        Returns:
            Tuple of (success, message)
        """
        payload = {
            "event": "video_processed",
            "status": status,
            "video": {
                "id": video_id,
                "title": video_title,
                "filename": filename,
                "url": f"https://www.youtube.com/watch?v={video_id}"
            },
            "timestamp": self._get_timestamp()
        }

        if channel_name:
            payload["channel"] = {"name": channel_name}

        return self.send_notification(webhook_url, payload)

    def send_batch_notification(
        self,
        webhook_url: str,
        channel_name: str,
        batch_id: str,
        videos_processed: int,
        videos_successful: int,
        videos_failed: int
    ) -> Tuple[bool, str]:
        """
        Send batch completion notification.

        Args:
            webhook_url: Webhook URL
            channel_name: Name of the channel
            batch_id: Batch identifier
            videos_processed: Total videos processed
            videos_successful: Successfully processed videos
            videos_failed: Failed videos

        Returns:
            Tuple of (success, message)
        """
        payload = {
            "event": "batch_completed",
            "channel": {"name": channel_name},
            "batch": {
                "id": batch_id,
                "processed": videos_processed,
                "successful": videos_successful,
                "failed": videos_failed
            },
            "timestamp": self._get_timestamp()
        }

        return self.send_notification(webhook_url, payload)

    def test_webhook(self, webhook_url: str) -> Tuple[bool, str]:
        """
        Test webhook with a simple ping message.

        Args:
            webhook_url: Webhook URL to test

        Returns:
            Tuple of (success, message)
        """
        payload = {
            "event": "test",
            "message": "This is a test webhook from YouTube Downloader",
            "timestamp": self._get_timestamp()
        }

        return self.send_notification(webhook_url, payload)

    def _get_timestamp(self) -> str:
        """Get current timestamp in ISO format."""
        from datetime import datetime
        return datetime.utcnow().isoformat() + "Z"