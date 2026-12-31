# Architecture

## 1. Tổng thể

```mermaid
flowchart LR
  UI[React UI] -->|REST + JWT| API[FastAPI app]
  MCPC[MCP client] -.->|Phase 2| API
  API --> PG[(PostgreSQL + pgvector)]
  API --> FS[(File storage)]
  API --> GW[AI Gateway]
  GW --> ANT[Anthropic API]
  GW --> VOY[Voyage API]
  API -.->|Phase 3| MQ[RabbitMQ]
  MQ -.-> W[Celery worker]
  W -.-> PG
```

Nét liền là Phase 1, nét đứt là phase sau. Phase 1 chỉ có **một process Python và một container PostgreSQL**.

## 2. Modular Monolith

- **Là gì:** một ứng dụng, một database, một lần deploy, nhưng code chia thành module nghiệp vụ có ranh giới rõ.
- **Vì sao cần:** một người làm thì microservices chỉ thêm network, deploy và debug. Không có ranh giới thì sau vài tháng mọi file gọi lẫn nhau.
- **Hoạt động ra sao:** một module chỉ được gọi `service.py` của module khác (với `ai_gateway` thì thêm `contracts.py`), không được đụng `models.py` hay query bảng của module đó.
- **Đánh đổi:** không scale riêng từng module, và ranh giới phải giữ bằng test vì Python không tự chặn import.
- **Ví dụ:** `rag` cần tìm chunk theo quyền thì gọi hàm của `documents`, không tự viết lại điều kiện quyền.

## 3. Module và chiều phụ thuộc

| Module | Trách nhiệm | Được gọi tới | Phase |
|---|---|---|---|
| `core` | Config, database session, `AuthContext`, lỗi, logging | không module nào | 1 |
| `auditing` | Ghi và đọc `audit_event` | core | 1 |
| `organization` | Organization, department | core | 1 |
| `identity` | User, role, đăng nhập, dựng `AuthContext` | core, organization, auditing | 1 |
| `documents` | Upload, lưu file, trích text, chunk, **quy tắc quyền tài liệu**, search | core, organization, auditing, ai_gateway | 1 |
| `ai_gateway` | Gọi LLM và embedding, usage, chi phí, lỗi provider | core | 1 |
| `rag` | Context, câu trả lời, kiểm tra trích dẫn | documents, ai_gateway, auditing | 1 |
| `erp` | Customer, product, quotation, tính tiền | core, auditing | 2 |
| `workflows` | Phê duyệt, Quotation Assistant, Invoice Assistant | erp, documents, ai_gateway, ai_tools, auditing | 2 |
| `ai_tools` | Tool registry, executor, MCP adapter | erp, documents, auditing | 2 |

Phụ thuộc chỉ đi một chiều, không vòng. `tests/test_architecture.py` đọc câu lệnh `import` để giữ luật này, không cần thêm thư viện. Test đó cũng bảo đảm chỉ `ai_gateway/providers/` được gọi ra nhà cung cấp AI.

**`AuthContext` đi ngược chiều phụ thuộc thế nào:** mọi module cần `AuthContext`, nhưng dựng nó phải đọc bảng user của `identity`. Vì vậy `core/auth.py` chỉ định nghĩa `AuthContext` và dependency của FastAPI, còn `main.py` cắm hàm `load_auth_context` của `identity` vào lúc khởi động. Nhờ đó `organization` và `documents` không phải import `identity`.

`ai_tools` là module riêng vì assistant và MCP server phải dùng chung đúng một đường thực thi tool.

## 4. Cấu trúc thư mục Phase 1

```text
enterprise-ai-workspace/
  backend/
    app/
      main.py
      core/            config.py security.py auth.py database.py schemas.py exceptions.py logging.py middleware.py
      modules/
        identity/      router.py schemas.py service.py models.py permissions.py
        organization/  router.py service.py models.py
        documents/     router.py schemas.py service.py models.py access.py storage.py file_check.py extraction.py chunking.py processing.py search.py
        ai_gateway/    contracts.py service.py models.py providers/{fake,anthropic,voyage}.py
        rag/           router.py schemas.py service.py models.py citations.py prompts/
        auditing/      router.py schemas.py service.py models.py
    alembic/  evals/  scripts/seed.py  tests/  pyproject.toml  Dockerfile
  frontend/            (EAW-113)
  docs/
  docker-compose.yml  .env.example  README.md
```

Chỉ tạo thư mục khi có file thật. `shared/`, `workers/`, `infrastructure/` chờ đến phase cần.

**Mức Clean Architecture áp dụng:** `router` (HTTP) gọi `service` (use case, transaction), `service` dùng SQLAlchemy model trực tiếp. Không có repository interface cho từng bảng, vì sẽ không đổi database. Chỉ có interface ở ba nơi thật sự có nhiều bản cài đặt: `LLMProvider`, `EmbeddingProvider`, `FileStorage`. Tính tiền báo giá (Phase 2) là hàm thuần, không phụ thuộc database, để test dễ.

## 5. Một câu hỏi đi qua hệ thống

```mermaid
sequenceDiagram
  participant U as User
  participant R as rag service
  participant D as documents
  participant G as ai_gateway
  U->>R: POST /knowledge/ask
  R->>G: embed question
  R->>D: search(ctx, question, vector)
  D-->>R: chunks the user may read
  Note over R,D: DB connection returned here
  R->>G: generate(prompt, chunks)
  G-->>R: segments with quotes
  R->>R: verify every quote
  R->>R: save answer, citations, audit
  R-->>U: answer + citations
```

Không giữ connection hay transaction trong lúc chờ LLM hay embedding. Nếu giữ, vài chục người hỏi cùng lúc sẽ dùng hết connection pool dù database gần như rảnh.

## 6. Xử lý tài liệu

Trạng thái của `document_version`: `uploaded → processing → ready` hoặc `failed`.

1. Kiểm tra kích thước, magic bytes và dung lượng giải nén. Số trang được kiểm tra ở bước 3, vì phải mở file mới biết.
2. Lưu file gốc với key ngẫu nhiên, ghi database, trả `202 Accepted`.
3. Chạy nền: trích text theo trang, chuẩn hóa Unicode NFC, chia chunk, gọi embedding theo lô, ghi chunk và đổi trạng thái trong một transaction.

Phase 1 dùng `BackgroundTasks` của FastAPI. **Đánh đổi:** server tắt giữa chừng thì tài liệu kẹt ở `processing`; quá 10 phút coi như lỗi và cho xử lý lại. Việc trích PDF cũng chiếm CPU của process API. Phase 3 chuyển đúng hàm đó sang Celery và RabbitMQ, khi OCR làm việc nền đủ nặng.

Ba điều giữ cho API không bị nghẽn khi nhiều người upload cùng lúc:

- **Mỗi lúc chỉ xử lý một tài liệu.** Thư viện PDFium không cho hai luồng gọi cùng lúc, và API cũng cần CPU. Tài liệu đang chờ không chiếm luồng nào.
- **Trả kết nối database trước khi chạy nền.** Mặc định FastAPI đóng session sau khi việc nền xong, nên khoảng 15 lượt upload là hết kết nối. `SessionDep` dùng `scope="function"` để đóng sớm.
- **Lượt chạy cũ không ghi đè lượt mới.** Mỗi lượt nhận việc bằng một câu `UPDATE` và nhớ `processing_started_at`; khi ghi kết quả mà mốc này đã đổi thì bỏ kết quả.

DOCX không có số trang cố định, nên trích dẫn DOCX dùng tiêu đề mục thay cho số trang.

## 7. Sync hay async

Phase 1 dùng endpoint `def` và SQLAlchemy sync. FastAPI chạy chúng trong thread pool, đủ cho demo, dễ debug hơn. Thêm một lý do cụ thể: `psycopg` async không chạy với event loop mặc định của Windows. Chuyển sang async khi cần streaming hoặc khi đo thấy thread pool là nút thắt.

## 8. Môi trường phát triển

| Mục | Hiện trạng ngày 2026-12-29 | Ảnh hưởng |
|---|---|---|
| Máy | Windows 11, i7-8565U, RAM 15,8 GB, lúc đo còn trống 1,5 GB, ổ C trống 65,9 GB | Không chạy embedding model lớn tại chỗ |
| Docker | 29.1.3, Compose 2.40.3, giới hạn **2 CPU và 4 GB** trong `.wslconfig` | Không chạy cùng lúc cả RabbitMQ, Redis, object storage, Grafana |
| Container khác | `vn30-warehouse` (PostgreSQL, Superset) đang chạy | Không dừng, không dùng chung |
| Port đã bị chiếm | 5432, 5672, 15672, 8000 | Dự án dùng PostgreSQL `55432`, API `8010`, UI `5173` |
| Python, Node | Python 3.12.0, Node 22.24, pnpm 10.28 | Đủ |
| Công cụ | `ruff` cài trong venv, chưa có `tesseract` | Tesseract chỉ cần ở Phase 3, chạy trong Docker |
| API key | Không bắt buộc | Có provider giả để làm và test khi chưa có key |
| Git | Git 2.42, `gh` 2.83 | Dự án có repo riêng ở `D:\WorkSpace\enterprise-ai-workspace` |
