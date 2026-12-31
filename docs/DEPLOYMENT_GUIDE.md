# Deployment Guide

## Chạy trên máy phát triển

Cần Docker và Python 3.12 trở lên. Chạy từ thư mục gốc của repo:

```powershell
Copy-Item .env.example .env   # đổi mọi giá trị change-me
docker compose up -d --wait
cd backend
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m alembic upgrade head   # tạo bảng
.venv\Scripts\python -m scripts.seed           # hai công ty mẫu, chạy lại không tạo trùng
.venv\Scripts\python -m uvicorn app.main:create_app --factory --port 8010
```

Mở http://127.0.0.1:8010/docs. `/health/live` cho biết process đang chạy, `/health/ready` cho biết database có trả lời.

Thử đăng nhập trong trang `/docs`: gọi `POST /api/v1/auth/login` với `lan@minh-an.example` và mật khẩu `SEED_PASSWORD`, chép `access_token`, bấm **Authorize** rồi dán vào. Sau đó gọi `GET /api/v1/me`.

Thử phân quyền: bằng tài khoản Lan, upload một file với `classification` là 2, rồi gọi `POST /api/v1/knowledge/search` với vài từ có trong file. Đăng nhập lại bằng `nam@minh-an.example` và tìm đúng câu đó: Nam không thấy tài liệu này.

Khi API trả lỗi, lấy `request_id` trong response rồi tìm mã đó trong log của API để thấy nguyên nhân.

Đổi schema: sửa `models.py`, rồi tạo migration, đọc lại file sinh ra và chạy nó:

```powershell
.venv\Scripts\python -m alembic revision --autogenerate --rev-id <số tiếp theo> -m "mo ta ngan"
.venv\Scripts\python -m alembic upgrade head
```

Kiểm tra code, chạy trong `backend`. Test tự bật một PostgreSQL tạm nên Docker phải đang chạy:

```powershell
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check
.venv\Scripts\python -m ruff format --check
```

| Thành phần | Port | Ghi chú |
|---|---|---|
| PostgreSQL | 55432 | 5432 đang do container `vn30-warehouse` dùng |
| API | 8010 | 8000 đang bị chiếm |
| UI | 5173 | Mặc định của Vite |

Chỉ PostgreSQL chạy trong Docker. API và UI chạy trực tiếp để sửa code nhanh.

| Biến môi trường | Bắt buộc | Ghi chú |
|---|---|---|
| `DATABASE_URL` | có | Mật khẩu phải trùng `POSTGRES_PASSWORD` |
| `POSTGRES_PASSWORD` | có | Docker Compose dùng để tạo database lần đầu |
| `SEED_PASSWORD` | khi chạy seed | Mật khẩu chung của các user mẫu, ví dụ `lan@minh-an.example` |
| `JWT_SECRET` | có | Ngẫu nhiên, ít nhất 32 ký tự; thiếu hoặc ngắn hơn thì ứng dụng không khởi động. Đổi giá trị này thì mọi token đã phát hết hiệu lực |
| `STORAGE_DIR` | có | Thư mục chứa file đã upload, nằm ngoài repo. API tự tạo thư mục cuối, thư mục cha phải có sẵn. Backup cần cả database và thư mục này |
| `LLM_PROVIDER` | không | `fake` (mặc định) hoặc `anthropic`. Với `anthropic`, API khởi động chậm hơn khoảng 12 giây trên máy phát triển vì phải nạp SDK |
| `EMBEDDING_PROVIDER` | không | `fake` (mặc định) hoặc `voyage`. Đổi giá trị này thì tài liệu cũ không tìm thấy nữa cho tới khi gọi `reprocess` |
| `ANTHROPIC_API_KEY`, `VOYAGE_API_KEY` | khi dùng provider thật | Điền vào `.env`; file này không vào Git |
| `DAILY_QUESTION_LIMIT` | từ EAW-110, không bắt buộc | Mặc định 50 câu mỗi user |

## Điều kiện trước khi đưa lên Internet (Phase 5)

- [ ] HTTPS, cookie và CORS đúng tên miền
- [ ] Secret nằm trong secret store, không trong image
- [ ] RLS bật, API dùng database role không sở hữu bảng
- [ ] Backup tự động **và đã khôi phục thử thành công**
- [ ] Spend limit ở mọi tài khoản AI
- [ ] Cảnh báo khi lỗi 5xx hoặc chi phí tăng bất thường
- [ ] Dữ liệu demo là giả lập, có tài khoản demo chỉ đọc
- [ ] Đã rà soát lại threat model trong [SECURITY_DESIGN.md](SECURITY_DESIGN.md)

Nơi deploy chưa chọn; quyết định ở EAW-504 theo chi phí lúc đó.
