"""SFTP Account model."""

from sqlalchemy import Column, String, Integer
from werkzeug.security import generate_password_hash, check_password_hash

from .base import BaseModel


class SFTPAccount(BaseModel):
    """SFTP account for uploading videos."""

    __tablename__ = "sftp_accounts"

    name = Column(String(200), nullable=False)
    host = Column(String(200), nullable=False)
    port = Column(Integer, nullable=False, default=22)
    username = Column(String(200), nullable=False)
    _password_hash = Column(String(255), nullable=True)

    def set_password(self, password):
        """Set encrypted password."""
        if password:
            self._password_hash = generate_password_hash(password)
        else:
            self._password_hash = None

    def check_password(self, password):
        """Check if password is correct."""
        if not self._password_hash or not password:
            return False
        return check_password_hash(self._password_hash, password)

    @property
    def password(self):
        """Password getter (for compatibility)."""
        return None  # Never return actual password

    @password.setter
    def password(self, value):
        """Password setter."""
        self.set_password(value)

    def to_dict(self, include_sensitive=False):
        """Convert to dictionary, optionally including sensitive data."""
        data = super().to_dict()
        if not include_sensitive:
            data.pop('_password_hash', None)
        return data

    def test_connection(self):
        """Test SFTP connection."""
        try:
            import paramiko
            transport = paramiko.Transport((self.host, self.port))
            if self._password_hash:
                # For testing, we'd need the original password
                # In practice, this should use key-based auth
                transport.connect(username=self.username)
            else:
                transport.connect(username=self.username)
            sftp = paramiko.SFTPClient.from_transport(transport)
            sftp.close()
            transport.close()
            return True, "Connection successful"
        except ImportError:
            return False, "paramiko not installed"
        except Exception as e:
            return False, f"Connection failed: {str(e)}"

    def __repr__(self):
        return f"<SFTPAccount(name='{self.name}', host='{self.host}')>"