"""Video model."""

from sqlalchemy import Column, String, Integer, DateTime, ForeignKey, Text, Index
from sqlalchemy.orm import relationship
from datetime import datetime

from .base import BaseModel


class Video(BaseModel):
    """Individual video download task."""

    __tablename__ = "videos"

    channel_id = Column(Integer, ForeignKey("channels.id", ondelete="CASCADE"), nullable=False)
    video_id = Column(String(120), nullable=False, index=True)
    title = Column(String(1000))
    webpage_url = Column(String(1000))
    status = Column(String(50), default="pending", nullable=False)
    message = Column(Text, default="")
    published_at = Column(String(50), nullable=True)
    finished_at = Column(DateTime, nullable=True)
    batch_id = Column(String(128), nullable=True, index=True)

    # Relationships
    channel = relationship("Channel", back_populates="videos")

    # Indexes for better query performance
    __table_args__ = (
        Index('ix_video_channel_status', 'channel_id', 'status'),
        Index('ix_video_batch_status', 'batch_id', 'status'),
    )

    # Status constants
    STATUS_PENDING = 'pending'
    STATUS_IN_PROGRESS = 'in_progress'
    STATUS_DOWNLOADED = 'downloaded'
    STATUS_UPLOADED = 'uploaded'
    STATUS_FAILED = 'failed'
    STATUS_CANCELLED = 'cancelled'

    VALID_STATUSES = [
        STATUS_PENDING,
        STATUS_IN_PROGRESS,
        STATUS_DOWNLOADED,
        STATUS_UPLOADED,
        STATUS_FAILED,
        STATUS_CANCELLED
    ]

    @property
    def is_completed(self):
        """Check if video processing is completed."""
        return self.status in [self.STATUS_DOWNLOADED, self.STATUS_UPLOADED]

    @property
    def is_failed(self):
        """Check if video processing failed."""
        return self.status == self.STATUS_FAILED

    @property
    def is_pending(self):
        """Check if video is pending processing."""
        return self.status == self.STATUS_PENDING

    @property
    def is_processing(self):
        """Check if video is currently being processed."""
        return self.status == self.STATUS_IN_PROGRESS

    @property
    def expected_filename(self):
        """Get expected filename for the video."""
        return f"{self.video_id}.mp4"

    def mark_as_completed(self, status=STATUS_DOWNLOADED, message=""):
        """Mark video as completed with given status."""
        if status not in [self.STATUS_DOWNLOADED, self.STATUS_UPLOADED]:
            raise ValueError(f"Invalid completion status: {status}")

        self.status = status
        self.message = message
        self.finished_at = datetime.utcnow()
        return self

    def mark_as_failed(self, message=""):
        """Mark video as failed."""
        self.status = self.STATUS_FAILED
        self.message = message
        self.finished_at = datetime.utcnow()
        return self

    def mark_as_in_progress(self, message=""):
        """Mark video as in progress."""
        self.status = self.STATUS_IN_PROGRESS
        self.message = message
        return self

    def mark_as_cancelled(self, message=""):
        """Mark video as cancelled."""
        self.status = self.STATUS_CANCELLED
        self.message = message
        self.finished_at = datetime.utcnow()
        return self

    def validate_status(self, new_status):
        """Validate status transition."""
        if new_status not in self.VALID_STATUSES:
            return False, f"Invalid status: {new_status}"

        # Define valid transitions
        valid_transitions = {
            self.STATUS_PENDING: [self.STATUS_IN_PROGRESS, self.STATUS_CANCELLED],
            self.STATUS_IN_PROGRESS: [self.STATUS_DOWNLOADED, self.STATUS_UPLOADED, self.STATUS_FAILED],
            self.STATUS_DOWNLOADED: [self.STATUS_UPLOADED],
            # Terminal states
            self.STATUS_UPLOADED: [],
            self.STATUS_FAILED: [self.STATUS_PENDING],  # Allow retry
            self.STATUS_CANCELLED: [self.STATUS_PENDING]  # Allow reactivation
        }

        current_status = self.status
        allowed_transitions = valid_transitions.get(current_status, [])

        if new_status not in allowed_transitions:
            return False, f"Invalid transition from {current_status} to {new_status}"

        return True, "Valid transition"

    def to_dict(self, include_channel=False):
        """Convert to dictionary."""
        data = super().to_dict()
        data['is_completed'] = self.is_completed
        data['is_failed'] = self.is_failed
        data['is_pending'] = self.is_pending
        data['is_processing'] = self.is_processing
        data['expected_filename'] = self.expected_filename

        if include_channel and self.channel:
            data['channel'] = {
                'id': self.channel.id,
                'name': self.channel.name,
                'source_url': self.channel.source_url
            }

        return data

    def __repr__(self):
        return f"<Video(video_id='{self.video_id}', status='{self.status}')>"