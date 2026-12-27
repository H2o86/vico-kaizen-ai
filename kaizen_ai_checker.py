import sqlite3
import json
import math
import re
import time
import unicodedata
from collections import Counter
import numpy as np
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity

FORMULA_ERROR_TAGS = {'#error', '#ref', '#value', '#name', '#div', '#na', '#num', '#null'}

# Generic/high-frequency tags that describe status, broad KPI goals, or 3M categories.
# Excluded from technical similarity so unrelated ideas sharing #DaApDung/#NangSuat/#Muda do not false-match.
NOISE_TAGS = {
    '#daapdung', '#dexuat',
    '#nangsuat', '#chatluong', '#antoan', '#chiphi', '#5s', '#moitruong', '#baomat',
    '#muda', '#mura', '#muri', '#kaizen', '#ci',
    '#loichatluong', '#ruiroantoan', '#huhongthietbi', '#thaotacthucong'
}

# Organizational unit tags (used separately to compare same-unit vs cross-unit scope)
UNIT_TAGS = {
    '#pxhoanthien', '#phongkscl', '#phongthietbi', '#pxnhietluyen', '#nhamaydisa',
    '#pxkhuon', '#phonghcns', '#pxcodien', '#phongcaitien', '#pxgcck', '#phongnctn',
    '#phongnccn', '#pxduc1', '#pxmauxop', '#phongkehoach', '#phongktkt', '#phongvattu',
    '#phongkdqt', '#phongktcn', '#toancongty', '#xuongduc2', '#bophankcs',
    '#hoanthienkscl', '#phongkinhdoanhquocte', '#phonghanhchinhnhansu'
}


def strip_vietnamese_accents(text):
    """Normalize Vietnamese text to lowercase unaccented ASCII for matching against CamelCase hashtags."""
    if not text:
        return ''
    text = text.replace('đ', 'd').replace('Đ', 'D')
    nfd = unicodedata.normalize('NFD', text)
    ascii_text = ''.join(ch for ch in nfd if unicodedata.category(ch) != 'Mn')
    ascii_text = re.sub(r'[^a-zA-Z0-9#\s]', ' ', ascii_text).lower()
    return re.sub(r'\s+', ' ', ascii_text).strip()


def split_camelcase_tag(tag):
    """Split '#DuongKiemTra' -> 'duong kiem tra', '#ManHinhHMI' -> 'man hinh hmi'."""
    body = tag.lstrip('#')
    if not body:
        return ''
    s = re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', body)
    s = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1 \2', s)
    s = re.sub(r'([a-zA-Z])(\d)', r'\1 \2', s)
    s = re.sub(r'(\d)([a-zA-Z])', r'\1 \2', s)
    s = s.replace('_', ' ')
    return re.sub(r'\s+', ' ', s).strip().lower()


def parse_hashtags(text):
    """Extract clean deduplicated hashtags and classify them into (all_tags, tech_tags, unit_tags)."""
    if not text:
        return [], [], []
    raw_tags = re.findall(r'#[A-Za-z0-9_]+', str(text))
    seen = set()
    all_tags, tech_tags, unit_tags = [], [], []
    for tag in raw_tags:
        low = tag.lower()
        if low in FORMULA_ERROR_TAGS or len(tag) <= 2 or low in seen:
            continue
        seen.add(low)
        all_tags.append(tag)
        if low in UNIT_TAGS:
            unit_tags.append(tag)
        elif low not in NOISE_TAGS:
            tech_tags.append(tag)
    return all_tags, tech_tags, unit_tags


class KaizenDuplicateChecker:
    def __init__(self, db_path='kaizen_database.db'):
        self.db_path = db_path
        self.all_records = []
        self.records = []
        self.indexes = {}
        self.vectorizer = None
        self.tfidf_matrix = None
        self.tag_vectorizer = None
        self.tag_tfidf_matrix = None
        self.tag_idf = {}
        self.tag_inverted_index = {}
        self.load_database()
        self.train_vectorizer()

    def load_database(self):
        """Load eligible benchmark records from SQLite database."""
        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()

        cursor.execute("PRAGMA table_info(kaizen_records)")
        cols = {row[1] for row in cursor.fetchall()}
        has_hashtags = 'hashtags' in cols
        has_ngay_gui = 'ngay_gui' in cols
        has_tk = 'trang_thai_trien_khai' in cols
        has_dt = 'trang_thai_duy_tri' in cols

        select_sql = f'''
            SELECT id, ma_kaizen, nam, ten_y_tuong, don_vi, nguoi_de_xuat,
                   thuc_trang, giai_phap, nguon_luc, danh_gia_hieu_qua,
                   co_hoi_nhan_rong, phan_loai, trang_thai, tien_thuong_vnd, full_text_search,
                   {'hashtags' if has_hashtags else "''"},
                   {'ngay_gui' if has_ngay_gui else "''"},
                   {'trang_thai_trien_khai' if has_tk else "''"},
                   {'trang_thai_duy_tri' if has_dt else "''"}
            FROM kaizen_records
        '''
        cursor.execute(select_sql)
        rows = cursor.fetchall()
        conn.close()

        self.all_records = []
        for r in rows:
            raw_hashtags = r[15] or ''
            all_tags, tech_tags, unit_tags = parse_hashtags(raw_hashtags)
            rec = {
                'id': r[0],
                'ma_kaizen': r[1],
                'nam': r[2],
                'ten_y_tuong': r[3] or '',
                'don_vi': r[4] or '',
                'nguoi_de_xuat': r[5] or '',
                'thuc_trang': r[6] or '',
                'giai_phap': r[7] or '',
                'nguon_luc': r[8] or '',
                'danh_gia_hieu_qua': r[9] or '',
                'co_hoi_nhan_rong': r[10] or '',
                'phan_loai': r[11] or '',
                'trang_thai': r[12] or '',
                'tien_thuong_vnd': r[13],
                'full_text_search': r[14] or '',
                'hashtags': ' '.join(all_tags),
                'hashtags_list': all_tags,
                'tech_hashtags': tech_tags,
                'tech_hashtags_lower': {t.lower(): t for t in tech_tags},
                'unit_hashtags_lower': {t.lower() for t in unit_tags},
                'ngay_gui': r[16] or '',
                'trang_thai_trien_khai': r[17] or '',
                'trang_thai_duy_tri': r[18] or ''
            }
            rec['is_eligible'] = self._is_eligible_for_evaluation(rec)
            self.all_records.append(rec)

        self.records = [r for r in self.all_records if r['is_eligible']]
        tagged_all = sum(1 for r in self.all_records if r['tech_hashtags'])
        tagged_eligible = sum(1 for r in self.records if r['tech_hashtags'])
        print(
            f"[KaizenDuplicateChecker] Loaded {len(self.all_records)} total records "
            f"({tagged_all} with technical hashtags), indexed {len(self.records)} eligible benchmark records "
            f"({tagged_eligible} with technical hashtags)."
        )

    def _is_eligible_for_evaluation(self, rec):
        """
        Rule:
        - Master Excel (CSDL cũ): Chỉ xem xét những ý tưởng có ghi nhận giá trị tiền thưởng (> 0).
        - Google Sheet: Chỉ xem xét những ý tưởng đã hoàn thành (Trạng thái hệ thống chứa 'hoàn thành').
        """
        source = rec.get('phan_loai', '')
        is_old = 'Google Sheet' not in source
        is_gs = 'Google Sheet' in source

        if is_old:
            rw = rec.get('tien_thuong_vnd')
            if rw is None or str(rw).strip() in ['', 'None']:
                return False
            try:
                return float(rw) > 0
            except Exception:
                return False

        if is_gs:
            st_sys = (rec.get('trang_thai') or '').strip().lower()
            return 'hoàn thành' in st_sys

        return True

    def preprocess_text(self, text):
        """Clean and normalize Vietnamese text (strip explicit #hashtags from text channel to avoid double-counting)."""
        if not text:
            return ""
        text = re.sub(r'#[A-Za-z0-9_]+', ' ', str(text))
        text = text.lower()
        text = re.sub(r'[^\w\sàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]', ' ', text)
        text = re.sub(r'\s+', ' ', text).strip()
        return text

    def _build_index(self, records):
        """Build dual TF-IDF matrices (Vietnamese text + CamelCase-expanded technical hashtags) for a record list."""
        index_data = {
            'records': records,
            'vectorizer': None,
            'tfidf_matrix': None,
            'tag_vectorizer': None,
            'tag_tfidf_matrix': None,
            'tag_idf': {},
            'tag_inverted_index': {}
        }
        if not records:
            return index_data

        # 1. Text TF-IDF matrix
        corpus = [
            self.preprocess_text(
                f"{r['ten_y_tuong']} {r['ten_y_tuong']} {r['giai_phap']} {r['giai_phap']} {r['thuc_trang']} {r['don_vi']}"
            )
            for r in records
        ]
        vectorizer = TfidfVectorizer(ngram_range=(1, 3), min_df=1)
        tfidf_matrix = vectorizer.fit_transform(corpus)

        # 2. Technical Hashtag concept TF-IDF + Inverted Index + IDF weights
        tag_corpus = []
        tag_doc_freq = Counter()
        tag_inverted_index = {}

        for idx, rec in enumerate(records):
            tech_tags = rec['tech_hashtags']
            expanded_parts = []
            for tag in tech_tags:
                low = tag.lower()
                tag_doc_freq[low] += 1
                tag_inverted_index.setdefault(low, []).append(idx)
                words = split_camelcase_tag(tag)
                # Include both exact token (without #) and CamelCase-split unaccented words
                expanded_parts.append(low.lstrip('#'))
                if words:
                    expanded_parts.append(words)
            tag_corpus.append(' '.join(expanded_parts))

        n_docs = len(records)
        tag_idf = {
            tag_low: math.log((n_docs + 1.0) / (df + 1.0)) + 1.0
            for tag_low, df in tag_doc_freq.items()
        }

        if any(tag_corpus):
            tag_vectorizer = TfidfVectorizer(ngram_range=(1, 2), min_df=1)
            tag_tfidf_matrix = tag_vectorizer.fit_transform(tag_corpus)
        else:
            tag_vectorizer = None
            tag_tfidf_matrix = None

        index_data.update({
            'vectorizer': vectorizer,
            'tfidf_matrix': tfidf_matrix,
            'tag_vectorizer': tag_vectorizer,
            'tag_tfidf_matrix': tag_tfidf_matrix,
            'tag_idf': tag_idf,
            'tag_inverted_index': tag_inverted_index
        })
        return index_data

    def train_vectorizer(self):
        """Build dual-scope indexes: 'eligible' (reward benchmark) and 'all' (every idea on system)."""
        self.indexes = {
            'eligible': self._build_index(self.records),
            'all': self._build_index(self.all_records)
        }
        elig_idx = self.indexes['eligible']
        self.vectorizer = elig_idx['vectorizer']
        self.tfidf_matrix = elig_idx['tfidf_matrix']
        self.tag_vectorizer = elig_idx['tag_vectorizer']
        self.tag_tfidf_matrix = elig_idx['tag_tfidf_matrix']
        self.tag_idf = elig_idx['tag_idf']
        self.tag_inverted_index = elig_idx['tag_inverted_index']

    def evaluate_proposal(self, content_text="", top_k=5, title="", status_quo="", solution="", unit="", scope="eligible"):
        """
        Evaluate a full improvement proposal text using Hybrid Text TF-IDF + Technical Hashtag Matching.
        Supports both single content_text input and legacy multi-field arguments.
        scope: 'eligible' (completed/rewarded benchmark) or 'all' (every idea in database).
        EXCLUDES self-matching if the input contains an existing Idea Code (mã Kaizen).
        """
        t0 = time.perf_counter()

        scope_key = 'all' if str(scope).strip().lower() == 'all' else 'eligible'
        idx_data = self.indexes.get(scope_key) or self.indexes['eligible']
        records = idx_data['records']
        vectorizer = idx_data['vectorizer']
        tfidf_matrix = idx_data['tfidf_matrix']
        tag_vectorizer = idx_data['tag_vectorizer']
        tag_tfidf_matrix = idx_data['tag_tfidf_matrix']
        tag_idf = idx_data['tag_idf']

        if not content_text:
            content_text = f"{title} {status_quo} {solution} {unit}".strip()

        clean_input = self.preprocess_text(content_text)
        input_all_tags, input_tech_tags, input_unit_tags = parse_hashtags(content_text)
        input_tech_lower = {t.lower() for t in input_tech_tags}
        input_unit_lower = {t.lower() for t in input_unit_tags}

        if not clean_input and not input_tech_tags:
            return None

        # Extract potential Idea Code (ma_kaizen) from input content to exclude self-match
        extracted_codes = set()
        code_matches = re.findall(r'\b\d{10,15}-\d+\b', content_text) + re.findall(r'\bKZ[0-9A-Z-]+\b', content_text, re.I)
        for cm in code_matches:
            extracted_codes.add(cm.strip().lower())

        content_lower = content_text.lower()
        for r in records:
            mk = str(r.get('ma_kaizen') or '').strip().lower()
            if mk and len(mk) > 3 and mk in content_lower:
                extracted_codes.add(mk)

        # 1. Text TF-IDF similarity
        query_vec = vectorizer.transform([clean_input])
        text_sims = cosine_similarity(query_vec, tfidf_matrix).flatten()

        # 2. Technical Hashtag concept similarity (works for both tagged and plain-text inputs)
        if tag_vectorizer is not None and tag_tfidf_matrix is not None:
            ascii_input = strip_vietnamese_accents(re.sub(r'#[A-Za-z0-9_]+', ' ', content_text))
            tag_query_parts = [ascii_input]
            for t in input_tech_tags:
                split_words = split_camelcase_tag(t)
                tag_query_parts.extend([t.lstrip('#').lower(), split_words, split_words])
            tag_query_vec = tag_vectorizer.transform([' '.join(tag_query_parts)])
            tag_concept_sims = cosine_similarity(tag_query_vec, tag_tfidf_matrix).flatten()
        else:
            tag_concept_sims = np.zeros(len(records), dtype=float)

        # 3. Combine text similarity + technical hashtag signal
        default_idf = math.log((len(records) + 1.0) / 1.0) + 1.0
        scored_items = []

        for idx, rec in enumerate(records):
            rec_code = str(rec.get('ma_kaizen') or '').strip().lower()
            if rec_code and rec_code in extracted_codes:
                continue

            text_sim = float(text_sims[idx])
            tag_concept_sim = float(tag_concept_sims[idx])

            rec_tech_map = rec['tech_hashtags_lower']
            matched_tech_tags = []
            exact_tag_sim = 0.0

            if input_tech_lower and rec_tech_map:
                common_keys = input_tech_lower.intersection(rec_tech_map.keys())
                if common_keys:
                    matched_tech_tags = [rec_tech_map[k] for k in sorted(common_keys)]
                    union_keys = input_tech_lower.union(rec_tech_map.keys())
                    num = sum(tag_idf.get(k, default_idf) for k in common_keys)
                    den = sum(tag_idf.get(k, default_idf) for k in union_keys)
                    exact_tag_sim = (num / den) if den > 0 else 0.0

            # Also check if plain-text unaccented query explicitly mentions a record's CamelCase tag phrase
            if not matched_tech_tags and rec_tech_map:
                ascii_body = strip_vietnamese_accents(content_text)
                for k, orig_tag in rec_tech_map.items():
                    phrase = split_camelcase_tag(orig_tag)
                    if len(phrase) >= 5 and phrase in ascii_body:
                        matched_tech_tags.append(orig_tag)

            tag_sim = max(tag_concept_sim, exact_tag_sim)

            if not rec_tech_map:
                # Legacy records without hashtags (2020-2025 Master Excel): never penalize
                final_sim = text_sim
            elif input_tech_lower:
                # Input contains explicit technical hashtags (e.g. from VICO Assistant Skill)
                blended = 0.60 * text_sim + 0.40 * tag_sim
                if len(matched_tech_tags) >= 2:
                    blended = min(0.99, blended + 0.08)
                final_sim = max(blended, text_sim * 0.92)
            else:
                # Plain-text input without hashtags: tag concepts boost relevant candidates without diluting text score
                blended = 0.78 * text_sim + 0.22 * tag_sim
                if matched_tech_tags:
                    blended = min(0.99, blended + 0.05 * min(len(matched_tech_tags), 2))
                final_sim = max(blended, text_sim)

            scored_items.append((final_sim, text_sim, tag_sim, idx, matched_tech_tags))

        scored_items.sort(key=lambda x: x[0], reverse=True)

        matches = []
        for final_sim, text_sim, tag_sim, idx, matched_tech_tags in scored_items[:top_k]:
            rec = records[idx]

            # Compute specific solution text similarity
            sol_clean = self.preprocess_text(rec['giai_phap'])
            sol_sim = 0.0
            if sol_clean and clean_input:
                vec_s = TfidfVectorizer(ngram_range=(1, 2), min_df=1).fit_transform([sol_clean, clean_input])
                sol_sim = float(cosine_similarity(vec_s[0], vec_s[1])[0][0])

            # Cross-unit check for reviewer context
            same_unit = None
            if input_unit_lower and rec['unit_hashtags_lower']:
                same_unit = bool(input_unit_lower.intersection(rec['unit_hashtags_lower']))

            matches.append({
                'ma_kaizen': rec['ma_kaizen'],
                'nam': rec['nam'],
                'ngay_gui': rec.get('ngay_gui', ''),
                'ten_y_tuong': rec['ten_y_tuong'],
                'don_vi': rec['don_vi'],
                'nguoi_de_xuat': rec['nguoi_de_xuat'],
                'thuc_trang': rec['thuc_trang'],
                'giai_phap': rec['giai_phap'],
                'danh_gia_hieu_qua': rec['danh_gia_hieu_qua'],
                'tien_thuong_vnd': rec['tien_thuong_vnd'],
                'trang_thai': rec.get('trang_thai', ''),
                'hashtags': rec.get('hashtags', ''),
                'hashtags_list': rec.get('hashtags_list', []),
                'matched_hashtags': matched_tech_tags,
                'same_unit': same_unit,
                'overall_similarity_pct': round(min(99.9, final_sim * 100), 1),
                'text_similarity_pct': round(min(99.9, text_sim * 100), 1),
                'tag_similarity_pct': round(min(99.9, tag_sim * 100), 1),
                'solution_similarity_pct': round(min(99.9, sol_sim * 100), 1)
            })

        max_score = matches[0]['overall_similarity_pct'] if matches else 0
        top_match = matches[0] if matches else None
        related_count = sum(1 for m in matches if m['overall_similarity_pct'] > 3.0)

        scope_label = (
            f"Phạm vi: Toàn bộ {len(records)} ý tưởng trên hệ thống"
            if scope_key == 'all'
            else f"Phạm vi: {len(records)} đề tài chuẩn xét thưởng (Hoàn thành / Thưởng > 0)"
        )
        tag_notice = ""
        if top_match and top_match.get('matched_hashtags'):
            tag_notice = f" | Khớp hashtag kỹ thuật: {' '.join(top_match['matched_hashtags'])}"
        count_notice = f"🔍 Tìm thấy {related_count} đề tài cải tiến có nội dung/hashtag liên quan ({scope_label}){tag_notice}."

        # Determine Duplicate Level & Criterion 8 Creativity Guidance (8-Criteria 2026 Regulation)
        # Duplicate = same solution description AND same target object/scope.
        # Per 2026 regulation (100 points total, 17.000 VNĐ/point): adjust Criterion 8 – Sáng tạo (0–15 điểm).
        if max_score >= 70:
            risk_level = "🔴 TRÙNG LẮP (CÙNG GIẢI PHÁP & ĐỐI TƯỢNG) — Sáng tạo: 0–3 điểm"
            risk_code = "HIGH_DUPLICATE"
            creativity_score_range = "0–3 điểm"
            creativity_level = "Sáng tạo thấp"
            creativity_desc = "Ý tưởng phổ biến, đã có cách làm tương tự; chủ yếu thực hiện hoặc thay đổi rất ít cách làm hiện tại."
            reward_policy = (
                f"{count_notice}\n\n"
                f"⚠️ PHÁT HIỆN TRÙNG LẮP CAO ({max_score}%) VỚI [{top_match['ma_kaizen']}] ({top_match['ten_y_tuong']}).\n"
                f"• Quy định đánh giá 8 tiêu chí [Mới 2026] (17.000 VNĐ/điểm): Không bác bỏ máy móc — hãy đối chiếu xem có CÙNG mô tả giải pháp VÀ CÙNG đối tượng tác động hay không.\n"
                f"• Nếu trùng lặp: Chấm 7 tiêu chí còn lại theo hiệu quả thực tế và điều chỉnh Tiêu chí 8 (Sáng tạo) về mức {creativity_score_range} – {creativity_level}: {creativity_desc}"
            )
            recommendation = (
                f"Đối chiếu cả đối tượng tác động và mô tả giải pháp với [{top_match['ma_kaizen']}] ({top_match['ten_y_tuong']}). "
                f"Nếu trùng lặp, điều chỉnh Tiêu chí 8 (Sáng tạo) xuống mức {creativity_score_range} ({creativity_level})."
            )
        elif max_score >= 35:
            risk_level = "🟡 TƯƠNG TỰ / CÓ ĐIỀU CHỈNH — Sáng tạo: 4–6 điểm"
            risk_code = "SIMILAR_SOLUTION"
            creativity_score_range = "4–6 điểm"
            creativity_level = "Có cải tiến"
            creativity_desc = "Có điều chỉnh hoặc kết hợp cách làm hiện có để giải quyết vấn đề cụ thể."
            reward_policy = (
                f"{count_notice}\n\n"
                f"ℹ️ PHÁT HIỆN ĐỀ TÀI TƯƠNG TỰ ({max_score}%) VỚI [{top_match['ma_kaizen']}] ({top_match['ten_y_tuong']}).\n"
                f"• Quy định đánh giá 8 tiêu chí [Mới 2026] (17.000 VNĐ/điểm): Một cải tiến chỉ coi là trùng lặp khi CÙNG mô tả giải pháp và CÙNG đối tượng tác động.\n"
                f"• Gợi ý Tiêu chí 8 (Sáng tạo): {creativity_score_range} – {creativity_level} ({creativity_desc}) nếu có điều chỉnh/áp dụng cho đối tượng khác; hoặc hạ về 0–3 điểm (Sáng tạo thấp) nếu gần như không thay đổi."
            )
            recommendation = (
                f"So sánh đối tượng tác động và mô tả giải pháp với [{top_match['ma_kaizen']}] ({top_match['ten_y_tuong']}). "
                f"Gợi ý chấm Tiêu chí 8 (Sáng tạo) ở mức {creativity_score_range} ({creativity_level}); các tiêu chí khác chấm theo thực tế."
            )
        else:
            risk_level = "🟢 Ý TƯỞNG MỚI / CHƯA PHÁT HIỆN TRÙNG — Sáng tạo: 7–15 điểm"
            risk_code = "NEW_IDEA"
            creativity_score_range = "7–15 điểm"
            creativity_level = "Sáng tạo rõ rệt / Cao / Nổi bật"
            creativity_desc = (
                "7–9: Sáng tạo rõ rệt (cách tiếp cận mới, khác đáng kể) | "
                "10–12: Sáng tạo cao (giải pháp mới với đơn vị) | "
                "13–15: Sáng tạo nổi bật (đột phá, chuẩn hóa & nhân rộng)."
            )
            reward_policy = (
                f"{count_notice}\n\n"
                f"✅ CHƯA PHÁT HIỆN TRÙNG LẮP (cùng giải pháp & cùng đối tượng tác động) trong CSDL.\n"
                f"• Gợi ý Tiêu chí 8 (Sáng tạo) theo bảng 8 tiêu chí [Mới 2026]: {creativity_score_range} tùy mức độ đổi mới:\n"
                f"  - 7–9 điểm (Sáng tạo rõ rệt): Có cách tiếp cận mới, khác đáng kể so với cách làm trước đây.\n"
                f"  - 10–12 điểm (Sáng tạo cao): Giải pháp mới đối với đơn vị, giải quyết hiệu quả vấn đề mà cách làm cũ chưa giải quyết tốt.\n"
                f"  - 13–15 điểm (Sáng tạo nổi bật): Giải pháp rất khác biệt hoặc có tính đột phá, có khả năng trở thành phương pháp chuẩn và nhân rộng."
            )
            recommendation = (
                "Chưa ghi nhận cải tiến trùng lặp cả đối tượng lẫn giải pháp trong CSDL. "
                "Đủ cơ sở chấm Tiêu chí 8 (Sáng tạo) trong khung 7–15 điểm tùy tính mới và khả năng nhân rộng."
            )

        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        report_md = self._format_report(
            content_text, risk_level, creativity_score_range, creativity_level, reward_policy, recommendation, matches
        )

        return {
            'risk_level': risk_level,
            'risk_code': risk_code,
            'creativity_score_range': creativity_score_range,
            'creativity_level': creativity_level,
            'creativity_desc': creativity_desc,
            'max_similarity_pct': max_score,
            'related_count': related_count,
            'scope': scope_key,
            'searched_count': len(records),
            'input_hashtags': input_all_tags,
            'input_tech_hashtags': input_tech_tags,
            'elapsed_ms': elapsed_ms,
            'reward_policy': reward_policy,
            'recommendation': recommendation,
            'matched_kaizens': matches,
            'report_markdown': report_md
        }

    def _format_report(self, content_text, risk_level, creativity_score_range, creativity_level, reward_policy, recommendation, matches):
        md = []
        md.append("# 🤖 BÁO CÁO AI ĐÁNH GIÁ TRÙNG LẮP & GỢI Ý ĐIỂM SÁNG TẠO (8 TIÊU CHÍ 2026)\n")
        md.append(f"**Nội dung ý tưởng nhập:**\n> {content_text[:300]}...\n")
        md.append("---\n")
        md.append("### 📊 ĐÁNH GIÁ CỦA AI:")
        md.append(f"- **Phân loại:** {risk_level}")
        md.append(f"- **Gợi ý Tiêu chí 8 (Sáng tạo):** `{creativity_score_range}` ({creativity_level})")
        md.append(f"- **Hướng dẫn chấm theo quy định 8 tiêu chí:** {reward_policy}")
        md.append(f"- **Khuyến nghị cho người đánh giá:** {recommendation}\n")

        md.append("### 🔍 TOP CÁC GIẢI PHÁP TƯƠNG TỰ TRONG CƠ SỞ DỮ LIỆU:")
        for idx, m in enumerate(matches, 1):
            md.append(f"#### {idx}. [{m['ma_kaizen']}] {m['ten_y_tuong']} (Năm {m['nam']})")
            md.append(
                f"- **Tương đồng tổng thể:** `{m['overall_similarity_pct']}%` | "
                f"**Giải pháp:** `{m['solution_similarity_pct']}%` | **Hashtag:** `{m['tag_similarity_pct']}%`"
            )
            if m.get('hashtags'):
                md.append(f"- **Hashtags:** `{m['hashtags']}`")
            md.append(f"- **Người đề xuất / Đơn vị:** {m['nguoi_de_xuat']} ({m['don_vi']})")
            md.append(f"- **Giải pháp gốc:** {m['giai_phap'][:200]}..." if len(m['giai_phap']) > 200 else f"- **Giải pháp gốc:** {m['giai_phap']}")
            md.append("")

        return "\n".join(md)


if __name__ == '__main__':
    checker = KaizenDuplicateChecker()
    res = checker.evaluate_proposal(
        "Lắp nắp che tôn bảo vệ đầu tay kéo máng lấy điện cẩu trục xoay tránh chập mưa\n"
        "HASHTAG: #AnToan #RuiRoAnToan #CauTruc #PXDuc1 #CheChanBaoVe #DeXuat"
    )
    print(f"Evaluated in {res['elapsed_ms']} ms")
    print(res['report_markdown'])
