"""Channel management routes."""

import os
from pathlib import Path
from datetime import datetime
from flask import Blueprint, request, redirect, url_for, render_template, flash, current_app

from app.models import db, Channel, SFTPAccount, Video
from app.services.youtube_service import YouTubeService
from app.services.worker_service import WorkerService
from app.utils.validators import (
    validate_channel_name, validate_url, validate_output_path,
    validate_webhook_url, validate_fetch_limit
)
from app.utils.security import validate_csrf_token, generate_secure_token

channels_bp = Blueprint('channels', __name__)


@channels_bp.route('/create', methods=['POST'])
def create():
    """Create a new channel."""
    try:
        # Validate input
        name = request.form.get('name', '').strip()
        source_url = request.form.get('source_url', '').strip()
        output_path = request.form.get('output_path', '').strip() or name
        webhook_url = request.form.get('webhook_url', '').strip()

        # Validation
        valid, msg = validate_channel_name(name)
        if not valid:
            flash(f"Invalid channel name: {msg}", 'error')
            return redirect(url_for('main.index'))

        valid, msg = validate_url(source_url)
        if not valid:
            flash(f"Invalid URL: {msg}", 'error')
            return redirect(url_for('main.index'))

        valid, msg = validate_output_path(output_path)
        if not valid:
            flash(f"Invalid output path: {msg}", 'error')
            return redirect(url_for('main.index'))

        if webhook_url:
            valid, msg = validate_webhook_url(webhook_url)
            if not valid:
                flash(f"Invalid webhook URL: {msg}", 'error')
                return redirect(url_for('main.index'))

        # Handle SFTP account
        ftp_account_id = request.form.get('ftp_account_id')
        if ftp_account_id:
            try:
                ftp_account_id = int(ftp_account_id)
                # Verify account exists
                account = db.session.query(SFTPAccount).get(ftp_account_id)
                if not account:
                    ftp_account_id = None
            except (ValueError, TypeError):
                ftp_account_id = None

        # Set up output path
        if os.path.isabs(output_path):
            full_output_path = output_path
        else:
            base_dir = current_app.config['BASE_OUTPUT_DIR']
            full_output_path = str(Path(base_dir) / output_path)

        # Create directory
        Path(full_output_path).mkdir(parents=True, exist_ok=True)

        # Create channel
        channel = Channel(
            name=name,
            source_url=source_url,
            output_path=full_output_path,
            ftp_account_id=ftp_account_id,
            sftp_remote_path=request.form.get('sftp_remote_path', '').strip() or None,
            webhook_url=webhook_url or None,
            downloads_enabled=True
        )

        db.session.add(channel)
        db.session.commit()

        current_app.logger.info(f"Created channel: {name} (ID: {channel.id})")
        flash(f"Channel '{name}' created successfully", 'success')

    except Exception as e:
        current_app.logger.exception("Error creating channel")
        db.session.rollback()
        flash("Failed to create channel", 'error')

    return redirect(url_for('main.index'))


@channels_bp.route('/<int:channel_id>')
def view(channel_id):
    """View channel details."""
    try:
        channel = db.session.query(Channel).get_or_404(channel_id)

        # Generate fresh fetch token if needed
        if not channel.fetch_form_token:
            channel.fetch_form_token = generate_secure_token()
            db.session.commit()

        # Get videos (limit to recent 500)
        videos = (
            db.session.query(Video)
            .filter(Video.channel_id == channel_id)
            .order_by(Video.created_at.desc())
            .limit(500)
            .all()
        )

        # Calculate statistics
        stats = {
            'total': len(videos),
            'pending': len([v for v in videos if v.is_pending]),
            'processing': len([v for v in videos if v.is_processing]),
            'downloaded': len([v for v in videos if v.status == Video.STATUS_DOWNLOADED]),
            'uploaded': len([v for v in videos if v.status == Video.STATUS_UPLOADED]),
            'failed': len([v for v in videos if v.is_failed])
        }

        return render_template(
            'channel_detail.html',
            channel=channel,
            videos=videos,
            stats=stats
        )

    except Exception as e:
        current_app.logger.exception(f"Error viewing channel {channel_id}")
        flash("Failed to load channel", 'error')
        return redirect(url_for('main.index'))


@channels_bp.route('/<int:channel_id>/edit')
def edit(channel_id):
    """Edit channel form."""
    try:
        channel = db.session.query(Channel).get_or_404(channel_id)
        accounts = db.session.query(SFTPAccount).order_by(SFTPAccount.created_at.desc()).all()

        return render_template(
            'channel_edit.html',
            channel=channel,
            accounts=accounts
        )

    except Exception as e:
        current_app.logger.exception(f"Error loading edit form for channel {channel_id}")
        flash("Failed to load edit form", 'error')
        return redirect(url_for('channels.view', channel_id=channel_id))


@channels_bp.route('/<int:channel_id>/update', methods=['POST'])
def update(channel_id):
    """Update channel."""
    try:
        channel = db.session.query(Channel).get_or_404(channel_id)

        # Get form data
        name = request.form.get('name', '').strip()
        source_url = request.form.get('source_url', '').strip()
        output_path = request.form.get('output_path', '').strip()
        webhook_url = request.form.get('webhook_url', '').strip()

        # Validate
        if name:
            valid, msg = validate_channel_name(name)
            if not valid:
                flash(f"Invalid channel name: {msg}", 'error')
                return redirect(url_for('channels.edit', channel_id=channel_id))
            channel.name = name

        if source_url:
            valid, msg = validate_url(source_url)
            if not valid:
                flash(f"Invalid URL: {msg}", 'error')
                return redirect(url_for('channels.edit', channel_id=channel_id))
            channel.source_url = source_url

        if output_path:
            valid, msg = validate_output_path(output_path)
            if not valid:
                flash(f"Invalid output path: {msg}", 'error')
                return redirect(url_for('channels.edit', channel_id=channel_id))

            if os.path.isabs(output_path):
                full_path = output_path
            else:
                base_dir = current_app.config['BASE_OUTPUT_DIR']
                full_path = str(Path(base_dir) / output_path)

            Path(full_path).mkdir(parents=True, exist_ok=True)
            channel.output_path = full_path

        if webhook_url:
            valid, msg = validate_webhook_url(webhook_url)
            if not valid:
                flash(f"Invalid webhook URL: {msg}", 'error')
                return redirect(url_for('channels.edit', channel_id=channel_id))

        channel.webhook_url = webhook_url or None

        # Handle SFTP account
        ftp_account_id = request.form.get('ftp_account_id')
        if ftp_account_id:
            try:
                ftp_account_id = int(ftp_account_id)
                account = db.session.query(SFTPAccount).get(ftp_account_id)
                channel.ftp_account_id = ftp_account_id if account else None
            except (ValueError, TypeError):
                channel.ftp_account_id = None
        else:
            channel.ftp_account_id = None

        channel.sftp_remote_path = request.form.get('sftp_remote_path', '').strip() or None

        db.session.commit()
        current_app.logger.info(f"Updated channel: {channel.name} (ID: {channel_id})")
        flash("Channel updated successfully", 'success')

    except Exception as e:
        current_app.logger.exception(f"Error updating channel {channel_id}")
        db.session.rollback()
        flash("Failed to update channel", 'error')

    return redirect(url_for('channels.view', channel_id=channel_id))


@channels_bp.route('/<int:channel_id>/fetch', methods=['POST'])
def fetch(channel_id):
    """Fetch videos for channel."""
    try:
        channel = db.session.query(Channel).get_or_404(channel_id)

        # Validate fetch token
        form_token = request.form.get('fetch_token', '').strip()
        if not validate_csrf_token(form_token, channel.fetch_form_token):
            current_app.logger.warning(f"Invalid fetch token for channel {channel_id}")
            flash("Invalid or expired fetch token", 'error')
            return redirect(url_for('channels.view', channel_id=channel_id))

        # Validate limit
        limit_str = request.form.get('limit', '50')
        valid, limit, msg = validate_fetch_limit(limit_str)
        if not valid:
            flash(f"Invalid fetch limit: {msg}", 'error')
            return redirect(url_for('channels.view', channel_id=channel_id))

        # Clear token (single use)
        channel.fetch_form_token = None
        db.session.commit()

        # Start fetch in background
        youtube_service = YouTubeService()
        videos_added, batch_id = youtube_service.fetch_channel_videos(channel, limit)

        if videos_added > 0:
            # Enable downloads and start worker
            channel.downloads_enabled = True
            channel.active_batch = batch_id
            db.session.commit()

            worker_service = WorkerService()
            worker_service.ensure_worker_running()

            flash(f"Fetched {videos_added} new videos", 'success')
        else:
            flash("No new videos found", 'info')

    except Exception as e:
        current_app.logger.exception(f"Error fetching videos for channel {channel_id}")
        flash("Failed to fetch videos", 'error')

    return redirect(url_for('channels.view', channel_id=channel_id))


@channels_bp.route('/<int:channel_id>/clear', methods=['POST'])
def clear(channel_id):
    """Clear channel videos and optionally delete files."""
    try:
        channel = db.session.query(Channel).get_or_404(channel_id)
        delete_files = request.form.get('delete_files', '0') == '1'

        videos = db.session.query(Video).filter(Video.channel_id == channel_id).all()
        deleted_files = 0

        # Delete files if requested
        if delete_files:
            for video in videos:
                try:
                    output_dir = Path(channel.output_path)
                    for file_path in output_dir.glob("*.mp4"):
                        if (video.video_id in file_path.name or
                                (video.title and video.title[:20] in file_path.name)):
                            file_path.unlink()
                            deleted_files += 1
                except Exception as e:
                    current_app.logger.warning(f"Error deleting files: {e}")

        # DELETE all videos from database (not just reset)
        video_count = len(videos)
        db.session.query(Video).filter(Video.channel_id == channel_id).delete()

        # Reset channel status
        channel.fetch_status = "idle"
        channel.active_batch = None
        channel.last_fetch_count = 0

        db.session.commit()

        message = f"Deleted {video_count} videos from database"
        if delete_files:
            message += f", deleted {deleted_files} files"

        current_app.logger.info(f"Cleared channel {channel.name}: {message}")
        flash(message, 'success')

    except Exception as e:
        current_app.logger.exception(f"Error clearing channel {channel_id}")
        db.session.rollback()
        flash("Failed to clear channel", 'error')

    return redirect(url_for('channels.view', channel_id=channel_id))


@channels_bp.route('/<int:channel_id>/download-all', methods=['POST'])
def download_all(channel_id):
    """Download all pending videos for channel and complete full workflow."""
    try:
        channel = db.session.query(Channel).get_or_404(channel_id)

        # Get pending videos
        pending_videos = (
            db.session.query(Video)
            .filter(
                Video.channel_id == channel_id,
                Video.status == Video.STATUS_PENDING
            )
            .all()
        )

        if not pending_videos:
            flash("No pending videos to download", 'info')
            return redirect(url_for('channels.view', channel_id=channel_id))

        current_app.logger.info(f"Starting download of {len(pending_videos)} videos for channel {channel.name}")

        # Import services
        youtube_service = YouTubeService()
        from app.services.sftp_service import SFTPService
        from app.services.webhook_service import WebhookService

        sftp_service = SFTPService()
        webhook_service = WebhookService()

        downloaded = 0
        uploaded = 0
        failed = 0

        for video in pending_videos:
            try:
                # Mark as in progress
                video.status = Video.STATUS_IN_PROGRESS
                video.message = "downloading"
                db.session.commit()

                # Step 1: Download
                success, message, local_file = youtube_service.download_video(
                    video, channel.output_path
                )

                if not success:
                    video.status = Video.STATUS_FAILED
                    video.message = message
                    failed += 1
                    db.session.commit()
                    continue

                video.status = Video.STATUS_DOWNLOADED
                video.message = "Downloaded successfully"
                downloaded += 1
                db.session.commit()

                # Ensure the file is named as <video_id>.mp4
                if local_file:
                    from pathlib import Path
                    current_path = Path(local_file)
                    expected_name = f"{video.video_id}.mp4"
                    expected_path = current_path.parent / expected_name

                    if current_path.name != expected_name:
                        try:
                            if expected_path.exists():
                                expected_path.unlink()
                            current_path.rename(expected_path)
                            local_file = str(expected_path)
                            current_app.logger.info(f"Renamed {current_path.name} to {expected_name}")
                        except Exception as e:
                            current_app.logger.warning(f"Failed to rename file: {e}")

                current_app.logger.info(f"Downloaded video {video.video_id}: {local_file}")

                # Step 2: SFTP Upload (if configured)
                if channel.ftp_account_id and local_file:
                    try:
                        video.message = "uploading to SFTP"
                        db.session.commit()

                        sftp_account = db.session.query(SFTPAccount).get(channel.ftp_account_id)
                        if sftp_account:
                            upload_success, upload_message = sftp_service.upload_file(
                                sftp_account,
                                local_file,
                                channel.sftp_remote_path
                            )

                            if upload_success:
                                video.status = Video.STATUS_UPLOADED
                                video.message = "Uploaded to SFTP successfully"
                                uploaded += 1

                                # Step 3: Delete local file after successful upload
                                try:
                                    from pathlib import Path
                                    Path(local_file).unlink()
                                    current_app.logger.info(f"Deleted local file: {local_file}")
                                except Exception as e:
                                    current_app.logger.warning(f"Failed to delete local file {local_file}: {e}")

                            else:
                                video.message = f"SFTP upload failed: {upload_message}"
                                current_app.logger.error(f"SFTP upload failed for {video.video_id}: {upload_message}")
                        else:
                            video.message = "SFTP account not found"

                        db.session.commit()

                    except Exception as e:
                        video.message = f"SFTP upload error: {str(e)}"
                        current_app.logger.exception(f"SFTP upload error for {video.video_id}")
                        db.session.commit()

                # Step 4: Send webhook notification (if configured) - Original format
                if channel.webhook_url:
                    try:
                        import json
                        import urllib.request

                        # Use original webhook format from app.py
                        filename = local_file.split('/')[-1] if local_file else f"{video.video_id}.mp4"
                        payload = {"title": video.title or "", "filename": filename}
                        data = json.dumps(payload).encode("utf-8")

                        req = urllib.request.Request(
                            channel.webhook_url,
                            data=data,
                            headers={"Content-Type": "application/json"},
                            method="POST"
                        )

                        with urllib.request.urlopen(req, timeout=15) as resp:
                            status = resp.getcode()
                            body = resp.read().decode(errors="ignore")

                        current_app.logger.info(f"Webhook POSTed {filename} -> status={status} body={body[:200]}")

                    except Exception as e:
                        current_app.logger.exception(f"Webhook error for {video.video_id}: {e}")

                # Update final status
                video.finished_at = datetime.utcnow()
                db.session.commit()

            except Exception as e:
                video.status = Video.STATUS_FAILED
                video.message = f"Error: {str(e)}"
                video.finished_at = datetime.utcnow()
                db.session.commit()
                failed += 1
                current_app.logger.exception(f"Error processing video {video.video_id}")

        # Send batch completion webhook if configured
        if channel.webhook_url and (downloaded + failed) > 0:
            try:
                webhook_service.send_batch_notification(
                    channel.webhook_url,
                    channel.name,
                    channel.active_batch or "direct-download",
                    downloaded + failed,
                    downloaded + uploaded,
                    failed
                )
            except Exception as e:
                current_app.logger.exception("Error sending batch completion webhook")

        # Create success message
        if uploaded > 0:
            flash(f"Processed {downloaded + failed} videos: {downloaded} downloaded, {uploaded} uploaded to SFTP, {failed} failed.", 'success')
        elif downloaded > 0:
            flash(f"Downloaded {downloaded} videos successfully. {failed} failed.", 'success')
        else:
            flash(f"Processing completed. {failed} videos failed.", 'warning')

    except Exception as e:
        current_app.logger.exception(f"Error processing videos for channel {channel_id}")
        db.session.rollback()
        flash("Failed to process videos", 'error')

    return redirect(url_for('channels.view', channel_id=channel_id))


@channels_bp.route('/<int:channel_id>/delete', methods=['POST'])
def delete(channel_id):
    """Delete channel and all its videos."""
    try:
        channel = db.session.query(Channel).get_or_404(channel_id)
        channel_name = channel.name

        # Videos will be deleted automatically due to cascade
        db.session.delete(channel)
        db.session.commit()

        current_app.logger.info(f"Deleted channel: {channel_name} (ID: {channel_id})")
        flash(f"Channel '{channel_name}' deleted successfully", 'success')

    except Exception as e:
        current_app.logger.exception(f"Error deleting channel {channel_id}")
        db.session.rollback()
        flash("Failed to delete channel", 'error')

    return redirect(url_for('main.index'))