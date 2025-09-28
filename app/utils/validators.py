"""Input validation utilities."""

import re
from urllib.parse import urlparse
from typing import Tuple


def validate_url(url: str) -> Tuple[bool, str]:
    """Validate URL format and domain."""
    if not url or not isinstance(url, str):
        return False, "URL is required and must be a string"

    try:
        parsed = urlparse(url.strip())
        if not parsed.scheme or not parsed.netloc:
            return False, "Invalid URL format"

        # Check for YouTube domains
        youtube_domains = [
            'youtube.com', 'www.youtube.com', 'youtu.be',
            'music.youtube.com', 'm.youtube.com'
        ]

        if parsed.netloc.lower() not in youtube_domains:
            return False, "URL must be from YouTube"

        return True, "Valid URL"

    except Exception:
        return False, "Invalid URL format"


def validate_channel_name(name: str) -> Tuple[bool, str]:
    """Validate channel name."""
    if not name or not isinstance(name, str):
        return False, "Channel name is required"

    name = name.strip()
    if len(name) < 1:
        return False, "Channel name cannot be empty"

    if len(name) > 200:
        return False, "Channel name too long (max 200 characters)"

    # Check for potentially dangerous characters
    if re.search(r'[<>"\'\\/]', name):
        return False, "Channel name contains invalid characters"

    return True, "Valid channel name"


def validate_output_path(path: str) -> Tuple[bool, str]:
    """Validate output path."""
    if not path or not isinstance(path, str):
        return False, "Output path is required"

    path = path.strip()
    if len(path) > 1000:
        return False, "Output path too long (max 1000 characters)"

    # Check for dangerous path patterns
    dangerous_patterns = ['../', '..\\', '/etc/', '/root/', '/home/', 'C:\\']
    for pattern in dangerous_patterns:
        if pattern in path:
            return False, f"Output path contains dangerous pattern: {pattern}"

    return True, "Valid output path"


def validate_webhook_url(url: str) -> Tuple[bool, str]:
    """Validate webhook URL."""
    if not url:
        return True, "Webhook URL is optional"

    try:
        parsed = urlparse(url.strip())
        if not parsed.scheme or not parsed.netloc:
            return False, "Invalid webhook URL format"

        if parsed.scheme not in ['http', 'https']:
            return False, "Webhook URL must use HTTP or HTTPS"

        if len(url) > 2000:
            return False, "Webhook URL too long (max 2000 characters)"

        return True, "Valid webhook URL"

    except Exception:
        return False, "Invalid webhook URL format"


def validate_sftp_config(host: str, port: int, username: str) -> Tuple[bool, str]:
    """Validate SFTP configuration."""
    if not host or not isinstance(host, str):
        return False, "SFTP host is required"

    if len(host.strip()) > 200:
        return False, "SFTP host too long (max 200 characters)"

    try:
        port = int(port)
        if port < 1 or port > 65535:
            return False, "SFTP port must be between 1 and 65535"
    except (ValueError, TypeError):
        return False, "SFTP port must be a valid number"

    if not username or not isinstance(username, str):
        return False, "SFTP username is required"

    if len(username.strip()) > 200:
        return False, "SFTP username too long (max 200 characters)"

    return True, "Valid SFTP configuration"


def sanitize_filename(filename: str) -> str:
    """Sanitize filename for safe filesystem usage."""
    if not filename:
        return "unnamed"

    # Remove or replace dangerous characters
    filename = re.sub(r'[<>:"/\\|?*]', '_', filename)
    filename = re.sub(r'[\x00-\x1f\x7f-\x9f]', '_', filename)

    # Remove leading/trailing dots and spaces
    filename = filename.strip('. ')

    # Limit length
    if len(filename) > 255:
        filename = filename[:255]

    return filename or "unnamed"


def validate_fetch_limit(limit: str) -> Tuple[bool, int, str]:
    """Validate fetch limit parameter."""
    try:
        limit_int = int(limit)
        if limit_int < 1:
            return False, 50, "Fetch limit must be at least 1"
        if limit_int > 500:
            return False, 50, "Fetch limit cannot exceed 500"
        return True, limit_int, "Valid fetch limit"
    except (ValueError, TypeError):
        return False, 50, "Fetch limit must be a valid number"