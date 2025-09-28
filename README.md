# YouTube Downloader Manager

A professional, secure web application for managing YouTube video downloads with SFTP upload capabilities and webhook notifications.

## ✨ Features

- **Web Interface**: Clean, Bootstrap-based UI for easy management
- **Multi-Channel Support**: Manage multiple YouTube channels/playlists
- **Batch Processing**: Secure batch system with single-use tokens
- **SFTP Upload**: Automatic upload to remote servers after download
- **Webhook Notifications**: Real-time notifications when videos are processed
- **Background Worker**: Efficient background processing with automatic lifecycle management
- **Security**: Input validation, CSRF protection, rate limiting, and secure headers
- **API**: RESTful API for programmatic access
- **Logging**: Comprehensive logging with web viewer

## 🔒 Security Improvements

This refactored version addresses numerous security issues from the original:

- ✅ Secure secret key generation
- ✅ Input validation and sanitization
- ✅ CSRF protection with single-use tokens
- ✅ Rate limiting
- ✅ Secure password hashing
- ✅ Security headers (CSP, X-Frame-Options, etc.)
- ✅ SQL injection prevention
- ✅ Path traversal protection

## 🏗️ Architecture

```
├── app/
│   ├── models/          # Database models
│   ├── routes/          # Blueprint route handlers
│   ├── services/        # Business logic services
│   ├── templates/       # Jinja2 templates
│   └── utils/           # Utilities (logging, validation, security)
├── config/              # Configuration management
├── migrations/          # Database migrations (auto-generated)
└── tests/               # Test suite
```

## 🚀 Quick Start

### 1. Environment Setup

```bash
# Clone/download the project
cd Youtube-Downloader

# Create virtual environment
python3 -m venv venv
source venv/bin/activate  # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt
```

### 2. Configuration

```bash
# Copy environment template
cp .env.example .env

# Edit .env with your settings
nano .env
```

### 3. Database Setup

```bash
# Initialize database
python run.py
# Database tables will be created automatically on first run
```

### 4. Run Application

```bash
# Development
python run.py

# Production
FLASK_ENV=production python run.py
```

Visit `http://localhost:5050` to access the web interface.

## 📋 Usage

### Web Interface

1. **Add Channels**: Enter YouTube channel or playlist URLs
2. **Configure SFTP**: Set up remote servers for automatic uploads
3. **Fetch Videos**: Discover new videos with configurable limits
4. **Monitor Progress**: Track download status in real-time
5. **View Logs**: Access application logs through the web interface

### API Usage

```bash
# Get all channels
curl http://localhost:5050/api/channels

# Create a channel
curl -X POST http://localhost:5050/api/channels \
  -H "Content-Type: application/json" \
  -d '{"name": "My Channel", "source_url": "https://youtube.com/@example"}'

# Fetch videos for a channel
curl -X POST http://localhost:5050/api/channels/1/fetch \
  -H "Content-Type: application/json" \
  -d '{"limit": 10}'

# Get application statistics
curl http://localhost:5050/api/stats
```

## ⚙️ Configuration

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `FLASK_ENV` | `development` | Environment (development/production) |
| `FLASK_PORT` | `5050` | Web server port |
| `SECRET_KEY` | *auto-generated* | Flask secret key |
| `DATABASE_URL` | `sqlite:///downloads.db` | Database connection string |
| `BASE_OUTPUT_DIR` | `downloads` | Base directory for downloads |
| `LOG_LEVEL` | `INFO` | Logging level |

### SFTP Configuration

Configure SFTP accounts in the web interface:

1. Go to Dashboard → SFTP Accounts
2. Add server details (host, port, username, password)
3. Test connection before saving
4. Assign to channels for automatic uploads

### Webhook Configuration

Set webhook URLs per channel to receive notifications:

```json
{
  "event": "video_processed",
  "status": "downloaded",
  "video": {
    "id": "video_id",
    "title": "Video Title",
    "filename": "video_id.mp4",
    "url": "https://www.youtube.com/watch?v=video_id"
  },
  "channel": {"name": "Channel Name"},
  "timestamp": "2023-12-01T12:00:00Z"
}
```

## 🔧 Development

### Project Structure

- **Models**: SQLAlchemy ORM models with proper relationships
- **Services**: Business logic separated from routes
- **Routes**: Flask blueprints for modular routing
- **Templates**: Responsive Bootstrap UI
- **Utils**: Validation, security, and logging utilities

### Running Tests

```bash
# Install test dependencies
pip install pytest pytest-flask

# Run tests
pytest tests/
```

### Code Quality

```bash
# Install development tools
pip install black flake8

# Format code
black app/ config/ tests/

# Lint code
flake8 app/ config/ tests/
```

## 📦 Dependencies

- **Flask**: Web framework
- **SQLAlchemy**: Database ORM
- **yt-dlp**: YouTube video downloading
- **paramiko**: SFTP functionality
- **Flask-Limiter**: Rate limiting

## 🔄 Migration from Original

If migrating from the original `app.py`:

1. **Backup your data**: Copy `downloads.db` and `downloads/` folder
2. **Install new version**: Follow setup instructions above
3. **Database migration**: The new version will automatically migrate the existing database schema
4. **Configuration**: Review and update settings in `.env`
5. **Test functionality**: Verify channels and downloads work correctly

## 📝 Changelog

### v2.0.0 (Refactored Version)

- ✨ **New**: Modular architecture with proper separation of concerns
- ✨ **New**: Comprehensive security improvements
- ✨ **New**: RESTful API with proper error handling
- ✨ **New**: Professional web interface with Bootstrap
- ✨ **New**: Configuration management with environment variables
- ✨ **New**: Enhanced logging and monitoring
- 🔧 **Improved**: Database models with proper relationships
- 🔧 **Improved**: Background worker with better lifecycle management
- 🔧 **Improved**: Error handling and user feedback
- 🛡️ **Security**: Multiple security vulnerabilities fixed

## 📄 License

This project is for educational and personal use. Respect YouTube's terms of service and copyright laws.

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests if applicable
5. Submit a pull request

## 📞 Support

- Check the logs at `/logs` in the web interface
- Review configuration in `.env`
- Ensure all dependencies are installed
- Verify YouTube URLs are accessible

For issues related to specific YouTube videos or channels, check the yt-dlp documentation.