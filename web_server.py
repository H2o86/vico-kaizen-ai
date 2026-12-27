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
    scope: str = "eligible"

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
        top_k=req.top_k,
        scope=req.scope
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

    res_vec = ai_checker.evaluate_proposal(content_text=content_text, top_k=req.top_k, scope=req.scope)
    candidates = res_vec.get("matched_kaizens", [])
    input_tags_str = " ".join(res_vec.get("input_hashtags", [])) or "Không có (văn bản thuần)"
    active_scope = res_vec.get("scope", "eligible")
    searched_count = res_vec.get("searched_count", 0)
    scope_context = (
        f"Toàn bộ {searched_count} ý tưởng trên hệ thống (bao gồm cả ý tưởng đang triển khai, xem xét, lưu ý tưởng, chưa khen thưởng — lưu ý nêu rõ trạng thái của đề tài trùng khi kết luận)"
        if active_scope == "all"
        else f"{searched_count} đề tài chuẩn xét thưởng (Hoàn thành / Tiền thưởng > 0)"
    )

    cand_text = ""
    for idx, c in enumerate(candidates):
        tags_str = c.get('hashtags') or 'Chưa gắn hashtag'
        matched_tags_str = " ".join(c.get('matched_hashtags') or []) or 'Không'
        cand_text += (
            f"\n{idx+1}. Mã Kaizen: [{c['ma_kaizen']}] | Năm: {c['nam']} | Trạng thái: {c.get('trang_thai', 'N/A')} | Tác giả: {c['nguoi_de_xuat']} ({c.get('don_vi', 'VICO')})\n"
            f"   Hashtags: {tags_str} | Hashtag kỹ thuật khớp: {matched_tags_str}\n"
            f"   Tên ý tưởng: {c['ten_y_tuong']}\n"
            f"   Thực trạng: {c.get('thuc_trang', 'N/A')}\n"
            f"   Giải pháp: {c.get('giai_phap', 'N/A')}\n"
            f"   Thưởng gốc: {c.get('tien_thuong_vnd', 'Theo quy chế VICO')}\n"
        )

    prompt_text = f"""Bạn là Chuyên gia Cao cấp Đánh giá Cải tiến (Senior Kaizen Specialist) của Công ty VICO.
Nhiệm vụ của bạn là đọc hiểu bản chất kỹ thuật, thực trạng, giải pháp và bộ Hashtag phân loại của đề tài mới, sau đó đối chiếu ngữ nghĩa sâu với danh sách các đề tài đã có trong CSDL VICO bên dưới.

PHẠM VI ĐỐI CHIẾU: {scope_context}

NỘI DUNG ĐỀ TÀI CẢI TIẾN MỚI CẦN ĐÁNH GIÁ:
\"\"\"
{content_text}
\"\"\"
HASHTAG NHẬN DIỆN TỪ BÀI MỚI: {input_tags_str}

DANH SÁCH {len(candidates)} ĐỀ TÀI LỊCH SỬ CÓ KHẢ NĂNG TƯƠNG ĐỒNG CAO NHẤT TRONG CSDL VICO:
{cand_text}

TIÊU CHÍ XÁC ĐỊNH TRÙNG LẮP (QUY ĐỊNH 8 TIÊU CHÍ [MỚI 2026] — 100 ĐIỂM, 1 ĐIỂM = 17.000 VNĐ):
- Một cải tiến CHỈ được coi là trùng lặp khi có **CÙNG mô tả giải pháp (cơ chế kỹ thuật)** VÀ **CÙNG đối tượng tác động (thiết bị, sản phẩm, công đoạn, vị trí)**.
- **KHÔNG** áp dụng quy chế thưởng mở rộng cũ hay bác bỏ thưởng máy móc. Thay vào đó, hãy đánh giá và gợi ý điều chỉnh **Tiêu chí 8 – Sáng tạo (0–15 điểm)** theo đúng thang điểm sau:
  • `0–3 điểm` — **Sáng tạo thấp**: Ý tưởng phổ biến, đã có cách làm tương tự; chủ yếu thực hiện hoặc thay đổi rất ít cách làm hiện tại. (Áp dụng khi trùng lặp cùng đối tượng tác động và cùng mô tả giải pháp)
  • `4–6 điểm` — **Có cải tiến**: Có điều chỉnh hoặc kết hợp cách làm hiện có để giải quyết vấn đề cụ thể. (Áp dụng khi giải pháp tương tự nhưng có điều chỉnh hoặc áp dụng sang đối tượng khác)
  • `7–9 điểm` — **Sáng tạo rõ rệt**: Có cách tiếp cận mới, khác đáng kể so với cách làm trước đây.
  • `10–12 điểm` — **Sáng tạo cao**: Giải pháp mới đối với đơn vị, giải quyết hiệu quả vấn đề mà cách làm cũ chưa giải quyết tốt.
  • `13–15 điểm` — **Sáng tạo nổi bật**: Giải pháp rất khác biệt hoặc có tính đột phá, có khả năng trở thành phương pháp chuẩn và nhân rộng.
- Lưu ý: Các hashtag chung (#NangSuat, #Muda, #DaApDung, #PXHoanThien...) KHÔNG phải bằng chứng trùng lặp.

PHÂN LOẠI KẾT QUẢ:
1. Trùng lặp (>= 70%): Cùng đối tượng tác động & cùng mô tả giải pháp → `risk_code`: "HIGH_DUPLICATE", `risk_level`: "🔴 TRÙNG LẮP (CÙNG GIẢI PHÁP & ĐỐI TƯỢNG) — Sáng tạo: 0–3 điểm", `creativity_score_range`: "0–3 điểm", `creativity_level`: "Sáng tạo thấp".
2. Tương tự / Có điều chỉnh (35%–69%): Tương tự giải pháp nhưng có điều chỉnh hoặc khác đối tượng → `risk_code`: "SIMILAR_SOLUTION", `risk_level`: "🟡 TƯƠNG TỰ / CÓ ĐIỀU CHỈNH — Sáng tạo: 4–6 điểm", `creativity_score_range`: "4–6 điểm", `creativity_level`: "Có cải tiến".
3. Ý tưởng mới (< 35%): Không trùng lặp cả đối tượng lẫn giải pháp → `risk_code`: "NEW_IDEA", `risk_level`: "🟢 Ý TƯỞNG MỚI / CHƯA PHÁT HIỆN TRÙNG — Sáng tạo: 7–15 điểm", chọn `creativity_score_range` phù hợp ("7–9 điểm", "10–12 điểm" hoặc "13–15 điểm").

YÊU CẦU TRẢ VỀ:
Hãy trả về DUY NHẤT một chuỗi JSON hợp lệ (không kèm Markdown code block hay text thừa) theo đúng cấu trúc:
{{
  "max_similarity_pct": 45.0,
  "risk_level": "🟡 TƯƠNG TỰ / CÓ ĐIỀU CHỈNH — Sáng tạo: 4–6 điểm",
  "risk_code": "SIMILAR_SOLUTION",
  "creativity_score_range": "4–6 điểm",
  "creativity_level": "Có cải tiến",
  "reward_policy": "Viết kết luận ngắn gọn so sánh đối tượng tác động & mô tả giải pháp, và hướng dẫn điều chỉnh điểm Tiêu chí 8 (Sáng tạo) theo thang 0–15 điểm (không nhắc tới quy chế thưởng cũ).",
  "matched_analysis": [
     {{
        "ma_kaizen": "Mã Kaizen",
        "similarity_pct": 45.0,
        "reasoning": "So sánh rõ (a) Đối tượng tác động và (b) Mô tả giải pháp giống/khác nhau thế nào trong 1-2 câu."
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
        "creativity_score_range": parsed_res.get("creativity_score_range", res_vec.get("creativity_score_range")),
        "creativity_level": parsed_res.get("creativity_level", res_vec.get("creativity_level")),
        "scope": res_vec.get("scope", req.scope),
        "searched_count": res_vec.get("searched_count"),
        "input_hashtags": res_vec.get("input_hashtags", []),
        "input_tech_hashtags": res_vec.get("input_tech_hashtags", []),
        "reward_policy": f"🧠 [KẾT QUẢ ĐÁNH GIÁ CHUYÊN SÂU BỞI GEMINI AI ({used_model})]\n\n" + parsed_res.get("reward_policy", ""),
        "matched_kaizens": merged_matches
    }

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
