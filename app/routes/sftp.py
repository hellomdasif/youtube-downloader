"""SFTP account management routes."""

import time
from flask import Blueprint, request, redirect, url_for, render_template, flash, current_app

from app.models import db, SFTPAccount, Channel
from app.services.sftp_service import SFTPService
from app.utils.validators import validate_sftp_config

sftp_bp = Blueprint('sftp', __name__)


@sftp_bp.route('/create', methods=['POST'])
def create():
    """Create a new SFTP account."""
    try:
        # Get form data
        name = request.form.get('name', '').strip()
        host = request.form.get('host', '').strip()
        port = request.form.get('port', '22')
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()

        # Set default name if empty
        if not name:
            name = f"SFTP-{host}-{username}" if host and username else f"Account-{int(time.time())}"

        # Validate configuration
        try:
            port = int(port)
        except (ValueError, TypeError):
            port = 22

        valid, msg = validate_sftp_config(host, port, username)
        if not valid:
            flash(f"Invalid SFTP configuration: {msg}", 'error')
            return redirect(url_for('main.index'))

        # Create account
        account = SFTPAccount(
            name=name,
            host=host,
            port=port,
            username=username
        )

        # Set password if provided
        if password:
            account.set_password(password)

        db.session.add(account)
        db.session.commit()

        current_app.logger.info(f"Created SFTP account: {name}")
        flash(f"SFTP account '{name}' created successfully", 'success')

    except Exception as e:
        current_app.logger.exception("Error creating SFTP account")
        db.session.rollback()
        flash("Failed to create SFTP account", 'error')

    return redirect(url_for('main.index'))


@sftp_bp.route('/<int:account_id>/edit')
def edit(account_id):
    """Edit SFTP account form."""
    try:
        account = db.session.query(SFTPAccount).get_or_404(account_id)
        return render_template('sftp_edit.html', account=account)

    except Exception as e:
        current_app.logger.exception(f"Error loading SFTP edit form for account {account_id}")
        flash("Failed to load edit form", 'error')
        return redirect(url_for('main.index'))


@sftp_bp.route('/<int:account_id>/update', methods=['POST'])
def update(account_id):
    """Update SFTP account."""
    try:
        account = db.session.query(SFTPAccount).get_or_404(account_id)

        # Get form data
        name = request.form.get('name', '').strip()
        host = request.form.get('host', '').strip()
        port = request.form.get('port', '22')
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()

        # Validate
        try:
            port = int(port)
        except (ValueError, TypeError):
            port = account.port or 22

        if name:
            account.name = name
        if host:
            account.host = host
        if username:
            account.username = username

        account.port = port

        # Update password if provided
        if password:
            account.set_password(password)

        # Validate final configuration
        valid, msg = validate_sftp_config(account.host, account.port, account.username)
        if not valid:
            flash(f"Invalid SFTP configuration: {msg}", 'error')
            return redirect(url_for('sftp.edit', account_id=account_id))

        db.session.commit()

        current_app.logger.info(f"Updated SFTP account: {account.name}")
        flash("SFTP account updated successfully", 'success')

    except Exception as e:
        current_app.logger.exception(f"Error updating SFTP account {account_id}")
        db.session.rollback()
        flash("Failed to update SFTP account", 'error')

    return redirect(url_for('main.index'))


@sftp_bp.route('/<int:account_id>/test', methods=['POST'])
def test_connection(account_id):
    """Test SFTP connection."""
    try:
        account = db.session.query(SFTPAccount).get_or_404(account_id)

        sftp_service = SFTPService()
        success, message = sftp_service.test_connection(account)

        if success:
            flash(f"Connection test successful: {message}", 'success')
            current_app.logger.info(f"SFTP connection test successful for {account.name}")
        else:
            flash(f"Connection test failed: {message}", 'error')
            current_app.logger.warning(f"SFTP connection test failed for {account.name}: {message}")

    except Exception as e:
        current_app.logger.exception(f"Error testing SFTP connection for account {account_id}")
        flash("Connection test failed due to server error", 'error')

    return redirect(url_for('main.index'))


@sftp_bp.route('/<int:account_id>/delete', methods=['POST'])
def delete(account_id):
    """Delete SFTP account."""
    try:
        account = db.session.query(SFTPAccount).get_or_404(account_id)
        account_name = account.name

        # Remove references from channels
        channels = db.session.query(Channel).filter(Channel.ftp_account_id == account_id).all()
        for channel in channels:
            channel.ftp_account_id = None
            current_app.logger.info(f"Removed SFTP account reference from channel {channel.name}")

        # Delete account
        db.session.delete(account)
        db.session.commit()

        current_app.logger.info(f"Deleted SFTP account: {account_name}")
        flash(f"SFTP account '{account_name}' deleted successfully", 'success')

    except Exception as e:
        current_app.logger.exception(f"Error deleting SFTP account {account_id}")
        db.session.rollback()
        flash("Failed to delete SFTP account", 'error')

    return redirect(url_for('main.index'))


@sftp_bp.route('/<int:account_id>/channels')
def view_channels(account_id):
    """View channels using this SFTP account."""
    try:
        account = db.session.query(SFTPAccount).get_or_404(account_id)
        channels = db.session.query(Channel).filter(Channel.ftp_account_id == account_id).all()

        return render_template(
            'sftp_channels.html',
            account=account,
            channels=channels
        )

    except Exception as e:
        current_app.logger.exception(f"Error viewing channels for SFTP account {account_id}")
        flash("Failed to load channels", 'error')
        return redirect(url_for('main.index'))