import hashlib
import hmac
from html import escape as escape_html

import httpx


def truncate_html(text: str, max_length: int = 300) -> str:
    plain = text.replace("<br />", "\n").replace("<br>", "\n")
    import re
    plain = re.sub(r"<[^>]+>", "", plain)
    plain = plain.strip()
    if len(plain) > max_length:
        plain = plain[:max_length].rsplit(" ", 1)[0] + "..."
    return escape_html(plain)


def parse_thread(raw: dict) -> dict:
    data = raw.get("data", raw)
    first_post = data.get("FirstPost", {}) or {}
    forum = data.get("Forum", {}) or {}

    return {
        "thread_id": data.get("thread_id", 0),
        "title": data.get("title", "Untitled"),
        "node_id": data.get("node_id"),
        "username": data.get("username", "Unknown"),
        "user_id": data.get("user_id"),
        "post_date": data.get("post_date", 0),
        "view_url": data.get("view_url", ""),
        "reply_count": data.get("reply_count", 0),
        "discussion_state": data.get("discussion_state", "visible"),
        "first_post": first_post.get("message", ""),
        "node_title": forum.get("title", ""),
    }


class XenForoClient:
    def __init__(self, base_url: str, api_key: str):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.client = httpx.AsyncClient(
            base_url=self.base_url,
            headers={"XF-Api-Key": self.api_key},
            timeout=30.0,
        )

    async def get_recent_threads(
        self, node_id: int | None = None, since_timestamp: int = 0, page: int = 1
    ) -> list[dict]:
        if node_id:
            url = f"/api/forums/{node_id}/threads"
        else:
            url = "/api/threads"

        params: dict = {"order": "post_date", "direction": "desc", "page": page}
        if since_timestamp > 0:
            import time
            days = max(1, (int(time.time()) - since_timestamp) // 86400 + 1)
            params["last_days"] = min(days, 30)

        response = await self.client.get(url, params=params)
        response.raise_for_status()
        data = response.json()

        threads = []
        items = data.get("data", data.get("threads", []))
        for item in items:
            parsed = parse_thread(item)
            if parsed["post_date"] <= since_timestamp:
                continue
            if parsed["discussion_state"] != "visible":
                continue
            threads.append(parsed)
        return threads

    async def get_thread_detail(self, thread_id: int) -> dict:
        response = await self.client.get(f"/api/threads/{thread_id}")
        response.raise_for_status()
        return parse_thread(response.json())

    async def get_node_list(self) -> list[dict]:
        response = await self.client.get("/api/nodes/")
        response.raise_for_status()
        data = response.json()
        nodes = []
        for item in data.get("nodes", []):
            nodes.append({
                "node_id": item.get("node_id", 0),
                "title": item.get("title", ""),
                "node_type_id": item.get("node_type_id", ""),
            })
        return nodes

    def verify_webhook_signature(self, request_body: bytes, signature: str | None, secret: str) -> bool:
        if not signature or not secret:
            return False
        expected = hmac.new(secret.encode(), request_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(signature, expected)

    async def close(self):
        await self.client.aclose()