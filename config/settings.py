"""Application configuration settings."""

import os
from pathlib import Path

# Base directory
BASE_DIR = Path(__file__).parent.parent.absolute()

class Config:
    """Base configuration class."""

    # Security
    SECRET_KEY = os.environ.get('SECRET_KEY', os.urandom(32).hex())

    # Database
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL', f'sqlite:///{BASE_DIR}/downloads.db')
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Application settings
    FLASK_PORT = int(os.environ.get('FLASK_PORT', 5050))
    FLASK_HOST = os.environ.get('FLASK_HOST', '127.0.0.1')
    DEBUG = os.environ.get('FLASK_DEBUG', 'False').lower() in ('true', '1', 'yes')

    # Download settings
    BASE_OUTPUT_DIR = Path(os.environ.get('BASE_OUTPUT_DIR', BASE_DIR / 'downloads'))
    MAX_TITLE_LENGTH = int(os.environ.get('MAX_TITLE_LENGTH', 200))
    WORKER_POLL_INTERVAL = float(os.environ.get('WORKER_POLL_INTERVAL', 1.0))

    # Logging
    LOG_LEVEL = os.environ.get('LOG_LEVEL', 'INFO')
    LOG_FILE = os.environ.get('LOG_FILE', str(BASE_DIR / 'app.log'))

    # Rate limiting
    RATELIMIT_STORAGE_URL = os.environ.get('RATELIMIT_STORAGE_URL', 'memory://')

    # YouTube-DL settings
    YT_DLP_FORMAT = os.environ.get('YT_DLP_FORMAT', 'bestvideo+bestaudio/best')
    YT_DLP_OUTPUT_FORMAT = os.environ.get('YT_DLP_OUTPUT_FORMAT', 'mp4')

    @classmethod
    def init_app(cls, app):
        """Initialize app with configuration."""
        # Ensure output directory exists
        cls.BASE_OUTPUT_DIR.mkdir(exist_ok=True)

class DevelopmentConfig(Config):
    """Development configuration."""
    DEBUG = True

class ProductionConfig(Config):
    """Production configuration."""
    DEBUG = False

class TestingConfig(Config):
    """Testing configuration."""
    TESTING = True
    DATABASE_URL = 'sqlite:///:memory:'

# Configuration mapping
config = {
    'development': DevelopmentConfig,
    'production': ProductionConfig,
    'testing': TestingConfig,
    'default': DevelopmentConfig
}