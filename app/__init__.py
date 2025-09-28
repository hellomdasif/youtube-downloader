"""YouTube Downloader Flask Application Factory."""

import logging
import os
from flask import Flask
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from config.settings import config
from app.models import db, migrate
from app.utils.logger import setup_logging


def create_app(config_name=None):
    """Create and configure Flask application."""
    if config_name is None:
        config_name = os.environ.get('FLASK_ENV', 'default')

    app = Flask(__name__)

    # Load configuration
    app.config.from_object(config[config_name])
    config[config_name].init_app(app)

    # Setup logging
    setup_logging(app)

    # Initialize extensions
    db.init_app(app)
    migrate.init_app(app, db)

    # Rate limiting disabled for development
    # limiter = Limiter(
    #     key_func=get_remote_address,
    #     default_limits=["10000 per day", "2000 per hour", "1000 per minute", "50 per second"]
    # )
    # limiter.init_app(app)

    # Register blueprints
    from app.routes.main import main_bp
    from app.routes.channels import channels_bp
    from app.routes.sftp import sftp_bp
    from app.routes.api import api_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(channels_bp, url_prefix='/channels')
    app.register_blueprint(sftp_bp, url_prefix='/sftp')
    app.register_blueprint(api_bp, url_prefix='/api')

    # Error handlers
    @app.errorhandler(404)
    def not_found_error(error):
        return {'error': 'Resource not found'}, 404

    @app.errorhandler(500)
    def internal_error(error):
        db.session.rollback()
        app.logger.error(f'Server Error: {error}')
        return {'error': 'Internal server error'}, 500

    @app.errorhandler(429)
    def ratelimit_handler(e):
        return {'error': 'Rate limit exceeded', 'message': str(e.description)}, 429

    return app