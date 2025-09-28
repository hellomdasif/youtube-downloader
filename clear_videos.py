#!/usr/bin/env python3
"""
Clear all existing videos to start fresh.
Only channels and SFTP accounts will remain.
"""

import sqlite3
from pathlib import Path

def clear_videos():
    """Clear all videos from the database."""
    db_path = Path("downloads.db")

    if not db_path.exists():
        print("❌ Database file not found.")
        return

    print("🧹 Clearing all existing videos to start fresh...")

    # Backup database
    from datetime import datetime
    backup_path = f"downloads_backup_cleared_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    import shutil
    shutil.copy2(db_path, backup_path)
    print(f"✅ Database backed up to: {backup_path}")

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    try:
        # Count existing videos
        cursor.execute("SELECT COUNT(*) FROM videos")
        video_count = cursor.fetchone()[0]

        if video_count == 0:
            print("ℹ️  No videos found in database. Already clean!")
            return

        print(f"📹 Found {video_count} existing videos")

        # Clear all videos
        cursor.execute("DELETE FROM videos")

        # Reset channel batch info
        cursor.execute("""
            UPDATE channels SET
                active_batch = NULL,
                fetch_status = 'idle',
                last_fetch_count = 0
        """)

        conn.commit()
        print(f"✅ Cleared {video_count} videos from database")
        print("✅ Reset channel fetch status")
        print("✅ Database is now clean and ready for fresh fetches!")

    except Exception as e:
        print(f"❌ Error clearing videos: {e}")
        conn.rollback()
    finally:
        conn.close()

if __name__ == "__main__":
    print("🧹 Video Database Cleaner")
    print("=" * 50)
    clear_videos()
    print("\n🚀 Now you can start fresh with 'python run.py'")
    print("💡 Fetch videos to see the complete workflow in action!")