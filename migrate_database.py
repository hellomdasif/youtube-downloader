#!/usr/bin/env python3
"""
Database migration script to update existing database to new schema.
This script will add missing columns to your existing database.
"""

import os
import sqlite3
from datetime import datetime
from pathlib import Path

def migrate_database():
    """Migrate existing database to new schema."""
    db_path = Path("downloads.db")

    if not db_path.exists():
        print("❌ Database file not found. Creating new database...")
        return False

    print("🔄 Migrating existing database to new schema...")

    # Backup original database
    backup_path = f"downloads_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
    import shutil
    shutil.copy2(db_path, backup_path)
    print(f"✅ Database backed up to: {backup_path}")

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    try:
        # Check current schema
        cursor.execute("PRAGMA table_info(channels)")
        channel_columns = {row[1] for row in cursor.fetchall()}

        cursor.execute("PRAGMA table_info(videos)")
        video_columns = {row[1] for row in cursor.fetchall()}

        cursor.execute("PRAGMA table_info(sftp_accounts)")
        sftp_columns = {row[1] for row in cursor.fetchall()}

        print(f"Current channels columns: {sorted(channel_columns)}")
        print(f"Current videos columns: {sorted(video_columns)}")
        print(f"Current SFTP columns: {sorted(sftp_columns)}")

        # Add missing columns (SQLite doesn't support CURRENT_TIMESTAMP in ALTER TABLE)
        migrations = []

        # Channels table migrations
        if 'updated_at' not in channel_columns:
            migrations.append("ALTER TABLE channels ADD COLUMN updated_at DATETIME")

        # Videos table migrations
        if 'updated_at' not in video_columns:
            migrations.append("ALTER TABLE videos ADD COLUMN updated_at DATETIME")

        # SFTP accounts table migrations
        if 'updated_at' not in sftp_columns:
            migrations.append("ALTER TABLE sftp_accounts ADD COLUMN updated_at DATETIME")

        if '_password_hash' not in sftp_columns:
            migrations.append("ALTER TABLE sftp_accounts ADD COLUMN _password_hash VARCHAR(255)")

        # Execute migrations
        for migration in migrations:
            print(f"Executing: {migration}")
            cursor.execute(migration)

        # Migrate passwords to hashed format (if there are any)
        if '_password_hash' not in sftp_columns:
            cursor.execute("SELECT id, password FROM sftp_accounts WHERE password IS NOT NULL")
            accounts_with_passwords = cursor.fetchall()

            if accounts_with_passwords:
                print(f"Found {len(accounts_with_passwords)} SFTP accounts with passwords")
                print("⚠️  Passwords will be cleared for security. Please re-enter them in the web interface.")

                # Clear old password field (we can't safely migrate plaintext passwords)
                cursor.execute("UPDATE sftp_accounts SET password = NULL")

        # Update all existing records with current timestamp for updated_at
        current_time = datetime.utcnow().isoformat()

        if 'updated_at' not in channel_columns:
            cursor.execute("UPDATE channels SET updated_at = ? WHERE updated_at IS NULL", (current_time,))

        if 'updated_at' not in video_columns:
            cursor.execute("UPDATE videos SET updated_at = ? WHERE updated_at IS NULL", (current_time,))

        if 'updated_at' not in sftp_columns:
            cursor.execute("UPDATE sftp_accounts SET updated_at = ? WHERE updated_at IS NULL", (current_time,))

        conn.commit()
        print("✅ Database migration completed successfully!")

        # Verify new schema
        cursor.execute("PRAGMA table_info(channels)")
        new_channel_columns = {row[1] for row in cursor.fetchall()}
        print(f"New channels columns: {sorted(new_channel_columns)}")

        return True

    except Exception as e:
        print(f"❌ Migration failed: {e}")
        conn.rollback()
        return False
    finally:
        conn.close()

def create_fresh_database():
    """Create a fresh database with new schema."""
    print("🔄 Creating fresh database with new schema...")

    from app import create_app
    from app.models import db

    app = create_app()
    with app.app_context():
        db.create_all()
        print("✅ Fresh database created successfully!")

if __name__ == "__main__":
    print("🔧 Database Migration Tool")
    print("=" * 50)

    if Path("downloads.db").exists():
        success = migrate_database()
        if not success:
            print("\n❌ Migration failed. You may need to create a fresh database.")
            print("Your data has been backed up. Check the backup file.")
    else:
        create_fresh_database()

    print("\n🚀 Migration complete! You can now run the application.")