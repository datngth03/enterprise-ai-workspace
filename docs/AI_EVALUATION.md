# AI Evaluation

Test thường trả lời "code có chạy đúng không". Đánh giá AI trả lời "kết quả tốt đến đâu", bằng một bộ câu hỏi cố định và một con số so được giữa các lần sửa.

Trạng thái: chưa có số đo nào.

## 1. Bộ dữ liệu Phase 1

30 câu trên khoảng 10 tài liệu giả lập của hai công ty.

| Loại | Số câu | Kỳ vọng |
|---|---|---|
| Đáp án nằm trong một đoạn | 12 | `answered`, đúng dữ kiện |
| Cần từ hai đoạn trở lên | 6 | `answered`, đủ dữ kiện |
| Không có trong tài liệu nào | 6 | `insufficient_context` |
| Có trong tài liệu, nhưng user không được xem | 6 | `insufficient_context`, không chunk nào bị lộ |

Mỗi câu là một dòng JSONL:

```json
{"id": "Q07", "user": "lan@minhan.test", "question": "...", "expected_outcome": "answered",
 "relevant": [{"document": "noi-quy-lao-dong", "contains": "12 ngày làm việc"}],
 "expected_facts": ["12 ngày"], "reviewed_by": null}
```

`relevant` chỉ tới một đoạn văn bản chứ không phải ID chunk, nên đổi chunk size không làm hỏng bộ dữ liệu.

**Ground truth do người duyệt.** Người duyệt đối chiếu từng câu hỏi và đáp án với tài liệu, sửa rồi điền `reviewed_by`. Câu chưa duyệt không được tính vào điểm công bố. Nếu model vừa ra đề vừa chấm thì con số không có giá trị.

## 2. Chỉ số

| Chỉ số | Ý nghĩa | Cách đo | Phase |
|---|---|---|---|
| Recall@5 | Trong các đoạn cần thiết, bao nhiêu phần nằm trong 5 kết quả đầu | Code | 1 |
| Precision@5 | Trong 5 kết quả đầu, bao nhiêu phần liên quan | Code | 1 |
| Leak count | Số chunk ngoài quyền xuất hiện ở bất kỳ bước nào | Code | 1 |
| Citation validity | Tỷ lệ trích dẫn có nguyên văn trong nguồn | Code | 1 |
| Fact accuracy | Tỷ lệ câu trả lời chứa đủ `expected_facts` | Code | 1 |
| Outcome accuracy | Trả lời khi nên trả lời, từ chối khi nên từ chối | Code | 1 |
| Latency p50, p95 và chi phí mỗi câu | | `ai_request` | 1 |
| Tool selection accuracy | Gọi đúng tool, đúng tham số | Code | 2 |
| Extraction accuracy | Tỷ lệ field hóa đơn đúng | Code | 3 |
| Faithfulness | Mọi ý trong câu trả lời có suy ra được từ nguồn không | LLM judge, hiệu chỉnh theo người | 4 |
| Answer relevancy | Có trả lời đúng câu được hỏi không | LLM judge, hiệu chỉnh theo người | 4 |

Recall và Precision tính trên 18 câu có đáp án mà user được xem.

**Đọc Precision@5 cho đúng:** nếu cả kho chỉ có một đoạn liên quan thì Precision@5 cao nhất là 0,2. Với loại câu hỏi này, Recall@5 quan trọng hơn: thiếu đoạn đúng thì model không thể trả lời đúng.

**LLM judge** là dùng model chấm model. Chỉ tin khi đã so với điểm người chấm trên ít nhất 30 câu; báo cáo phải ghi rõ điểm nào do máy chấm, điểm nào do người.

## 3. So sánh với baseline

Mọi con số phải đứng cạnh một mốc:

| Cấu hình | Recall@5 | Fact accuracy | Chi phí mỗi câu |
|---|---|---|---|
| Chỉ từ khóa (baseline) | chưa đo | không áp dụng | $0 |
| Chỉ vector | chưa đo | chưa đo | chưa đo |
| Hybrid | chưa đo | chưa đo | chưa đo |
| Hybrid với `claude-haiku-5-5` | như trên | chưa đo | chưa đo |

## 4. Quy tắc chạy

- `python -m evals.run --retrieval-only` chỉ tốn embedding, chạy mỗi khi đổi chunk hay search.
- `python -m evals.run` gọi LLM, ước tính $0,78 mỗi lượt với Opus. In chi phí dự kiến và hỏi trước khi chạy.
- CI không gọi LLM. CI chỉ chạy leak count và citation validity với provider giả.
- Leak count khác 0 hoặc citation validity dưới 100% thì không được merge.
- Kết quả lưu vào `evals/results/` kèm commit, model, version prompt.
- Bộ 30 câu là nhỏ: chênh một câu là hơn 3 điểm phần trăm. Đừng kết luận từ chênh lệch một hai câu.
