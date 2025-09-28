#!/usr/bin/env python3
"""
YouTube Downloader Manager - Main application entry point.

This is the new, refactored version of the YouTube downloader with improved
architecture, security, and maintainability.
"""

import os
import sys
from pathlib import Path

# Add the project root to Python path
project_root = Path(__file__).parent
sys.path.insert(0, str(project_root))

from app import create_app
from app.services.worker_service import WorkerService


def main():
    """Main application entry point."""
    # Get configuration from environment
    config_name = os.environ.get('FLASK_ENV', 'development')

    # Create Flask application
    app = create_app(config_name)

    # Initialize database tables
    with app.app_context():
        from app.models import db
        db.create_all()
        app.logger.info("Database tables created/verified")

    # Get configuration
    host = app.config.get('FLASK_HOST', '127.0.0.1')
    port = app.config.get('FLASK_PORT', 5050)
    debug = app.config.get('DEBUG', False)

    app.logger.info(f"Starting YouTube Downloader Manager on {host}:{port}")
    app.logger.info(f"Debug mode: {debug}")
    app.logger.info(f"Configuration: {config_name}")

    if not debug:
        app.logger.warning("paramiko library status: %s",
                          "available" if hasattr(sys.modules.get('paramiko', None), 'Transport') else "not installed")

    try:
        # Run the Flask application
        app.run(
            host=host,
            port=port,
            debug=debug,
            use_reloader=False,  # Disable reloader to prevent worker thread issues
            threaded=True
        )
    except KeyboardInterrupt:
        app.logger.info("Application stopped by user")
    except Exception as e:
        app.logger.exception("Application failed to start")
        sys.exit(1)


if __name__ == '__main__':
    main()