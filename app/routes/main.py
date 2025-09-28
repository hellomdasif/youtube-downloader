"""Main application routes."""

from flask import Blueprint, render_template, current_app
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from app.models import db, Channel, SFTPAccount, Video
from app.utils.security import generate_secure_token

main_bp = Blueprint('main', __name__)


@main_bp.route('/')
def index():
    """Main dashboard page."""
    try:
        # Get all channels with their SFTP accounts
        channels = (
            db.session.query(Channel)
            .order_by(Channel.created_at.desc())
            .all()
        )

        # Get all SFTP accounts
        accounts = (
            db.session.query(SFTPAccount)
            .order_by(SFTPAccount.created_at.desc())
            .all()
        )

        # Generate fresh fetch tokens for each channel
        for channel in channels:
            channel.fetch_form_token = generate_secure_token()

        db.session.commit()

        return render_template(
            'index.html',
            channels=channels,
            accounts=accounts
        )

    except Exception as e:
        current_app.logger.exception("Error loading main dashboard")
        return render_template(
            'error.html',
            error="Failed to load dashboard"
        ), 500


@main_bp.route('/ping')
def ping():
    """Health check endpoint."""
    return {'status': 'ok', 'message': 'Service is running'}, 200


@main_bp.route('/status')
def status():
    """Application status endpoint."""
    try:
        # Get basic statistics
        total_channels = db.session.query(Channel).count()
        total_videos = db.session.query(Video).count()
        pending_videos = db.session.query(Video).filter(
            Video.status == Video.STATUS_PENDING
        ).count()
        processing_videos = db.session.query(Video).filter(
            Video.status == Video.STATUS_IN_PROGRESS
        ).count()

        # Check worker status
        from app.services.worker_service import WorkerService
        worker_service = WorkerService()
        worker_running = worker_service.is_running()

        return {
            'status': 'ok',
            'statistics': {
                'channels': total_channels,
                'videos': {
                    'total': total_videos,
                    'pending': pending_videos,
                    'processing': processing_videos
                },
                'worker_running': worker_running
            }
        }, 200

    except Exception as e:
        current_app.logger.exception("Error getting application status")
        return {'status': 'error', 'message': 'Failed to get status'}, 500


@main_bp.route('/logs')
def logs():
    """View application logs (last 500 lines)."""
    try:
        log_file = current_app.config.get('LOG_FILE')
        if not log_file:
            return "Log file not configured", 404

        try:
            with open(log_file, 'r', encoding='utf-8', errors='ignore') as f:
                lines = f.readlines()[-500:]
                log_content = ''.join(lines)
        except FileNotFoundError:
            return "Log file not found", 404

        return render_template('logs.html', log_content=log_content)

    except Exception as e:
        current_app.logger.exception("Error reading logs")
        return f"Error reading logs: {str(e)}", 500


@main_bp.errorhandler(404)
def not_found(error):
    """404 error handler."""
    return render_template('error.html', error="Page not found"), 404


@main_bp.errorhandler(500)
def internal_error(error):
    """500 error handler."""
    db.session.rollback()
    return render_template('error.html', error="Internal server error"), 500