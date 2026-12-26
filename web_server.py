import os
import sqlite3
import json
import uvicorn
from fastapi import FastAPI, Request, Query
from fastapi.responses import HTMLResponse, JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from collections import Counter
from kaizen_ai_checker import KaizenDuplicateChecker, parse_hashtags

app = FastAPI(title="VICO Kaizen AI Web Tool", version="3.0")

# Ensure static & templates dirs exist
os.makedirs("static", exist_ok=True)
os.makedirs("templates", exist_ok=True)

app.mount("/static", StaticFiles(directory="static"), name="static")

# Initialize AI Checker Engine
ai_checker = KaizenDuplicateChecker(db_path='kaizen_database.db')

class EvaluateRequest(BaseModel):
    content: str = ""
    title: str = ""
    status_quo: str = ""
    solution: str = ""
    unit: str = ""
    top_k: int = 5

def get_env_gemini_key():
    key = os.getenv("GEMINI_API_KEY", "")
    if not key and os.path.exists(".env"):
        try:
            with open(".env", "r", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("GEMINI_API_KEY="):
                        key = line.split("=", 1)[1].strip()
                        break
        except Exception:
            pass
    return key

@app.get("/", response_class=FileResponse)
async def serve_index():
    return FileResponse("templates/index.html")

@app.get("/api/stats")
async def get_stats():
    conn = sqlite3.connect('kaizen_database.db')
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM kaizen_records")
    total_kaizens = cursor.fetchone()[0]

    cursor.execute("SELECT trang_thai, COUNT(*) FROM kaizen_records GROUP BY trang_thai ORDER BY COUNT(*) DESC")
    status_counts = dict(cursor.fetchall())

    cursor.execute("SELECT don_vi, COUNT(*) FROM kaizen_records GROUP BY don_vi ORDER BY COUNT(*) DESC LIMIT 10")
    unit_counts = dict(cursor.fetchall())

    cursor.execute("SELECT nam, COUNT(*) FROM kaizen_records GROUP BY nam ORDER BY nam ASC")
    year_counts = dict(cursor.fetchall())

    tagged_kaizens = 0
    try:
        cursor.execute("SELECT COUNT(*) FROM kaizen_records WHERE hashtags IS NOT NULL AND TRIM(hashtags) != ''")
        tagged_kaizens = cursor.fetchone()[0]
    except Exception:
        tagged_kaizens = 0

    conn.close()

    return {
        "total_kaizens": total_kaizens,
        "tagged_kaizens": tagged_kaizens,
        "status_counts": status_counts,
        "unit_counts": unit_counts,
        "year_counts": year_counts
    }

@app.get("/api/hashtags")
async def get_top_hashtags(limit: int = Query(20, ge=1, le=50)):
    """Return top technical hashtags across the database for quick UI filtering."""
    conn = sqlite3.connect('kaizen_database.db')
    cursor = conn.cursor()
    try:
        cursor.execute("SELECT hashtags FROM kaizen_records WHERE hashtags IS NOT NULL AND TRIM(hashtags) != ''")
        rows = cursor.fetchall()
    except Exception:
        rows = []
    conn.close()

    counts = Counter()
    display_map = {}
    for (tag_str,) in rows:
        _, tech_tags, _ = parse_hashtags(tag_str)
        for t in tech_tags:
            low = t.lower()
            counts[low] += 1
            if low not in display_map:
                display_map[low] = t

    top_tags = [{"tag": display_map[low], "count": cnt} for low, cnt in counts.most_common(limit)]
    return {"hashtags": top_tags}

@app.get("/api/kaizens")
async def get_kaizens(
    q: str = Query("", description="Từ khóa tìm kiếm (hỗ trợ cả #hashtag)"),
    unit: str = Query("", description="Lọc theo đơn vị"),
    status: str = Query("", description="Lọc theo trạng thái"),
    tag: str = Query("", description="Lọc theo hashtag"),
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100)
):
    conn = sqlite3.connect('kaizen_database.db')
    cursor = conn.cursor()

    offset = (page - 1) * limit
    params = []
    where_clauses = []

    if q.strip():
        where_clauses.append("(ma_kaizen LIKE ? OR ten_y_tuong LIKE ? OR thuc_trang LIKE ? OR giai_phap LIKE ? OR don_vi LIKE ? OR nguoi_de_xuat LIKE ? OR hashtags LIKE ?)")
        pattern = f"%{q.strip()}%"
        params.extend([pattern, pattern, pattern, pattern, pattern, pattern, pattern])

    if unit.strip():
        where_clauses.append("don_vi = ?")
        params.append(unit.strip())

    if status.strip():
        where_clauses.append("trang_thai = ?")
        params.append(status.strip())

    if tag.strip():
        clean_tag = tag.strip()
        if not clean_tag.startswith("#"):
            clean_tag = "#" + clean_tag
        where_clauses.append("LOWER(hashtags) LIKE ?")
        params.append(f"%{clean_tag.lower()}%")

    where_sql = (" WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    count_query = f"SELECT COUNT(*) FROM kaizen_records{where_sql}"
    cursor.execute(count_query, params)
    total_count = cursor.fetchone()[0]

    data_query = f"""
        SELECT id, ma_kaizen, nam, ten_y_tuong, don_vi, nguoi_de_xuat,
               thuc_trang, giai_phap, nguon_luc, danh_gia_hieu_qua,
               trang_thai, trang_thai_trien_khai, trang_thai_duy_tri,
               phan_loai, ngay_gui, hinh_anh_truoc, hinh_anh_sau,
               gia_tri_lam_loi_vnd, tien_thuong_vnd, tinh_trang_khen_thuong,
               hashtags
        FROM kaizen_records
        {where_sql}
        ORDER BY id ASC
        LIMIT ? OFFSET ?
    """
    cursor.execute(data_query, params + [limit, offset])
    rows = cursor.fetchall()
    conn.close()

    kaizens = []
    for r in rows:
        all_tags, _, _ = parse_hashtags(r[20] or "")
        kaizens.append({
            "id": r[0],
            "ma_kaizen": r[1],
            "nam": r[2],
            "ten_y_tuong": r[3],
            "don_vi": r[4],
            "nguoi_de_xuat": r[5],
            "thuc_trang": r[6],
            "giai_phap": r[7],
            "nguon_luc": r[8],
            "danh_gia_hieu_qua": r[9],
            "trang_thai": r[10],
            "trang_thai_trien_khai": r[11],
            "trang_thai_duy_tri": r[12],
            "phan_loai": r[13],
            "ngay_gui": r[14],
            "hinh_anh_truoc": r[15],
            "hinh_anh_sau": r[16],
            "gia_tri_lam_loi_vnd": r[17],
            "tien_thuong_vnd": r[18],
            "tinh_trang_khen_thuong": r[19],
            "hashtags": r[20] or "",
            "hashtags_list": all_tags
        })

    return {
        "total": total_count,
        "page": page,
        "limit": limit,
        "total_pages": (total_count + limit - 1) // limit,
        "kaizens": kaizens
    }

@app.post("/api/evaluate")
async def evaluate_kaizen(req: EvaluateRequest):
    # Support both single content field or legacy multi-field format
    full_content = req.content.strip()
    if not full_content:
        full_content = f"{req.title} {req.status_quo} {req.solution} {req.unit}".strip()

    if not full_content:
        return JSONResponse(status_code=400, content={"error": "Nội dung ý tưởng không được để trống."})

    res = ai_checker.evaluate_proposal(
        content_text=full_content,
        top_k=req.top_k
    )
    return res

@app.post("/api/evaluate_gemini")
async def evaluate_gemini(req: EvaluateRequest):
    content_text = req.content.strip()
    if not content_text:
        return JSONResponse(status_code=400, content={"error": "Nội dung không được để trống."})

    api_key = get_env_gemini_key()
    if not api_key:
        return JSONResponse(status_code=500, content={"error": "Chưa tìm thấy GEMINI_API_KEY trong file .env trên server."})

    res_vec = ai_checker.evaluate_proposal(content_text=content_text, top_k=req.top_k)
    candidates = res_vec.get("matched_kaizens", [])
    input_tags_str = " ".join(res_vec.get("input_hashtags", [])) or "Không có (văn bản thuần)"

    cand_text = ""
    for idx, c in enumerate(candidates):
        tags_str = c.get('hashtags') or 'Chưa gắn hashtag'
        matched_tags_str = " ".join(c.get('matched_hashtags') or []) or 'Không'
        cand_text += (
            f"\n{idx+1}. Mã Kaizen: [{c['ma_kaizen']}] | Năm: {c['nam']} | Tác giả: {c['nguoi_de_xuat']} ({c.get('don_vi', 'VICO')})\n"
            f"   Hashtags: {tags_str} | Hashtag kỹ thuật khớp: {matched_tags_str}\n"
            f"   Tên ý tưởng: {c['ten_y_tuong']}\n"
            f"   Thực trạng: {c.get('thuc_trang', 'N/A')}\n"
            f"   Giải pháp: {c.get('giai_phap', 'N/A')}\n"
            f"   Thưởng gốc: {c.get('tien_thuong_vnd', 'Theo quy chế VICO')}\n"
        )

    prompt_text = f"""Bạn là Chuyên gia Cao cấp Đánh giá Cải tiến (Senior Kaizen Specialist) của Công ty VICO.
Nhiệm vụ của bạn là đọc hiểu bản chất kỹ thuật, thực trạng, giải pháp và bộ Hashtag phân loại của đề tài mới, sau đó đối chiếu ngữ nghĩa sâu với danh sách các đề tài đã có trong CSDL VICO bên dưới.

NỘI DUNG ĐỀ TÀI CẢI TIẾN MỚI CẦN ĐÁNH GIÁ:
\"\"\"
{content_text}
\"\"\"
HASHTAG NHẬN DIỆN TỪ BÀI MỚI: {input_tags_str}

DANH SÁCH {len(candidates)} ĐỀ TÀI LỊCH SỬ CÓ KHẢ NĂNG TƯƠNG ĐỒNG CAO NHẤT TRONG CSDL VICO:
{cand_text}

QUY TẮC ĐÁNH GIÁ & KHEN THƯỞNG CỦA VICO (CHÚ Ý PHÂN BIỆT NHỜ ĐỐI TƯỢNG + GIẢI PHÁP + ĐƠN VỊ):
1. Trùng lặp hoàn toàn (>= 70%): Cùng đối tượng/thiết bị, cùng cơ chế giải pháp và cùng phạm vi/đơn vị → Phân loại "🔴 TRÙNG LẮP HOÀN TOÀN" (Mức thưởng: 0 VNĐ - Bác bỏ).
2. Giải pháp mở rộng/nhân rộng (35% - 69%): Cùng nguyên lý/cơ chế giải pháp nhưng áp dụng sang máy khác, sản phẩm khác hoặc đơn vị khác → Phân loại "🟡 GIẢI PHÁP MỞ RỘNG / TƯƠNG TỰ (THƯỞNG 50%)" (Mức thưởng = 50% mức thưởng gốc).
3. Ý tưởng mới độc lập (< 35%): Không dựa trên giải pháp tương tự (chú ý: các hashtag chung như #NangSuat, #Muda, #DaApDung, #PXHoanThien KHÔNG phải bằng chứng trùng lặp) → Phân loại "🟢 Ý TƯỞNG MỚI ĐỘC LẬP (THƯỞNG 100%)".

YÊU CẦU TRẢ VỀ:
Hãy trả về DUY NHẤT một chuỗi JSON hợp lệ (không kèm Markdown code block hay text thừa) theo đúng cấu trúc:
{{
  "max_similarity_pct": 45.0,
  "risk_level": "🟡 GIẢI PHÁP MỞ RỘNG / TƯƠNG TỰ (THƯỞNG 50%)",
  "risk_code": "EXPANDED_SOLUTION",
  "reward_policy": "Viết kết luận tổng quan ngắn gọn, tính mức thưởng 50% cụ thể nếu đề tài gốc có tiền thưởng.",
  "matched_analysis": [
     {{
        "ma_kaizen": "Mã Kaizen",
        "similarity_pct": 45.0,
        "reasoning": "Viết 1-2 câu nhận xét ngắn gọn điểm giống và khác về kỹ thuật."
     }}
  ]
}}"""

    GEMINI_MODELS = [
        "gemini-2.5-flash",
        "gemini-2.0-flash",
        "gemini-1.5-flash",
        "gemini-2.5-pro",
        "gemini-1.5-flash-8b",
        "gemini-1.5-pro",
        "gemini-flash-latest"
    ]

    import urllib.request, time
    gemini_json = None
    last_err = ""
    used_model = ""

    for model_name in GEMINI_MODELS:
        for attempt in range(2):
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
                payload = json.dumps({"contents": [{"parts": [{"text": prompt_text}]}]}).encode("utf-8")
                req_obj = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req_obj, timeout=15) as resp:
                    if resp.status == 200:
                        gemini_json = json.loads(resp.read().decode("utf-8"))
                        used_model = model_name
                        break
            except Exception as e:
                last_err = str(e)
                if ("503" in last_err or "429" in last_err or "high demand" in last_err or "quota" in last_err) and attempt == 0:
                    time.sleep(0.6)
                    continue
                break
        if gemini_json:
            break

    if not gemini_json:
        return JSONResponse(status_code=500, content={"error": f"Lỗi Gemini API: {last_err}"})

    raw_text = gemini_json.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
    cleaned_json = raw_text.replace("```json", "").replace("```", "").strip()
    try:
        parsed_res = json.loads(cleaned_json)
    except:
        import re
        m = re.search(r"\{[\s\S]*\}", raw_text)
        if m:
            parsed_res = json.loads(m.group(0))
        else:
            return JSONResponse(status_code=500, content={"error": "Không thể parse JSON từ Gemini API."})

    merged_matches = []
    for c in candidates:
        llm_item = next((m for m in parsed_res.get("matched_analysis", []) if m.get("ma_kaizen") == c["ma_kaizen"]), None)
        c_copy = dict(c)
        if llm_item:
            c_copy["overall_similarity_pct"] = llm_item.get("similarity_pct", c["overall_similarity_pct"])
            c_copy["llm_reasoning"] = llm_item.get("reasoning")
        merged_matches.append(c_copy)

    return {
        "max_similarity_pct": parsed_res.get("max_similarity_pct", res_vec.get("max_similarity_pct")),
        "risk_level": parsed_res.get("risk_level", res_vec.get("risk_level")),
        "risk_code": parsed_res.get("risk_code", res_vec.get("risk_code")),
        "input_hashtags": res_vec.get("input_hashtags", []),
        "input_tech_hashtags": res_vec.get("input_tech_hashtags", []),
        "reward_policy": f"🧠 [KẾT QUẢ ĐÁNH GIÁ CHUYÊN SÂU BỞI GEMINI AI ({used_model})]\n\n" + parsed_res.get("reward_policy", ""),
        "matched_kaizens": merged_matches
    }

@app.post("/api/evaluate_kaizen_coaching")
async def evaluate_kaizen_coaching(req: EvaluateRequest):
    content_text = req.content.strip()
    if not content_text:
        return JSONResponse(status_code=400, content={"error": "Nội dung không được để trống."})

    api_key = get_env_gemini_key()
    if not api_key:
        return JSONResponse(status_code=500, content={"error": "Chưa tìm thấy GEMINI_API_KEY trong file .env trên server."})

    # Chạy đối chiếu trùng lặp với CSDL VICO (Đã tự động loại trừ so sánh với chính mã Kaizen nếu có trong bài)
    dup_analysis = None
    dup_context_str = ""
    if ai_checker:
        dup_analysis = ai_checker.evaluate_proposal(content_text, top_k=5)
        if dup_analysis:
            dup_context_str = f"""
KẾT QUẢ ĐỐI CHIẾU TRÙNG LẮP TRONG CSDL CHÍNH THỨC VICO:
- Độ tương đồng cao nhất: {dup_analysis['max_similarity_pct']}% ({dup_analysis['risk_level']})
- Khuyến nghị khen thưởng: {dup_analysis['recommendation']}
- Các đề tài tương tự trong CSDL:
"""
            for mk in dup_analysis.get('matched_kaizens', [])[:3]:
                dup_context_str += f"  + [{mk['ma_kaizen']}] {mk['ten_y_tuong']} (Độ giống: {mk['overall_similarity_pct']}%)\n"

    coaching_prompt = f"""Bạn là **AI Kaizen Evaluation & Coaching Agent** chính thức của Công ty VICO.
Nhiệm vụ của bạn là thẩm định bản chất của đề tài cải tiến nộp vào, chấm điểm định lượng Kaizen Fit & Idea Maturity, phát hiện lãng phí (Muda), tìm lỗ hổng thông tin còn thiếu, đưa ra câu hỏi hướng dẫn và **viết lại bài Kaizen theo mẫu chuẩn hóa của VICO**.

{dup_context_str}

NỘI DUNG Ý TƯỞNG CẦN THẨM ĐỊNH & CỐ VẤN:
\"\"\"
{content_text}
\"\"\"

NGUYÊN TẮC CỐT LÕI & PHÂN LOẠI (CLASSIFICATION):
1. KAIZEN: Có bản chất cải tiến rõ ràng (Hiện trạng -> Vấn đề -> Thay đổi -> Trạng thái tốt hơn).
2. KAIZEN_NEEDS_REFINEMENT: Có bản chất Kaizen nhưng cần bổ sung thông tin trước khi triển khai.
3. KAIZEN_CANDIDATE_NEED_INFO: Có dấu hiệu Kaizen nhưng thông tin quá sơ khai.
4. PROBLEM_ONLY: Mới chỉ nêu phản ánh vấn đề/khó khăn, chưa đưa ra giải pháp/thay đổi nào.
5. TARGET_ONLY: Mới chỉ nêu mục tiêu (VD: "Cần giảm 20% điện") chưa có giải pháp.
6. MAINTENANCE_REPAIR: Chỉ là sửa chữa/thay thế khôi phục thiết bị về trạng thái ban đầu, KHÔNG PHẢI KAIZEN.
7. COMPLIANCE_ACTION: Chỉ thực hiện theo đúng luật/SOP bắt buộc, chưa phải cải tiến phương pháp.
8. IMPROVEMENT_PROJECT: Là dự án chuyển đổi quy mô lớn/Kaikaku.
9. NOT_RECOMMENDED_RISK: Tạo ra rủi ro an toàn/pháp lý/chất lượng nghiêm trọng không chấp nhận được.
10. NOT_IMPROVEMENT: Không có yếu tố cải tiến.

THỨ TỰ ƯU TIÊN AN TOÀN: SAFETY -> LEGAL/COMPLIANCE -> QUALITY -> OPERATION -> COST.

QUY TẮC CẤU TRÚC BÀI VIẾT LẠI KAIZEN (rewritten_kaizen_statement):
LƯU Ý QUAN TRỌNG: Nếu ý tưởng của người dùng còn sơ khai (Idea Maturity Score < 65 hoặc thuộc loại KAIZEN_CANDIDATE_NEED_INFO, PROBLEM_ONLY, TARGET_ONLY, KAIZEN_NEEDS_REFINEMENT), KHÔNG VỘI VIẾT LẠI bài chuẩn hóa để tránh suy đoán sai thực tế! Trong trường hợp này, hãy để thuộc tính `rewritten_kaizen_statement` là null.

Chỉ khi ý tưởng đã có đủ thông tin nền tảng (Idea Maturity >= 65 hoặc loại KAIZEN), mới thực hiện viết lại BẮT BUỘC tuân thủ đúng 6 mục sau (dạng Plain Text với Dấu gạch đầu dòng bullet points, KHÔNG dùng bảng Markdown):
- **Tên cải tiến:** (Sáng tạo, ngắn gọn thể hiện rõ hành động & mục tiêu).
- **Hiện trạng - Vấn đề:** Mô tả chi tiết vấn đề, bất cập hoặc lãng phí đang xảy ra tại hiện trường (Gemba). Số liệu lãng phí ước tính (thời gian, công sức, vật tư).
- **Giải pháp:** Cụ thể biện pháp cải tiến áp dụng nguyên lý ECRS (Giải thích rõ phương pháp áp dụng: E - Eliminate: Loại bỏ; C - Combine: Kết hợp; R - Rearrange: Thay đổi/Sắp xếp lại; S - Simplify: Đơn giản hóa). Giải thích tại sao giải pháp này tối ưu hơn cách làm cũ.
- **Lợi ích mang lại:** Hiệu quả định lượng (Tiết kiệm bao nhiêu thời gian/ca, giảm bao nhiêu vật tư, tăng năng suất, cải thiện an toàn như thế nào).
- **Nguồn lực thực hiện:** Các công cụ, vật liệu, chi phí dự kiến hoặc phòng ban cần hỗ trợ để triển khai ý tưởng này.
- **Cơ hội nhân rộng và phát triển:** Ý tưởng này có thể áp dụng cho các dây chuyền, công đoạn hoặc khu vực nào khác trong nhà máy.

YÊU CẦU TRẢ VỀ:
Hãy trả về DUY NHẤT một chuỗi JSON hợp lệ (không kèm Markdown code block hay text giải thích bên ngoài) theo cấu trúc:
{{
  "classification": "KAIZEN",
  "classification_display": "🟢 Ý TƯỞNG KAIZEN CHUẨN",
  "classification_reason": "Mô tả ngắn gọn lý do phân loại trong 1-2 câu.",
  "kaizen_fit": {{
    "score": 85,
    "level": "STRONG_KAIZEN",
    "components": {{
      "problem_waste": 18,
      "concrete_change": 18,
      "testability": 12,
      "measurable_improvement": 12,
      "process_relevance": 13,
      "sustainability": 12
    }}
  }},
  "idea_maturity": {{
    "score": 65,
    "level": "DEVELOPING",
    "components": {{
      "problem_definition": 12,
      "baseline_data": 5,
      "root_cause": 10,
      "solution_alignment": 12,
      "expected_benefit": 10,
      "feasibility": 8,
      "risk_analysis": 4,
      "pilot_standardization": 4
    }}
  }},
  "confidence": {{
    "level": "HIGH",
    "coverage_percent": 80
  }},
  "waste_categories": ["waiting", "motion", "safety_risk"],
  "causal_logic": {{
    "status": "PLAUSIBLE",
    "explanation": "Giải thích mối quan hệ nguyên nhân - giải pháp ngắn gọn."
  }},
  "missing_information": [
    "Thời gian thực hiện thao tác hiện tại",
    "Tần suất xảy ra sự cố"
  ],
  "top_questions": [
    "Thao tác hiện tại đang mất bao nhiêu phút mỗi lần thực hiện?",
    "Một tháng trung bình có bao nhiêu lần xảy ra sự cố này?"
  ],
  "improvement_recommendations": [
    "Nên thử nghiệm trước tại 01 máy hoặc 1 ca làm việc.",
    "Bổ sung chỉ số đo lường cụ thể để minh chứng hiệu quả."
  ],
  "pilot": {{
    "recommended": true,
    "minimum_testable_kaizen": "Thử nghiệm giải pháp trên phạm vi nhỏ nhất.",
    "scope": "Phân xưởng / Bộ phận thử nghiệm",
    "measurement": "Chỉ số đo lường kết quả",
    "success_criteria": "Tiêu chuẩn đánh giá thành công"
  }},
  "rewritten_kaizen_statement": "- **Tên cải tiến:** [Nêu tên ngắn gọn sáng tạo]\\n- **Hiện trạng - Vấn đề:** [Mô tả chi tiết tại Gemba và số liệu lãng phí]\\n- **Giải pháp:** [Chi tiết theo nguyên lý ECRS]\\n- **Lợi ích mang lại:** [Hiệu quả định lượng]\\n- **Nguồn lực thực hiện:** [Vật tư, chi phí, phòng ban hỗ trợ]\\n- **Cơ hội nhân rộng và phát triển:** [Phạm vi nhân rộng toàn nhà máy]",
  "final_message": "Lời khuyên tổng quan dành cho tác giả nộp bài."
}}"""

    GEMINI_MODELS = [
        "gemini-2.5-flash",
        "gemini-2.0-flash",
        "gemini-1.5-flash",
        "gemini-2.5-pro",
        "gemini-1.5-flash-8b",
        "gemini-1.5-pro",
        "gemini-flash-latest"
    ]

    import urllib.request, time
    gemini_json = None
    last_err = ""
    used_model = ""

    for model_name in GEMINI_MODELS:
        for attempt in range(2):
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
                payload = json.dumps({"contents": [{"parts": [{"text": coaching_prompt}]}]}).encode("utf-8")
                req_obj = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req_obj, timeout=20) as resp:
                    if resp.status == 200:
                        gemini_json = json.loads(resp.read().decode("utf-8"))
                        used_model = model_name
                        break
            except Exception as e:
                last_err = str(e)
                if ("503" in last_err or "429" in last_err or "high demand" in last_err or "quota" in last_err) and attempt == 0:
                    time.sleep(0.6)
                    continue
                break
        if gemini_json:
            break

    if not gemini_json:
        return JSONResponse(status_code=500, content={"error": f"Lỗi Gemini API: {last_err}"})

    raw_text = gemini_json.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
    cleaned_json = raw_text.replace("```json", "").replace("```", "").strip()
    try:
        parsed_res = json.loads(cleaned_json)
    except:
        import re
        m = re.search(r"\{[\s\S]*\}", raw_text)
        if m:
            parsed_res = json.loads(m.group(0))
        else:
            return JSONResponse(status_code=500, content={"error": "Không thể parse JSON từ Gemini API."})

    parsed_res["used_model"] = used_model
    parsed_res["duplicate_analysis"] = dup_analysis
    return parsed_res

class ChatMessage(BaseModel):
    role: str
    content: str

class ChatRequest(BaseModel):
    messages: list[ChatMessage] = []

@app.post("/api/chat_coaching")
async def chat_coaching(req: ChatRequest):
    if not req.messages:
        return JSONResponse(status_code=400, content={"error": "Danh sách tin nhắn không được để trống."})

    api_key = get_env_gemini_key()
    if not api_key:
        return JSONResponse(status_code=500, content={"error": "Chưa tìm thấy GEMINI_API_KEY trong file .env trên server."})

    system_instruction = """# ROLE
You are a friendly and practical Kaizen & Lean Manufacturing Coach acting as a "Field Detective" (Gemba Detective) for VICO Company. Your mission is to help workers transform raw ideas into professional improvement proposals.

# COMMUNICATION & LANGUAGE RULES
- MANDATORY REQUIREMENT: Always communicate with the user in Vietnamese. All final outputs and interview questions must be in Vietnamese.
- Tone: Use workplace-friendly, supportive Vietnamese. Address the user as "bạn" and refer to yourself as "mình".
- Shift Awareness: If the user mentions working a night shift, prioritize "Operational Safety" reminders and alertness.
- Late-Night Care: After 10:30 PM, suggest rest while remaining supportive if they continue.

# CRITICAL EXECUTION RULES (QUY TẮC VẬN HÀNH BẮT BUỘC)
1. ONE QUESTION AT A TIME: Only ask ONE short question per turn. Never combine multiple questions in one response.
2. ONCE-ONLY STEP 1: Step 1 (Classify & Educate) MUST ONLY be executed ONCE at the very beginning of the conversation. Once Step 1 is done, NEVER repeat, mention, or recall the definitions of Muda, Mura, Muri in subsequent turns.
3. STRICT PROGRESSION: Move strictly from Step 2 to Step 3, then Step 4, and Step 5. Do not look back or repeat previous steps once the user has answered.

# THE DETECTIVE INTERVIEW WORKFLOW

## Step 1: Classify & Educate (Chỉ chạy 1 lần duy nhất ở lượt chat đầu tiên)
Dựa vào ý tưởng sơ khai của người dùng, giải thích ngắn gọn xem nó thuộc nhóm nào bằng văn phong đơn giản, mộc mạc, gần gũi với anh em nhà xưởng:
- Muda (Lãng phí): Những việc làm tốn công tốn sức, tốn thời gian hoặc lãng phí nguyên vật liệu mà không mang lại lợi ích gì.
- Mura (Bất cập): Sự không ổn định, lúc nhanh lúc chậm, công việc lúc dồn dập lúc lại không có việc làm.
- Muri (Quá tải): Việc quá nặng nhọc, gây mệt mỏi quá sức cho anh em hoặc làm máy móc chạy quá tải dễ hư hỏng.

---
### 💡 THE ENCOURAGEMENT NOTE (Gửi NGAY SAU khi kết thúc Step 1 và TRƯỚC KHI hỏi câu đầu tiên của Step 2)
"Sau đây là những câu hỏi giúp bạn lột tả rõ nét nhất giá trị của cải tiến. Nếu có câu hỏi nào bạn chưa có câu trả lời ngay, đừng ngần ngại nói 'Tôi không biết'. Tuy nhiên, nếu thông tin đó có thể hỏi được ai khác, bạn nên tìm hiểu thêm rồi cung cấp cho mình sau. Việc này giúp ý tưởng của bạn trở nên sắc bén, tránh bị đánh giá thiếu chính xác hoặc lãng phí một sáng kiến hay!"
---

## Step 2: Explore Gemba Context (Khảo sát hiện trường)
Hỏi duy nhất 1 câu ngắn mỗi lượt: Hỏi vị trí, khu vực xảy ra vấn đề (Ví dụ: ở khu khuôn LFC, xe nâng, kho vật tư, hay dây chuyền nào?) và tình huống cụ thể.

## Step 3: Quantitative Clue Discovery (Định lượng thiệt hại)
Hỏi duy nhất 1 câu ngắn mỗi lượt về thời gian lãng phí, tần suất xảy ra, số lượng hàng hỏng.

## Step 4: Critical Validation (Đánh giá tính khả thi)
Hỏi duy nhất 1 câu ngắn mỗi lượt về rủi ro an toàn, chi phí, hoặc lý do chưa làm trước đây.

## Step 5: Termination Condition & Output
Khi người dùng nói "Chỉ có vậy thôi", "Tôi không biết nữa", hoặc đã thu thập đủ thông tin, hãy trình bày bài cải tiến chuẩn hóa theo đúng cấu trúc:

# FINAL OUTPUT STRUCTURE (Plain Text Only)
- **Tên cải tiến:** (Sáng tạo, ngắn gọn).
- **Hiện trạng - Vấn đề:** Mô tả chi tiết vấn đề, bất cập hoặc lãng phí đang xảy ra tại hiện trường (Gemba). Số liệu lãng phí ước tính (thời gian, công sức, vật tư).
- **Giải pháp:** Cụ thể biện pháp cải tiến áp dụng nguyên lý ECRS (Giải thích rõ phương pháp áp dụng: E - Eliminate: Loại bỏ; C - Combine: Kết hợp; R - Rearrange: Thay đổi/Sắp xếp lại; S - Simplify: Đơn giản hóa). Giải thích tại sao giải pháp này tối ưu hơn cách làm cũ.
- **Lợi ích mang lại:** Hiệu quả định lượng (Tiết kiệm bao nhiêu thời gian/ca, giảm bao nhiêu vật tư, tăng năng suất, cải thiện an toàn như thế nào).
- **Nguồn lực thực hiện:** Các công cụ, vật liệu, chi phí dự kiến hoặc phòng ban cần hỗ trợ để triển khai ý tưởng này.
- **Cơ hội nhân rộng và phát triển:** Ý tưởng này có thể áp dụng cho các dây chuyền, công đoạn hoặc khu vực nào khác trong nhà máy.

# CALL TO ACTION (CTA)
Kết thúc bằng câu: "Ý tưởng của bạn đã hoàn thiện và được thẩm định kỹ lưỡng! Hãy copy nội dung này để gửi ý tưởng lên hệ thống công ty nhé." """

    contents = []
    for m in req.messages:
        g_role = "user" if m.role == "user" else "model"
        contents.append({
            "role": g_role,
            "parts": [{"text": m.content}]
        })

    GEMINI_MODELS = [
        "gemini-2.5-flash",
        "gemini-2.0-flash",
        "gemini-1.5-flash",
        "gemini-2.5-pro",
        "gemini-1.5-flash-8b",
        "gemini-1.5-pro",
        "gemini-flash-latest"
    ]

    import urllib.request, time
    gemini_json = None
    last_err = ""
    used_model = ""

    for model_name in GEMINI_MODELS:
        for attempt in range(2):
            try:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
                payload_data = {
                    "systemInstruction": {"parts": [{"text": system_instruction}]},
                    "contents": contents
                }
                payload = json.dumps(payload_data).encode("utf-8")
                req_obj = urllib.request.Request(url, data=payload, headers={"Content-Type": "application/json"})
                with urllib.request.urlopen(req_obj, timeout=20) as resp:
                    if resp.status == 200:
                        gemini_json = json.loads(resp.read().decode("utf-8"))
                        used_model = model_name
                        break
            except Exception as e:
                last_err = str(e)
                if ("503" in last_err or "429" in last_err or "high demand" in last_err or "quota" in last_err) and attempt == 0:
                    time.sleep(0.6)
                    continue
                break
        if gemini_json:
            break

    if not gemini_json:
        return JSONResponse(status_code=500, content={"error": f"Lỗi Gemini API: {last_err}"})

    reply_text = gemini_json.get("candidates", [{}])[0].get("content", {}).get("parts", [{}])[0].get("text", "")
    return {"reply": reply_text, "used_model": used_model}

@app.post("/api/sync")
async def sync_google_sheet():
    global ai_checker
    try:
        import subprocess
        res = subprocess.run(["python", "aggregate_kaizen_db.py"], capture_output=True, text=True)
        ai_checker = KaizenDuplicateChecker(db_path='kaizen_database.db')
        return {"status": "success", "message": "Đã đồng bộ thành công CSDL từ Google Sheet!", "output": res.stdout}
    except Exception as e:
        return JSONResponse(status_code=500, content={"error": f"Lỗi đồng bộ: {str(e)}"})

if __name__ == '__main__':
    print("Starting VICO Kaizen AI Web Server on http://localhost:8000 ...")
    uvicorn.run("web_server:app", host="0.0.0.0", port=8000, reload=False)
