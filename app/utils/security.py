"""Security utilities."""

import secrets
import uuid
from functools import wraps
from flask import request, jsonify, current_app


def generate_secure_token() -> str:
    """Generate a cryptographically secure random token."""
    return secrets.token_hex(32)


def generate_batch_id() -> str:
    """Generate a unique batch ID."""
    return uuid.uuid4().hex


def validate_csrf_token(token: str, stored_token: str) -> bool:
    """Validate CSRF token using constant-time comparison."""
    if not token or not stored_token:
        return False
    return secrets.compare_digest(token, stored_token)


def require_json_content_type(f):
    """Decorator to require JSON content type for API endpoints."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not request.is_json:
            return jsonify({'error': 'Content-Type must be application/json'}), 400
        return f(*args, **kwargs)
    return decorated_function


def sanitize_input(data: str, max_length: int = None) -> str:
    """Basic input sanitization."""
    if not data:
        return ""

    # Strip whitespace
    data = data.strip()

    # Remove null bytes
    data = data.replace('\x00', '')

    # Limit length if specified
    if max_length and len(data) > max_length:
        data = data[:max_length]

    return data


class SecurityHeaders:
    """Security headers middleware."""

    def __init__(self, app=None):
        if app:
            self.init_app(app)

    def init_app(self, app):
        """Initialize security headers for Flask app."""
        app.after_request(self.add_security_headers)

    @staticmethod
    def add_security_headers(response):
        """Add security headers to response."""
        # Prevent clickjacking
        response.headers['X-Frame-Options'] = 'DENY'

        # Prevent MIME type sniffing
        response.headers['X-Content-Type-Options'] = 'nosniff'

        # Enable XSS protection
        response.headers['X-XSS-Protection'] = '1; mode=block'

        # Referrer policy
        response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'

        # Content Security Policy (basic)
        csp = (
            "default-src 'self'; "
            "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "script-src 'self' https://cdn.jsdelivr.net; "
            "img-src 'self' data:; "
            "font-src 'self' https://cdn.jsdelivr.net;"
        )
        response.headers['Content-Security-Policy'] = csp

        return response


def validate_api_key(api_key: str) -> bool:
    """Validate API key (placeholder for future implementation)."""
    # This would validate against stored API keys
    # For now, return True if running in development
    return current_app.config.get('DEBUG', False)


def rate_limit_key_func():
    """Generate rate limit key based on IP and user agent."""
    return f"{request.remote_addr}:{hash(request.user_agent.string)}"