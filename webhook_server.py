import json
import logging

from fastapi import FastAPI, Header, HTTPException, Request

from dedup import DedupTracker
from telegram_sender import TelegramSender
from xenforo_client import XenForoClient

logger = logging.getLogger(__name__)


class WebhookServer:
    def __init__(
        self,
        xf_client: XenForoClient,
        tg_sender: TelegramSender,
        dedup: DedupTracker,
        webhook_secret: str,
        webhook_path: str,
        watch_nodes: list[int] | None = None,
    ):
        self.xf_client = xf_client
        self.tg_sender = tg_sender
        self.dedup = dedup
        self.webhook_secret = webhook_secret
        self.webhook_path = webhook_path
        self.watch_nodes = watch_nodes
        self.app = FastAPI(title="XenForo-Telegram Webhook")
        self._setup_routes()

    def _setup_routes(self):
        @self.app.post(self.webhook_path)
        async def handle_webhook(request: Request):
            body = await request.body()

            # 1. Verify secret
            signature = request.headers.get("X-XF-Signature") or request.headers.get("xf-webhook-secret")
            if not self.xf_client.verify_webhook_signature(body, signature, self.webhook_secret):
                raise HTTPException(status_code=401, detail="Invalid webhook signature")

            # 2. Parse payload
            try:
                payload = json.loads(body)
            except json.JSONDecodeError:
                raise HTTPException(status_code=400, detail="Invalid JSON")

            content_type = payload.get("content_type", "")
            event = payload.get("event", "")
            data = payload.get("data", payload)

            # 3. Filter: only process thread/post insert
            if event != "insert":
                return {"status": "ignored", "reason": f"event={event}"}
            if content_type not in ("thread", "post"):
                return {"status": "ignored", "reason": f"content_type={content_type}"}

            # 4. Filter by node_id
            if self.watch_nodes:
                node_id = data.get("node_id")
                if node_id not in self.watch_nodes:
                    return {"status": "ignored", "reason": f"node_id={node_id} not watched"}

            # 5. Filter visible only
            if data.get("discussion_state") and data.get("discussion_state") != "visible":
                return {"status": "ignored", "reason": "not visible"}

            # 6. Dedup check
            thread_id = data.get("thread_id") or data.get("content_id")
            content_id = f"{content_type}_{thread_id}"
            if self.dedup.is_already_sent(content_id):
                return {"status": "ignored", "reason": "already sent"}

            # 7. Format and send
            thread_data = {
                "thread_id": data.get("thread_id", thread_id),
                "title": data.get("title", "Untitled"),
                "node_id": data.get("node_id"),
                "username": data.get("username", "Unknown"),
                "user_id": data.get("user_id"),
                "post_date": data.get("post_date", 0),
                "view_url": data.get("view_url", ""),
                "reply_count": data.get("reply_count", 0),
                "first_post": (data.get("FirstPost") or {}).get("message", ""),
                "node_title": (data.get("Forum") or {}).get("title", ""),
            }

            try:
                message_id = self.tg_sender.send_thread_notification(thread_data)
                self.dedup.mark_sent(content_id, content_type, message_id)
                return {"status": "sent", "content_id": content_id}
            except Exception as e:
                logger.error("Failed to send notification: %s", e)
                return {"status": "error", "reason": str(e)}

        @self.app.get("/health")
        async def health_check():
            return {"status": "ok", "mode": "webhook"}

    def run(self, host: str = "0.0.0.0", port: int = 8080):
        import uvicorn
        uvicorn.run(self.app, host=host, port=port)