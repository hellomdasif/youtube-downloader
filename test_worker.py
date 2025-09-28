#!/usr/bin/env python3
"""
Test script to manually trigger the worker and test download functionality.
"""

from app import create_app
from app.models import db, Video, Channel
from app.services.worker_service import WorkerService
import time

def test_worker():
    """Test the worker functionality."""
    app = create_app()

    with app.app_context():
        # Check current state
        videos = db.session.query(Video).all()
        pending = db.session.query(Video).filter(Video.status == 'pending').all()
        channel = db.session.query(Channel).first()

        print(f"📊 Database Status:")
        print(f"   Total videos: {len(videos)}")
        print(f"   Pending videos: {len(pending)}")

        if channel:
            print(f"   Channel downloads enabled: {channel.downloads_enabled}")
            print(f"   Channel active batch: {channel.active_batch}")

        if not pending:
            print("❌ No pending videos to process")
            return

        # Enable downloads on channel
        if channel and not channel.downloads_enabled:
            print("🔧 Enabling downloads on channel...")
            channel.downloads_enabled = True
            db.session.commit()

        # Try to start worker
        print("🚀 Starting worker...")
        worker = WorkerService()
        print(f"   Worker already running: {worker.is_running()}")

        started = worker.start_worker(force=True)
        print(f"   Worker started: {started}")

        if started:
            print("⏳ Waiting for worker to process videos...")
            for i in range(30):  # Wait up to 30 seconds
                time.sleep(1)

                # Check progress
                pending_now = db.session.query(Video).filter(Video.status == 'pending').count()
                in_progress = db.session.query(Video).filter(Video.status == 'in_progress').count()
                completed = db.session.query(Video).filter(Video.status.in_(['downloaded', 'uploaded'])).count()

                print(f"   Progress: {pending_now} pending, {in_progress} in progress, {completed} completed")

                if pending_now == 0 and in_progress == 0:
                    print("✅ All videos processed!")
                    break

                if not worker.is_running():
                    print("⚠️ Worker stopped")
                    break

            print(f"🔄 Final worker status: {worker.is_running()}")

        # Final status
        final_videos = db.session.query(Video).all()
        for video in final_videos:
            print(f"   📹 {video.video_id}: {video.status} - {video.message}")

if __name__ == "__main__":
    print("🧪 Worker Test")
    print("=" * 50)
    test_worker()