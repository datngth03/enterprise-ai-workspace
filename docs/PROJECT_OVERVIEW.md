# Project Overview

Trạng thái: **đang làm Phase 1.** Tiến độ từng ticket ở [TASK_BACKLOG.md](TASK_BACKLOG.md). Cập nhật 2026-12-31.

## Sản phẩm là gì

Một nền tảng nội bộ để nhân viên hỏi tài liệu, soạn báo giá và kiểm tra hóa đơn với sự trợ giúp của AI. Lời hứa cốt lõi, cũng là điểm khác với một chatbot RAG thông thường:

> AI chỉ thấy và chỉ làm được những gì người đang đăng nhập được phép. Con số tài chính do code tính, quyết định do người duyệt.

## Khối lượng

Ước lượng thô theo từng phase, sẽ hiệu chỉnh theo thực tế.

| Phase | Kết quả demo được | Giờ |
|---|---|---|
| 1. Knowledge Assistant | Hỏi tài liệu, có trích dẫn, đúng quyền, có điểm đánh giá | 36,5 |
| 2. Quotation Assistant, Tool Calling, MCP | Một câu tiếng Việt thành báo giá nháp, quản lý duyệt | 42 |
| 3. Invoice Assistant, xử lý nền | Upload hóa đơn, đối chiếu đơn mua, báo sai lệch | 40 |
| 4. AI Platform | Provider thứ hai, Prompt Library, ngân sách, masking | 30 |
| 5. Production | Monitoring, E2E test, deploy, backup | 35 |
| **Tổng** | | **183,5** |

Với 20 giờ mỗi tuần là khoảng 9 tuần. Với 10 giờ mỗi tuần là khoảng 18 tuần.

**Phạm vi hiện tại:** Phase 1, demo được độc lập. Tiếp theo là Phase 2 với tool calling và MCP. Phase 3 đến 5 làm khi còn thời gian.

**Mốc demo sớm nhất:** xong EAW-101 đến EAW-110 (26,5 giờ), demo bằng Swagger UI. Bộ đánh giá, hybrid search, giao diện và CI làm sau mốc này.

## Kịch bản demo Phase 1 (2 phút)

Dữ liệu mẫu có hai công ty giả lập: Minh An và Hải Phong.

1. Lan (phòng Nhân sự, Minh An) hỏi "Khung lương trưởng nhóm là bao nhiêu?" và nhận câu trả lời kèm trích dẫn, tên file, số trang.
2. Nam (phòng Kinh doanh, Minh An) hỏi đúng câu đó. Hệ thống nói không tìm thấy trong tài liệu Nam được xem, và không để lộ rằng tài liệu tồn tại.
3. Vy (Hải Phong) hỏi câu đó và không thấy gì của Minh An.
4. Mở bảng điểm: Recall@5, tỷ lệ trích dẫn hợp lệ, số lần rò rỉ quyền bằng 0, chi phí mỗi câu.

## Bản đồ tài liệu

| Cần biết | Đọc |
|---|---|
| Phạm vi, vai trò, workflow, tiêu chí nghiệm thu | [REQUIREMENTS.md](REQUIREMENTS.md) |
| Các khối hệ thống, ranh giới module | [ARCHITECTURE.md](ARCHITECTURE.md) |
| Bảng, quan hệ, index | [DATABASE_DESIGN.md](DATABASE_DESIGN.md) |
| Endpoint | [API_SPECIFICATION.md](API_SPECIFICATION.md) |
| Đăng nhập, phân quyền, tenant isolation, mối đe dọa | [SECURITY_DESIGN.md](SECURITY_DESIGN.md) |
| RAG, AI Gateway, tool, MCP | [AI_ARCHITECTURE.md](AI_ARCHITECTURE.md) |
| Cách chấm điểm AI | [AI_EVALUATION.md](AI_EVALUATION.md) |
| Ticket, phụ thuộc, rủi ro | [TASK_BACKLOG.md](TASK_BACKLOG.md) |
| Cách kiểm thử | [TEST_PLAN.md](TEST_PLAN.md) |
| Chạy và triển khai | [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) |
| Vì sao chọn vậy | [DECISION_LOG.md](DECISION_LOG.md) |
| Đã làm gì, khi nào | [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md) |
