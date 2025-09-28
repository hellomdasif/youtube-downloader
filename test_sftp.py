#!/usr/bin/env python3

import paramiko
import traceback
import os

def test_sftp_upload():
    host = "72.60.99.46"
    port = 2222
    user = "ftpuser"
    local_file = "/Users/asif/Documents/Youtube-Downloader/KnowSparkz/test.mp4"
    remote_dir = "/upload/KnowSparkz"
    remote_file = "test.mp4"

    transport = None
    sftp = None

    try:
        print(f"Testing SFTP upload to {host}:{port} as {user}")
        print(f"Local file: {local_file} ({os.path.getsize(local_file)} bytes)")

        # Create transport
        print("Creating transport...")
        transport = paramiko.Transport((host, port))

        # Connect (no password = use SSH keys)
        print("Connecting...")
        transport.connect(username=user)
        print("✅ SSH connection successful")

        # Create SFTP client
        print("Creating SFTP client...")
        sftp = paramiko.SFTPClient.from_transport(transport)
        print("✅ SFTP client created successfully")

        # Test directory access
        print(f"Checking remote directory: {remote_dir}")
        try:
            sftp.chdir(remote_dir)
            print(f"✅ Directory {remote_dir} accessible")
        except Exception as e:
            print(f"❌ Directory access failed: {e}")
            # Try to create directory
            try:
                sftp.mkdir(remote_dir)
                sftp.chdir(remote_dir)
                print(f"✅ Created and accessed directory {remote_dir}")
            except Exception as e2:
                print(f"❌ Directory creation failed: {e2}")
                return False

        # Upload file
        print(f"Uploading {local_file} -> {remote_file}")
        sftp.put(local_file, remote_file)
        print("✅ File uploaded successfully")

        # Verify upload
        try:
            stat = sftp.stat(remote_file)
            print(f"✅ Remote file size: {stat.st_size} bytes")
            return True
        except Exception as e:
            print(f"❌ Upload verification failed: {e}")
            return False

    except Exception as e:
        print(f"❌ SFTP test failed: {e}")
        traceback.print_exc()
        return False
    finally:
        if sftp:
            sftp.close()
        if transport:
            transport.close()
        print("Connection closed")

if __name__ == "__main__":
    success = test_sftp_upload()
    print(f"\nTest result: {'SUCCESS' if success else 'FAILED'}")