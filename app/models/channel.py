"""Channel model."""

from sqlalchemy import Column, String, Integer, DateTime, ForeignKey, Text, Boolean
from sqlalchemy.orm import relationship
from urllib.parse import urlparse

from .base import BaseModel


class Channel(BaseModel):
    """YouTube channel or playlist."""

    __tablename__ = "channels"

    name = Column(String(200), nullable=False)
    username = Column(String(200), nullable=True)
    source_url = Column(String(1000), nullable=False)
    output_path = Column(String(1000), nullable=False)

    # Fetch metadata
    last_fetch_count = Column(Integer, default=0)
    last_fetch_at = Column(DateTime, nullable=True)
    fetch_status = Column(String(50), default="idle")
    last_fetch_limit = Column(Integer, nullable=True)
    fetch_form_token = Column(String(128), nullable=True)
    active_batch = Column(String(128), nullable=True)

    # Download control
    downloads_enabled = Column(Boolean, default=True)

    # SFTP configuration
    ftp_account_id = Column(Integer, ForeignKey("sftp_accounts.id"), nullable=True)
    sftp_remote_path = Column(String(1000), nullable=True)

    # Webhook configuration
    webhook_url = Column(String(2000), nullable=True)

    # Relationships
    ftp_account = relationship("SFTPAccount", backref="channels")
    videos = relationship("Video", back_populates="channel", cascade="all, delete-orphan")

    def validate_source_url(self):
        """Validate that source URL is a valid YouTube URL."""
        try:
            parsed = urlparse(self.source_url)
            valid_domains = ['youtube.com', 'www.youtube.com', 'youtu.be', 'music.youtube.com']
            return parsed.netloc.lower() in valid_domains
        except Exception:
            return False

    @property
    def pending_videos_count(self):
        """Count of pending videos."""
        return len([v for v in self.videos if v.status == 'pending'])

    @property
    def downloaded_videos_count(self):
        """Count of downloaded/uploaded videos."""
        return len([v for v in self.videos if v.status in ('downloaded', 'uploaded')])

    @property
    def failed_videos_count(self):
        """Count of failed videos."""
        return len([v for v in self.videos if v.status == 'failed'])

    @property
    def is_fetching(self):
        """Check if channel is currently fetching."""
        return self.fetch_status == 'running'

    def to_dict(self, include_videos=False):
        """Convert to dictionary."""
        data = super().to_dict()
        data['pending_count'] = self.pending_videos_count
        data['downloaded_count'] = self.downloaded_videos_count
        data['failed_count'] = self.failed_videos_count
        data['is_fetching'] = self.is_fetching

        if include_videos:
            data['videos'] = [video.to_dict() for video in self.videos]

        return data

    def __repr__(self):
        return f"<Channel(name='{self.name}', url='{self.source_url}')>"