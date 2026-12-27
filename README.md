# 🚀 VICO KAIZEN AI - Hệ Thống CSDL & Đánh Giá Trùng Lặp Ý Tưởng Cải Tiến

Hệ thống quản lý, tổng hợp CSDL cải tiến và đánh giá trùng lặp ý tưởng bằng AI cho công ty VICO. 

Tích hợp kho CSDL **904 đề tài Kaizen** (80 đề tài lịch sử 2020–2025 và 824 đề tài mới từ Google Sheet tab `Data`), chuẩn hóa **6 hashtag VICO** trên 100% bản ghi, hỗ trợ đánh giá trùng lặp bằng Hybrid TF-IDF + Hashtag & Gemini LLM theo **Quy định 8 tiêu chí [Mới 2026]**.

---

## 🌟 Tính Năng Chính

1. **🤖 AI Duplicate Evaluator (01 Khung nhập duy nhất + 2 Phạm vi đối chiếu):**
   - Dán toàn bộ nội dung đề tài cải tiến (kèm `HASHTAG:` nếu có) vào 1 ô duy nhất.
   - Tùy chọn phạm vi: **Chuẩn xét thưởng** (Hoàn thành / Thưởng > 0 — 318 đề tài) hoặc **Toàn bộ ý tưởng trên hệ thống** (mọi trạng thái — 904 đề tài).
   - AI quét độ tương đồng % kết hợp TF-IDF và Hashtag kỹ thuật (đã lọc nhiễu), so sánh **cùng mô tả giải pháp + cùng đối tượng tác động**.

2. **📊 Quy Định Đánh Giá 8 Tiêu Chí [Mới 2026] (100 điểm, 1 điểm = 17.000 VNĐ):**
   - Đã bỏ quy chế tính thưởng mở rộng kiểu cũ. Khi phát hiện cải tiến trùng/tương tự, người đánh giá điều chỉnh giảm điểm **Tiêu chí 8 – Sáng tạo (0–15 điểm)**:
     - **0–3 điểm (Sáng tạo thấp):** Ý tưởng phổ biến, đã có cách làm tương tự; chủ yếu thực hiện hoặc thay đổi rất ít cách làm hiện tại.
     - **4–6 điểm (Có cải tiến):** Có điều chỉnh hoặc kết hợp cách làm hiện có để giải quyết vấn đề cụ thể.
     - **7–9 điểm (Sáng tạo rõ rệt):** Có cách tiếp cận mới, khác đáng kể so với cách làm trước đây.
     - **10–12 điểm (Sáng tạo cao):** Giải pháp mới đối với đơn vị, giải quyết hiệu quả vấn đề mà cách làm cũ chưa giải quyết tốt.
     - **13–15 điểm (Sáng tạo nổi bật):** Giải pháp rất khác biệt hoặc có tính đột phá, có khả năng trở thành phương pháp chuẩn và nhân rộng.

3. **📚 Tra Cứu Kho Kaizen (904 Đề Tài, 100% Có Hashtag Chuẩn):**
   - Tìm kiếm từ khóa & `#hashtag` tức thì (Full-Text Search FTS5 Tiếng Việt).
   - Thanh lọc nhanh theo nhóm hashtag kỹ thuật và trạng thái.
   - Xem Modal chi tiết Thực trạng / Giải pháp / Lợi ích / Hashtag từng đề tài.

4. **🔄 Nút Đồng Bộ Google Sheet 1-Click:**
   - Tải dữ liệu mới nhất từ Google Sheet trực tuyến chỉ với 1 click.

---

## 🛠️ Cấu Trúc Dự Án

```
├── web_server.py           # FastAPI Web Server & REST APIs
├── kaizen_ai_checker.py    # Engine AI Đánh giá Trùng lặp (TF-IDF + Cosine Similarity)
├── aggregate_kaizen_db.py  # ETL Pipeline tổng hợp CSDL (Master Excel + Google Sheet)
├── check_kaizen.py         # Công cụ CLI kiểm tra trùng lặp từ dòng lệnh
├── test_ai_checker.py      # Kịch bản kiểm thử tự động
├── templates/
│   └── index.html          # Giao diện Web App (Dark Glassmorphism UI)
└── static/
    ├── style.css           # Custom CSS Stylings
    └── app.js              # Client JavaScript & API Handler
```

---

## 🚀 Hướng Dẫn Chạy Dự Án

### 1. Cài đặt thư viện Python:
```bash
pip install fastapi uvicorn pandas openpyxl scikit-learn numpy
```

### 2. Tổng hợp CSDL Kaizen (Tạo database):
```bash
python aggregate_kaizen_db.py
```

### 3. Khởi chạy Web Application:
```bash
python web_server.py
```
Truy cập địa chỉ trên trình duyệt: **`http://localhost:8000`**

---

## 📄 Giấy Phép
Bản quyền thuộc về **VICO Kaizen Team**.
