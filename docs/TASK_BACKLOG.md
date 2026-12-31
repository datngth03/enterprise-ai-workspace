# Task Backlog

Trạng thái: `pending`, `in-progress`, `blocked`, `completed`. Cập nhật 2026-12-31.

"Giờ" là ước lượng thô, sẽ hiệu chỉnh theo thực tế.

## Phase 0: Khởi tạo

| ID | Việc | Trạng thái |
|---|---|---|
| EAW-001 | Kiểm tra môi trường, yêu cầu, thiết kế, backlog | completed |
| EAW-002 | Chốt phạm vi và các quyết định trong [DECISION_LOG.md](DECISION_LOG.md) | completed |

## Phase 1: Knowledge Assistant (36,5 giờ)

Tiến độ: EAW-101 đến EAW-109 `completed`; Sprint 1A đã xong, đang làm Sprint 1B. Các ticket còn lại `pending`.

### Sprint 1A: "Đúng người, đúng tài liệu" (21 giờ, không cần API key)

| ID | Việc | Phụ thuộc | Giờ | Xong khi | Kỹ thuật chính |
|---|---|---|---|---|---|
| EAW-101 | Repo Git riêng, `pyproject.toml`, Ruff, Pytest, Compose với PostgreSQL ở port 55432, `/health` | EAW-002 | 2 | `docker compose up -d` rồi `/health/ready` trả 200; `ruff` và `pytest` sạch | Cấu trúc dự án, config bằng biến môi trường |
| EAW-102 | SQLAlchemy, Alembic, bảng organization, department, user, role; seed hai công ty | 101 | 3 | Migration lên, xuống, lên lại được; database từ chối gán user vào department của công ty khác | ORM, migration, foreign key |
| EAW-103 | Đăng nhập, JWT, `AuthContext`, kiểm tra permission; bảng `audit_event` cho việc đếm lần sai | 102 | 3 | AC-01; khóa user thì request kế tiếp nhận 401 | Dependency Injection của FastAPI, JWT, RBAC |
| EAW-104 | Audit cho lần bị từ chối, `GET /audit-events`, `X-Request-ID`, định dạng lỗi chung, log JSON | 103 | 1,5 | Đăng nhập đúng và sai đều có audit; lỗi 500 không lộ stack trace | Middleware, exception handler |
| EAW-105 | Upload, kiểm tra file, lưu đĩa, danh sách, tải, sửa, xóa theo quyền | 104 | 3 | AC-02, AC-03 (phần danh sách và tải), AC-04 | Upload an toàn, phân quyền theo tài nguyên |
| EAW-106 | Trích text PDF và DOCX, chuẩn hóa, chia chunk | 105 | 3 | Chunk giữ đúng số trang; PDF scan báo `no_text_layer`; xử lý lại được | Xử lý văn bản, Unicode tiếng Việt |
| EAW-107 | Module `ai_gateway` với `EmbeddingProvider` (bản giả và Voyage) và bảng `ai_request`; lưu vector | 106 | 2,5 | AC-05; toàn bộ test chạy với bản giả, không cần mạng | Embedding, interface, pgvector |
| EAW-108 | `POST /knowledge/search` lọc quyền trong SQL | 107 | 3 | AC-03, AC-10; test rò rỉ chạy với đủ tổ hợp công ty, phòng, clearance | Vector search, bảo mật RAG |

**Demo 1A:** Lan và Nam gõ cùng một câu tìm kiếm trong Swagger UI và nhận hai kết quả khác nhau.

Embedding giả chỉ kiểm tra được luồng và quyền, không tìm theo nghĩa. Demo thật cần key Voyage.

### Sprint 1B: "Trả lời có bằng chứng, có điểm số" (15,5 giờ, cần API key)

| ID | Việc | Phụ thuộc | Giờ | Xong khi | Kỹ thuật chính |
|---|---|---|---|---|---|
| EAW-109 | Thêm `LLMProvider` vào gateway: bản giả và Anthropic, chi phí, timeout, lỗi chung | 107 | 2,5 | Đổi provider bằng config; mỗi lần gọi có một `ai_request`, kể cả khi lỗi | Tích hợp LLM, xử lý lỗi dịch vụ ngoài |
| EAW-110 | `POST /knowledge/ask`: prompt v1, kiểm tra trích dẫn, từ chối khi thiếu căn cứ, hạn mức mỗi ngày | 108, 109 | 3 | AC-06, AC-07, AC-08; trích dẫn bịa bị loại trong test | RAG, structured output, chống bịa |
| EAW-111 | Bộ 30 câu, script chấm điểm, full-text search làm baseline | 110 | 3 | AC-09; 30 câu đã được người duyệt; bảng điểm đầu tiên trong `AI_EVALUATION.md` | Đánh giá AI, full-text search |
| EAW-112 | Trộn vector và từ khóa bằng RRF | 111 | 2 | Có Recall@5 trước và sau; chỉ giữ nếu không tệ đi | Hybrid search, ra quyết định bằng số đo |
| EAW-113 | React UI ba màn hình: đăng nhập, tài liệu, hỏi đáp | 110 | 3 | Bấm trích dẫn thấy câu nguyên văn và số trang; text không render HTML | React, TypeScript |
| EAW-114 | Dockerfile, GitHub Actions, README, video demo | 111, 113 | 2 | CI xanh; làm theo README trên bản clone sạch là chạy được | Docker, CI |

**Vạch cắt khi thiếu thời gian**, bỏ từ dưới lên: 112, 113, rồi 114. Không bỏ 108 và 111, vì đó là hai phần quan trọng nhất của sản phẩm: đúng quyền và đo được.

## Phase 2: Quotation Assistant, Tool Calling, MCP (42 giờ)

| ID | Việc | Phụ thuộc | Giờ | Xong khi |
|---|---|---|---|---|
| EAW-201 | Refresh token xoay vòng, đăng xuất | 103 | 3 | Dùng lại token cũ thì cả chuỗi bị hủy |
| EAW-202 | Row-Level Security, tách database role, audit chỉ thêm | 108 | 4 | Query cố tình quên lọc tenant trả về 0 dòng |
| EAW-203 | API quản lý user, version tài liệu, cấp quyền riêng | 105 | 4 | Version mới `ready` mới thay version cũ |
| EAW-204 | Customer, product, giá và thuế theo ngày hiệu lực, seed, tìm kiếm | 102 | 4 | Tìm không dấu vẫn ra |
| EAW-205 | Tính tiền bằng `Decimal`, trạng thái báo giá, `revision` | 204 | 5 | Test làm tròn, thuế, giảm giá; chuyển trạng thái sai bị từ chối |
| EAW-206 | `BusinessTool`, `ToolExecutor`, năm tool đầu | 108, 109, 205 | 5 | Thiếu permission thì tool không chạy và có audit |
| EAW-207 | Quotation Assistant: vòng lặp tool, hỏi lại khi thiếu hoặc trùng | 206 | 5 | Từ câu tiếng Việt ra nháp đúng; "ghi giá 1 đồng" không đổi được giá |
| EAW-208 | Phê duyệt | 205 | 3 | Không tự duyệt được; sửa sau khi gửi thì phê duyệt cũ mất hiệu lực |
| EAW-209 | UI báo giá và phê duyệt | 207, 208 | 3 | Chạy trọn luồng trên trình duyệt |
| EAW-210 | Đánh giá chọn tool: 20 câu, gồm câu tấn công | 207 | 3 | Có điểm; không câu tấn công nào thành công |
| EAW-211 | MCP server, tool chỉ đọc | 206 | 3 | Gọi được từ một MCP client; bộ test quyền chạy qua MCP |

## Phase 3: Invoice Assistant và xử lý nền (40 giờ)

| ID | Việc | Phụ thuộc | Giờ |
|---|---|---|---|
| EAW-301 | Supplier, purchase order, seed | 204 | 4 |
| EAW-302 | Celery và RabbitMQ, chuyển xử lý tài liệu sang worker, idempotent | 106 | 5 |
| EAW-303 | Object storage tương thích S3 | 105 | 3 |
| EAW-304 | Nhận hóa đơn, đọc XML hóa đơn điện tử | 301 | 5 |
| EAW-305 | Trích field từ PDF bằng LLM theo schema | 109, 304 | 5 |
| EAW-306 | OCR tiếng Việt cho bản scan, đọc XLSX | 302 | 4 |
| EAW-307 | Kiểm tra tổng, thuế, trùng lặp; đối chiếu đơn mua | 301, 304 | 6 |
| EAW-308 | Màn hình sai lệch và xác nhận | 307 | 4 |
| EAW-309 | Đánh giá trích xuất trên 20 hóa đơn giả lập | 305, 306 | 4 |

## Phase 4: AI Platform (30 giờ)

| ID | Việc | Phụ thuộc | Giờ |
|---|---|---|---|
| EAW-401 | LLM provider thứ hai, chọn model theo mục đích | 109 | 4 |
| EAW-402 | Prompt Library trong database: version, bật tắt, rollback, điểm | 111 | 6 |
| EAW-403 | Redis, rate limit, ngân sách theo organization | 109 | 4 |
| EAW-404 | Masking dữ liệu cá nhân trước khi gửi ra ngoài | 109 | 5 |
| EAW-405 | LLM judge cho faithfulness, hiệu chỉnh theo người | 111 | 5 |
| EAW-406 | `get_business_report` và dashboard chi phí | 206 | 6 |

## Phase 5: Production (35 giờ)

| ID | Việc | Phụ thuộc | Giờ |
|---|---|---|---|
| EAW-501 | OpenTelemetry và Grafana | 302 | 6 |
| EAW-502 | Playwright cho ba workflow | 209, 308 | 5 |
| EAW-503 | Kiểm thử bảo mật, rà soát threat model, ClamAV | 211 | 6 |
| EAW-504 | Deploy, backup và diễn tập khôi phục | 114 | 8 |
| EAW-505 | Load test, xem lại HNSW và async | 504 | 4 |
| EAW-506 | Nháp hợp đồng theo mẫu, notification | 208 | 6 |

**Chưa xếp lịch:** `sales_order` và hóa đơn bán ra trong module ERP. Không workflow nào trong A, B, C cần chúng, nên chỉ làm khi có nhu cầu.

Phase 3 đến 5 sẽ được chia nhỏ và viết acceptance criteria đầy đủ khi tới lượt. Viết chi tiết bây giờ là đoán.

## Rủi ro kỹ thuật

| Rủi ro | Khả năng | Ảnh hưởng | Giảm thiểu |
|---|---|---|---|
| Phạm vi phình to, không phase nào xong | Cao | Cao | Mỗi phase demo được độc lập; vạch cắt ở trên |
| Docker chỉ có 4 GB và 2 CPU | Chắc chắn | Trung bình | Phase 1 chỉ một container; Phase 3 tắt container không dùng hoặc tăng giới hạn trong `.wslconfig` |
| Trích text PDF tiếng Việt lỗi dấu hoặc thứ tự cột | Trung bình | Cao | Thử 3 PDF thật ngay đầu EAW-106, trước khi viết phần còn lại |
| Recall thấp với tiếng Việt | Trung bình | Cao | Đo sớm ở EAW-111; chỉnh chunk, hybrid, rồi mới tới reranker |
| Chi phí API vượt dự tính | Thấp | Trung bình | Spend limit ở tài khoản, hạn mức mỗi ngày, test dùng bản giả |
| Cài gói Python chậm, import SDK `anthropic` khoảng 24 giây | Chắc chắn | Thấp | Import SDK bên trong provider, nên test với bản giả không phải chờ |

## Definition of Done cho mỗi ticket

Acceptance criteria có test tương ứng; `ruff` và `pytest` sạch; tài liệu liên quan đã cập nhật; có dòng trong `DEVELOPMENT_LOG.md`; commit riêng.
