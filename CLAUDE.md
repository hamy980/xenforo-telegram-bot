# XenForo → Telegram Bot

Bot tự động gửi thông báo bài viết mới từ forum XenForo sang kênh/nhóm Telegram.

## Tech Stack
- Python 3.10+
- pyTelegramBotAPI (Telegram Bot)
- FastAPI + uvicorn (webhook server)
- httpx (XenForo API client)
- APScheduler (polling scheduler)
- sqlite3 (dedup tracking)
- PyYAML (config)

## Project Structure
```
xenforo-telegram-bot/
├── config.yaml           # Cấu hình (API keys qua .env)
├── .env.example          # Template cho secrets
├── bot.py                # Entry point, Telegram bot commands
├── webhook_server.py     # FastAPI server nhận XenForo webhook
├── poller.py             # Polling XenForo API cho thread mới
├── xenforo_client.py     # XenForo API client
├── telegram_sender.py    # Telegram message formatter + sender
├── dedup.py              # SQLite-based dedup tracking
├── requirements.txt      # Python dependencies
└── docs/
    ├── spec.md           # SPARC Phase 1: Specification
    ├── pseudocode.md      # SPARC Phase 2: Pseudocode
    └── architecture.md   # SPARC Phase 3: Architecture
```

## Mode
- **webhook**: XenForo 2.3+ push → bot server → Telegram (real-time)
- **polling**: Bot poll XenForo API → Telegram (fallback, any XF 2.x)
- **both**: Chạy cả hai

## SPARC Phase
- Phase 1 (Specification): COMPLETE
- Phase 2 (Pseudocode): COMPLETE
- Phase 3 (Architecture): COMPLETE
- Phase 4 (Refinement/Implementation): NEXT
- Phase 5 (Completion): PENDING