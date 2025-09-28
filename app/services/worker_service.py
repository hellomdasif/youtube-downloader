"""Background worker service for video processing."""

import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import sessionmaker

from app.models import db, Video, Channel
from app.services.youtube_service import YouTubeService
from app.services.sftp_service import SFTPService
from app.services.webhook_service import WebhookService
from app.utils.logger import get_logger

logger = get_logger('downloader')


class WorkerService:
    """Background worker for processing video downloads."""

    def __init__(self):
        self.youtube_service = YouTubeService()
        self.sftp_service = SFTPService()
        self.webhook_service = WebhookService()

        self._worker_thread: Optional[threading.Thread] = None
        self._stop_event: Optional[threading.Event] = None
        self._worker_lock = threading.Lock()

    def is_running(self) -> bool:
        """Check if worker is currently running."""
        with self._worker_lock:
            return (
                self._worker_thread is not None and
                self._worker_thread.is_alive()
            )

    def start_worker(self, force: bool = False) -> bool:
        """
        Start the background worker.

        Args:
            force: Start worker even if no pending work

        Returns:
            True if worker was started, False if already running or no work
        """
        with self._worker_lock:
            if self.is_running():
                logger.debug("Worker already running")
                return False

            if not force and not self._has_pending_work():
                logger.debug("No pending work, not starting worker")
                return False

            self._stop_event = threading.Event()
            self._worker_thread = threading.Thread(
                target=self._worker_loop,
                args=(self._stop_event,),
                daemon=True,
                name="VideoDownloadWorker"
            )
            self._worker_thread.start()

            logger.info("Background worker started")
            return True

    def stop_worker(self, timeout: float = 10.0) -> bool:
        """
        Stop the background worker.

        Args:
            timeout: Maximum time to wait for worker to stop

        Returns:
            True if worker stopped successfully
        """
        with self._worker_lock:
            if not self.is_running():
                logger.debug("Worker not running")
                return True

            if self._stop_event:
                self._stop_event.set()

            # Wait for worker to stop
            if self._worker_thread:
                self._worker_thread.join(timeout=timeout)

                if self._worker_thread.is_alive():
                    logger.warning("Worker did not stop within timeout")
                    return False

            self._worker_thread = None
            self._stop_event = None

            logger.info("Background worker stopped")
            return True

    def ensure_worker_running(self) -> bool:
        """Ensure worker is running if there's pending work."""
        if self.is_running():
            return True

        if self._has_pending_work():
            return self.start_worker()

        return False

    def _has_pending_work(self) -> bool:
        """Check if there are videos pending processing."""
        try:
            # Create a new session for this check
            Session = sessionmaker(bind=db.engine)
            session = Session()

            try:
                count = (
                    session.query(func.count(Video.id))
                    .join(Channel)
                    .filter(
                        Video.status == Video.STATUS_PENDING,
                        Video.batch_id == Channel.active_batch,
                        Channel.active_batch.isnot(None),
                        Channel.downloads_enabled == True
                    )
                    .scalar()
                )

                return count > 0

            finally:
                session.close()

        except Exception as e:
            logger.exception("Error checking for pending work")
            return False

    def _worker_loop(self, stop_event: threading.Event):
        """Main worker loop."""
        logger.info("Worker loop started")

        try:
            while not stop_event.is_set():
                try:
                    self._process_next_video()
                except Exception as e:
                    logger.exception("Error in worker loop iteration")

                # Check if we should continue
                if stop_event.wait(timeout=1.0):
                    break

                # Auto-stop if no more work
                if not self._has_pending_work():
                    logger.info("No more pending work, stopping worker")
                    break

        except Exception as e:
            logger.exception("Fatal error in worker loop")
        finally:
            logger.info("Worker loop exiting")
            with self._worker_lock:
                self._worker_thread = None
                self._stop_event = None

    def _process_next_video(self):
        """Process the next pending video."""
        # Create a new session for this operation
        Session = sessionmaker(bind=db.engine)
        session = Session()

        try:
            # Clean up completed batches
            self._cleanup_completed_batches(session)

            # Get next video to process
            video = (
                session.query(Video)
                .join(Channel)
                .filter(
                    Video.status == Video.STATUS_PENDING,
                    Video.batch_id == Channel.active_batch,
                    Channel.active_batch.isnot(None),
                    Channel.downloads_enabled == True
                )
                .order_by(Video.created_at)
                .first()
            )

            if not video:
                return

            channel = video.channel
            if not channel:
                video.mark_as_failed("Channel not found")
                session.commit()
                return

            logger.info(f"Processing video {video.video_id} from channel {channel.name}")

            # Mark as in progress
            video.mark_as_in_progress("downloading")
            session.commit()

            # Ensure output directory
            output_path = Path(channel.output_path)
            output_path.mkdir(parents=True, exist_ok=True)

            # Check if file already exists
            expected_file = output_path / f"{video.video_id}.mp4"
            if expected_file.exists():
                logger.info(f"File already exists for {video.video_id}")
                status = Video.STATUS_UPLOADED if channel.ftp_account_id else Video.STATUS_DOWNLOADED
                video.mark_as_completed(status, "File already exists")
                session.commit()
                return

            # Download video
            success, message, local_file = self.youtube_service.download_video(
                video, str(output_path)
            )

            if not success:
                video.mark_as_failed(message)
                session.commit()
                return

            # Video downloaded successfully
            video.mark_as_completed(Video.STATUS_DOWNLOADED, "Downloaded successfully")
            session.commit()

            # Send webhook notification
            if channel.webhook_url:
                try:
                    self.webhook_service.send_video_notification(
                        channel.webhook_url,
                        video.title,
                        video.video_id,
                        Path(local_file).name,
                        channel.name,
                        "downloaded"
                    )
                except Exception as e:
                    logger.exception(f"Webhook notification failed for {video.video_id}")

            # Upload to SFTP if configured
            if channel.ftp_account_id and local_file:
                try:
                    upload_success, upload_message = self.sftp_service.upload_file(
                        channel.ftp_account,
                        local_file,
                        channel.sftp_remote_path,
                        Path(local_file).name
                    )

                    if upload_success:
                        # Remove local file after successful upload
                        try:
                            Path(local_file).unlink()
                            logger.info(f"Removed local file after upload: {local_file}")
                        except Exception as e:
                            logger.warning(f"Failed to remove local file {local_file}: {e}")

                        video.status = Video.STATUS_UPLOADED
                        video.message = upload_message
                        session.commit()

                        # Send upload notification
                        if channel.webhook_url:
                            try:
                                self.webhook_service.send_video_notification(
                                    channel.webhook_url,
                                    video.title,
                                    video.video_id,
                                    Path(local_file).name,
                                    channel.name,
                                    "uploaded"
                                )
                            except Exception as e:
                                logger.exception(f"Upload webhook notification failed for {video.video_id}")

                    else:
                        logger.warning(f"SFTP upload failed for {video.video_id}: {upload_message}")
                        video.message = f"Downloaded locally. Upload failed: {upload_message}"
                        session.commit()

                except Exception as e:
                    logger.exception(f"SFTP upload error for {video.video_id}")
                    video.message = f"Downloaded locally. Upload error: {str(e)}"
                    session.commit()

        except Exception as e:
            logger.exception("Error processing video")
        finally:
            session.close()

    def _cleanup_completed_batches(self, session):
        """Clean up batches that have no pending videos."""
        try:
            active_channels = (
                session.query(Channel)
                .filter(Channel.active_batch.isnot(None))
                .all()
            )

            for channel in active_channels:
                pending_count = (
                    session.query(func.count(Video.id))
                    .filter(
                        Video.channel_id == channel.id,
                        Video.batch_id == channel.active_batch,
                        Video.status == Video.STATUS_PENDING
                    )
                    .scalar()
                )

                if pending_count == 0:
                    logger.info(f"Clearing completed batch {channel.active_batch} for channel {channel.name}")
                    channel.active_batch = None
                    session.commit()

        except Exception as e:
            logger.exception("Error cleaning up completed batches")