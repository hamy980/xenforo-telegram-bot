import time
from html import escape as escape_html

import telebot
from telebot.apihelper import ApiHTTPException
from telebot.types import InlineKeyboardButton, InlineKeyboardMarkup

from xenforo_client import truncate_html


DEFAULT_TEMPLATE = (
    "<b>\U0001F4CC {title}</b>\n"
    "<i>by {username}</i> · {node_title}\n"
    "\n"
    "{excerpt}\n"
    "\n"
    "\U0001F517 <a href=\"{url}\">Đọc tiếp</a>"
)


class TelegramSender:
    def __init__(self, bot_token: str, chat_id: str, parse_mode: str = "HTML", message_template: str | None = None):
        self.bot = telebot.TeleBot(token=bot_token, parse_mode=parse_mode)
        self.chat_id = chat_id
        self.parse_mode = parse_mode
        self.message_template = message_template or DEFAULT_TEMPLATE

    def format_thread_message(self, thread_data: dict) -> str:
        excerpt = truncate_html(thread_data.get("first_post", ""), max_length=300)
        return self.message_template.format(
            title=escape_html(thread_data.get("title", "Untitled")),
            username=escape_html(thread_data.get("username", "Unknown")),
            node_title=escape_html(thread_data.get("node_title", "")),
            excerpt=excerpt,
            url=thread_data.get("view_url", ""),
        )

    def send_thread_notification(self, thread_data: dict) -> int | None:
        text = self.format_thread_message(thread_data)

        markup = InlineKeyboardMarkup(row_width=1)
        view_url = thread_data.get("view_url", "")
        if view_url:
            markup.add(InlineKeyboardButton("\U0001F517 Đọc trên diễn đàn", url=view_url))

        for attempt in range(1, 4):
            try:
                msg = self.bot.send_message(
                    chat_id=self.chat_id,
                    text=text,
                    parse_mode=self.parse_mode,
                    reply_markup=markup if view_url else None,
                    disable_web_page_preview=False,
                )
                return msg.message_id
            except ApiHTTPException as e:
                if e.status_code == 429:
                    retry_after = 5
                    try:
                        result = e.result_json
                        if isinstance(result, dict):
                            params = result.get("parameters", {})
                            if isinstance(params, dict):
                                retry_after = params.get("retry_after", 5)
                    except Exception:
                        pass
                    time.sleep(retry_after)
                elif e.status_code and e.status_code >= 500:
                    time.sleep(2 ** attempt)
                else:
                    raise
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt)

        return None