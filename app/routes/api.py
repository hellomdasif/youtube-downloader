"""API routes for programmatic access."""

import os
import time
from pathlib import Path
from flask import Blueprint, request, jsonify, current_app

from app.models import db, Channel, Video, SFTPAccount
from app.services.youtube_service import YouTubeService
from app.services.worker_service import WorkerService
from app.services.webhook_service import WebhookService
from app.utils.security import require_json_content_type
from app.utils.validators import validate_url, validate_channel_name

api_bp = Blueprint('api', __name__)


@api_bp.route('/channels', methods=['GET'])
def list_channels():
    """List all channels."""
    try:
        channels = db.session.query(Channel).all()
        return jsonify({
            'status': 'success',
            'data': [channel.to_dict() for channel in channels]
        })
    except Exception as e:
        current_app.logger.exception("API: Error listing channels")
        return jsonify({
            'status': 'error',
            'message': 'Failed to list channels'
        }), 500


@api_bp.route('/channels/<int:channel_id>', methods=['GET'])
def get_channel(channel_id):
    """Get channel details."""
    try:
        channel = db.session.query(Channel).get_or_404(channel_id)
        return jsonify({
            'status': 'success',
            'data': channel.to_dict(include_videos=True)
        })
    except Exception as e:
        current_app.logger.exception(f"API: Error getting channel {channel_id}")
        return jsonify({
            'status': 'error',
            'message': 'Failed to get channel'
        }), 500


@api_bp.route('/channels', methods=['POST'])
@require_json_content_type
def create_channel():
    """Create a new channel via API."""
    try:
        data = request.get_json()

        # Validate required fields
        name = data.get('name', '').strip()
        source_url = data.get('source_url', '').strip()

        if not name or not source_url:
            return jsonify({
                'status': 'error',
                'message': 'Name and source_url are required'
            }), 400

        # Validate input
        valid, msg = validate_channel_name(name)
        if not valid:
            return jsonify({
                'status': 'error',
                'message': f'Invalid channel name: {msg}'
            }), 400

        valid, msg = validate_url(source_url)
        if not valid:
            return jsonify({
                'status': 'error',
                'message': f'Invalid URL: {msg}'
            }), 400

        # Create channel
        output_path = data.get('output_path', name)
        if not os.path.isabs(output_path):
            base_dir = current_app.config['BASE_OUTPUT_DIR']
            output_path = str(Path(base_dir) / output_path)

        Path(output_path).mkdir(parents=True, exist_ok=True)

        channel = Channel(
            name=name,
            source_url=source_url,
            output_path=output_path,
            webhook_url=data.get('webhook_url'),
            downloads_enabled=data.get('downloads_enabled', True)
        )

        db.session.add(channel)
        db.session.commit()

        current_app.logger.info(f"API: Created channel {name}")

        return jsonify({
            'status': 'success',
            'data': channel.to_dict(),
            'message': 'Channel created successfully'
        }), 201

    except Exception as e:
        current_app.logger.exception("API: Error creating channel")
        db.session.rollback()
        return jsonify({
            'status': 'error',
            'message': 'Failed to create channel'
        }), 500


@api_bp.route('/channels/<int:channel_id>/fetch', methods=['POST'])
def fetch_channel_videos(channel_id):
    """Fetch videos for a channel."""
    try:
        channel = db.session.query(Channel).get_or_404(channel_id)

        # Get limit from request
        data = request.get_json() if request.is_json else {}
        limit = data.get('limit', 50)

        try:
            limit = int(limit)
            if limit < 1 or limit > 500:
                limit = 50
        except (ValueError, TypeError):
            limit = 50

        # Start fetch
        youtube_service = YouTubeService()
        videos_added, batch_id = youtube_service.fetch_channel_videos(channel, limit)

        if videos_added > 0:
            # Start worker
            worker_service = WorkerService()
            worker_service.ensure_worker_running()

        return jsonify({
            'status': 'success',
            'data': {
                'videos_added': videos_added,
                'batch_id': batch_id,
                'channel': channel.to_dict()
            },
            'message': f'Fetched {videos_added} new videos'
        })

    except Exception as e:
        current_app.logger.exception(f"API: Error fetching videos for channel {channel_id}")
        return jsonify({
            'status': 'error',
            'message': 'Failed to fetch videos'
        }), 500


@api_bp.route('/videos', methods=['GET'])
def list_videos():
    """List videos with optional filtering."""
    try:
        # Get query parameters
        channel_id = request.args.get('channel_id', type=int)
        status = request.args.get('status')
        limit = request.args.get('limit', 100, type=int)
        offset = request.args.get('offset', 0, type=int)

        # Build query
        query = db.session.query(Video)

        if channel_id:
            query = query.filter(Video.channel_id == channel_id)

        if status:
            query = query.filter(Video.status == status)

        # Apply pagination
        query = query.order_by(Video.created_at.desc())
        query = query.offset(offset).limit(min(limit, 500))

        videos = query.all()

        return jsonify({
            'status': 'success',
            'data': [video.to_dict(include_channel=True) for video in videos],
            'pagination': {
                'limit': limit,
                'offset': offset,
                'count': len(videos)
            }
        })

    except Exception as e:
        current_app.logger.exception("API: Error listing videos")
        return jsonify({
            'status': 'error',
            'message': 'Failed to list videos'
        }), 500


@api_bp.route('/worker/status', methods=['GET'])
def worker_status():
    """Get worker status."""
    try:
        worker_service = WorkerService()
        running = worker_service.is_running()

        return jsonify({
            'status': 'success',
            'data': {
                'worker_running': running,
                'has_pending_work': worker_service._has_pending_work()
            }
        })

    except Exception as e:
        current_app.logger.exception("API: Error getting worker status")
        return jsonify({
            'status': 'error',
            'message': 'Failed to get worker status'
        }), 500


@api_bp.route('/worker/start', methods=['POST'])
def start_worker():
    """Start the background worker."""
    try:
        worker_service = WorkerService()
        started = worker_service.start_worker(force=True)

        return jsonify({
            'status': 'success',
            'data': {'worker_started': started},
            'message': 'Worker started' if started else 'Worker already running'
        })

    except Exception as e:
        current_app.logger.exception("API: Error starting worker")
        return jsonify({
            'status': 'error',
            'message': 'Failed to start worker'
        }), 500


@api_bp.route('/worker/stop', methods=['POST'])
def stop_worker():
    """Stop the background worker."""
    try:
        worker_service = WorkerService()
        stopped = worker_service.stop_worker()

        return jsonify({
            'status': 'success',
            'data': {'worker_stopped': stopped},
            'message': 'Worker stopped' if stopped else 'Worker was not running'
        })

    except Exception as e:
        current_app.logger.exception("API: Error stopping worker")
        return jsonify({
            'status': 'error',
            'message': 'Failed to stop worker'
        }), 500


@api_bp.route('/webhook/test', methods=['POST'])
@require_json_content_type
def test_webhook():
    """Test a webhook URL."""
    try:
        data = request.get_json()
        webhook_url = data.get('webhook_url', '').strip()

        if not webhook_url:
            return jsonify({
                'status': 'error',
                'message': 'webhook_url is required'
            }), 400

        webhook_service = WebhookService()
        success, message = webhook_service.test_webhook(webhook_url)

        return jsonify({
            'status': 'success' if success else 'error',
            'data': {
                'webhook_url': webhook_url,
                'test_successful': success
            },
            'message': message
        })

    except Exception as e:
        current_app.logger.exception("API: Error testing webhook")
        return jsonify({
            'status': 'error',
            'message': 'Failed to test webhook'
        }), 500


@api_bp.route('/stats', methods=['GET'])
def get_statistics():
    """Get application statistics."""
    try:
        # Count statistics
        total_channels = db.session.query(Channel).count()
        total_videos = db.session.query(Video).count()

        status_counts = {}
        for status in Video.VALID_STATUSES:
            count = db.session.query(Video).filter(Video.status == status).count()
            status_counts[status] = count

        # Worker status
        worker_service = WorkerService()
        worker_running = worker_service.is_running()

        return jsonify({
            'status': 'success',
            'data': {
                'channels': {
                    'total': total_channels
                },
                'videos': {
                    'total': total_videos,
                    'by_status': status_counts
                },
                'worker': {
                    'running': worker_running
                }
            }
        })

    except Exception as e:
        current_app.logger.exception("API: Error getting statistics")
        return jsonify({
            'status': 'error',
            'message': 'Failed to get statistics'
        }), 500


@api_bp.route('/channels/<int:channel_id>/status', methods=['GET'])
def get_channel_status(channel_id):
    """Get real-time channel status for UI updates."""
    try:
        channel = db.session.query(Channel).get_or_404(channel_id)

        # Get video counts
        videos = db.session.query(Video).filter(Video.channel_id == channel_id).all()

        stats = {
            'total': len(videos),
            'pending': len([v for v in videos if v.status == Video.STATUS_PENDING]),
            'processing': len([v for v in videos if v.status == Video.STATUS_IN_PROGRESS]),
            'downloaded': len([v for v in videos if v.status == Video.STATUS_DOWNLOADED]),
            'uploaded': len([v for v in videos if v.status == Video.STATUS_UPLOADED]),
            'failed': len([v for v in videos if v.status == Video.STATUS_FAILED])
        }

        # Worker status
        worker_service = WorkerService()
        worker_running = worker_service.is_running()

        return jsonify({
            'status': 'success',
            'data': {
                'channel': {
                    'id': channel.id,
                    'name': channel.name,
                    'fetch_status': channel.fetch_status,
                    'downloads_enabled': channel.downloads_enabled,
                    'active_batch': channel.active_batch,
                    'last_fetch_at': channel.last_fetch_at.isoformat() if channel.last_fetch_at else None
                },
                'stats': stats,
                'worker_running': worker_running
            }
        })

    except Exception as e:
        current_app.logger.exception(f"API: Error getting channel {channel_id} status")
        return jsonify({
            'status': 'error',
            'message': 'Failed to get channel status'
        }), 500