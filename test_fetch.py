#!/usr/bin/env python3
"""
Test script to verify the fetch functionality works correctly.
"""

from app import create_app
from app.models import db, Channel
from app.services.youtube_service import YouTubeService

def test_fetch():
    """Test the fetch functionality."""
    app = create_app()

    with app.app_context():
        # Get the first channel
        channel = db.session.query(Channel).first()

        if not channel:
            print("❌ No channels found. Please add a channel first.")
            return

        print(f"🔍 Testing fetch for channel: {channel.name}")
        print(f"📺 Source URL: {channel.source_url}")

        # Test the YouTube service
        youtube_service = YouTubeService()

        try:
            # Fetch 3 videos as a test
            videos_added, batch_id = youtube_service.fetch_channel_videos(channel, limit=3)

            print(f"✅ Fetch completed!")
            print(f"   Videos added: {videos_added}")
            print(f"   Batch ID: {batch_id}")

            if videos_added > 0:
                print(f"✅ Success! Added {videos_added} new videos to process.")
                print("💡 Start the app with 'python run.py' to see them being downloaded.")
            else:
                print("ℹ️  No new videos found (may already be downloaded).")

        except Exception as e:
            print(f"❌ Fetch failed: {e}")
            import traceback
            traceback.print_exc()

if __name__ == "__main__":
    print("🧪 YouTube Fetch Test")
    print("=" * 50)
    test_fetch()