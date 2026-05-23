# SPARC Phase 2 — Pseudocode: XenForo → Telegram Bot

## 1. config.yaml — Cấu hình

```yaml
xenforo:
  base_url: "https://example.com/community"
  api_key: "${XF_API_KEY}"        # từ .env
  webhook_secret: "${XF_WEBHOOK_SECRET}"  # từ .env
  watch_nodes: []                  # rỗng = tất cả, hoặc [5, 12]
  poll_interval_seconds: 60
  mode: "webhook"                  # "webhook" | "polling" | "both"

telegram:
  bot_token: "${TG_BOT_TOKEN}"    # từ .env
  chat_id: "@mychannel"            # hoặc -100XXXXXXXXXX
  parse_mode: "HTML"

webhook_server:
  host: "0.0.0.0"
  port: 8080
  path: "/webhook/xenforo"

database:
  path: "bot.db"

message_template: |
  <b>📌 {title}</b>
  <i>by {username}</i> · {node_title}

  {excerpt}

  🔗 <a href="{url}">Đọc tiếp</a>
```

## 2. dedup.py — Dedup Tracking (SQLite)

```
FUNCTION init_db(path):
    CREATE TABLE IF NOT EXISTS sent_items (
        content_id TEXT PRIMARY KEY,  -- "thread_{id}" or "post_{id}"
        content_type TEXT,             -- "thread" | "post"
        sent_at TIMESTAMP,
        telegram_message_id INTEGER
    )
    CREATE INDEX IF NOT EXISTS idx_content_id ON sent_items(content_id)

FUNCTION is_already_sent(content_id) -> bool:
    SELECT 1 FROM sent_items WHERE content_id = content_id
    RETURN exists

FUNCTION mark_sent(content_id, content_type, telegram_message_id):
    INSERT OR IGNORE INTO sent_items (content_id, content_type, sent_at, telegram_message_id)
    VALUES (content_id, content_type, now(), telegram_message_id)

FUNCTION cleanup_old_records(days=30):
    DELETE FROM sent_items WHERE sent_at < now() - days
```

## 3. xenforo_client.py — XenForo API Client

```
CLASS XenForoClient:
    PROPERTIES: base_url, api_key, httpx_client

    FUNCTION __init__(base_url, api_key):
        self.base_url = base_url
        self.api_key = api_key
        self.client = httpx.AsyncClient(
            base_url=base_url,
            headers={"XF-Api-Key": api_key},
            timeout=30
        )

    FUNCTION get_recent_threads(node_id=None, since_timestamp=0, page=1) -> list[Thread]:
        IF node_id:
            url = f"/api/forums/{node_id}/threads"
        ELSE:
            url = "/api/threads"

        params = {"order": "post_date", "direction": "desc", "page": page}
        IF since_timestamp > 0:
            params["last_days"] = calculate_days_since(since_timestamp)

        response = AWAIT self.client.GET(url, params=params)
        response.raise_for_status()
        data = response.json()

        threads = []
        FOR item IN data.get("data", []):
            IF item["post_date"] <= since_timestamp:
                BREAK
            IF item["discussion_state"] != "visible":
                CONTINUE
            threads.append(parse_thread(item))

        RETURN threads

    FUNCTION get_thread_detail(thread_id) -> Thread:
        response = AWAIT self.client.GET(f"/api/threads/{thread_id}")
        response.raise_for_status()
        RETURN parse_thread(response.json())

    FUNCTION get_node_list() -> list[Node]:
        response = AWAIT self.client.GET("/api/nodes/")
        response.raise_for_status()
        RETURN [parse_node(item) FOR item IN data]

    FUNCTION verify_webhook_signature(request_body, signature, secret) -> bool:
        RETURN signature == secret

    FUNCTION parse_thread(raw) -> dict:
        RETURN {
            "thread_id": raw["thread_id"],
            "title": raw.get("title", "Untitled"),
            "node_id": raw.get("node_id"),
            "username": raw.get("username", "Unknown"),
            "user_id": raw.get("user_id"),
            "post_date": raw.get("post_date", 0),
            "view_url": raw.get("view_url", ""),
            "reply_count": raw.get("reply_count", 0),
            "first_post": raw.get("FirstPost", {}).get("message", ""),
            "node_title": raw.get("Forum", {}).get("title", ""),
        }
```

## 4. telegram_sender.py — Telegram Message Formatter + Sender

```
CLASS TelegramSender:
    PROPERTIES: bot, chat_id, parse_mode, message_template

    FUNCTION format_thread_message(thread_data) -> str:
        excerpt = truncate_html(thread_data["first_post"], max_length=300)
        RETURN message_template.format(
            title=escape_html(thread_data["title"]),
            username=escape_html(thread_data["username"]),
            node_title=escape_html(thread_data.get("node_title", "")),
            excerpt=excerpt,
            url=thread_data["view_url"]
        )

    FUNCTION send_thread_notification(thread_data) -> message_id:
        text = self.format_thread_message(thread_data)

        markup = InlineKeyboardMarkup(row_width=1)
        markup.add(InlineKeyboardButton("🔗 Đọc trên diễn đàn", url=thread_data["view_url"]))

        FOR attempt IN range(1, 4):
            TRY:
                msg = self.bot.send_message(
                    chat_id=self.chat_id,
                    text=text,
                    parse_mode=self.parse_mode,
                    reply_markup=markup,
                    disable_web_page_preview=False
                )
                RETURN msg.message_id
            EXCEPT ApiRetryException:
                sleep(2 ** attempt)
            EXCEPT ApiHTTPException AS e:
                IF e.status_code == 429:
                    retry_after = e.result_json.get("parameters", {}).get("retry_after", 5)
                    sleep(retry_after)
                ELIF e.status_code >= 500:
                    sleep(2 ** attempt)
                ELSE:
                    RAISE
            EXCEPT NetworkError:
                sleep(2 ** attempt)

        RAISE Exception("Failed to send after 3 attempts")
```

## 5. webhook_server.py — FastAPI Webhook Receiver

```
CLASS WebhookServer:
    FUNCTION _setup_routes():
        @app.POST(config.webhook_path)
        ASYNC handle_webhook(request):
            -- 1. Verify secret
            IF NOT xf_client.verify_webhook_signature(body, headers.get("xf-webhook-secret")):
                RAISE HTTPException(401)

            -- 2. Parse payload
            payload = json.loads(body)
            content_type = payload.get("content_type")
            event = payload.get("event")

            -- 3. Filter: chỉ xử lý thread_insert / post_insert
            IF event != "insert": RETURN {"status": "ignored"}
            IF content_type NOT IN ["thread", "post"]: RETURN {"status": "ignored"}

            -- 4. Filter by node_id
            IF config.watch_nodes AND data.get("node_id") NOT IN config.watch_nodes:
                RETURN {"status": "ignored"}

            -- 5. Filter visible only
            IF data.get("discussion_state") != "visible":
                RETURN {"status": "ignored"}

            -- 6. Dedup check
            content_id = f"{content_type}_{data['thread_id']}"
            IF dedup.is_already_sent(content_id):
                RETURN {"status": "ignored"}

            -- 7. Format và gửi
            thread_data = xf_client.parse_thread(data)
            message_id = tg_sender.send_thread_notification(thread_data)
            dedup.mark_sent(content_id, content_type, message_id)
            RETURN {"status": "sent"}

        @app.GET("/health")
        ASYNC health_check():
            RETURN {"status": "ok", "mode": "webhook"}
```

## 6. poller.py — XenForo API Polling

```
CLASS Poller:
    PROPERTIES: xf_client, tg_sender, dedup, config, last_poll_timestamp

    FUNCTION poll_once() -> int:
        sent_count = 0
        page = 1

        WHILE page <= 5:
            threads = AWAIT xf_client.get_recent_threads(
                since_timestamp=self.last_poll_timestamp,
                page=page
            )
            IF NOT threads: BREAK

            FOR thread IN reversed(threads):
                content_id = f"thread_{thread['thread_id']}"
                IF dedup.is_already_sent(content_id):
                    BREAK  -- đã gửi, dừng

                IF config.watch_nodes AND thread["node_id"] NOT IN config.watch_nodes:
                    CONTINUE
                IF thread.get("discussion_state") != "visible":
                    CONTINUE

                IF NOT thread.get("first_post"):
                    thread = AWAIT xf_client.get_thread_detail(thread["thread_id"])

                message_id = tg_sender.send_thread_notification(thread)
                dedup.mark_sent(content_id, "thread", message_id)
                sent_count += 1

            page += 1

        self.last_poll_timestamp = int(time.time())
        RETURN sent_count

    FUNCTION start(scheduler):
        scheduler.add_job(
            self.poll_once,
            trigger="interval",
            seconds=config.poll_interval_seconds,
            max_instances=1,
            misfire_grace_time=30
        )
```

## 7. bot.py — Entry Point + Telegram Bot Commands

```
ASYNC FUNCTION main():
    config = load_config("config.yaml")
    load_env(".env")

    xf_client = XenForoClient(config.xenforo.base_url, config.xenforo.api_key)
    tg_sender = TelegramSender(config.telegram.bot_token, config.telegram.chat_id, ...)
    db = DedupTracker(config.database.path)
    db.init_db()

    bot = TeleBot(config.telegram.bot_token)

    -- Commands: /start, /status, /nodes, /test, /last
    -- (xem chi tiết trong pseudocode đầy đủ ở session trước)

    IF config.xenforo.mode IN ["webhook", "both"]:
        webhook_server = WebhookServer(...)
        Thread(target=webhook_server.run).start()

    IF config.xenforo.mode IN ["polling", "both"]:
        poller = Poller(...)
        scheduler = AsyncIOScheduler()
        poller.start(scheduler)
        scheduler.start()

    bot.infinity_polling()
```

## Data Flow

```
XenForo ──webhook──▶ WebhookServer ──▶ DedupTracker ──▶ TelegramSender ──▶ Telegram
XenForo ──API──────▶ Poller ─────────▶ DedupTracker ──▶ TelegramSender ──▶ Telegram
Admin ──────────────▶ Bot Commands ──────────────────────────────────────▶ Status/Test
```