# Decision Log

## Quyết định về phạm vi, chốt ngày 2026-12-31

| ID | Quyết định | Vì sao |
|---|---|---|
| U-2 | Chỉ làm Phase 1 trước | Demo được độc lập; cả năm phase cần khoảng 183,5 giờ |
| U-3 | Hoãn Redis, RabbitMQ, Celery, object storage sang Phase 3 và 4 | Docker trên máy chỉ có 4 GB; Phase 1 chưa có việc nào cần chúng |
| U-4 | `pypdfium2` thay PyMuPDF; ổ đĩa thay MinIO ở Phase 1, kho S3 khác ở Phase 3 | PyMuPDF dùng AGPL hoặc giấy phép trả tiền; repo MinIO ngừng bảo trì từ 25/04/2026 |
| U-5 | `claude-opus-5-6` và `voyage-4`, trần $15 cho Phase 1 | Ước tính khoảng $12; viết code và test Sprint 1A chưa cần key |
| U-6 | Dự án ở `D:\WorkSpace\enterprise-ai-workspace`, repo Git riêng | Tách khỏi repo Git của thư mục home |

Để tới phase sau mới cần: ngưỡng giảm giá phải duyệt và cách làm tròn (Phase 2); có mẫu hóa đơn XML hay không (Phase 3).

## Quyết định kỹ thuật

Trạng thái chung: **đang áp dụng** từ 2026-12-31.

| ID | Quyết định | Lý do | Đánh đổi |
|---|---|---|---|
| D-01 | Modular Monolith, một database | Một người làm; ranh giới giữ bằng test import | Không scale riêng từng module |
| D-02 | Làm theo lát cắt dọc: mỗi phase một workflow chạy trọn | Demo sớm, phát hiện sai sớm | Một số phần nền phải sửa lại sau |
| D-03 | Multi-tenant bằng `organization_id` và composite FK; RLS ở Phase 2 | Rẻ, database tự chặn liên kết chéo | Phase 1 còn dựa vào code cho phần đọc |
| D-04 | Quyền đọc từ database mỗi request, không nhúng vào JWT | Thu hồi có hiệu lực ngay | Thêm một query |
| D-05 | Lọc quyền trong câu SQL tìm vector | Lọc sau thì thiếu kết quả và rò tín hiệu | Query phức tạp hơn |
| D-06 | Chưa dùng HNSW | Dữ liệu nhỏ, tìm chính xác không bỏ sót | Phải thêm khi dữ liệu lớn |
| D-07 | Endpoint và SQLAlchemy sync | Đơn giản, dễ debug; `psycopg` async vướng event loop mặc định của Windows | Kém hơn khi rất nhiều request chờ cùng lúc |
| D-08 | `pypdfium2` thay PyMuPDF | Giấy phép BSD/Apache, không ràng buộc khi sản phẩm đóng mã nguồn | Trích bảng kém hơn; đổi lại được vì nằm sau một hàm |
| D-09 | `FileStorage`: ổ đĩa ở Phase 1, API S3 ở Phase 3 | Không thêm container; mã S3 dùng được với nhiều kho. Ứng viên chạy tại chỗ là SeaweedFS, chưa đánh giá | Chưa chạy được nhiều server |
| D-10 | `BackgroundTasks` trước, Celery sau | Không cần broker khi chỉ có một việc nền ngắn | Server tắt thì phải xử lý lại |
| D-11 | Trích dẫn bằng câu nguyên văn, code kiểm tra | Không phụ thuộc provider; chặn trích dẫn bịa | Tốn thêm token đầu ra |
| D-12 | Workflow A không dùng agent hay tool | Luôn phải tìm kiếm, nên code làm rẻ hơn và ít bề mặt tấn công hơn | Không tự tìm nhiều vòng |
| D-13 | Vòng lặp tool tự viết trên Messages API, không dùng Managed Agents hay LangChain | Phải chèn quyền, audit, bước duyệt; giữ được nhiều provider; luồng chạy tường minh | Tự bảo trì vòng lặp |
| D-14 | LLM không có tham số giá, không có tool duyệt | Giá trị tài chính do code tính, người quyết | Ít "tự động" hơn |
| D-15 | Mọi AI provider có bản giả | Test miễn phí, chạy được khi chưa có key | Bản giả không nói gì về chất lượng |
| D-16 | Không LangChain, LlamaIndex | RAG ở đây chỉ vài trăm dòng; tự viết thì dễ kiểm soát | Không có sẵn connector |
| D-17 | Trả 404 thay 403 khi không được xem tài liệu | 403 xác nhận tài liệu có tồn tại | Khó phân biệt lỗi khi debug; xem audit |
| D-18 | Gọi Voyage bằng `httpx`, không dùng SDK `voyageai` | SDK kéo theo 38 gói, gồm LangChain, NumPy và Pillow, trong khi chỉ cần một endpoint | Tự viết khoảng 90 dòng cho lỗi, retry và kiểm tra kết quả |
| D-19 | Tắt retry của SDK Anthropic, dùng một lần thử lại tự viết | SDK chờ đúng bằng `retry-after` của server, không có giới hạn trên, và gọi lại cả khi timeout. Khi bị rate limit, các luồng của API có thể cùng ngủ và làm treo cả hệ thống | Có thể thử lại quá sớm; lần thứ hai cũng lỗi thì người dùng phải tự hỏi lại |

## Phiên bản đã tra trên PyPI ngày 2026-12-29

FastAPI 0.170.1, Pydantic 2.14.4, SQLAlchemy 2.1.10, Alembic 1.20.1, psycopg 3.3.11, pgvector 0.5.1, anthropic 2.25.0, mcp 2.4.1, celery 5.7.0, pypdfium2 5.16.1, python-docx 1.2.0, PyJWT 2.15.1, argon2-cffi 25.1.0, testcontainers 4.16.0, ruff 0.17.8, python-multipart 0.0.37 (FastAPI bắt buộc phải có để nhận file). Theo metadata, tất cả hỗ trợ Python 3.12. Chưa cài thử cùng nhau; Phiên bản đang dùng được ghim trong `backend/pyproject.toml`, thêm dần theo từng ticket.

## Nguồn

- MinIO ngừng bảo trì: https://github.com/minio/minio
- Giấy phép PyMuPDF: https://pymupdf.readthedocs.io/en/latest/about.html
- Embedding và Voyage: https://platform.claude.com/docs/en/build-with-claude/embeddings
- Giá Voyage: https://docs.voyageai.com/docs/pricing
- Citations bằng `search_result`: https://platform.claude.com/docs/en/build-with-claude/search-results
- Tìm vector có lọc: https://github.com/pgvector/pgvector
- MCP Python SDK: https://github.com/modelcontextprotocol/python-sdk
