# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Development Setup

This is a Python Flask application for YouTube video downloading and management. The project uses a virtual environment with Python 3.13.

### Environment Setup
```bash
# Activate virtual environment (if using the existing one)
source venv/bin/activate

# Install dependencies (main packages are already installed)
pip install flask sqlalchemy yt-dlp paramiko

# Run the application
python3 app.py
```

The application runs on `http://127.0.0.1:5050` by default.

### Key Dependencies
- **Flask**: Web framework for the management interface
- **SQLAlchemy**: ORM for database operations (SQLite)
- **yt-dlp**: YouTube video downloading library
- **paramiko**: SFTP upload functionality (optional)

## Architecture Overview

### Core Components

**Database Layer (`sqlite:///downloads.db`)**
- `SFTPAccount`: Remote server credentials for uploading
- `Channel`: YouTube channels/playlists to monitor
- `Video`: Individual video download tasks with status tracking

**Application Flow**
1. Users add channels through the web interface
2. Fetch operations discover new videos using yt-dlp and create Video records
3. A background worker thread processes pending videos
4. Downloaded videos are optionally uploaded via SFTP and webhooks are triggered

**Batch Processing System**
- Each fetch operation creates a unique `batch_id`
- Only videos from the channel's active batch are processed by workers
- This prevents processing of stale/cancelled fetch requests
- Single-use fetch tokens prevent accidental duplicate submissions

### Key Design Patterns

**Lazy Worker Management**
- Background worker threads are started only when needed
- Workers automatically exit when no pending work remains
- `ensure_worker_running_if_needed()` manages worker lifecycle

**File Naming Convention**
- All downloaded videos are renamed to `{video_id}.mp4` format
- This ensures consistent naming regardless of original file extension

**Status Flow**
- `pending` → `in_progress` → `downloaded` OR `uploaded`
- Failed downloads are marked as `failed`
- Cancelled items (from superseded fetches) are marked as `cancelled`

### Database Migration System

The app includes automatic column addition for database schema updates via `ensure_columns()`. This allows the SQLite database to evolve without manual intervention.

### Configuration

Key configuration constants in `app.py`:
- `FLASK_PORT = 5050`: Web interface port
- `BASE_OUTPUT_DIR = "downloads"`: Local download directory
- `WORKER_POLL_SEC = 1.0`: Worker polling interval
- `MAX_TITLE_LEN = 200`: Title truncation limit

### SFTP Integration

Optional SFTP upload functionality:
- Per-channel SFTP account assignment
- Automatic remote directory creation
- Files are deleted locally after successful upload
- Upload failures leave files in local storage

### Webhook Integration

Per-channel webhook notifications with JSON payload:
```json
{
  "title": "Video Title",
  "filename": "video_id.mp4"
}
```

## Database Operations

The application uses SQLAlchemy sessions with proper cleanup. When modifying database code:
- Always use try/finally blocks with `session.close()`
- Handle migrations through `ensure_columns()` function
- Video status should follow the defined flow pattern

## Worker Thread Management

The background worker processes videos sequentially:
- Only processes videos where `batch_id` matches channel's `active_batch`
- Automatically cleans up completed batches
- Uses `downloads_enabled` flag for per-channel control
- Thread-safe implementation with proper locking