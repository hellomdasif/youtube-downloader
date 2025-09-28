"""YouTube download and metadata service."""

import os
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Tuple, Optional

from yt_dlp import YoutubeDL
from sqlalchemy.orm import Session

from app.models import Video, Channel, db
from app.utils.logger import get_logger
from app.utils.validators import sanitize_filename
from app.utils.security import generate_batch_id

logger = get_logger('youtube_service')


class YouTubeService:
    """Service for YouTube operations."""

    def __init__(self):
        self.ydl_opts_fetch = {
            "skip_download": True,
            "quiet": True,
            "ignoreerrors": True,
            "extract_flat": "in_playlist",
            "playlistreverse": False,  # Get newest first
        }

        self.ydl_opts_download = {
            "continuedl": True,
            "noplaylist": True,
            "quiet": True,
            "ignoreerrors": True,
            "format": "bestvideo+bestaudio/best",
            "merge_output_format": "mp4",
        }

    def fetch_channel_videos(
        self,
        channel: Channel,
        limit: int = 50
    ) -> Tuple[int, str]:
        """
        Fetch videos from YouTube channel/playlist.

        Returns:
            Tuple of (videos_added, batch_id)
        """
        try:
            logger.info(f"Fetching videos for channel {channel.name} (limit: {limit})")

            # Update channel status
            channel.fetch_status = "running"
            channel.last_fetch_at = datetime.utcnow()
            channel.last_fetch_limit = limit
            db.session.commit()

            # Cancel leftover pending items
            self._cancel_pending_videos(channel)

            # Generate new batch ID
            batch_id = generate_batch_id()

            # Set dynamic playlist limit - extract only what we need (limit * 2 for safety)
            opts = dict(self.ydl_opts_fetch)
            opts["playlistend"] = limit * 2  # Get a bit more than needed in case some are duplicates

            # Extract video information
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(channel.source_url, download=False)

            if not info:
                logger.error(f"No info returned for channel {channel.name}")
                channel.fetch_status = "failed"
                db.session.commit()
                return 0, ""

            entries = info.get("entries", []) or []
            entries = [e for e in entries if e]

            # Sort entries by upload_date (newest first) to get LATEST videos
            def get_upload_date(entry):
                try:
                    date_str = entry.get("upload_date") or entry.get("release_date")
                    if date_str:
                        return datetime.strptime(date_str, "%Y%m%d")
                    return datetime.min
                except:
                    return datetime.min

            entries.sort(key=get_upload_date, reverse=True)
            logger.info(f"Found {len(entries)} total videos, processing latest {limit}")

            # Process LATEST entries up to limit
            added = 0
            processed = 0
            for entry in entries:
                if added >= limit:
                    logger.info(f"Reached target of {limit} videos, stopping")
                    break

                processed += 1
                result = self._process_video_entry(entry, channel, batch_id)
                if result:
                    added += 1
                    logger.info(f"Added video {added}/{limit}: {entry.get('title', 'Unknown')[:50]}")
                else:
                    logger.debug(f"Skipped video {processed} (already exists): {entry.get('title', 'Unknown')[:50]}")

                # Stop early if we've processed enough entries without finding new videos
                if processed >= len(entries) or (processed >= limit * 2 and added == 0):
                    logger.info(f"Processed {processed} entries, stopping")
                    break

            # Update channel
            channel.last_fetch_count = self._get_total_videos_count(channel)
            channel.last_fetch_at = datetime.utcnow()
            channel.fetch_status = "done" if added > 0 else "idle"
            channel.active_batch = batch_id if added > 0 else None
            db.session.commit()

            logger.info(f"Added {added} new videos for channel {channel.name}")
            return added, batch_id

        except Exception as e:
            logger.exception(f"Error fetching videos for channel {channel.name}")
            channel.fetch_status = "failed"
            db.session.commit()
            return 0, ""

    def download_video(
        self,
        video: Video,
        output_path: str
    ) -> Tuple[bool, str, Optional[str]]:
        """
        Download a single video.

        Returns:
            Tuple of (success, message, local_file_path)
        """
        try:
            logger.info(f"Downloading video {video.video_id}")

            # Ensure output directory exists
            Path(output_path).mkdir(parents=True, exist_ok=True)

            # Check if file already exists
            expected_file = Path(output_path) / f"{video.video_id}.mp4"
            if expected_file.exists():
                logger.info(f"Video {video.video_id} already exists")
                return True, "File already exists", str(expected_file)

            # Set up download options
            outtmpl = str(Path(output_path) / "%(id)s.%(ext)s")
            opts = dict(self.ydl_opts_download)
            opts["outtmpl"] = outtmpl

            # Download video
            with YoutubeDL(opts) as ydl:
                info = ydl.extract_info(video.webpage_url, download=True)

            # Find downloaded file and rename to standard format
            local_file = self._find_and_rename_file(output_path, video.video_id)

            if local_file:
                logger.info(f"Successfully downloaded {video.video_id}")
                return True, "Downloaded successfully", local_file
            else:
                logger.error(f"Downloaded file not found for {video.video_id}")
                return False, "Downloaded file not found", None

        except Exception as e:
            logger.exception(f"Error downloading video {video.video_id}")
            return False, f"Download error: {str(e)}", None

    def get_video_info(self, url: str) -> Optional[Dict]:
        """Get video information without downloading."""
        try:
            with YoutubeDL(self.ydl_opts_fetch) as ydl:
                return ydl.extract_info(url, download=False)
        except Exception as e:
            logger.exception(f"Error getting video info for {url}")
            return None

    def _cancel_pending_videos(self, channel: Channel) -> int:
        """Cancel all pending videos for a channel."""
        try:
            cancelled = (
                db.session.query(Video)
                .filter(
                    Video.channel_id == channel.id,
                    Video.status == Video.STATUS_PENDING
                )
                .update({
                    Video.status: Video.STATUS_CANCELLED,
                    Video.message: "superseded-by-new-fetch",
                    Video.finished_at: datetime.utcnow(),
                    Video.batch_id: None
                })
            )

            if cancelled > 0:
                logger.info(f"Cancelled {cancelled} pending videos for channel {channel.name}")
                db.session.commit()

            return cancelled
        except Exception as e:
            logger.exception("Error cancelling pending videos")
            db.session.rollback()
            return 0

    def _process_video_entry(
        self,
        entry: Dict,
        channel: Channel,
        batch_id: str
    ) -> bool:
        """Process a single video entry from YouTube."""
        video_id = entry.get("id") or entry.get("video_id") or entry.get("url")
        if not video_id:
            return False

        # Check if already exists with completed status
        existing = (
            db.session.query(Video)
            .filter(
                Video.channel_id == channel.id,
                Video.video_id == video_id,
                Video.status.in_([Video.STATUS_DOWNLOADED, Video.STATUS_UPLOADED])
            )
            .first()
        )

        if existing:
            logger.debug(f"Video {video_id} already completed, skipping")
            return False

        # Determine webpage URL
        webpage_url = self._get_webpage_url(entry, video_id)

        # Create video record
        title_raw = entry.get("title") or video_id
        title = self._truncate_title(title_raw)

        video = Video(
            channel_id=channel.id,
            video_id=video_id,
            title=title,
            webpage_url=webpage_url,
            published_at=entry.get("upload_date") or entry.get("release_date"),
            status=Video.STATUS_PENDING,
            batch_id=batch_id
        )

        db.session.add(video)
        return True

    def _get_webpage_url(self, entry: Dict, video_id: str) -> str:
        """Get webpage URL for video."""
        if entry.get("webpage_url"):
            return entry.get("webpage_url")
        elif isinstance(entry.get("url"), str) and entry.get("url").startswith("http"):
            return entry.get("url")
        else:
            return f"https://www.youtube.com/watch?v={video_id}"

    def _truncate_title(self, title: str, max_length: int = 200) -> str:
        """Truncate and sanitize video title."""
        if not title:
            return ""

        # Sanitize and truncate
        title = sanitize_filename(title)
        return title[:max_length].strip() if len(title) > max_length else title

    def _find_and_rename_file(self, output_path: str, video_id: str) -> Optional[str]:
        """Find downloaded file and rename to standard format."""
        try:
            output_dir = Path(output_path)
            target_name = f"{video_id}.mp4"
            target_path = output_dir / target_name

            # Check if already correctly named
            if target_path.exists():
                return str(target_path)

            # Find candidates
            candidates = list(output_dir.glob(f"{video_id}.*"))
            if not candidates:
                # Try case-insensitive search
                candidates = [
                    f for f in output_dir.iterdir()
                    if f.name.lower().startswith(video_id.lower() + ".")
                ]

            if candidates:
                source_file = candidates[0]
                if target_path.exists():
                    target_path.unlink()
                source_file.rename(target_path)
                return str(target_path)

            # If no candidates found, try to find latest MP4
            mp4_files = list(output_dir.glob("*.mp4"))
            if mp4_files:
                latest_file = max(mp4_files, key=lambda f: f.stat().st_mtime)
                if target_path.exists():
                    target_path.unlink()
                latest_file.rename(target_path)
                return str(target_path)

            return None

        except Exception as e:
            logger.exception(f"Error finding/renaming file for {video_id}")
            return None

    def _get_total_videos_count(self, channel: Channel) -> int:
        """Get total video count for channel."""
        return db.session.query(Video).filter(Video.channel_id == channel.id).count()