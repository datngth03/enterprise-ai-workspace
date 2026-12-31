# AI Architecture

Phân vai trong mọi workflow: **LLM** hiểu ngôn ngữ và diễn đạt. **Code** kiểm tra quyền, tính tiền, xác minh trích dẫn. **Người** duyệt.

## 1. AI Gateway

- **Là gì:** module duy nhất được phép gọi nhà cung cấp AI.
- **Vì sao cần:** nếu mỗi nơi tự gọi SDK thì không biết tổng chi phí, không đổi được provider, và test nào cũng tốn tiền.
- **Hoạt động ra sao:** module nghiệp vụ gửi `LLMRequest`, gateway chọn provider theo config, đặt timeout, gọi, đổi lỗi về một bộ lỗi chung, ghi `ai_request`.
- **Đánh đổi:** chỉ dùng được những gì mọi provider đều có, hoặc phải mở rộng interface.
- **Ví dụ:** test dùng `FakeProvider`, chạy thật dùng `AnthropicProvider`; `rag` không biết sự khác nhau.

```python
class LLMProvider(Protocol):
    def generate(self, request: LLMRequest) -> LLMResponse: ...

class EmbeddingProvider(Protocol):
    model: str
    def embed(self, texts: list[str], kind: Literal["query", "document"]) -> EmbeddingResult: ...
```

| Kiểu | Trường |
|---|---|
| `LLMRequest` | `system`, `messages`, `max_output_tokens`, `output_schema?` (một class Pydantic); `tools?` thêm ở Phase 2 |
| `LLMResponse` | `text`, `parsed` khi có schema, `stop_reason`, `usage`; `tool_calls` thêm ở Phase 2 |
| `Usage` | `input_tokens`, `output_tokens`, `cache_read_tokens` |

**Lỗi chung:** `ProviderTimeoutError`, `ProviderRateLimitedError`, `ProviderUnavailableError`, `ProviderRequestRejectedError` (HTTP 503); `ProviderInvalidOutputError`, `ProviderOutputTruncatedError`, `ProviderRefusedError` (HTTP 502).

**Kiểm tra câu trả lời** nằm ở gateway, không ở provider. Provider chỉ dịch `stop_reason` về bốn giá trị: `complete`, `truncated`, `refused`, `invalid`; giá trị lạ tính là `invalid`. Gateway ghi token và chi phí trước, rồi mới báo lỗi, vì câu trả lời hỏng vẫn bị tính tiền. Khi model từ chối, hệ thống báo lỗi `ai_refused` chứ không tự chuyển sang model khác.

**Timeout và retry:** timeout 25 giây. Cả hai provider dùng chung một lần thử lại sau 1 giây, chỉ khi gặp 429, lỗi 5xx hoặc mất kết nối. Không thử lại sau timeout: người dùng đã chờ đủ lâu, và lần gọi đầu vẫn có thể bị tính tiền. Retry có sẵn của SDK Anthropic được tắt, xem D-19.

**Chi phí:** `token × đơn giá` từ một bảng giá trong config, có ngày cập nhật. Đây là ước tính; hóa đơn của provider mới là số thật.

**Model.** Mặc định `claude-opus-5-6`. Model này luôn bật thinking và không nhận `temperature`. Token dùng để suy nghĩ tính vào `max_output_tokens` và tính tiền như token ra. Mức suy nghĩ đặt là `effort: medium`, sẽ xem lại bằng số đo ở EAW-111.

**Embedding.** Anthropic không có embedding model. Dùng `voyage-4`, 1024 chiều, qua API.

- **Embedding là gì:** một dãy số đại diện cho nghĩa của đoạn văn. Hai đoạn gần nghĩa có hai dãy số gần nhau, nên "ngày phép năm" tìm được "nghỉ hằng năm" dù không trùng từ.
- **Vì sao không chạy tại chỗ:** máy chỉ trống khoảng 1,5 GB RAM lúc đo.
- **Provider giả** đếm từ, nên hai đoạn chung từ thì gần nhau, còn chung nghĩa mà khác từ thì không. Đủ để test luồng và quyền, không dùng để đánh giá chất lượng.
- `voyage-4-nano` là model mở cùng họ, vector tương thích với `voyage-4`, là đường lui khi cần giữ dữ liệu trong nội bộ.

**Chi phí ước tính** (giá xem ngày 2026-12-29; số token là giả định, sẽ đo ở EAW-111):

| Việc | Giả định | `claude-opus-5-6` ($4 / $20 mỗi triệu token) | `claude-haiku-5-5` ($0,10 / $0,50) |
|---|---|---|---|
| Một câu hỏi | 3.000 token vào, 700 token ra | $0,026 | $0,00065 |
| Một lượt đánh giá 30 câu | | $0,78 | $0,02 |
| Cả Phase 1 | 450 câu hỏi thật | khoảng $12 | khoảng $0,30 |

Embedding 1.000 trang (khoảng 0,5 triệu token) hết $0,03 với `voyage-4`, và nằm trong 200 triệu token miễn phí theo bảng giá của Voyage.

Kế hoạch: lấy Opus làm mốc chất lượng, rồi chạy cùng bộ đánh giá với Haiku. Nếu điểm giữ nguyên thì đổi, tiết kiệm khoảng 40 lần. Quyết định bằng số đo, không đoán trước.

## 2. RAG

- **Là gì:** Retrieval-Augmented Generation. Tìm đoạn tài liệu liên quan trước, rồi đưa cho model đọc và trả lời.
- **Vì sao cần:** model không biết nội quy riêng của từng công ty, và khi không biết nó có thể bịa. Fine-tuning không giải quyết được phân quyền: kiến thức đã học thì ai hỏi cũng ra.
- **Đánh đổi:** câu trả lời không thể tốt hơn đoạn tìm được. Vì vậy phải đo khâu tìm kiếm riêng.

### Nạp tài liệu

| Bước | Lựa chọn Phase 1 | Lý do |
|---|---|---|
| Trích text | `pypdfium2` cho PDF, `python-docx` cho DOCX | Xem D-08 |
| Chuẩn hóa | Unicode NFC, gộp khoảng trắng, header và footer lặp chỉ giữ bản đầu tiên | Tiếng Việt có hai cách mã hóa dấu; không chuẩn hóa thì cùng một chữ lại khác nhau |
| Chunk | Khoảng 1.200 ký tự, overlap 200, ưu tiên cắt ở tiêu đề rồi cuối câu; một chunk không chứa hai điều khoản | Quá nhỏ thì mất ngữ cảnh, quá lớn thì loãng nghĩa. Điểm khởi đầu, chỉnh theo Recall@5 |
| Embedding | Tiêu đề tài liệu + tiêu đề mục + nội dung | "Điều 12" đứng một mình không nói gì về nghỉ phép. Đổi tên tài liệu thì xử lý lại để tính vector mới |

PDF không có text layer nhận lỗi `no_text_layer`, vì OCR nằm ở Phase 3.

Tài liệu `restricted` được lưu và đạt `ready` nhưng không tạo chunk. Search còn loại `restricted` ngay trong SQL, phòng khi tài liệu được nâng mức sau khi đã có chunk. Hạ mức từ `restricted` xuống thì hệ thống tự xử lý lại để tạo chunk. Tài liệu bị xóa khi đang chờ xử lý cũng không được gửi tới provider và không giữ chunk.

**Tiêu đề mục** lấy từ style của Word, hoặc từ chữ đầu dòng: Phần, Phụ lục, Chương, Mục, Điều. Mỗi chunk giữ cả đường dẫn, ví dụ `Chương I > Điều 5. Nghỉ phép năm`.

**Giới hạn đã biết:** số tự động của Word ("Điều 1." do Word đánh số) không nằm trong text nên không lấy được; bảng trong PDF mất đường kẻ, chỉ còn chữ theo hàng; PDF trộn trang chữ với trang scan thì phần scan bị bỏ qua mà vẫn báo `ready`; PDF dùng font cũ (VNI, TCVN3) có thể ra ký tự sai.

### Tìm kiếm

1. Embedding câu hỏi.
2. SQL lấy 20 chunk gần nhất theo vector, với điều kiện quyền, `is_current` và `status = 'ready'` trong cùng câu lệnh.
3. EAW-112 thêm 20 chunk theo từ khóa, trộn bằng Reciprocal Rank Fusion: `score = Σ 1 / (60 + rank)`.
4. Lấy 6 chunk đầu.

**Hybrid search** cần vì vector giỏi về nghĩa nhưng kém với mã số như "QT-07" hay "Điều 12", còn từ khóa thì ngược lại. Làm bản vector trước, đo, rồi mới thêm, để có số trước và sau.

### Trả lời và trích dẫn

Model nhận các chunk có nhãn `S1` đến `S6` và trả JSON theo schema:

```json
{
  "sufficient": true,
  "segments": [
    { "text": "Nhân viên chính thức có 12 ngày phép mỗi năm.",
      "evidence": [{ "source": "S2", "quote": "được nghỉ 12 ngày làm việc hưởng nguyên lương" }] }
  ]
}
```

Code kiểm tra:

1. `source` có trong danh sách đã gửi.
2. `quote`, sau khi gộp khoảng trắng, có nguyên văn trong chunk đó.
3. Segment không còn evidence hợp lệ thì bị bỏ. Không còn segment nào thì kết quả là `insufficient_context`.

Không tìm được chunk nào thì trả `insufficient_context` luôn, không gọi model.

**Giới hạn cần biết:** kiểm tra này chứng minh câu trích có thật, không chứng minh câu trả lời suy ra đúng từ câu trích. Phần đó thuộc về đánh giá, xem [AI_EVALUATION.md](AI_EVALUATION.md).

Claude có sẵn tính năng citations qua `search_result`, đảm bảo con trỏ nguồn hợp lệ và không tính token cho phần trích. Không dùng ở đây vì nó không đi cùng structured output và sẽ khóa gateway vào một provider.

## 3. Prompt

Phase 1: prompt là file trong Git, `rag/prompts/knowledge_answer.v1.md`. Sửa prompt là tạo `v2`, không ghi đè. Mỗi `ai_request` ghi tên và version. Phase 4 chuyển vào database để bật, tắt, rollback không cần deploy và gắn điểm đánh giá vào từng version.

## 4. Tool Calling (Phase 2)

- **Là gì:** model không tự chạy gì cả. Nó trả về "hãy gọi `search_customer` với tham số này", code của ứng dụng quyết định có chạy hay không, rồi đưa kết quả lại.
- **Vì sao cần:** model không có dữ liệu khách hàng, và số liệu phải lấy từ database chứ không phải trí nhớ của model.
- **Đánh đổi:** mỗi vòng thêm một lần gọi model, chậm và tốn hơn. Vì vậy Workflow A không dùng tool: lúc nào cũng phải tìm kiếm thì cứ để code tìm.

```python
class BusinessTool(Protocol[InputT, OutputT]):
    name: str
    description: str
    input_model: type[InputT]
    output_model: type[OutputT]
    permission: Permission
    effect: Literal["read", "draft"]
    def run(self, ctx: AuthContext, data: InputT) -> OutputT: ...
```

`ToolExecutor` là đường duy nhất để chạy tool: kiểm tra tên → validate input → kiểm tra permission → gọi application service với `ctx` → validate output → audit. `ctx` luôn do server tạo từ user đang đăng nhập; model không thể truyền `user_id` hay `organization_id`, vì input schema không có các trường đó.

| Tool | Input | Output | Permission | Effect | Phase |
|---|---|---|---|---|---|
| `search_documents` | `query`, `limit` | Chunk, tài liệu, trang | `knowledge.ask` | read | 2 |
| `search_customer` | `query`, `limit` | ID, tên, mã số thuế | `customer.read` | read | 2 |
| `search_product` | `query`, `limit` | ID, SKU, tên, đơn vị, giá niêm yết | `product.read` | read | 2 |
| `get_quotation` | `quotation_id` | Báo giá và các dòng | `quotation.create` | read | 2 |
| `create_quotation_draft` | `customer_id`, `lines[product_id, quantity, discount_percent?]`, `note?` | ID nháp, tổng tiền **do backend tính** | `quotation.create` | draft | 2 |
| `extract_invoice_data` | `document_version_id` | Field và độ tin cậy | `invoice.upload` | read | 3 |
| `get_business_report` | `report_type`, `date_from`, `date_to` | Bảng số liệu | `report.read` | read | 4 |

Không có tool duyệt, gửi hay xóa. `effect` không có giá trị nào mạnh hơn `draft`, nên AI không thể hoàn tất một giao dịch.

Vòng lặp tự viết trên Messages API, tối đa 6 vòng, dừng có thông báo khi quá giới hạn. Cần tự viết vì phải chèn kiểm tra quyền, audit và bước duyệt vào giữa.

### Quotation Assistant

| Bước | Ai làm |
|---|---|
| Hiểu "báo giá cho anh Tuấn bên Hòa Phát 20 màn hình, giảm 5%" | LLM |
| Tìm khách, sản phẩm; trùng tên thì hỏi lại | Tool và LLM |
| Lấy giá, thuế, tính từng dòng và tổng bằng `Decimal` | Code |
| Giảm 5% có vượt ngưỡng không | Code |
| Xem và gửi duyệt | Người bán |
| Duyệt | `sales_manager` |

## 5. MCP Server (Phase 2)

- **Là gì:** Model Context Protocol, chuẩn chung để ứng dụng AI bên ngoài (Claude Desktop, IDE) gọi tool của hệ thống.
- **Khác Tool Calling thế nào:** tool calling là cơ chế giữa model và ứng dụng này; MCP là cách ứng dụng *khác* dùng tool của hệ thống mà không viết tích hợp riêng.
- **Trong dự án:** một adapter mỏng trên `ToolExecutor`, gắn vào FastAPI tại `/mcp` bằng Streamable HTTP, viết bằng SDK chính thức `mcp` bản 2.
- **Bảo mật:** dùng token của user thật, dựng cùng `AuthContext`, chỉ liệt kê tool user có quyền. Bản đầu chỉ mở tool `read`.
- **Đánh đổi:** thêm một cửa vào hệ thống, nên bộ test quyền phải chạy cả qua cửa này.
