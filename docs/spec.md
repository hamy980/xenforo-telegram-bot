# SPARC Phase 1 — Specification: XenForo → Telegram Bot

## Functional Requirements

- **FR-1**: Bot tự động gửi thông báo bài viết mới từ XenForo sang kênh/nhóm Telegram
- **FR-2**: Hỗ trợ 2 chế độ: Webhook (XenForo 2.3+, real-time) và Polling (XenForo 2.x+, fallback)
- **FR-3**: Cho phép cấu hình: chọn forum/node cụ thể để theo dõi, chọn kênh Telegram đích
- **FR-4**: Tin nhắn Telegram chứa: tiêu đề, tác giả, trích dẫn ngắn, link bài viết, avatar
- **FR-5**: Hỗ trợ theo dõi cả thread mới (`thread_insert`) và bài trả lời mới (`post_insert`)
- **FR-6**: Cấu hình qua file YAML/JSON hoặc biến môi trường
- **FR-7**: Admin commands trên Telegram: `/status`, `/nodes`, `/test`, `/last`

## Non-Functional Requirements

- **NFR-1**: Độ trễ webhook < 3 giây từ khi XenForo gửi đến khi Telegram nhận
- **NFR-2**: Polling interval cấu hình được (mặc định 60s)
- **NFR-3**: Không gửi trùng lặp - theo dõi ID bài đã gửi qua SQLite
- **NFR-4**: Tự động retry khi Telegram API lỗi (3 lần, exponential backoff)
- **NFR-5**: Xác thực webhook secret để chống giả mạo

## Acceptance Criteria

- **AC-1**: Given XenForo webhook gửi `thread_insert`, khi bot nhận payload, thì tin nhắn gửi đến kênh Telegram trong < 3 giây với đầy đủ tiêu đề, link, tác giả
- **AC-2**: Given XenForo 2.2 (không có webhook), khi polling chạy, thì bot phát hiện thread mới qua API `GET /threads/?order=post_date&direction=desc` và gửi sang Telegram
- **AC-3**: Given cùng một thread được gửi 2 lần (webhook retry hoặc polling overlap), khi bot xử lý, thì chỉ gửi 1 lần duy nhất (dedup qua SQLite)

## Constraints

- **Performance**: Webhook < 3s, Polling 30-300s interval
- **Security**: Webhook secret verification, API key bảo mật, bot token bảo mật
- **Compatibility**: XenForo 2.1+ (polling), XenForo 2.3+ (webhook)
- **Infrastructure**: Python 3.10+, cần public URL nếu dùng webhook (ngrok/cloudflare tunnel cho dev)

## Edge Cases

- **EC-1**: XenForo gửi webhook nhưng bot server down → khi restart, polling fallback sẽ catch up các thread bị miss
- **EC-2**: Telegram API trả về 429 (rate limit) → retry với exponential backoff
- **EC-3**: Webhook payload thiếu field (title rỗng, user bị xóa) → sử dụng fallback values, không crash

## Integration Points

- **IP-1**: XenForo REST API (`GET /threads/`, `GET /forums/{id}/threads`) — polling
- **IP-2**: XenForo Webhooks (`thread_insert`, `post_insert`) — push
- **IP-3**: Telegram Bot API (`sendMessage`) — gửi tin nhắn
- **IP-4**: SQLite — dedup tracking