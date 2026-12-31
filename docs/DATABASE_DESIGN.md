# Database Design

PostgreSQL 17 với pgvector 1.0, image `pgvector/pgvector:1.0.0-pg17`.

## 1. Quy ước

- Khóa chính `uuid`, trừ `audit_event` dùng `bigint identity` để giữ thứ tự.
- Mọi bảng nghiệp vụ có `organization_id NOT NULL`. Ngoại lệ: `organization` (chính là tenant) và `audit_event` (đăng nhập sai với email lạ không thuộc organization nào).
- **Composite foreign key:** bảng cha có `UNIQUE (organization_id, id)`, bảng con tham chiếu cả cặp. Nhờ vậy database từ chối một tài liệu của công ty A gắn vào phòng ban của công ty B, kể cả khi code có bug.
- Trạng thái là `text` kèm `CHECK`, không dùng `ENUM` của PostgreSQL vì khó đổi trong migration.
- Tiền: `NUMERIC(18,2)` và cột `currency`. Không dùng `float`.

**Migration là gì:** mỗi thay đổi schema là một file có thứ tự, chạy bằng Alembic, để mọi máy có cùng cấu trúc. Đánh đổi: không sửa migration đã phát hành, phải viết file mới.

## 2. Phase 1: 11 bảng

```mermaid
erDiagram
  organization ||--o{ department : has
  organization ||--o{ app_user : has
  department ||--o{ app_user : groups
  app_user ||--o{ user_role : has
  department |o--o{ document : owns
  document ||--|{ document_version : has
  document_version ||--o{ document_chunk : split_into
  app_user ||--o{ knowledge_query : asks
  knowledge_query ||--o{ knowledge_citation : cites
  document_version ||--o{ knowledge_citation : source
  knowledge_query |o--o| ai_request : uses
  app_user |o--o{ audit_event : acts
```

| Bảng | Cột chính (ngoài `id`, `organization_id`, `created_at`) | Ràng buộc và index |
|---|---|---|
| `organization` | `name`, `slug`, `is_active` | `UNIQUE(slug)` |
| `department` | `name` | `UNIQUE(organization_id, name)` |
| `app_user` | `email`, `password_hash`, `full_name`, `department_id`, `clearance`, `is_active` | `UNIQUE(lower(email))`; `clearance` 0 đến 3 |
| `user_role` | `user_id`, `role` | `PK(user_id, role)`; `CHECK` role hợp lệ |
| `document` | `title`, `department_id` (NULL là toàn công ty), `classification`, `created_by`, `deleted_at` | index `(organization_id, department_id)`; `classification` 0 đến 3 |
| `document_version` | `document_id`, `version_no`, `file_name`, `mime_type`, `size_bytes`, `sha256`, `storage_key`, `status`, `error_code`, `page_count`, `is_current`, `processing_started_at` | `UNIQUE(document_id, version_no)`; `UNIQUE(document_id) WHERE is_current`; `UNIQUE(storage_key)` |
| `document_chunk` | `document_version_id`, `ordinal`, `page_from`, `page_to`, `heading`, `content`, `search_text`, `content_tsv`, `embedding vector(1024)`, `embedding_model` | `UNIQUE(document_version_id, ordinal)`; index `organization_id`; GIN `content_tsv`; `ON DELETE CASCADE` theo version. `search_text`, `content_tsv` ở EAW-111 |
| `knowledge_query` | `user_id`, `question`, `answer`, `outcome`, `ai_request_id` | index `(organization_id, user_id, created_at)` |
| `knowledge_citation` | `query_id`, `ordinal`, `document_version_id`, `chunk_id`, `page_from`, `quote` | `chunk_id` thành NULL khi index lại; version và trang vẫn còn |
| `ai_request` | `user_id`, `purpose`, `provider`, `model`, `prompt_name`, `prompt_version`, `input_tokens`, `output_tokens`, `cache_read_tokens`, `cost_usd NUMERIC(12,6)`, `latency_ms`, `status`, `error_code` | index `(organization_id, created_at)`, `(user_id, created_at)`. Các cột `prompt_*` thêm ở EAW-110. Câu trả lời hỏng vẫn có token và chi phí; token để trống khi provider không trả lời |
| `audit_event` | `actor_user_id`, `action`, `resource_type`, `resource_id`, `outcome`, `request_id`, `detail jsonb` | index `(organization_id, created_at)`, `(action, created_at)`; chỉ thêm, không sửa |

`classification` và `clearance` là số nguyên để so sánh `<=` trực tiếp trong SQL. Code dùng `IntEnum`: 0 public, 1 internal, 2 confidential, 3 restricted.

## 3. Các quyết định đáng chú ý

**Quyền nằm ở `document`, không chép xuống chunk.** Search join chunk với document. Chậm hơn một chút, đổi lại việc đổi classification có hiệu lực ngay (AC-10) và không bao giờ lệch.

**Chưa tạo HNSW index.** HNSW là index tìm vector gần đúng: rất nhanh, nhưng có thể bỏ sót, nhất là khi lọc theo quyền. Với vài nghìn chunk mỗi công ty, PostgreSQL lọc theo `organization_id` rồi tính khoảng cách chính xác là đủ và recall đạt tuyệt đối so với tìm chính xác. Thêm HNSW khi NFR-02 không đạt, rồi so Recall@5 trước và sau. Đo ngày 2026-12-31 trên máy phát triển, 10.000 chunk trong một công ty: một người dùng p95 161 ms, năm người tìm cùng lúc p95 568 ms.

**Full-text tiếng Việt.** PostgreSQL không có cấu hình tiếng Việt. Code Python tạo `search_text` (chữ thường, bỏ dấu, `đ` thành `d`), và `content_tsv` là generated column `to_tsvector('simple', search_text)`. Nhờ đó gõ "nghi phep" vẫn tìm ra "nghỉ phép". Đánh đổi: từ khác dấu bị coi là giống nhau; phần vector bù lại.

**Đổi embedding model.** Vector của hai model khác nhau không so được với nhau, nên query luôn lọc theo `embedding_model` đang dùng. Đổi model thì phải embedding lại: gọi `POST /documents/{id}/reprocess` cho từng tài liệu.

## 4. Phase sau (mức khái quát)

| Phase | Bảng | Điểm cần nhớ |
|---|---|---|
| 2 | `refresh_token` | Lưu hash, có `family_id` để phát hiện dùng lại |
| 2 | `document_grant` | Cấp quyền tài liệu cho một user hoặc department |
| 2 | `customer`, `product`, `product_price`, `tax_rate` | Giá và thuế có `valid_from`, `valid_to` |
| 2 | `quotation`, `quotation_line` | `status`, `revision`; dòng báo giá chụp lại giá, thuế tại thời điểm tạo |
| 2 | `approval_request` | Dùng chung: `subject_type`, `subject_id`, `subject_revision`, `status`, `requested_by`, `decided_by`; `CHECK (decided_by <> requested_by)` |
| 3 | `supplier`, `purchase_order`, `purchase_order_line` | Cần cho Workflow C |
| 3 | `supplier_invoice`, `supplier_invoice_line`, `invoice_discrepancy` | `UNIQUE(organization_id, supplier_id, invoice_series, invoice_number)` chặn nhập trùng |
| 4 | `prompt`, `prompt_version`, `model_config`, `budget` | `prompt_version` không được sửa, chỉ thêm; rollback là trỏ về version cũ |
| 5 | `sales_order`, `sales_invoice`, `contract`, `notification` | Chi tiết hóa khi tới |

Phase 2 thêm **Row-Level Security** của PostgreSQL làm lớp bảo vệ thứ hai, và tách database role: `eaw_migrator` sở hữu bảng, `eaw_app` chỉ đọc ghi và không được `UPDATE`, `DELETE` trên `audit_event`.
