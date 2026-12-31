# Requirements

## 1. Phạm vi MVP

MVP là ba workflow A, B, C, làm theo thứ tự, mỗi workflow là một phase demo được. **Phase 1 chỉ có Workflow A.** Yêu cầu của B và C ghi ở mức đủ để kiến trúc Phase 1 không cản đường, và sẽ chi tiết hóa khi tới phase đó.

## 2. Vai trò và quyền

Một user thuộc đúng một organization và một department, có một hoặc nhiều role, và một mức clearance.

| Permission | employee | knowledge_manager | sales_staff | sales_manager | accountant | org_admin |
|---|---|---|---|---|---|---|
| `document.read`, `knowledge.ask` | x | x | x | x | x | x |
| `document.upload`, `document.manage` | | x | | | | |
| `customer.read`, `product.read`, `quotation.create` | | | x | x | | |
| `quotation.approve` | | | | x | | |
| `invoice.upload`, `invoice.confirm` | | | | | x | |
| `report.read` | | | | x | x | |
| `user.manage`, `audit.read`, `usage.read` | | | | | | x |

Phase 1 dùng ba role: `employee`, `knowledge_manager`, `org_admin`.

**Quy tắc xem tài liệu**, áp dụng giống nhau cho danh sách, tải file, tìm kiếm, hỏi đáp và MCP:

1. Tài liệu cùng organization với user, và
2. tài liệu không gắn department, hoặc gắn đúng department của user, và
3. `document.classification <= user.clearance`, theo thứ tự `public < internal < confidential < restricted`.

`org_admin` quản lý người dùng nhưng **không** được bỏ qua quy tắc này: quản trị hệ thống không đồng nghĩa với quyền đọc bảng lương.

## 3. Workflow

**A. Knowledge Assistant (Phase 1).** Đăng nhập → nạp organization, department, role, clearance từ database → tìm chunk, có lọc quyền ngay trong SQL → LLM trả lời từ các chunk đó → code kiểm tra từng trích dẫn → trả lời, ghi usage và audit. Không đủ căn cứ thì nói không đủ.

**B. Quotation Assistant (Phase 2).** Người bán viết yêu cầu → AI trích customer, product, số lượng → thiếu hoặc trùng tên thì hỏi lại → backend lấy giá và tính tiền → bản nháp → người bán xem, gửi duyệt → `sales_manager` duyệt hoặc từ chối → lưu, ghi audit. Người tạo không được tự duyệt. Sửa báo giá sau khi gửi thì phải duyệt lại.

**C. Invoice Assistant (Phase 3).** Kế toán upload hóa đơn → kiểm tra và lưu bản gốc → trích field → code kiểm tra tổng, thuế, trùng lặp → đối chiếu đơn mua → liệt kê sai lệch → người xác nhận.

## 4. Functional requirements

| ID | Yêu cầu | Phase |
|---|---|---|
| FR-01 | Đăng nhập bằng email và mật khẩu, nhận access token | 1 |
| FR-02 | Mọi request nghiệp vụ gắn với một user và một organization đã xác thực | 1 |
| FR-03 | Upload PDF (có text layer) và DOCX, kèm title, department, classification | 1 |
| FR-04 | Xem trạng thái xử lý; xử lý lại tài liệu bị lỗi | 1 |
| FR-05 | Danh sách, chi tiết, tải file gốc theo quy tắc quyền | 1 |
| FR-06 | Tìm kiếm ngữ nghĩa và từ khóa trong tài liệu được phép xem | 1 |
| FR-07 | Hỏi đáp có trích dẫn: tên tài liệu, số trang (nếu định dạng có trang), câu nguyên văn | 1 |
| FR-08 | Nói rõ khi không đủ căn cứ | 1 |
| FR-09 | Ghi token, chi phí ước tính, latency cho mỗi lần gọi model | 1 |
| FR-10 | Audit đăng nhập, upload, tải file, hỏi đáp, lần bị từ chối | 1 |
| FR-11 | Giới hạn số câu hỏi mỗi user mỗi ngày | 1 |
| FR-12 | Refresh token, đăng xuất, quản lý user, version tài liệu, cấp quyền riêng cho từng tài liệu | 2 |
| FR-13 | Customer, product, giá, quotation; báo giá qua AI; phê duyệt | 2 |
| FR-14 | Business tool dùng chung cho assistant và MCP server | 2 |
| FR-15 | Supplier, purchase order, hóa đơn đầu vào, đối chiếu, xác nhận | 3 |
| FR-16 | XLSX và OCR cho bản scan | 3 |
| FR-17 | Prompt Library, provider thứ hai, ngân sách theo organization, masking, báo cáo | 4 |
| FR-18 | Notification, nháp hợp đồng, dashboard vận hành | 5 |

## 5. Non-functional requirements

Các con số là mục tiêu để đo, chưa phải kết quả.

| ID | Yêu cầu | Mục tiêu |
|---|---|---|
| NFR-01 | Rò rỉ dữ liệu giữa tenant, department, clearance trong bộ test | 0 |
| NFR-02 | Search p95 với 10.000 chunk, không tính thời gian gọi embedding API | < 500 ms |
| NFR-03 | Trả lời câu hỏi p95 | < 20 giây |
| NFR-04 | RAM của các container Phase 1 | < 1 GB |
| NFR-05 | Test chạy được khi không có API key và không tốn tiền | 100% test trong CI |
| NFR-06 | Từ máy sạch có Docker đến demo | theo README, không bước ẩn |
| NFR-07 | Secret | chỉ trong biến môi trường, không vào Git và log |
| NFR-08 | Thời gian lưu | UTC, `timestamptz` |

## 6. Acceptance criteria của Phase 1

| ID | Tiêu chí |
|---|---|
| AC-01 | Sai mật khẩu 5 lần trong 15 phút cho một email thì lần sau nhận 429. |
| AC-02 | User organization A dùng ID tài liệu của organization B ở mọi endpoint đều nhận 404. |
| AC-03 | Tài liệu ngoài department hoặc vượt clearance không xuất hiện trong danh sách, tìm kiếm, hỏi đáp; tải file nhận 404. |
| AC-04 | File quá 20 MB nhận 413; file giả phần mở rộng nhận 415; cả hai không để lại file hay bản ghi. |
| AC-05 | PDF và DOCX hợp lệ đạt trạng thái `ready`. Tài liệu lỗi có `error_code` và xử lý lại được. |
| AC-06 | Mỗi câu trả lời `answered` có ít nhất một trích dẫn, và mọi câu trích có nguyên văn trong chunk mà user được xem. |
| AC-07 | Câu hỏi ngoài tài liệu trả về `insufficient_context`. |
| AC-08 | Mỗi lần gọi model tạo một bản ghi `ai_request`; mỗi câu hỏi tạo một `audit_event`, và audit không chứa nội dung câu hỏi. |
| AC-09 | Bộ đánh giá 30 câu: rò rỉ quyền = 0 và trích dẫn hợp lệ = 100% là điều kiện bắt buộc; Recall@5 ≥ 0,85 là mục tiêu, chốt lại sau lần đo đầu. |
| AC-10 | Đổi classification hoặc department có hiệu lực ngay ở lần tìm kiếm kế tiếp, không cần index lại. |

## 7. Ngoài phạm vi

Ngoài MVP: SSO/SAML, thanh toán, ký số, app mobile, sửa tài liệu trực tuyến, fine-tuning, agent tự gửi email hay báo giá ra ngoài, text-to-SQL, Kubernetes, microservices, một user thuộc nhiều organization.

Ngoài Phase 1: chat nhiều lượt, streaming, XLSX, OCR, đăng ký tài khoản (user tạo bằng seed script), ERP, MCP.

## 8. Điểm cần làm rõ

| Vấn đề | Cách xử lý |
|---|---|
| Workflow C so với purchase order, nhưng module ERP chưa có `purchase_order` và `supplier`. `invoice` trong ERP là hóa đơn bán ra, còn Workflow C xử lý hóa đơn mua vào. | Thêm `supplier`, `purchase_order`, `supplier_invoice` ở Phase 3, tách khỏi hóa đơn bán ra. |
| Chưa xác định `GetBusinessReport` gồm những báo cáo nào. | Danh sách báo cáo cố định có tham số, ví dụ doanh số báo giá theo tháng. Không cho LLM viết SQL. |
| Chưa chốt ngưỡng giảm giá, thuế, cách làm tròn. | Chốt ở đầu Phase 2. Giả định tạm: VND, làm tròn từng dòng về đồng, thuế suất là dữ liệu có ngày hiệu lực. |
| Hóa đơn đầu vào có thể là XML, PDF hoặc bản scan. | Hóa đơn điện tử Việt Nam có file XML cấu trúc sẵn, nên đọc XML trước, PDF sau, OCR sau cùng. Kiểm tra dữ liệu mẫu có XML ở đầu Phase 3. |
