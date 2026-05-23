# SPARC Phase 3 — Architecture: XenForo → Telegram Bot

## Bounded Contexts

| Context | Trách nhiệm | Module |
|---------|-------------|--------|
| **Ingestion** | Nhận dữ liệu thread mới từ XenForo (webhook + polling) | `webhook_server.py`, `poller.py` |
| **Transformation** | Parse & format thread data thành Telegram message | `xenforo_client.py` (parse), `telegram_sender.py` (format) |
| **Delivery** | Gửi message đến Telegram, retry logic | `telegram_sender.py` |
| **Dedup** | Theo dõi đã gửi, chống trùng lặp | `dedup.py` |
| **Configuration** | Load & validate config, secrets | `bot.py` (load_config) |
| **Admin** | Telegram bot commands | `bot.py` (handlers) |

## API Contracts

### XenForo Webhook → Bot (Inbound)

```
POST /webhook/xenforo
Headers:
  XF-Webhook-Secret: <secret>
  xf-webhook-event: thread_insert | post_insert
  xf-content-type: thread | post
  Content-Type: application/json

Body:
{
  "content_type": "thread",
  "event": "insert",
  "content_id": 12345,
  "data": {
    "thread_id": 12345,
    "title": "...",
    "node_id": 5,
    "username": "...",
    "view_url": "https://...",
    "post_date": 1700000000,
    "discussion_state": "visible",
    "FirstPost": { "message": "..." },
    "Forum": { "title": "..." },
    ...
  }
}

Response:
{ "status": "sent" | "ignored" | "error", "content_id"?: string, "reason"?: string }
```

### Bot → Telegram (Outbound)

```
POST https://api.telegram.org/bot{token}/sendMessage
Body:
{
  "chat_id": "@channel_name" | "-100XXXXXXXXXX",
  "text": "<b>📌 Title</b>\n<i>by Author</i> · Forum\n\nexcerpt...\n\n🔗 <a href=\"url\">Đọc tiếp</a>",
  "parse_mode": "HTML",
  "reply_markup": {
    "inline_keyboard": [[{"text": "🔗 Đọc trên diễn đàn", "url": "https://..."}]]
  }
}

Response: { "ok": true, "result": { "message_id": 42, ... } }
```

### Bot → XenForo API (Polling)

```
GET /api/threads/?order=post_date&direction=desc&page=1
Headers: XF-Api-Key: <key>
Response: { "threads": [...] }

GET /api/forums/{id}/threads?order=post_date&direction=desc&page=1
Headers: XF-Api-Key: <key>
Response: { "threads": [...] }
```

## Dependency Graph

```
bot.py → config.yaml → .env
  ├── XenForoClient (httpx)
  ├── TelegramSender (pyTelegramBotAPI)
  ├── DedupTracker (sqlite3)
  ├── WebhookServer (FastAPI + uvicorn)
  └── Poller (APScheduler)
```

Không có circular dependency. Mọi module đều phụ thuộc vào config và giao tiếp qua interfaces rõ ràng.

## Security Architecture

- **Secrets**: API keys, bot token, webhook secret → `.env` file, không commit
- **Webhook auth**: Mọi inbound request phải có `XF-Webhook-Secret` header khớp với config
- **Bot commands**: Chỉ respond trong `chat_id` đã config (admin-only)
- **DB**: SQLite file local, không remote access

## Error Handling Strategy

| Error | Strategy |
|-------|----------|
| Telegram 429 Rate Limit | Retry sau `retry_after` seconds |
| Telegram 5xx | Exponential backoff, 3 attempts |
| Network error | Exponential backoff, 3 attempts |
| Invalid webhook secret | Return 401, log warning |
| Missing payload fields | Use fallback values ("Unknown", "Untitled") |
| DB locked | Retry với short timeout |
| XenForo API error | Log error, skip this poll cycle |

## Data Model (SQLite)

```sql
CREATE TABLE sent_items (
    content_id TEXT PRIMARY KEY,   -- "thread_{id}" or "post_{id}"
    content_type TEXT NOT NULL,     -- "thread" | "post"
    sent_at TIMESTAMP NOT NULL,
    telegram_message_id INTEGER
);

CREATE INDEX idx_content_id ON sent_items(content_id);
CREATE INDEX idx_sent_at ON sent_items(sent_at);
```

Cleanup: auto-delete records older than 30 days.