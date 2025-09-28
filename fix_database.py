#!/usr/bin/env python3
"""
Fix database compatibility between old and new schema.
This script handles column name mismatches.
"""

import sqlite3
from datetime import datetime
from pathlib import Path

def fix_database():
    """Fix database column name mismatches."""
    db_path = Path("downloads.db")

    if not db_path.exists():
        print("❌ Database file not found.")
        return False

    print("🔄 Fixing database schema compatibility...")

    # Backup database
    backup_path = f"downloads_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    import shutil
    shutil.copy2(db_path, backup_path)
    print(f"✅ Database backed up to: {backup_path}")

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    try:
        # Check current video table schema
        cursor.execute("PRAGMA table_info(videos)")
        video_columns = {row[1]: row for row in cursor.fetchall()}

        print(f"Current videos table columns: {list(video_columns.keys())}")

        # Fix videos table: rename added_at to created_at if needed
        if 'added_at' in video_columns and 'created_at' not in video_columns:
            print("🔄 Renaming videos.added_at to videos.created_at...")

            # SQLite doesn't support column rename directly, so we need to:
            # 1. Create new table with correct schema
            # 2. Copy data
            # 3. Drop old table
            # 4. Rename new table

            # Create new videos table with correct schema
            cursor.execute("""
                CREATE TABLE videos_new (
                    id INTEGER PRIMARY KEY,
                    channel_id INTEGER NOT NULL,
                    video_id VARCHAR(120) NOT NULL,
                    title VARCHAR(1000),
                    webpage_url VARCHAR(1000),
                    status VARCHAR(50) DEFAULT 'pending' NOT NULL,
                    message TEXT DEFAULT '',
                    published_at VARCHAR(50),
                    created_at DATETIME NOT NULL,
                    updated_at DATETIME,
                    finished_at DATETIME,
                    batch_id VARCHAR(128),
                    FOREIGN KEY(channel_id) REFERENCES channels (id) ON DELETE CASCADE
                )
            """)

            # Copy data from old to new table
            cursor.execute("""
                INSERT INTO videos_new (
                    id, channel_id, video_id, title, webpage_url, status, message,
                    published_at, created_at, updated_at, finished_at, batch_id
                )
                SELECT
                    id, channel_id, video_id, title, webpage_url, status, message,
                    published_at, added_at, updated_at, finished_at, batch_id
                FROM videos
            """)

            # Create indexes
            cursor.execute("CREATE INDEX ix_videos_new_video_id ON videos_new (video_id)")
            cursor.execute("CREATE INDEX ix_videos_new_batch_id ON videos_new (batch_id)")
            cursor.execute("CREATE INDEX ix_videos_new_channel_status ON videos_new (channel_id, status)")
            cursor.execute("CREATE INDEX ix_videos_new_batch_status ON videos_new (batch_id, status)")

            # Drop old table and rename new one
            cursor.execute("DROP TABLE videos")
            cursor.execute("ALTER TABLE videos_new RENAME TO videos")

            print("✅ Videos table schema fixed")

        conn.commit()
        print("✅ Database schema fix completed successfully!")
        return True

    except Exception as e:
        print(f"❌ Schema fix failed: {e}")
        conn.rollback()
        import traceback
        traceback.print_exc()
        return False
    finally:
        conn.close()

if __name__ == "__main__":
    print("🔧 Database Schema Fix Tool")
    print("=" * 50)

    success = fix_database()
    if success:
        print("\n🚀 Schema fix complete! You can now run the application.")
    else:
        print("\n❌ Schema fix failed. Check the error messages above.")