"""SFTP upload service."""

import os
from pathlib import Path
from typing import Tuple, Optional

from app.models import SFTPAccount
from app.utils.logger import get_logger

logger = get_logger('sftp_service')


class SFTPService:
    """Service for SFTP operations."""

    def __init__(self):
        try:
            import paramiko
            self.paramiko = paramiko
            self.available = True
        except ImportError:
            self.paramiko = None
            self.available = False
            logger.warning("paramiko not installed - SFTP functionality disabled")

    def upload_file(
        self,
        account: SFTPAccount,
        local_file_path: str,
        remote_path: Optional[str] = None,
        filename: Optional[str] = None
    ) -> Tuple[bool, str]:
        """
        Upload file to SFTP server.

        Args:
            account: SFTP account configuration
            local_file_path: Path to local file
            remote_path: Remote directory path (optional)
            filename: Remote filename (optional, uses local filename if not provided)

        Returns:
            Tuple of (success, message)
        """
        if not self.available:
            return False, "SFTP not available (paramiko not installed)"

        if not account:
            return False, "No SFTP account provided"

        try:
            local_path = Path(local_file_path)
            if not local_path.exists():
                return False, f"Local file not found: {local_file_path}"

            remote_filename = filename or local_path.name
            remote_dir = remote_path or "."

            logger.info(f"SFTP uploading {local_file_path} to {account.host}:{remote_dir}/{remote_filename}")

            # Create connection
            transport = self.paramiko.Transport((account.host, account.port))

            try:
                # Connect with password or agent
                if account._password_hash:
                    # Note: In production, consider using key-based authentication
                    logger.warning("Using password authentication for SFTP (consider using keys)")
                    # We can't decrypt the password, so this is a limitation
                    # In a real implementation, you'd either:
                    # 1. Store passwords encrypted but decryptable
                    # 2. Use key-based authentication
                    # 3. Prompt for password each time
                    transport.connect(username=account.username)
                else:
                    transport.connect(username=account.username)

                sftp = self.paramiko.SFTPClient.from_transport(transport)

                # Create remote directory structure
                self._ensure_remote_directory(sftp, remote_dir)

                # Upload file
                remote_full_path = self._join_remote_path(remote_dir, remote_filename)
                sftp.put(str(local_path), remote_full_path)

                logger.info(f"Successfully uploaded {remote_filename} to {account.host}")
                return True, f"Uploaded to {remote_full_path}"

            finally:
                try:
                    if 'sftp' in locals():
                        sftp.close()
                    transport.close()
                except Exception:
                    pass

        except Exception as e:
            logger.exception(f"SFTP upload failed for {local_file_path}")
            return False, f"Upload error: {str(e)}"

    def test_connection(self, account: SFTPAccount) -> Tuple[bool, str]:
        """Test SFTP connection."""
        if not self.available:
            return False, "SFTP not available (paramiko not installed)"

        try:
            transport = self.paramiko.Transport((account.host, account.port))
            transport.connect(username=account.username)

            # Try to create SFTP client
            sftp = self.paramiko.SFTPClient.from_transport(transport)

            # Test by listing current directory
            sftp.listdir('.')

            sftp.close()
            transport.close()

            logger.info(f"SFTP connection test successful for {account.host}")
            return True, "Connection successful"

        except Exception as e:
            logger.exception(f"SFTP connection test failed for {account.host}")
            return False, f"Connection failed: {str(e)}"

    def _ensure_remote_directory(self, sftp, remote_path: str) -> bool:
        """Ensure remote directory exists."""
        if not remote_path or remote_path in (".", "/"):
            return True

        try:
            # Try to change to directory
            sftp.chdir(remote_path)
            return True
        except Exception:
            # Directory doesn't exist, try to create it
            return self._create_remote_directory(sftp, remote_path)

    def _create_remote_directory(self, sftp, path: str) -> bool:
        """Create remote directory recursively."""
        try:
            if not path or path in (".", "/"):
                return True

            # Handle absolute vs relative paths
            is_absolute = path.startswith("/")
            parts = [p for p in path.split("/") if p]

            current_path = "/" if is_absolute else "."

            for part in parts:
                if current_path == "/":
                    current_path = f"/{part}"
                elif current_path == ".":
                    current_path = part
                else:
                    current_path = f"{current_path}/{part}"

                try:
                    sftp.chdir(current_path)
                except Exception:
                    try:
                        sftp.mkdir(current_path)
                        sftp.chdir(current_path)
                    except Exception as e:
                        logger.error(f"Failed to create remote directory {current_path}: {e}")
                        return False

            return True

        except Exception as e:
            logger.exception(f"Error creating remote directory {path}")
            return False

    def _join_remote_path(self, directory: str, filename: str) -> str:
        """Join remote directory and filename."""
        if not directory or directory == ".":
            return filename

        # Normalize path separators for remote systems (usually Unix-like)
        directory = directory.replace("\\", "/")
        return f"{directory.rstrip('/')}/{filename}"

    def list_remote_directory(
        self,
        account: SFTPAccount,
        remote_path: str = "."
    ) -> Tuple[bool, list, str]:
        """
        List files in remote directory.

        Returns:
            Tuple of (success, file_list, message)
        """
        if not self.available:
            return False, [], "SFTP not available"

        try:
            transport = self.paramiko.Transport((account.host, account.port))
            transport.connect(username=account.username)
            sftp = self.paramiko.SFTPClient.from_transport(transport)

            files = sftp.listdir(remote_path)

            sftp.close()
            transport.close()

            return True, files, "Directory listed successfully"

        except Exception as e:
            logger.exception(f"Error listing remote directory {remote_path}")
            return False, [], f"Error: {str(e)}"