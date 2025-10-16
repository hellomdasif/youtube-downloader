# app.py
"""
yt-dlp Manager — per-channel SFTP accounts + webhook + store files as <video_id>.mp4

Minimal changes over your original:
- Fetch is single-use (nonce) + PRG to avoid re-run on reload.
- New fetch cancels leftover pending items for the channel (marks them 'cancelled').
- Fetch creates a batch_id; worker only processes videos with batch_id == channel.active_batch.
- Worker is started lazily (only when needed after a user action).
All original features (SFTP, webhooks, UI) are preserved.
"""
import os
import threading
import time
import logging
import traceback
import json
import urllib.request
import uuid
from datetime import datetime
from flask import Flask, render_template_string, request, redirect, url_for
from sqlalchemy import (
    create_engine, Column, Integer, String, DateTime, Text, ForeignKey, func
)
from sqlalchemy.orm import declarative_base, sessionmaker, relationship
from yt_dlp import YoutubeDL

try:
    import paramiko
except Exception:
    paramiko = None

# ---------- CONFIG ----------
DB_PATH = "sqlite:///downloads.db"
WORKER_POLL_SEC = 1.0
BASE_OUTPUT_DIR = os.path.abspath("downloads")
LOG_PATH = os.path.abspath("app.log")
MAX_TITLE_LEN = 200
FLASK_PORT = 5050

os.makedirs(BASE_OUTPUT_DIR, exist_ok=True)

# ---------- LOGGING ----------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(LOG_PATH), logging.StreamHandler()],
)
logger = logging.getLogger("yt-dlp-manager")

# ---------- DB ----------
engine = create_engine(DB_PATH, connect_args={"check_same_thread": False}, echo=False)
Base = declarative_base()
SessionFactory = sessionmaker(bind=engine, expire_on_commit=False)

class SFTPAccount(Base):
    __tablename__ = "sftp_accounts"
    
    id = Column(Integer, primary_key=True)
    name = Column(String(200), nullable=False)  # friendly name
    host = Column(String(200), nullable=False)
    port = Column(Integer, nullable=True, default=22)
    username = Column(String(200), nullable=False)
    password = Column(String(1000), nullable=True)  # optional (can use agent)
    created_at = Column(DateTime, default=datetime.utcnow)

class Channel(Base):
    __tablename__ = "channels"

    id = Column(Integer, primary_key=True)
    name = Column(String(200))
    username = Column(String(200), nullable=True)
    source_url = Column(String(1000))
    output_path = Column(String(1000))
    created_at = Column(DateTime, default=datetime.utcnow)

    # fetch metadata
    last_fetch_count = Column(Integer, default=0)
    last_fetch_at = Column(DateTime, nullable=True)
    fetch_status = Column(String(50), default="idle")
    last_fetch_limit = Column(Integer, nullable=True)
    fetch_form_token = Column(String(128), nullable=True)  # single-use form token

    # active batch id: worker processes only videos whose batch_id matches this
    active_batch = Column(String(128), nullable=True)

    # downloads control
    downloads_enabled = Column(Integer, default=1)  # 1=enabled, 0=stopped

    # reference to SFTPAccount (optional)
    ftp_account_id = Column(Integer, ForeignKey("sftp_accounts.id"), nullable=True)
    ftp_account = relationship("SFTPAccount")

    # per-channel remote path + webhook
    sftp_remote_path = Column(String(1000), nullable=True)
    webhook_url = Column(String(2000), nullable=True)

    # toggles for optional features
    enable_sftp_upload = Column(Integer, default=1)  # 1=enabled, 0=disabled
    enable_webhook = Column(Integer, default=1)  # 1=enabled, 0=disabled

    videos = relationship("Video", back_populates="channel", cascade="all, delete-orphan")

class Video(Base):
    __tablename__ = "videos"
    
    id = Column(Integer, primary_key=True)
    channel_id = Column(Integer, ForeignKey("channels.id", ondelete="CASCADE"))
    video_id = Column(String(120), index=True)
    title = Column(String(1000))
    webpage_url = Column(String(1000))
    status = Column(String(50), default="pending")  # pending, in_progress, downloaded, uploaded, failed, cancelled
    message = Column(Text, default="")
    published_at = Column(String(50), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    added_at = Column(DateTime, default=datetime.utcnow)
    finished_at = Column(DateTime, nullable=True)
    
    # the fetch batch which created this video
    batch_id = Column(String(128), nullable=True)
    
    channel = relationship("Channel", back_populates="videos")

# create tables if missing
Base.metadata.create_all(engine)

# migration: add missing columns if DB was created earlier
def ensure_columns():
    """Safely add missing columns to existing tables"""
    conn = engine.raw_connection()
    cur = conn.cursor()
    try:
        # channels columns
        cur.execute("PRAGMA table_info(channels)")
        existing_cols = {row[1] for row in cur.fetchall()}
        required_channels = {
            "ftp_account_id": "ALTER TABLE channels ADD COLUMN ftp_account_id INTEGER",
            "sftp_remote_path": "ALTER TABLE channels ADD COLUMN sftp_remote_path VARCHAR(1000)",
            "webhook_url": "ALTER TABLE channels ADD COLUMN webhook_url VARCHAR(2000)",
            "last_fetch_limit": "ALTER TABLE channels ADD COLUMN last_fetch_limit INTEGER",
            "fetch_form_token": "ALTER TABLE channels ADD COLUMN fetch_form_token VARCHAR(128)",
            "active_batch": "ALTER TABLE channels ADD COLUMN active_batch VARCHAR(128)",
            "downloads_enabled": "ALTER TABLE channels ADD COLUMN downloads_enabled INTEGER DEFAULT 1",
            "last_fetch_count": "ALTER TABLE channels ADD COLUMN last_fetch_count INTEGER DEFAULT 0",
            "last_fetch_at": "ALTER TABLE channels ADD COLUMN last_fetch_at DATETIME",
            "fetch_status": "ALTER TABLE channels ADD COLUMN fetch_status VARCHAR(50) DEFAULT 'idle'",
            "enable_sftp_upload": "ALTER TABLE channels ADD COLUMN enable_sftp_upload INTEGER DEFAULT 1",
            "enable_webhook": "ALTER TABLE channels ADD COLUMN enable_webhook INTEGER DEFAULT 1",
        }
        for col_name, sql in required_channels.items():
            if col_name not in existing_cols:
                try:
                    logger.info("Adding missing column: %s", col_name)
                    cur.execute(sql)
                    conn.commit()
                    logger.info("Successfully added column: %s", col_name)
                except Exception as e:
                    logger.warning("Failed to add column %s: %s", col_name, e)
        # videos columns
        cur.execute("PRAGMA table_info(videos)")
        vcols = {row[1] for row in cur.fetchall()}
        required_video_cols = {
            "batch_id": "ALTER TABLE videos ADD COLUMN batch_id VARCHAR(128)",
            "added_at": "ALTER TABLE videos ADD COLUMN added_at DATETIME DEFAULT CURRENT_TIMESTAMP",
            "finished_at": "ALTER TABLE videos ADD COLUMN finished_at DATETIME"
        }
        for col_name, sql in required_video_cols.items():
            if col_name not in vcols:
                try:
                    logger.info("Adding missing video column: %s", col_name)
                    cur.execute(sql)
                    conn.commit()
                    logger.info("Successfully added video column: %s", col_name)
                except Exception as e:
                    logger.warning("Failed to add video column %s: %s", col_name, e)
        logger.info("Database migration check completed")
    except Exception as e:
        logger.exception("Database migration failed: %s", e)
    finally:
        cur.close()
        conn.close()

# Run migrations if needed
ensure_columns()

# ---------- TEMPLATES (unchanged except we inject the hidden fetch token and last_fetch_limit) ----------
INDEX_HTML = """
<!doctype html>
<html>
<head>
    <meta charset="utf-8">
    <title>yt-dlp Manager — Channels & SFTP Accounts</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.2/dist/css/bootstrap.min.css" rel="stylesheet">
</head>
<body>
    <div class="container py-4">
        <h2>Channels</h2>
        <form method="post" action="{{ url_for('channels_create') }}" class="mb-3">
            <div class="row g-1">
                <div class="col-sm-2"><input class="form-control" name="name" placeholder="Channel name" required></div>
                <div class="col-sm-4"><input class="form-control" name="source_url" placeholder="Channel/playlist URL" required></div>
                <div class="col-sm-2"><input class="form-control" name="output_path" placeholder="local folder (inside downloads)"></div>
                <div class="col-sm-2">
                    <select class="form-select" name="ftp_account_id">
                        <option value="">-- Select SFTP account (optional) --</option>
                        {% for a in accounts %}
                        <option value="{{ a.id }}">{{ a.name }} ({{ a.username }}@{{ a.host }})</option>
                        {% endfor %}
                    </select>
                </div>
                <div class="col-sm-2"><input class="form-control" name="sftp_remote_path" placeholder="Remote path (optional)"></div>
            </div>
            <div class="row g-1 mt-1">
                <div class="col-sm-3"><input class="form-control" name="webhook_url" placeholder="Webhook URL (per-channel)"></div>
                <div class="col-sm-1">
                    <div class="form-check mt-2">
                        <input class="form-check-input" type="checkbox" name="enable_sftp_upload" value="1" checked id="create_sftp_toggle">
                        <label class="form-check-label small" for="create_sftp_toggle">SFTP</label>
                    </div>
                </div>
                <div class="col-sm-1">
                    <div class="form-check mt-2">
                        <input class="form-check-input" type="checkbox" name="enable_webhook" value="1" checked id="create_webhook_toggle">
                        <label class="form-check-label small" for="create_webhook_toggle">Webhook</label>
                    </div>
                </div>
                <div class="col-sm-2"><button class="btn btn-primary w-100">Create channel</button></div>
            </div>
        </form>
        
        {% for c in channels %}
        <div class="card my-2">
            <div class="card-body">
                <h5>{{ c.name }}</h5>
                <div><strong>Source:</strong> {{ c.source_url }}</div>
                <div><strong>Local:</strong> {{ c.output_path }}</div>
                <div><strong>SFTP:</strong> 
                    {% if c.ftp_account %}{{ c.ftp_account.username }}@{{ c.ftp_account.host }} : {{ c.sftp_remote_path or '.' }}{% else %}-{% endif %}
                </div>
                <div><strong>Webhook:</strong> {{ c.webhook_url or '-' }}</div>
                <div class="mt-2">
                    <a class="btn btn-sm btn-outline-primary" href="{{ url_for('channel_view', channel_id=c.id) }}">Open</a>
                    <a class="btn btn-sm btn-outline-secondary" href="{{ url_for('channel_edit', channel_id=c.id) }}">Edit</a>
                    <form style="display:inline" method="post" action="{{ url_for('channels_fetch', channel_id=c.id) }}">
                        <!-- use last_fetch_limit if present; include single-use fetch token -->
                        <input type="hidden" name="limit" value="{{ c.last_fetch_limit or 50 }}">
                        <input type="hidden" name="fetch_token" value="{{ c.fetch_form_token or '' }}">
                        <button class="btn btn-sm btn-outline-success">Fetch top {{ c.last_fetch_limit or 50 }}</button>
                    </form>
                </div>
            </div>
        </div>
        {% else %}
        <p>No channels yet.</p>
        {% endfor %}
        
        <hr>
        <h3>SFTP Accounts</h3>
        <form method="post" action="{{ url_for('sftp_create') }}" class="mb-3">
            <div class="row g-1">
                <div class="col-sm-3"><input class="form-control" name="name" placeholder="Account name" required></div>
                <div class="col-sm-3"><input class="form-control" name="host" placeholder="host" required></div>
                <div class="col-sm-1"><input class="form-control" name="port" placeholder="22" value="22"></div>
                <div class="col-sm-2"><input class="form-control" name="username" placeholder="username" required></div>
                <div class="col-sm-3"><input class="form-control" name="password" placeholder="password (optional)"></div>
            </div>
            <div class="row g-1 mt-1">
                <div class="col-sm-10"></div>
                <div class="col-sm-2"><button class="btn btn-outline-primary w-100">Create SFTP account</button></div>
            </div>
        </form>
        
        <div>
            {% for a in accounts %}
            <div class="card my-2">
                <div class="card-body">
                    <h6>{{ a.name }}</h6>
                    <div>{{ a.username }}@{{ a.host }}:{{ a.port or 22 }}</div>
                    <div class="mt-2">
                        <a class="btn btn-sm btn-outline-secondary" href="{{ url_for('sftp_edit', account_id=a.id) }}">Edit</a>
                        <form style="display:inline" method="post" action="{{ url_for('sftp_delete', account_id=a.id) }}">
                            <button class="btn btn-sm btn-outline-danger">Delete</button>
                        </form>
                    </div>
                </div>
            </div>
            {% else %}
            <p>No SFTP accounts yet.</p>
            {% endfor %}
        </div>
        
        <hr>
        <small>Logs: <a href="/logs">/logs</a> — Health: <a href="/ping">/ping</a></small>
    </div>
</body>
</html>
"""

CHANNEL_HTML = """
<!doctype html>
<html>
<head>
    <meta charset="utf-8">
    <title>Channel {{ channel.name }}</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.2/dist/css/bootstrap.min.css" rel="stylesheet">
</head>
<body>
    <div class="container py-4">
        <a href="{{ url_for('index') }}" class="btn btn-link">← Back</a>
        <h3>{{ channel.name }}</h3>
        <p><strong>Source:</strong> {{ channel.source_url }}</p>
        <p><strong>Local folder:</strong> {{ channel.output_path }}</p>
        <p><strong>SFTP:</strong> 
            {% if channel.ftp_account %}{{ channel.ftp_account.username }}@{{ channel.ftp_account.host }}{% else %}-{% endif %} : {{ channel.sftp_remote_path or '.' }}
        </p>
        <p><strong>Webhook:</strong> {{ channel.webhook_url or '-' }} <span class="badge {% if channel.enable_webhook %}bg-success{% else %}bg-secondary{% endif %}">{{ 'Enabled' if channel.enable_webhook else 'Disabled' }}</span></p>
        <p><strong>SFTP Upload:</strong> <span class="badge {% if channel.enable_sftp_upload %}bg-success{% else %}bg-secondary{% endif %}">{{ 'Enabled' if channel.enable_sftp_upload else 'Disabled' }}</span></p>

        <div class="mb-3">
            <form method="post" action="{{ url_for('channels_fetch', channel_id=channel.id) }}" style="display:inline">
                <label class="form-label small text-muted me-2">Top N:</label>
                <input type="number" name="limit" value="{{ channel.last_fetch_limit or 50 }}" min="1" max="500" style="width:100px" class="form-control d-inline" />
                <input type="hidden" name="fetch_token" value="{{ channel.fetch_form_token or '' }}">
                <button class="btn btn-success btn-sm ms-2">Fetch top N</button>
            </form>
            
            <form method="post" action="{{ url_for('channel_clear', channel_id=channel.id) }}" style="display:inline" class="ms-2">
                <input type="hidden" name="delete_files" value="0">
                <button class="btn btn-outline-danger btn-sm">Clear statuses</button>
            </form>
            
            <form method="post" action="{{ url_for('channel_clear', channel_id=channel.id) }}" style="display:inline" class="ms-2">
                <input type="hidden" name="delete_files" value="1">
                <button class="btn btn-danger btn-sm">Clear + Delete files</button>
            </form>

            <a href="{{ url_for('channel_view', channel_id=channel.id) }}" class="btn btn-outline-info btn-sm ms-2">Refresh</a>
            
            {% if channel.downloads_enabled %}
            <form method="post" action="{{ url_for('channel_stop', channel_id=channel.id) }}" style="display:inline" class="ms-2">
                <button class="btn btn-warning btn-sm">Stop Downloads</button>
            </form>
            {% else %}
            <form method="post" action="{{ url_for('channel_start', channel_id=channel.id) }}" style="display:inline" class="ms-2">
                <button class="btn btn-success btn-sm">Start Downloads</button>
            </form>
            {% endif %}
            
            <a class="btn btn-sm btn-outline-secondary ms-2" href="{{ url_for('channel_edit', channel_id=channel.id) }}">Edit Channel</a>
        </div>
        
        <div class="mb-2">
            <strong>Fetch:</strong>
            <span class="badge bg-secondary">Status: {{ channel.fetch_status or 'idle' }}</span>
            <span class="badge bg-info">Discovered: {{ channel.last_fetch_count or 0 }}</span>
            <span class="text-muted">Last fetch: {{ channel.last_fetch_at or '-' }}</span>
            <span class="text-muted ms-2">Active batch: {{ channel.active_batch or '-' }}</span>
        </div>
        
        <div class="mb-2">
            <strong>Stats:</strong>
            <span class="badge bg-secondary">Total: {{ stats.total }}</span>
            <span class="badge bg-info">Pending: {{ stats.pending }}</span>
            <span class="badge bg-success">Uploaded: {{ stats.uploaded }}</span>
            <span class="badge bg-primary">Already Done: {{ stats.already_done }}</span>
            <span class="badge bg-warning text-dark">Failed: {{ stats.failed }}</span>
        </div>
        
        <table class="table table-sm">
            <thead><tr><th>#</th><th>ID</th><th>Title</th><th>Status</th><th>Message</th><th>Finished</th></tr></thead>
            <tbody>
                {% for v in videos %}
                <tr>
                    <td>{{ loop.index }}</td>
                    <td style="max-width:200px;word-break:break-all">{{ v.video_id }}</td>
                    <td style="max-width:600px;word-break:break-word">{{ v.title }}</td>
                    <td>{{ v.status }}</td>
                    <td style="max-width:300px;word-break:break-word">{{ v.message }}</td>
                    <td>{{ v.finished_at or '-' }}</td>
                </tr>
                {% endfor %}
            </tbody>
        </table>
    </div>
</body>
</html>
"""

EDIT_CHANNEL_HTML = """
<!doctype html>
<html>
<head>
    <meta charset="utf-8">
    <title>Edit Channel {{ channel.name }}</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.2/dist/css/bootstrap.min.css" rel="stylesheet">
</head>
<body>
    <div class="container py-4">
        <a href="{{ url_for('channel_view', channel_id=channel.id) }}" class="btn btn-link">← Back</a>
        <h3>Edit Channel</h3>
        <form method="post" action="{{ url_for('channel_update', channel_id=channel.id) }}">
            <div class="mb-3">
                <label class="form-label">Channel name</label>
                <input class="form-control" name="name" value="{{ channel.name }}" required>
            </div>
            <div class="mb-3">
                <label class="form-label">Source URL</label>
                <input class="form-control" name="source_url" value="{{ channel.source_url }}" required>
            </div>
            <div class="mb-3">
                <label class="form-label">Local output path</label>
                <input class="form-control" name="output_path" value="{{ channel.output_path }}">
            </div>
            <div class="mb-3">
                <label class="form-label">SFTP Account</label>
                <select class="form-select" name="ftp_account_id">
                    <option value="">-- No SFTP account --</option>
                    {% for a in accounts %}
                    <option value="{{ a.id }}" {% if channel.ftp_account_id == a.id %}selected{% endif %}>
                        {{ a.name }} ({{ a.username }}@{{ a.host }})
                    </option>
                    {% endfor %}
                </select>
            </div>
            <div class="mb-3">
                <label class="form-label">SFTP Remote path</label>
                <input class="form-control" name="sftp_remote_path" value="{{ channel.sftp_remote_path or '' }}">
            </div>
            <div class="mb-3">
                <label class="form-label">Webhook URL</label>
                <input class="form-control" name="webhook_url" value="{{ channel.webhook_url or '' }}">
            </div>
            <div class="mb-3">
                <div class="form-check">
                    <input class="form-check-input" type="checkbox" name="enable_sftp_upload" value="1" {% if channel.enable_sftp_upload %}checked{% endif %} id="edit_sftp_toggle">
                    <label class="form-check-label" for="edit_sftp_toggle">Enable SFTP Upload</label>
                </div>
            </div>
            <div class="mb-3">
                <div class="form-check">
                    <input class="form-check-input" type="checkbox" name="enable_webhook" value="1" {% if channel.enable_webhook %}checked{% endif %} id="edit_webhook_toggle">
                    <label class="form-check-label" for="edit_webhook_toggle">Enable Webhook Notifications</label>
                </div>
            </div>
            <button class="btn btn-primary">Update Channel</button>
        </form>
    </div>
</body>
</html>
"""

SFTP_EDIT_HTML = """
<!doctype html>
<html>
<head>
    <meta charset="utf-8">
    <title>Edit SFTP Account {{ account.name }}</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.2/dist/css/bootstrap.min.css" rel="stylesheet">
</head>
<body>
    <div class="container py-4">
        <a href="{{ url_for('index') }}" class="btn btn-link">← Back</a>
        <h3>Edit SFTP Account</h3>
        <form method="post" action="{{ url_for('sftp_update', account_id=account.id) }}">
            <div class="mb-3">
                <label class="form-label">Account name</label>
                <input class="form-control" name="name" value="{{ account.name }}" required>
            </div>
            <div class="mb-3">
                <label class="form-label">Host</label>
                <input class="form-control" name="host" value="{{ account.host }}" required>
            </div>
            <div class="mb-3">
                <label class="form-label">Port</label>
                <input class="form-control" name="port" value="{{ account.port or 22 }}">
            </div>
            <div class="mb-3">
                <label class="form-label">Username</label>
                <input class="form-control" name="username" value="{{ account.username }}" required>
            </div>
            <div class="mb-3">
                <label class="form-label">Password</label>
                <input class="form-control" name="password" placeholder="Leave blank to keep current password">
            </div>
            <button class="btn btn-primary">Update Account</button>
        </form>
    </div>
</body>
</html>
"""


# ---------- helpers ----------
def log_exception(exc: Exception):
    tb = traceback.format_exc()
    logger.error("Exception: %s\n%s", exc, tb)
    return tb

def truncate_title(title: str, limit=MAX_TITLE_LEN) -> str:
    if not title:
        return ""
    return title[:limit].strip()

def ensure_local_output_path(ch: Channel) -> str:
    out = ch.output_path or ch.name
    if os.path.isabs(out):
        path = out
    else:
        path = os.path.join(BASE_OUTPUT_DIR, out)
    os.makedirs(path, exist_ok=True)
    ch.output_path = path
    return path

# ---------- SFTP uploader (unchanged) ----------
def sftp_upload_file_account(account: SFTPAccount, remote_path_base: str, local_path: str, filename: str):
    if not paramiko:
        return False, "paramiko-not-installed"
    if not account:
        return False, "no-account"
    
    host = account.host
    port = int(account.port) if account.port else 22
    user = account.username or ""
    pwd = account.password or ""
    remote_base = remote_path_base or "."
    
    transport = None
    sftp = None
    try:
        logger.info("SFTP connecting %s:%s as %s", host, port, user)
        transport = paramiko.Transport((host, port))
        if pwd:
            transport.connect(username=user, password=pwd)
        else:
            transport.connect(username=user)
        
        sftp = paramiko.SFTPClient.from_transport(transport)
        
        # create/cd to remote_base
        remote_dir = (remote_base or ".").strip()
        
        def make_remote_dirs(sftp_client, path):
            if path in (".", ""):
                return True
            is_abs = path.startswith("/")
            parts = [p for p in path.split("/") if p != ""]
            cur = "/" if is_abs else "."
            for p in parts:
                cur = (cur.rstrip("/") + "/" + p) if cur != "." else p
                try:
                    sftp_client.chdir(cur)
                except IOError:
                    try:
                        sftp_client.mkdir(cur)
                        sftp_client.chdir(cur)
                    except Exception as e:
                        logger.exception("Failed to create remote dir %s: %s", cur, e)
                        return False
            return True
        
        try:
            sftp.chdir(remote_dir)
        except Exception:
            ok = make_remote_dirs(sftp, remote_dir)
            if not ok:
                # try removing leading slash
                if remote_dir.startswith("/"):
                    alt = remote_dir.lstrip("/")
                    ok2 = make_remote_dirs(sftp, alt)
                    if not ok2:
                        return False, f"cannot-mkdir-remote:{remote_dir}"
                    else:
                        sftp.chdir(alt)
                else:
                    return False, f"cannot-mkdir-remote:{remote_dir}"
        
        remote_final = os.path.join(sftp.getcwd(), filename).replace(os.path.sep, "/")
        logger.info("SFTP putting %s -> %s", local_path, remote_final)
        sftp.put(local_path, remote_final)
        return True, f"uploaded:{remote_final}"
        
    except Exception as e:
        logger.exception("SFTP upload failed")
        return False, f"sftp-error:{e}"
    finally:
        try:
            if sftp:
                sftp.close()
            if transport:
                transport.close()
        except Exception:
            pass

# ---------- webhook POST helper (unchanged) ----------
def post_webhook_url(webhook_url: str, title: str, filename: str):
    if not webhook_url:
        return False, "no-webhook"
    
    try:
        payload = {"title": title or "", "filename": filename}
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            webhook_url, data=data, 
            headers={"Content-Type": "application/json"}, 
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            status = resp.getcode()
            body = resp.read().decode(errors="ignore")
        logger.info("Webhook POSTed %s -> status=%s body=%s", filename, status, (body or "")[:200])
        return True, f"http{status}"
    except Exception as e:
        logger.exception("Webhook POST failed for %s", filename)
        return False, f"webhook-error:{e}"

# ---------- fetch logic: cancels leftovers, adds up to N new unique ones, assign batch_id ----------
def fetch_channel_videos(channel_id, limit=50, batch_id=None):
    session = SessionFactory()
    try:
        ch = session.query(Channel).get(channel_id)
        if not ch:
            logger.error("Fetch: channel %s not found", channel_id)
            return 0
        
        ch.fetch_status = "running"
        ch.last_fetch_at = datetime.utcnow()
        ch.last_fetch_limit = limit
        session.commit()
        
        # Cancel leftover pending items (mark them cancelled) for this channel
        try:
            cancelled = session.query(Video).filter(Video.channel_id == channel_id, Video.status == "pending").update({
                Video.status: "cancelled",
                Video.message: "superseded-by-new-fetch",
                Video.finished_at: datetime.utcnow(),
                Video.batch_id: None
            }, synchronize_session=False)
            if cancelled:
                logger.info("Fetch: cancelled %d leftover pending items for channel %s", cancelled, channel_id)
            session.commit()
        except Exception:
            logger.exception("Failed to cancel leftover pending items")
            session.rollback()
        
        # Use yt-dlp to list entries (flat)
        ydl_opts = {
            "skip_download": True,
            "quiet": True,
            "ignoreerrors": True,
            "extract_flat": "in_playlist"
        }
        
        with YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(ch.source_url, download=False)
        
        if not info:
            ch.fetch_status = "failed"
            session.commit()
            logger.error("Fetch: yt-dlp returned no info for %s", ch.source_url)
            return 0
        
        entries = info.get("entries", []) or []
        entries = [e for e in entries if e]
        
        processed = 0
        added = 0
        for e in entries:
            if processed >= limit:
                break

            vid = e.get("id") or e.get("video_id") or e.get("url")
            if not vid:
                continue

            processed += 1  # Count this video toward the limit regardless of duplicate status

            # Check if already downloaded/uploaded previously for this channel
            exists = session.query(Video).filter(
                Video.channel_id == channel_id,
                Video.video_id == vid,
                Video.status.in_(("downloaded", "uploaded"))
            ).first()
            if exists:
                # Update existing video with current batch_id and mark as already-done
                exists.batch_id = batch_id
                exists.status = "already-done" if exists.status == "uploaded" else exists.status
                exists.message = "already uploaded - skipped"
                added += 1
                continue

            # Determine webpage URL
            if e.get("webpage_url"):
                webpage = e.get("webpage_url")
            elif isinstance(e.get("url"), str) and e.get("url").startswith("http"):
                webpage = e.get("url")
            else:
                webpage = f"https://www.youtube.com/watch?v={vid}"

            title_raw = e.get("title") or vid
            title = truncate_title(title_raw, MAX_TITLE_LEN)

            v = Video(
                channel_id=channel_id,
                video_id=vid,
                title=title,
                webpage_url=webpage,
                published_at=e.get("upload_date") or e.get("release_date") or None,
                status="pending",
                batch_id=batch_id
            )
            session.add(v)
            added += 1
        
        session.commit()
        
        total = session.query(func.count(Video.id)).filter(Video.channel_id == channel_id).scalar()
        ch.last_fetch_count = total
        ch.last_fetch_at = datetime.utcnow()
        ch.fetch_status = "done" if added > 0 else "idle"
        session.commit()
        
        logger.info("Fetch: processed %d videos, added %d for channel %s (batch=%s total=%d)", processed, added, channel_id, batch_id, total)
        return added
        
    except Exception:
        logger.exception("Fetch error for channel %s", channel_id)
        try:
            ch = session.query(Channel).get(channel_id)
            if ch:
                ch.fetch_status = "failed"
                session.commit()
        except Exception:
            pass
        return 0
    finally:
        session.close()

# ---------- FLASK app & routes ----------
app = Flask(__name__)
app.secret_key = "please-change-this-secret"  # optional for flash messages

# Worker control (lazy start)
_worker_thread = None
_worker_lock = threading.Lock()

def worker_is_running():
    global _worker_thread
    return _worker_thread is not None and _worker_thread.is_alive()

def ensure_worker_running_if_needed():
    """
    Starts a worker if any channel has active_batch set and there are pending items
    for that active batch and downloads_enabled == 1.
    """
    global _worker_thread
    with _worker_lock:
        if worker_is_running():
            logger.debug("Worker already running")
            return
        session = SessionFactory()
        try:
            pending_for_active = session.query(func.count(Video.id)).join(Channel).filter(
                Video.status == "pending",
                Video.batch_id == Channel.active_batch,
                Channel.active_batch.isnot(None),
                Channel.downloads_enabled == 1
            ).scalar()
            if pending_for_active and pending_for_active > 0:
                stop_event = threading.Event()
                _worker_thread = threading.Thread(target=downloader_loop, args=(stop_event,), daemon=True)
                _worker_thread.start()
                logger.info("Worker lazy-started (pending active items=%d)", pending_for_active)
            else:
                logger.debug("No pending active batch items; worker not started")
        except Exception:
            logger.exception("ensure_worker_running_if_needed failed")
        finally:
            session.close()

@app.route("/")
def index():
    session = SessionFactory()
    try:
        channels = session.query(Channel).order_by(Channel.created_at.desc()).all()
        accounts = session.query(SFTPAccount).order_by(SFTPAccount.created_at.desc()).all()
        # generate fresh single-use tokens for forms (so reload won't re-submit)
        updated = False
        for ch in channels:
            ch.fetch_form_token = uuid.uuid4().hex
            updated = True
        if updated:
            session.commit()
        return render_template_string(INDEX_HTML, channels=channels, accounts=accounts)
    except Exception as e:
        logger.exception("Error in index route")
        return f"Database error: {e}", 500
    finally:
        session.close()

@app.route("/ping")
def ping():
    return "ok", 200

# --- SFTP accounts management (unchanged) ---
@app.route("/sftp/create", methods=["POST"])
def sftp_create():
    session = SessionFactory()
    try:
        name = request.form.get("name") or f"account-{int(time.time())}"
        host = request.form.get("host") or ""
        try:
            port = int(request.form.get("port") or 22)
        except Exception:
            port = 22
        username = request.form.get("username") or ""
        password = request.form.get("password") or None
        
        acc = SFTPAccount(name=name, host=host, port=port, username=username, password=password)
        session.add(acc)
        session.commit()
        logger.info("Created SFTP account %s", name)
        return redirect(url_for("index"))
    except Exception as e:
        logger.exception("Error creating SFTP account")
        return f"Error creating SFTP account: {e}", 500
    finally:
        session.close()

@app.route("/sftp/<int:account_id>/edit")
def sftp_edit(account_id):
    session = SessionFactory()
    try:
        acc = session.query(SFTPAccount).get(account_id)
        if not acc:
            return "Account not found", 404
        return render_template_string(SFTP_EDIT_HTML, account=acc)
    except Exception as e:
        logger.exception("Error in sftp_edit route")
        return f"Error: {e}", 500
    finally:
        session.close()

@app.route("/sftp/<int:account_id>/update", methods=["POST"])
def sftp_update(account_id):
    session = SessionFactory()
    try:
        acc = session.query(SFTPAccount).get(account_id)
        if not acc:
            return "Account not found", 404
        
        acc.name = request.form.get("name") or acc.name
        acc.host = request.form.get("host") or acc.host
        try:
            acc.port = int(request.form.get("port") or acc.port or 22)
        except Exception:
            acc.port = acc.port or 22
        acc.username = request.form.get("username") or acc.username
        
        pw = request.form.get("password")
        if pw and pw.strip() != "":
            acc.password = pw
        
        session.commit()
        logger.info("Updated SFTP account %s", acc.name)
        return redirect(url_for("index"))
    except Exception as e:
        logger.exception("Error updating SFTP account")
        return f"Error updating SFTP account: {e}", 500
    finally:
        session.close()

@app.route("/sftp/<int:account_id>/delete", methods=["POST"])
def sftp_delete(account_id):
    session = SessionFactory()
    try:
        acc = session.query(SFTPAccount).get(account_id)
        if acc:
            # ensure no channels reference this account (set to null)
            channels = session.query(Channel).filter(Channel.ftp_account_id == acc.id).all()
            for ch in channels:
                ch.ftp_account_id = None
            session.delete(acc)
            session.commit()
        return redirect(url_for("index"))
    except Exception as e:
        logger.exception("Error deleting SFTP account")
        return f"Error deleting SFTP account: {e}", 500
    finally:
        session.close()

# --- channels (create, view, edit, update) ---
@app.route("/channels/create", methods=["POST"])
def channels_create():
    session = SessionFactory()
    try:
        name = request.form.get("name") or f"Channel {int(time.time())}"
        source_url = request.form.get("source_url") or ""
        out = request.form.get("output_path") or name
        
        if os.path.isabs(out):
            out_path = out
        else:
            out_path = os.path.join(BASE_OUTPUT_DIR, out)
        
        os.makedirs(out_path, exist_ok=True)
        
        ftp_account_id = request.form.get("ftp_account_id") or None
        try:
            ftp_account_id = int(ftp_account_id) if ftp_account_id else None
        except Exception:
            ftp_account_id = None
        
        sftp_remote_path = request.form.get("sftp_remote_path") or None
        webhook_url = request.form.get("webhook_url") or None
        enable_sftp_upload = 1 if request.form.get("enable_sftp_upload") else 0
        enable_webhook = 1 if request.form.get("enable_webhook") else 0

        ch = Channel(
            name=name,
            source_url=source_url,
            output_path=out_path,
            ftp_account_id=ftp_account_id,
            sftp_remote_path=sftp_remote_path,
            webhook_url=webhook_url,
            downloads_enabled=1,
            enable_sftp_upload=enable_sftp_upload,
            enable_webhook=enable_webhook,
        )
        session.add(ch)
        session.commit()
        logger.info("Created channel %s id=%s", name, ch.id)
        return redirect(url_for("index"))
    except Exception as e:
        logger.exception("Error creating channel")
        return f"Error creating channel: {e}", 500
    finally:
        session.close()

@app.route("/channels/<int:channel_id>")
def channel_view(channel_id):
    session = SessionFactory()
    try:
        ch = session.query(Channel).get(channel_id)
        if not ch:
            return "Channel not found", 404
        
        # ensure single-use token exists
        if not ch.fetch_form_token:
            ch.fetch_form_token = uuid.uuid4().hex
            session.commit()
        
        videos = session.query(Video).filter(Video.channel_id == channel_id).order_by(Video.added_at.desc()).limit(500).all()
        
        total = session.query(func.count(Video.id)).filter(Video.channel_id == channel_id).scalar()
        pending = session.query(func.count(Video.id)).filter(Video.channel_id == channel_id, Video.status == "pending").scalar()
        uploaded = session.query(func.count(Video.id)).filter(Video.channel_id == channel_id, Video.status == "uploaded").scalar()
        failed = session.query(func.count(Video.id)).filter(Video.channel_id == channel_id, Video.status == "failed").scalar()
        already_done = session.query(func.count(Video.id)).filter(Video.channel_id == channel_id, Video.status == "already-done").scalar()

        stats = {"total": total, "pending": pending, "uploaded": uploaded, "failed": failed, "already_done": already_done}
        
        accounts = session.query(SFTPAccount).all()
        return render_template_string(CHANNEL_HTML, channel=ch, videos=videos, stats=stats, accounts=accounts)
    except Exception as e:
        logger.exception("Error in channel_view route")
        return f"Error: {e}", 500
    finally:
        session.close()

@app.route("/channels/<int:channel_id>/edit")
def channel_edit(channel_id):
    session = SessionFactory()
    try:
        ch = session.query(Channel).get(channel_id)
        accounts = session.query(SFTPAccount).order_by(SFTPAccount.created_at.desc()).all()
        if not ch:
            return "Channel not found", 404
        return render_template_string(EDIT_CHANNEL_HTML, channel=ch, accounts=accounts)
    except Exception as e:
        logger.exception("Error in channel_edit route")
        return f"Error: {e}", 500
    finally:
        session.close()

@app.route("/channels/<int:channel_id>/update", methods=["POST"])
def channel_update(channel_id):
    session = SessionFactory()
    try:
        ch = session.query(Channel).get(channel_id)
        if not ch:
            return "Channel not found", 404
        
        ch.name = request.form.get("name") or ch.name
        ch.source_url = request.form.get("source_url") or ch.source_url
        
        out = request.form.get("output_path") or ch.output_path or ch.name
        if os.path.isabs(out):
            ch.output_path = out
        else:
            ch.output_path = os.path.join(BASE_OUTPUT_DIR, out)
        
        os.makedirs(ch.output_path, exist_ok=True)
        
        ftp_account_id = request.form.get("ftp_account_id") or None
        try:
            ch.ftp_account_id = int(ftp_account_id) if ftp_account_id else None
        except Exception:
            ch.ftp_account_id = None
        
        ch.sftp_remote_path = request.form.get("sftp_remote_path") or ch.sftp_remote_path
        ch.webhook_url = request.form.get("webhook_url") or ch.webhook_url
        ch.enable_sftp_upload = 1 if request.form.get("enable_sftp_upload") else 0
        ch.enable_webhook = 1 if request.form.get("enable_webhook") else 0
        ch.downloads_enabled = 1

        session.commit()
        logger.info("Updated channel %s id=%s", ch.name, ch.id)
        return redirect(url_for("channel_view", channel_id=channel_id))
    except Exception as e:
        logger.exception("Error updating channel")
        return f"Error updating channel: {e}", 500
    finally:
        session.close()

# --- core change: fetch route uses single-use token + batch logic + cancel pending leftovers ---
@app.route("/channels/<int:channel_id>/fetch", methods=["POST"])
def channels_fetch(channel_id):
    try:
        limit_raw = request.form.get("limit")
        limit = int(limit_raw) if limit_raw and int(limit_raw) > 0 else 50
    except Exception:
        limit = 50
    
    form_token = request.form.get("fetch_token")
    session = SessionFactory()
    try:
        ch = session.query(Channel).get(channel_id)
        if not ch:
            logger.error("Fetch: channel not found %s", channel_id)
            return redirect(url_for("index"))
        
        # Validate single-use token: it must match stored token
        if not form_token or not ch.fetch_form_token or form_token != ch.fetch_form_token:
            logger.info("Fetch token missing/invalid for channel %s (token=%s stored=%s) - ignoring", channel_id, form_token, ch.fetch_form_token)
            return redirect(url_for("channel_view", channel_id=channel_id), code=303)
        
        # consume token and create batch_id
        batch_id = uuid.uuid4().hex
        ch.fetch_form_token = None
        ch.last_fetch_limit = limit
        ch.last_fetch_at = datetime.utcnow()
        ch.fetch_status = "running"
        ch.active_batch = batch_id
        session.commit()
    except Exception:
        logger.exception("channels_fetch token handling failed")
        session.close()
        return redirect(url_for("channel_view", channel_id=channel_id), code=303)
    finally:
        # close session before calling fetch_channel_videos which uses its own session
        try:
            session.close()
        except:
            pass
    
    # Now run fetch which will cancel leftover pending items and add up to N new unique videos assigned to batch_id
    added = fetch_channel_videos(channel_id, limit=limit, batch_id=batch_id)
    logger.info("channels_fetch added=%d for channel=%s batch=%s", added, channel_id, batch_id)
    
    # Enable downloads for the channel (user intent)
    ses2 = SessionFactory()
    try:
        ch2 = ses2.query(Channel).get(channel_id)
        if ch2:
            ch2.downloads_enabled = 1
            ses2.commit()
    except Exception:
        logger.exception("Failed to enable downloads after fetch")
    finally:
        ses2.close()
    
    # Lazy-start worker if there are pending items for active batch
    try:
        ensure_worker_running_if_needed()
    except Exception:
        logger.exception("Failed to ensure worker running after fetch")
    
    # Redirect with 303 to avoid browser re-POST on reload
    return redirect(url_for("channel_view", channel_id=channel_id), code=303)

@app.route("/channels/<int:channel_id>/clear", methods=["POST"])
def channel_clear(channel_id):
    session = SessionFactory()
    try:
        delete_files = int(request.form.get("delete_files", 0))
        ch = session.query(Channel).get(channel_id)
        if not ch:
            return "Channel not found", 404
        
        videos = session.query(Video).filter(Video.channel_id == channel_id).all()
        deleted = 0

        if delete_files:
            # Delete files and video records from database
            for v in videos:
                try:
                    for f in os.listdir(ch.output_path):
                        if not f.lower().endswith(".mp4"):
                            continue
                        if v.video_id in f or (v.title and v.title[:20] in f):
                            try:
                                os.remove(os.path.join(ch.output_path, f))
                                deleted += 1
                            except Exception:
                                pass
                except Exception:
                    logger.exception("Error while deleting files for channel %s", channel_id)

                # Delete video record from database
                session.delete(v)
        else:
            # Just reset status without deleting records
            for v in videos:
                v.status, v.message, v.finished_at = "pending", "", None
        
        session.commit()
        logger.info("Cleared channel %s: deleted_files=%d reset %d videos", channel_id, deleted, len(videos))
        return redirect(url_for("channel_view", channel_id=channel_id))
    except Exception as e:
        logger.exception("Error clearing channel")
        return f"Error clearing channel: {e}", 500
    finally:
        session.close()

@app.route("/channels/<int:channel_id>/stop", methods=["POST"])
def channel_stop(channel_id):
    session = SessionFactory()
    try:
        ch = session.query(Channel).get(channel_id)
        if not ch:
            return "Channel not found", 404
        
        ch.downloads_enabled = 0
        session.commit()
        logger.info("Stopped downloads for channel %s", channel_id)
        return redirect(url_for("channel_view", channel_id=channel_id))
    except Exception as e:
        logger.exception("Error stopping channel")
        return f"Error stopping channel: {e}", 500
    finally:
        session.close()

@app.route("/channels/<int:channel_id>/start", methods=["POST"])
def channel_start(channel_id):
    session = SessionFactory()
    try:
        ch = session.query(Channel).get(channel_id)
        if not ch:
            return "Channel not found", 404
        
        ch.downloads_enabled = 1
        session.commit()
        logger.info("Started downloads for channel %s", channel_id)
        ensure_worker_running_if_needed()
        return redirect(url_for("channel_view", channel_id=channel_id))
    except Exception as e:
        logger.exception("Error starting channel")
        return f"Error starting channel: {e}", 500
    finally:
        session.close()

@app.route("/logs")
def logs():
    try:
        if not os.path.exists(LOG_PATH):
            return "Log file not created yet.", 200
        with open(LOG_PATH, "r", encoding="utf-8", errors="ignore") as fh:
            lines = fh.readlines()[-500:]
        return "<pre>" + "".join(lines) + "</pre>"
    except Exception as e:
        tb = log_exception(e)
        return f"<pre>{tb}</pre>", 500

# ---------- background downloader (processes only items that match channel.active_batch) ----------
def downloader_loop(stop_event: threading.Event):
    logger.info("Worker started.")
    
    ydl_common = {
        "continuedl": True,
        "noplaylist": True,
        "quiet": True,
        "ignoreerrors": True,
        "format": "bestvideo+bestaudio/best",
        "merge_output_format": "mp4",
    }
    
    try:
        while not stop_event.is_set():
            session = SessionFactory()
            try:
                # Clean up: if a channel has active_batch set but there are no pending items for that batch, clear it
                active_channels = session.query(Channel).filter(Channel.active_batch.isnot(None)).all()
                for ch in active_channels:
                    cnt = session.query(func.count(Video.id)).filter(
                        Video.channel_id == ch.id,
                        Video.batch_id == ch.active_batch,
                        Video.status == "pending"
                    ).scalar()
                    if cnt == 0:
                        logger.info("Clearing active_batch for channel %s because batch %s has no pending items", ch.id, ch.active_batch)
                        ch.active_batch = None
                        session.commit()
                
                # pick oldest pending video that belongs to its channel's active_batch and channel downloads enabled
                v = session.query(Video).join(Channel).filter(
                    Video.status == "pending",
                    Video.batch_id == Channel.active_batch,
                    Channel.active_batch.isnot(None),
                    Channel.downloads_enabled == 1
                ).order_by(Video.added_at).first()
                
                if not v:
                    session.close()
                    logger.info("Worker: no pending videos in active batches - exiting.")
                    break
                
                ch = session.query(Channel).get(v.channel_id)
                if not ch:
                    v.status = "failed"
                    v.message = "channel-missing"
                    v.finished_at = datetime.utcnow()
                    session.commit()
                    session.close()
                    continue
                
                # ensure output path
                ensure_local_output_path(ch)
                
                # skip if file already exists
                target_name = f"{v.video_id}.mp4"
                target_path = os.path.join(ch.output_path, target_name)
                if os.path.exists(target_path):
                    v.status = "uploaded" if ch.ftp_account_id else "downloaded"
                    v.message = "exists-on-disk"
                    v.finished_at = datetime.utcnow()
                    session.commit()
                    logger.info("Skipping %s (exists): %s", v.video_id, target_path)
                    session.close()
                    continue
                
                # mark in progress
                v.status = "in_progress"
                v.message = "downloading"
                session.commit()
                
                outtmpl = os.path.join(ch.output_path, "%(id)s.%(ext)s")
                opts = dict(ydl_common)
                opts["outtmpl"] = outtmpl
                
                try:
                    logger.info("Downloading %s -> %s (batch=%s)", v.webpage_url, ch.output_path, v.batch_id)
                    with YoutubeDL(opts) as ydl:
                        info = ydl.extract_info(v.webpage_url, download=True)
                    
                    v.status = "downloaded"
                    v.message = "downloaded"
                    v.finished_at = datetime.utcnow()
                    session.commit()
                    logger.info("Downloaded: %s (id=%s)", info.get("title") or v.video_id, info.get("id") or v.video_id)
                    
                except Exception:
                    v.status = "failed"
                    v.message = "download-error"
                    v.finished_at = datetime.utcnow()
                    session.commit()
                    logger.exception("Failed to download %s", v.webpage_url)
                    session.close()
                    continue
                
                # downloaded file should be <id>.<ext> -> rename to <id>.mp4 if necessary
                downloaded_filename = f"{v.video_id}.mp4"
                local_path = os.path.join(ch.output_path, downloaded_filename)
                
                if not os.path.exists(local_path):
                    candidates = [f for f in os.listdir(ch.output_path) if f.lower().startswith(v.video_id.lower() + ".")]
                    found = None
                    for f in candidates:
                        if f.lower().startswith(v.video_id.lower()):
                            found = f
                            break
                    
                    if found:
                        src = os.path.join(ch.output_path, found)
                        dst = os.path.join(ch.output_path, downloaded_filename)
                        try:
                            if os.path.exists(dst):
                                os.remove(dst)
                            os.rename(src, dst)
                            local_path = dst
                        except Exception:
                            logger.exception("Failed to rename %s -> %s", src, dst)
                    else:
                        mp4s = [os.path.join(ch.output_path, f) for f in os.listdir(ch.output_path) if f.lower().endswith(".mp4")]
                        if mp4s:
                            local_path = max(mp4s, key=os.path.getsize)
                            downloaded_filename = os.path.basename(local_path)
                        else:
                            v.status = "failed"
                            v.message = "file-missing-after-download"
                            v.finished_at = datetime.utcnow()
                            session.commit()
                            session.close()
                            logger.error("Downloaded but file missing for %s", v.video_id)
                            continue
                
                # rename final file to VIDEOID.mp4 if not already that
                final_name = f"{v.video_id}.mp4"
                final_path = os.path.join(ch.output_path, final_name)
                try:
                    if os.path.abspath(local_path) != os.path.abspath(final_path):
                        if os.path.exists(final_path):
                            os.remove(final_path)
                        os.rename(local_path, final_path)
                    downloaded_filename = final_name
                    local_path = final_path
                except Exception:
                    logger.exception("Failed to ensure final filename for %s", v.video_id)
                
                # call webhook (per-channel) if enabled
                try:
                    if ch.enable_webhook:
                        okw, msgw = post_webhook_url(ch.webhook_url, v.title, downloaded_filename)
                        logger.info("Webhook result for %s: %s %s", downloaded_filename, okw, msgw)
                    else:
                        logger.info("Webhook disabled for channel %s - skipping notification", ch.id)
                except Exception:
                    logger.exception("Webhook call failed for %s", downloaded_filename)

                # attempt SFTP upload if account present and enabled
                uploaded = False
                upload_msg = "no-sftp"
                if ch.enable_sftp_upload and ch.ftp_account_id:
                    account = session.query(SFTPAccount).get(ch.ftp_account_id)
                    ok, upload_msg = sftp_upload_file_account(account, ch.sftp_remote_path, local_path, os.path.basename(local_path))
                    if ok:
                        uploaded = True
                elif not ch.enable_sftp_upload and ch.ftp_account_id:
                    upload_msg = "sftp-disabled"
                    logger.info("SFTP upload disabled for channel %s - keeping file locally", ch.id)
                
                if uploaded:
                    try:
                        os.remove(local_path)
                    except Exception:
                        logger.exception("Failed to remove local file %s", local_path)
                    
                    v.status = "uploaded"
                    v.message = upload_msg or "uploaded"
                    v.finished_at = datetime.utcnow()
                    session.commit()
                    logger.info("Uploaded %s -> %s:%s", downloaded_filename, ch.ftp_account.host if ch.ftp_account else "?", ch.sftp_remote_path)
                else:
                    v.status = "downloaded"
                    v.message = upload_msg
                    v.finished_at = datetime.utcnow()
                    session.commit()
                    logger.warning("Downloaded but not uploaded: %s (msg=%s)", local_path, upload_msg)
                
            except Exception:
                logger.exception("Worker outer exception")
            finally:
                session.close()
            
            if stop_event.is_set():
                break
            time.sleep(0.2)
    except Exception:
        logger.exception("Worker crashed unexpectedly")
    finally:
        logger.info("Worker loop exiting (auto-stop).")
        with _worker_lock:
            global _worker_thread
            _worker_thread = None

@app.route("/debug")
def debug_worker():
    """Debug endpoint to check worker and channel status"""
    session = SessionFactory()
    try:
        # Check worker status
        worker_running = worker_is_running()

        # Check channels and their status
        channels = session.query(Channel).all()
        channel_info = []

        for ch in channels:
            videos = session.query(Video).filter(Video.channel_id == ch.id).all()
            pending_count = len([v for v in videos if v.status == "pending"])
            active_batch_videos = [v for v in videos if v.batch_id == ch.active_batch and v.status == "pending"]

            channel_info.append({
                "id": ch.id,
                "name": ch.name,
                "downloads_enabled": ch.downloads_enabled,
                "active_batch": ch.active_batch,
                "total_videos": len(videos),
                "pending_videos": pending_count,
                "active_batch_pending": len(active_batch_videos)
            })

        # Check query that ensure_worker_running_if_needed uses
        pending_for_active = session.query(func.count(Video.id)).join(Channel).filter(
            Video.status == "pending",
            Video.batch_id == Channel.active_batch,
            Channel.active_batch.isnot(None),
            Channel.downloads_enabled == 1
        ).scalar()

        return {
            "worker_running": worker_running,
            "worker_thread_exists": _worker_thread is not None,
            "worker_thread_alive": _worker_thread.is_alive() if _worker_thread else False,
            "pending_for_active_query": pending_for_active,
            "channels": channel_info
        }
    finally:
        session.close()

# ---------- start (do NOT auto-start worker) ----------
if __name__ == "__main__":
    if paramiko is None:
        logger.warning("paramiko not installed — SFTP upload will not work. Install with: pip install paramiko")
    logger.info("Starting Flask app. Worker will be started lazily after user fetch/start actions.")
    app.run(debug=False, use_reloader=False, threaded=True, host="127.0.0.1", port=FLASK_PORT)
