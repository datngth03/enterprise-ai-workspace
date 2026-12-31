# Development Log

Mục mới nhất ở trên.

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
