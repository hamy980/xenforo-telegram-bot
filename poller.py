import logging
import time

from apscheduler.schedulers.asyncio import AsyncIOScheduler

from dedup import DedupTracker
from telegram_sender import TelegramSender
from xenforo_client import XenForoClient

logger = logging.getLogger(__name__)


class Poller:
    def __init__(
        self,
        xf_client: XenForoClient,
        tg_sender: TelegramSender,
        dedup: DedupTracker,
        watch_nodes: list[int] | None = None,
        poll_interval: int = 60,
    ):
        self.xf_client = xf_client
        self.tg_sender = tg_sender
        self.dedup = dedup
        self.watch_nodes = watch_nodes
        self.poll_interval = poll_interval
        self.last_poll_timestamp = int(time.time())
        self._scheduler: AsyncIOScheduler | None = None

    async def poll_once(self) -> int:
        sent_count = 0
        page = 1

        try:
            while page <= 5:
                threads = await self.xf_client.get_recent_threads(
                    since_timestamp=self.last_poll_timestamp,
                    page=page,
                )
                if not threads:
                    break

                for thread in reversed(threads):
                    content_id = f"thread_{thread['thread_id']}"

                    if self.dedup.is_already_sent(content_id):
                        continue

                    if self.watch_nodes and thread.get("node_id") not in self.watch_nodes:
                        continue
                    if thread.get("discussion_state") != "visible":
                        continue

                    # Fetch full detail if first_post is missing
                    if not thread.get("first_post"):
                        try:
                            thread = await self.xf_client.get_thread_detail(thread["thread_id"])
                        except Exception as e:
                            logger.warning("Failed to get thread detail for %s: %s", thread["thread_id"], e)
                            continue

                    try:
                        message_id = self.tg_sender.send_thread_notification(thread)
                        self.dedup.mark_sent(content_id, "thread", message_id)
                        sent_count += 1
                    except Exception as e:
                        logger.error("Failed to send notification for %s: %s", content_id, e)

                page += 1
        except Exception as e:
            logger.error("Poll cycle failed: %s", e)
        finally:
            self.last_poll_timestamp = int(time.time())

        if sent_count > 0:
            logger.info("Poll cycle: sent %d notifications", sent_count)

        return sent_count

    def start(self, scheduler: AsyncIOScheduler | None = None):
        self._scheduler = scheduler or AsyncIOScheduler()
        self._scheduler.add_job(
            self.poll_once,
            trigger="interval",
            seconds=self.poll_interval,
            max_instances=1,
            misfire_grace_time=30,
        )
        self._scheduler.start()

    def stop(self):
        if self._scheduler:
            self._scheduler.shutdown(wait=False)