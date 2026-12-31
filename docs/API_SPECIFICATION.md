# API Specification

Bản thiết kế. Khi có code, OpenAPI tại `/docs` là nguồn chính xác; file này giữ quy ước và ý định.

## 1. Quy ước

- Tiền tố `/api/v1`. JSON, `snake_case`, thời gian ISO 8601 UTC.
- `Authorization: Bearer <access token>` cho mọi endpoint, trừ login và health.
- Client không bao giờ gửi `organization_id`. Server lấy từ user đã xác thực.
- Danh sách: `?limit=20&offset=0`, tối đa 100, trả `{"items": [...], "total": n}`.
- Mọi response có header `X-Request-ID`. Server luôn tự tạo mã này, không nhận mã từ client.
- Lỗi: `{"error": {"code": "document_not_found", "message": "...", "request_id": "..."}}`. Riêng `/health/ready` giữ dạng `{"status": ...}`.

| HTTP | Khi nào |
|---|---|
| 401 | Thiếu token, token sai hoặc hết hạn |
| 403 | Thiếu permission cho **hành động**, ví dụ `employee` upload |
| 404 | Không có, hoặc có nhưng user không được biết là có |
| 409 | Sai trạng thái, ví dụ xử lý lại tài liệu đang `ready` |
| 413, 415, 422 | File quá 20 MB (request không phải upload: quá 1 MB), sai loại, dữ liệu không hợp lệ |
| 429 | Vượt giới hạn đăng nhập hoặc số câu hỏi |
| 502, 503 | Provider AI trả kết quả hỏng, hoặc quá tải hay timeout |

## 2. Phase 1

| Method và path | Permission | Ghi chú |
|---|---|---|
| `POST /auth/login` | công khai | `{email, password}` → `{access_token, expires_in}` |
| `GET /me` | đã đăng nhập | User, organization, department, roles, clearance (số 0 đến 3) |
| `GET /departments` | đã đăng nhập | Để chọn khi upload |
| `POST /documents` | `document.upload` | Multipart: `file`, `title`, `department_id?`, `classification`. Trả 202 |
| `GET /documents` | `document.read` | Lọc `status`, `department_id` |
| `GET /documents/{id}` | `document.read` | Kèm trạng thái version hiện tại |
| `PATCH /documents/{id}` | `document.manage` | Title, department, classification |
| `DELETE /documents/{id}` | `document.manage` | Soft delete, biến mất khỏi tìm kiếm ngay |
| `GET /documents/{id}/file` | `document.read` | `Content-Disposition: attachment` |
| `POST /documents/{id}/reprocess` | `document.manage` | Trả 202. Chỉ khi `failed`, kẹt quá 10 phút, hoặc vector thuộc embedding model cũ; ngoài ra 409 |
| `POST /knowledge/search` | `knowledge.ask` | `{query, limit}` → `{items: [...]}`, gần nghĩa nhất trước. `query` tối đa 1.000 ký tự, `limit` từ 1 đến 20, mặc định 6. Mỗi kết quả có tài liệu, tiêu đề mục, trang, nội dung và `score` (1 là trùng hướng, 0 là không liên quan) |
| `POST /knowledge/ask` | `knowledge.ask` | Xem dưới |
| `GET /usage/summary` | `usage.read` | Token, chi phí theo ngày và model |
| `GET /audit-events` | `audit.read` | Mới nhất trước. Lọc `action`, `actor_user_id`, `since`, `until` (thời gian có múi giờ) |
| `GET /health/live`, `GET /health/ready` | công khai, ngoài `/api/v1` | `ready` có kiểm tra database |

Người upload chỉ được đặt classification không quá clearance của mình, và department là của mình hoặc toàn công ty. `PATCH` chịu cùng luật. Trong `PATCH`, trường không gửi thì giữ nguyên, còn `department_id: null` nghĩa là chia sẻ cho toàn công ty. Đổi title, hoặc hạ classification từ `restricted` xuống, thì tài liệu tự được xử lý lại; trong lúc đó search tạm thời không thấy tài liệu này.

`error_code` của tài liệu `failed`:

| Mã | Nghĩa |
|---|---|
| `no_text_layer` | Bản scan hoặc file không có chữ. Cần OCR (Phase 3) |
| `password_protected` | PDF đặt mật khẩu |
| `unreadable_file` | File hỏng |
| `document_too_long` | Quá 500 trang, 2 triệu ký tự, hoặc DOCX có quá 20 MB XML |
| `ai_timeout`, `ai_rate_limited`, `ai_unavailable`, `ai_invalid_output` | Nhà cung cấp embedding gặp lỗi. Xử lý lại sau |
| `ai_request_rejected` | Nhà cung cấp từ chối, thường do sai API key |
| `embedding_missing` | Tài liệu có từ trước khi hệ thống dùng vector. Xử lý lại |
| `processing_failed` | Lỗi của hệ thống, xem log theo `request_id` rồi xử lý lại |

`POST /knowledge/ask`:

```json
{ "question": "Nhân viên chính thức được nghỉ phép bao nhiêu ngày?" }
```

```json
{
  "query_id": "5f0c...",
  "outcome": "answered",
  "segments": [
    { "text": "Nhân viên chính thức có 12 ngày phép mỗi năm.", "citations": [1] }
  ],
  "citations": [
    {
      "number": 1,
      "document_id": "a1b2...",
      "document_title": "Nội quy lao động",
      "version_no": 1,
      "page": 7,
      "heading": "Điều 12. Nghỉ hằng năm",
      "quote": "được nghỉ 12 ngày làm việc hưởng nguyên lương"
    }
  ]
}
```

`outcome` là `answered` hoặc `insufficient_context`. Trường hợp sau có `segments` rỗng, và thông báo cố định không gợi ý rằng có tài liệu bị ẩn.

## 3. Phase sau

- **Phase 2:** `/auth/refresh`, `/auth/logout`, `/users`, `/documents/{id}/versions`, `/customers`, `/products`, `/quotations`, `/quotations/{id}/submit`, `/approvals/{id}/approve`, `/approvals/{id}/reject`, `/assistants/quotation/messages`, MCP tại `/mcp`.
- **Phase 3:** `/purchase-orders`, `/supplier-invoices`, `/supplier-invoices/{id}/discrepancies`, `/supplier-invoices/{id}/confirm`.
- **Phase 4:** `/prompts`, `/prompts/{name}/versions`, `/ai/models`, `/budgets`, `/reports/{report_type}`.
