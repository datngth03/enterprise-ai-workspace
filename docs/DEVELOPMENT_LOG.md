# Development Log

Mục mới nhất ở trên.

## 2026-12-31: Sửa lỗi tài liệu đã xóa và đổi tên

**Đã làm**
- Tài liệu bị xóa khi đang chờ hoặc đang xử lý thì không còn được gửi tới provider embedding và không giữ chunk.
- Đổi tên tài liệu thì xử lý lại, vì vector chứa cả tên. Trước đây vector giữ tên cũ và `reprocess` trả 409. Đổi phòng ban, hoặc đổi classification giữa các mức dưới `restricted`, vẫn không tốn lần embedding nào.

**Đã kiểm tra**
- 276 test đạt; Ruff sạch. Bốn test mới thất bại trên code cũ và đạt sau khi sửa.

**Đánh đổi:** trong lúc xử lý lại, search tạm thời không thấy tài liệu vừa đổi tên. Provider lỗi đúng lúc đó thì tài liệu thành `failed`, phải gọi `reprocess`.

## 2026-12-31: Gọi LLM qua gateway (EAW-109)

**Đã làm**
- Interface `LLMProvider` với bản giả và bản Anthropic, chọn bằng `LLM_PROVIDER`. Chưa có endpoint nào dùng, phần đó thuộc EAW-110.
- Gateway kiểm tra `stop_reason` và schema của câu trả lời, ghi token và chi phí vào `ai_request`, kể cả khi câu trả lời hỏng. Migration `0006`.
- Một lần thử lại dùng chung cho cả hai provider, thay cho retry của SDK (D-19).

**Đã kiểm tra**
- 269 test đạt khi đường ra Internet bị chặn, và biến môi trường không thể bật provider trả phí trong test; Ruff sạch. Cố tình cài 18 lỗi vào bản sao, test bắt được cả 18.
- Gọi server Anthropic thật với key sai: báo `ai_request_rejected`, có `ai_request`, key và câu hỏi không lọt vào log. Thiếu key thì ứng dụng không khởi động.

**Phát hiện:** SDK `anthropic` mất khoảng 12 giây để nạp trên máy phát triển, nên chỉ nạp khi được chọn. SDK cũng đọc địa chỉ server từ biến `ANTHROPIC_BASE_URL`; địa chỉ đã được ghim trong code để key không đi nhầm chỗ.

**Chưa kiểm tra:** câu trả lời thật, thời gian trả lời và chi phí thật của Claude, vì chưa có API key.

## 2026-12-31: Tìm kiếm có phân quyền (EAW-108), hết Sprint 1A

**Đã làm**
- Module `rag` và `POST /api/v1/knowledge/search`. Quy tắc quyền nằm ngay trong câu SQL tìm vector.
- Không giữ kết nối database trong lúc chờ provider. Audit ghi số kết quả, không ghi câu tìm kiếm.

**Đã kiểm tra**
- 229 test đạt; Ruff sạch. Cố tình cài 9 lỗi vào bản sao, trong đó có lỗi lọc quyền sau khi tìm, test bắt được cả 9.
- Demo 1A qua API thật trên database tạm: Lan và Nam gõ cùng một câu, Lan thấy khung lương ở đầu, Nam không thấy, người của công ty khác không có kết quả. Đổi quyền tài liệu thì lần tìm kế tiếp đổi theo.
- NFR-02 với 10.000 chunk: một người dùng p95 161 ms, đạt mức 500 ms. Năm người tìm cùng lúc p95 568 ms.

**Chưa kiểm tra:** chất lượng tìm theo nghĩa, vì mới chạy với provider giả; PDF tiếng Việt thực tế.

## 2026-12-31: AI gateway và embedding (EAW-107)

**Đã làm**
- Module `ai_gateway`: interface `EmbeddingProvider`, bản giả chạy offline và bản Voyage; lỗi của provider đổi về một bộ lỗi chung.
- Bảng `ai_request` ghi mọi lần gọi, kể cả lần lỗi; migration `0005` thêm cột vector vào `document_chunk`.
- Tài liệu `restricted` không bao giờ được gửi tới provider. Quyền được đọc lại ngay trước khi gửi.
- `tests/test_architecture.py` giữ ranh giới giữa các module.

**Đã kiểm tra**
- 204 test đạt, không cần mạng; Ruff sạch. Cố tình cài 14 lỗi vào bản sao: lần đầu test bỏ sót một lỗi (nội dung lỗi của provider bị ghi vào log), đã siết lại test và bắt được cả 14.
- Gọi server Voyage thật với key sai: tài liệu báo `ai_request_rejected`, có `ai_request`, key không lọt vào log. Đổi sang bản giả rồi xử lý lại thì đạt `ready`.
- Nâng cấp một database đã có chunk từ trước: tài liệu cũ báo `embedding_missing` và xử lý lại được.

**Chưa kiểm tra:** Voyage với key thật.

## 2026-12-31: Trích text và chia chunk (EAW-106)

**Đã làm**
- Trích text từ PDF (`pypdfium2`) và DOCX (`python-docx`), chuẩn hóa Unicode NFC, chia chunk có số trang và tiêu đề mục.
- Bảng `document_chunk` và migration `0004`.
- Xử lý nền sau khi upload; `POST /documents/{id}/reprocess` cho tài liệu lỗi hoặc bị kẹt.
- Tài liệu `restricted` đạt `ready` nhưng không có chunk.

**Phát hiện khi thử**
- Word ghi cả chân trang lên đầu phần text của mỗi trang, nên phải tìm dòng lặp ở cả hai đầu trang.
- FastAPI giữ kết nối database cho tới khi việc nền xong. Đã sửa để trả kết nối trước.
- DOCX 125 KB có thể tốn hơn 700 MB RAM khi đọc. Đã giới hạn lượng XML.

**Đã kiểm tra**
- 173 test đạt; Ruff sạch. Cố tình cài 19 lỗi vào bản sao: lần đầu test bỏ sót một lỗi (số tiền bị nhầm là số trang), đã siết lại test và bắt được cả 19.
- PDF do Word và Edge xuất: đủ dấu tiếng Việt, đúng thứ tự trên trang hai cột.
- Chạy API thật: 60 lượt upload cùng lúc xong trong 18 giây, trong lúc đó `GET /me` vẫn trả lời với trung vị 29 ms (lúc rảnh 22 ms). Tắt đột ngột server khi đang xử lý, bật lại: 11 tài liệu bị kẹt đều xử lý lại được, không trùng chunk.

**Chưa kiểm tra:** PDF tiếng Việt lấy từ thực tế; các file thử đều tự tạo.

## 2026-12-31: Tài liệu và quyền xem (EAW-105)

**Đã làm**
- Bảng `document`, `document_version` và migration `0003`.
- Upload PDF và DOCX, danh sách, chi tiết, tải, sửa, xóa. Quy tắc xem tài liệu nằm ở một chỗ duy nhất: `documents/access.py`.
- File lưu ở `STORAGE_DIR` với tên ngẫu nhiên; loại file xác định từ nội dung, không tin tên file.
- Giới hạn dung lượng cho mọi request.

**Đã kiểm tra**
- 130 test đạt; Ruff sạch. Access matrix thử 24 tài liệu với 4 user qua mọi endpoint, so với bảng viết tay. Một test báo lỗi nếu có endpoint mới nhận ID mà chưa nằm trong ma trận.
- Cố tình cài 9 lỗi vào một bản sao: test bắt được cả 9.
- Chạy API thật: file 19 MB tải về giống từng byte; 25 MB và 90 MB nhận 413 đúng định dạng lỗi; không sót file nào trong thư mục lưu trữ và thư mục tạm.

**Chưa làm:** tài liệu dừng ở trạng thái `uploaded`. Trích text và xử lý lại thuộc EAW-106.

## 2026-12-31: Lỗi, log và audit (EAW-104)

**Đã làm**
- Mỗi request có một `X-Request-ID`, xuất hiện trong response, log và `audit_event`.
- Mọi lỗi dùng chung một định dạng. Service ném lớp con của `AppError`, router không phải chuyển đổi lỗi.
- Log JSON, mỗi request một dòng; log của Uvicorn cũng đi qua định dạng này.
- Audit khi thiếu permission và khi đăng nhập lúc đang bị chặn; `GET /audit-events` cho `org_admin`.

**Đã kiểm tra**
- 78 test đạt; Ruff sạch. Cố tình cài 8 lỗi vào một bản sao: lần đầu test bỏ sót một lỗi (lần bị chặn làm kéo dài thời gian khóa), đã siết lại test và bắt được cả 8.
- Chạy API thật trên một database tạm rồi đổi tên một bảng để gây lỗi 500 thật: response không lộ chi tiết, tìm theo `request_id` trong log ra đúng lỗi, server vẫn chạy tiếp.
- Toàn bộ log là JSON hợp lệ, không chứa mật khẩu hay token.

## 2026-12-31: Đăng nhập và phân quyền (EAW-103)

**Đã làm**
- `POST /auth/login`, `GET /me`, `GET /departments`; access token HS256 hạn 60 phút.
- `AuthContext` dựng lại từ database ở mỗi request; `require(Permission.X)` trả 403 khi thiếu permission.
- Bảng `audit_event` và migration `0002`, làm sớm hơn kế hoạch vì AC-01 đếm lần sai từ bảng này. EAW-104 làm phần còn lại.

**Đã kiểm tra**
- 59 test đạt; Ruff sạch. Cố tình cài 5 lỗi vào một bản sao (quên `commit`, bỏ kiểm tra user bị khóa, bỏ lọc công ty, bỏ kiểm tra permission, nhận token không có hạn): test bắt được cả 5.
- Chạy API thật trên một database tạm: khóa Lan thì request kế tiếp nhận 401; sai 5 lần thì lần sau nhận 429 dù đúng mật khẩu.
- Thời gian trả lời khi email có thật và không có thật ngang nhau, khoảng 140 đến 170 ms.
- Log của API không chứa mật khẩu và token đã dùng khi thử.

## 2026-12-31: Công ty, phòng ban, người dùng (EAW-102)

**Đã làm**
- Bảng `organization`, `department`, `app_user`, `user_role` và migration `0001`.
- `scripts/seed.py` tạo Minh An và Hải Phong với bốn user trong [TEST_PLAN.md](TEST_PLAN.md). Mật khẩu lấy từ `SEED_PASSWORD`, lưu dạng Argon2id.
- Test chạy trên PostgreSQL thật bằng Testcontainers.

**Đã kiểm tra**
- 17 test đạt; Ruff sạch. Cả lượt mất khoảng 35 giây, phần lớn là chờ container khởi động.
- Migration lên, xuống, lên lại được; `alembic check` không thấy khác biệt giữa model và schema.
- Chuyển một user sang phòng ban của công ty khác bằng SQL: PostgreSQL từ chối do `fk_app_user_organization_id_department_id`.
- Chạy seed hai lần không tạo dữ liệu trùng.

**Ghi chú:** role hợp lệ nằm ở cả `Role` trong Python và `CHECK` trong database, nên thêm role mới cần kèm một migration.

## 2026-12-31: Khung dự án (EAW-101)

**Đã làm**
- Chốt phạm vi Phase 1 và các quyết định U-2 đến U-6.
- Repo Git riêng, `pyproject.toml` ghim phiên bản, cấu hình bằng biến môi trường, `/health/live`, `/health/ready`, Docker Compose cho PostgreSQL ở port 55432.

**Đã kiểm tra**
- 5 test đạt; `ruff check` và `ruff format --check` sạch.
- Chạy API thật với một PostgreSQL 18 tạm ở port 55432: `ready` trả 200, tắt database thì trả 503 trong khi `live` vẫn 200, bật lại thì `ready` về 200. Log không chứa mật khẩu.
- `docker compose up -d --wait` với image `pgvector/pgvector:1.0.0-pg17`: PostgreSQL 17.12, extension `vector` 1.0.0 có sẵn. API thật trả `ready` 200, dừng container thì 503, bật lại thì về 200.

**Sự cố:** Docker Desktop báo lỗi "The file cannot be accessed by the system" ở `%LOCALAPPDATA%\Docker\run`. Xóa hai file socket cũ trong đó và mở lại Docker Desktop từ PowerShell thường thì chạy được.

**Ghi chú:** Starlette cảnh báo `TestClient` sẽ bỏ `httpx`, thay bằng `httpx2`. Hiện vẫn chạy bình thường.

## 2026-12-29: Khởi tạo (EAW-001)

**Đã làm**
- Kiểm tra môi trường; kết quả ở mục 8 của [ARCHITECTURE.md](ARCHITECTURE.md).
- Viết yêu cầu, thiết kế, backlog và các tài liệu trong thư mục này.
- Tra phiên bản thư viện, giấy phép, giá embedding từ nguồn chính thức.

- Kiểm tra tài liệu bằng script: link nội bộ, mã ticket, phụ thuộc, tổng giờ, acceptance criteria đều khớp; ba sơ đồ Mermaid đúng cú pháp.

**Phát hiện đáng chú ý**
- Repo MinIO đã lưu trữ, không còn bảo trì (U-4).
- PyMuPDF dùng AGPL hoặc giấy phép thương mại (U-4).
- Workflow C cần thêm `purchase_order` và `supplier` trong module ERP.
- Docker chỉ có 4 GB RAM và 2 CPU; port 5432, 5672, 15672, 8000 đã bị chiếm.

**Chưa làm**
- Chưa có source code, chưa tạo repo Git, chưa cài gói nào.
- Chưa gọi API của Claude hay Voyage. Mọi con số chi phí là ước tính.

**Tiếp theo:** chốt U-2 đến U-6, rồi bắt đầu EAW-101.
