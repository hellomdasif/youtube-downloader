"""Database models package."""

from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate

db = SQLAlchemy()
migrate = Migrate()

from .channel import Channel
from .video import Video
from .sftp_account import SFTPAccount

__all__ = ['db', 'migrate', 'Channel', 'Video', 'SFTPAccount']