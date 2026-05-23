import asyncio
import logging
import os
import re
import threading
from pathlib import Path

import yaml
from dotenv import load_dotenv

from dedup import DedupTracker
from poller import Poller
from telegram_sender import TelegramSender
from webhook_server import WebhookServer
from xenforo_client import XenForoClient

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def _resolve_env(value: str) -> str:
    """Replace ${VAR} patterns with environment variable values."""
    def replacer(match):
        var = match.group(1)
        result = os.environ.get(var, "")
        if not result:
            logger.warning("Environment variable %s is not set", var)
        return result
    return re.sub(r"\$\{(\w+)}", replacer, str(value))


def _resolve_config(config: dict) -> dict:
    """Recursively resolve ${VAR} references in config values."""
    resolved = {}
    for key, value in config.items():
        if isinstance(value, dict):
            resolved[key] = _resolve_config(value)
        elif isinstance(value, str):
            resolved[key] = _resolve_env(value)
        elif isinstance(value, list):
            resolved[key] = [_resolve_env(v) if isinstance(v, str) else v for v in value]
        else:
            resolved[key] = value
    return resolved


def load_config(config_path: str = "config.yaml") -> dict:
    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
    load_dotenv()
    return _resolve_config(config)


def main():
    config = load_config()

    xf_cfg = config["xenforo"]
    tg_cfg = config["telegram"]
    ws_cfg = config.get("webhook_server", {})
    db_cfg = config.get("database", {})

    # Initialize components
    xf_client = XenForoClient(
        base_url=xf_cfg["base_url"],
        api_key=xf_cfg["api_key"],
    )

    tg_sender = TelegramSender(
        bot_token=tg_cfg["bot_token"],
        chat_id=tg_cfg["chat_id"],
        parse_mode=tg_cfg.get("parse_mode", "HTML"),
        message_template=config.get("message_template"),
    )

    db = DedupTracker(db_cfg.get("path", "bot.db"))
    db.init_db()

    watch_nodes = xf_cfg.get("watch_nodes") or None
    mode = xf_cfg.get("mode", "webhook")

    # Admin commands
    bot = tg_sender.bot

    @bot.message_handler(commands=["start"])
    def cmd_start(message):
        if str(message.chat.id) != str(tg_sender.chat_id).lstrip("@"):
            return
        bot.reply_to(message, "XenForo → Telegram Bot is running.\n\nCommands: /status /nodes /test /last")

    @bot.message_handler(commands=["status"])
    def cmd_status(message):
        if str(message.chat.id) != str(tg_sender.chat_id).lstrip("@"):
            return
        lines = [
            f"Mode: {mode}",
            f"Watch nodes: {watch_nodes or 'all'}",
            f"Poll interval: {xf_cfg.get('poll_interval_seconds', 60)}s",
            f"XenForo: {xf_cfg['base_url']}",
        ]
        bot.reply_to(message, "\n".join(lines))

    @bot.message_handler(commands=["nodes"])
    def cmd_nodes(message):
        if str(message.chat.id) != str(tg_sender.chat_id).lstrip("@"):
            return
        try:
            nodes = asyncio.run(xf_client.get_node_list())
            lines = [f"• {n['node_id']}: {n['title']} ({n['node_type_id']})" for n in nodes[:20]]
            bot.reply_to(message, "Forum nodes:\n" + "\n".join(lines))
        except Exception as e:
            bot.reply_to(message, f"Failed to fetch nodes: {e}")

    @bot.message_handler(commands=["test"])
    def cmd_test(message):
        if str(message.chat.id) != str(tg_sender.chat_id).lstrip("@"):
            return
        test_data = {
            "thread_id": 0,
            "title": "Test Thread",
            "username": "TestUser",
            "node_title": "Test Forum",
            "view_url": xf_cfg["base_url"],
            "first_post": "This is a test notification.",
        }
        try:
            msg_id = tg_sender.send_thread_notification(test_data)
            bot.reply_to(message, f"Test sent. Message ID: {msg_id}")
        except Exception as e:
            bot.reply_to(message, f"Test failed: {e}")

    @bot.message_handler(commands=["last"])
    def cmd_last(message):
        if str(message.chat.id) != str(tg_sender.chat_id).lstrip("@"):
            return
        items = db.get_last_sent(limit=5)
        if not items:
            bot.reply_to(message, "No items sent yet.")
            return
        lines = [f"• {i['content_id']} at {i['sent_at']}" for i in items]
        bot.reply_to(message, "Last sent:\n" + "\n".join(lines))

    # Start components based on mode
    webhook_server = None
    poller = None

    if mode in ("webhook", "both"):
        webhook_server = WebhookServer(
            xf_client=xf_client,
            tg_sender=tg_sender,
            dedup=db,
            webhook_secret=xf_cfg.get("webhook_secret", ""),
            webhook_path=ws_cfg.get("path", "/webhook/xenforo"),
            watch_nodes=watch_nodes,
        )
        wh_thread = threading.Thread(
            target=webhook_server.run,
            kwargs={"host": ws_cfg.get("host", "0.0.0.0"), "port": ws_cfg.get("port", 8080)},
            daemon=True,
        )
        wh_thread.start()
        logger.info("Webhook server started on %s:%s", ws_cfg.get("host", "0.0.0.0"), ws_cfg.get("port", 8080))

    if mode in ("polling", "both"):
        poller = Poller(
            xf_client=xf_client,
            tg_sender=tg_sender,
            dedup=db,
            watch_nodes=watch_nodes,
            poll_interval=xf_cfg.get("poll_interval_seconds", 60),
        )
        scheduler_thread = threading.Thread(target=lambda: poller.start(), daemon=True)
        scheduler_thread.start()
        logger.info("Poller started (interval: %ds)", xf_cfg.get("poll_interval_seconds", 60))

    logger.info("Bot started in %s mode", mode)
    bot.infinity_polling()


if __name__ == "__main__":
    main()