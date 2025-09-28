#!/usr/bin/env python3
"""
Simple test to download one video directly without the worker.
"""

from app import create_app
from app.models import db, Video, Channel
from app.services.youtube_service import YouTubeService
from pathlib import Path

def simple_test():
    """Test downloading one video directly."""
    app = create_app()

    with app.app_context():
        # Get first pending video
        video = db.session.query(Video).filter(Video.status == 'pending').first()

        if not video:
            print("❌ No pending videos found")
            return

        print(f"📹 Testing download of video: {video.video_id}")
        print(f"   Title: {video.title}")
        print(f"   URL: {video.webpage_url}")

        # Get channel
        channel = video.channel
        if not channel:
            print("❌ No channel found")
            return

        print(f"📺 Channel: {channel.name}")
        print(f"   Output path: {channel.output_path}")

        # Try to download
        print("⬇️ Starting download...")
        youtube_service = YouTubeService()

        success, message, local_file = youtube_service.download_video(
            video, channel.output_path
        )

        print(f"✅ Download result: {success}")
        print(f"   Message: {message}")
        print(f"   Local file: {local_file}")

        if success and local_file:
            file_path = Path(local_file)
            if file_path.exists():
                file_size = file_path.stat().st_size
                print(f"   File size: {file_size:,} bytes")
            else:
                print("   ⚠️ File not found on disk")

if __name__ == "__main__":
    print("🧪 Simple Download Test")
    print("=" * 50)
    simple_test()