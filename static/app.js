let currentPage = 1;
let searchDebounceTimer = null;
let allKaizensCache = [];
let lastMatchedKaizensMap = {};
let activeHashtagFilter = "";
let isLocalServer = true;

// Primary tab 'Data' (gid=1248666712) includes structured columns + 'Ghi chú' with hashtags
const LIVE_GS_CSV_URL = 'https://docs.google.com/spreadsheets/d/e/2PACX-1vS3V5Gp8fEM7amTugmV5tXM6ROfKi2X_q-WABk9TJutPITpF0tJd1gBWQ-tKaCHnKpvBqEHymFWbdVT/pub?gid=1248666712&single=true&output=csv';

const APP_VERSION = "v571.0";
const APP_BUILD_TIME = "27/12/2026 - 14:00";

const FORMULA_ERROR_TAGS = new Set(['#error', '#ref', '#value', '#name', '#div', '#na', '#num', '#null']);
const NOISE_TAGS = new Set([
    '#daapdung', '#dexuat',
    '#nangsuat', '#chatluong', '#antoan', '#chiphi', '#5s', '#moitruong', '#baomat',
    '#muda', '#mura', '#muri', '#kaizen', '#ci',
    '#loichatluong', '#ruiroantoan', '#huhongthietbi', '#thaotacthucong'
]);
const UNIT_TAGS = new Set([
    '#pxhoanthien', '#phongkscl', '#phongthietbi', '#pxnhietluyen', '#nhamaydisa',
    '#pxkhuon', '#phonghcns', '#pxcodien', '#phongcaitien', '#pxgcck', '#phongnctn',
    '#phongnccn', '#pxduc1', '#pxmauxop', '#phongkehoach', '#phongktkt', '#phongvattu',
    '#phongkdqt', '#phongktcn', '#toancongty', '#xuongduc2', '#bophankcs',
    '#hoanthienkscl', '#phongkinhdoanhquocte', '#phonghanhchinhnhansu'
]);

function stripAccentsJS(text) {
    if (!text) return "";
    return String(text)
        .replace(/đ/g, 'd').replace(/Đ/g, 'D')
        .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
        .replace(/[^a-zA-Z0-9#\s]/g, ' ')
        .toLowerCase()
        .replace(/\s+/g, ' ')
        .trim();
}

function splitCamelCaseTagJS(tag) {
    const body = String(tag || '').replace(/^#/, '');
    if (!body) return '';
    return body
        .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
        .replace(/([A-Z]+)([A-Z][a-z])/g, '$1 $2')
        .replace(/([a-zA-Z])(\d)/g, '$1 $2')
        .replace(/(\d)([a-zA-Z])/g, '$1 $2')
        .replace(/_/g, ' ')
        .replace(/\s+/g, ' ')
        .trim()
        .toLowerCase();
}

function parseHashtagsJS(text) {
    if (!text) return { all: [], tech: [], unit: [] };
    const raw = String(text).match(/#[A-Za-z0-9_]+/g) || [];
    const seen = new Set();
    const all = [], tech = [], unit = [];
    for (const tag of raw) {
        const low = tag.toLowerCase();
        if (FORMULA_ERROR_TAGS.has(low) || tag.length <= 2 || seen.has(low)) continue;
        seen.add(low);
        all.push(tag);
        if (UNIT_TAGS.has(low)) unit.push(tag);
        else if (!NOISE_TAGS.has(low)) tech.push(tag);
    }
    return { all, tech, unit };
}

function parseVndJS(val) {
    if (val === null || val === undefined) return null;
    if (typeof val === 'number') return val > 0 ? val : null;
    let s = String(val).trim();
    if (!s || ['nan', 'none', '*empty*'].includes(s.toLowerCase())) return null;
    s = s.replace(/[^\d.,]/g, '');
    if (!s) return null;
    if (/\.\d{1,2}$/.test(s)) {
        s = s.replace(/,/g, '');
    } else if (/,\d{1,2}$/.test(s)) {
        s = s.replace(/\./g, '').replace(/,/g, '.');
    } else {
        s = s.replace(/[,.]/g, '');
    }
    const num = parseFloat(s);
    return !isNaN(num) && num > 0 ? num : null;
}

function escapeHtml(str) {
    return String(str || '')
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

function renderHashtagPillsHTML(tagsInput, matchedTags = [], clickable = false, maxDisplay = 10) {
    const parsed = Array.isArray(tagsInput) ? { all: tagsInput } : parseHashtagsJS(tagsInput);
    const tags = parsed.all || [];
    if (!tags.length) return '';

    const matchedSet = new Set((matchedTags || []).map(t => t.toLowerCase()));
    const sorted = [...tags].sort((a, b) => {
        const am = matchedSet.has(a.toLowerCase()) ? 0 : (NOISE_TAGS.has(a.toLowerCase()) ? 2 : 1);
        const bm = matchedSet.has(b.toLowerCase()) ? 0 : (NOISE_TAGS.has(b.toLowerCase()) ? 2 : 1);
        return am - bm;
    });

    return sorted.slice(0, maxDisplay).map(tag => {
        const low = tag.toLowerCase();
        let cls = 'hashtag-pill';
        if (matchedSet.has(low)) cls += ' tag-matched';
        else if (NOISE_TAGS.has(low)) cls += ' tag-muted';
        else if (!UNIT_TAGS.has(low)) cls += ' tag-tech';
        if (clickable) cls += ' tag-clickable';
        const safeTag = escapeHtml(tag);
        const clickAttr = clickable ? ` onclick="event.stopPropagation(); filterByHashtag('${safeTag}')"` : '';
        const icon = matchedSet.has(low) ? '<i class="fa-solid fa-check"></i> ' : '';
        return `<span class="${cls}"${clickAttr}>${icon}${safeTag}</span>`;
    }).join('');
}

document.addEventListener("DOMContentLoaded", async () => {
    setElementText("sys-version-tag", APP_VERSION);
    setElementText("sys-build-time", APP_BUILD_TIME);
    loadGeminiKey();
    await initApp();
});

function setElementText(id, text) {
    const el = document.getElementById(id);
    if (el) el.innerText = text;
}

function saveGeminiKey() {
    const input = document.getElementById("gemini-api-key");
    if (input) {
        const val = input.value.trim();
        if (val) {
            localStorage.setItem("VICO_GEMINI_API_KEY", val);
            input.classList.remove("highlight-input");
        } else {
            localStorage.removeItem("VICO_GEMINI_API_KEY");
        }
    }
}

function getPublicFallbackKey() {
    try {
        return atob("QVEuQWI4Uk42S0h5cVE1R0ljQ2E2Q0dFRUlpR0pDbWFnM2JlMndaZEJxU2ZCVnlENWx3SkE=");
    } catch (e) {
        return "";
    }
}

function loadGeminiKey() {
    const saved = localStorage.getItem("VICO_GEMINI_API_KEY") || getPublicFallbackKey();
    const input = document.getElementById("gemini-api-key");
    if (input) {
        input.value = saved;
    }
}

function getGeminiApiKey() {
    const input = document.getElementById("gemini-api-key");
    if (input && input.value.trim()) {
        return input.value.trim();
    }
    const saved = localStorage.getItem("VICO_GEMINI_API_KEY");
    if (saved && saved.trim()) {
        return saved.trim();
    }
    return getPublicFallbackKey();
}

async function callGeminiApiWithFallback(payload, apiKey) {
    const GEMINI_MODELS = [
        "gemini-2.5-flash",
        "gemini-2.0-flash",
        "gemini-1.5-flash",
        "gemini-2.5-pro",
        "gemini-1.5-flash-8b",
        "gemini-1.5-pro",
        "gemini-flash-latest"
    ];

    let lastErrorMsg = "";
    for (const modelName of GEMINI_MODELS) {
        for (let attempt = 1; attempt <= 2; attempt++) {
            try {
                const geminiUrl = `https://generativelanguage.googleapis.com/v1beta/models/${modelName}:generateContent?key=${encodeURIComponent(apiKey)}`;
                const res = await fetch(geminiUrl, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify(payload)
                });

                if (res.ok) {
                    const data = await res.json();
                    return { geminiJson: data, usedModel: modelName };
                }

                const errData = await res.json().catch(() => ({}));
                lastErrorMsg = errData.error?.message || `HTTP ${res.status}`;

                if ((res.status === 503 || res.status === 429 || lastErrorMsg.includes("high demand") || lastErrorMsg.includes("spikes")) && attempt === 1) {
                    await new Promise(r => setTimeout(r, 600));
                    continue;
                }
                break;
            } catch (mErr) {
                lastErrorMsg = mErr.message;
                break;
            }
        }
    }
    throw new Error(lastErrorMsg || "Tất cả mô hình Gemini LLM API hiện đang quá tải tạm thời.");
}

function toggleKeyVisibility() {
    const input = document.getElementById("gemini-api-key");
    if (input) {
        input.type = input.type === "password" ? "text" : "password";
    }
}

function formatVND(val) {
    if (val === null || val === undefined || val === '') return null;
    const num = parseFloat(val);
    if (isNaN(num) || num <= 0) return null;
    return new Intl.NumberFormat('vi-VN').format(num) + " VNĐ";
}

async function initApp() {
    try {
        const res = await fetch("/api/stats");
        if (res.ok) {
            isLocalServer = true;
            fetchStats();
            fetchTopHashtags();
            fetchDatabase(1);
            return;
        }
    } catch (e) {
        isLocalServer = false;
    }

    // Static GitHub Pages mode
    isLocalServer = false;
    await loadStaticJSONDatabase();
}

async function loadStaticJSONDatabase() {
    try {
        const res = await fetch("./kaizen_database.json?v=571.0");
        allKaizensCache = await res.json();
        
        // Fetch live updates from Google Sheet Data tab with hashtag sync & strict deduplication
        await fetchLiveGoogleSheetUpdates();

        updateUIStats();
        renderTopHashtagsFromCache();
        renderStaticTable(1);

    } catch (err) {
        console.error("Failed to load kaizen_database.json:", err);
    }
}

// RFC4180 Compliant CSV Parser for multi-line cells
function parseRFC4180CSV(text) {
    let rows = [];
    let row = [''];
    let inQuotes = false;
    let i = 0;

    while (i < text.length) {
        const c = text[i];
        const nextC = i + 1 < text.length ? text[i + 1] : '';

        if (c === '"') {
            if (inQuotes && nextC === '"') {
                row[row.length - 1] += '"';
                i++;
            } else {
                inQuotes = !inQuotes;
            }
        } else if (c === ',' && !inQuotes) {
            row.push('');
        } else if ((c === '\r' || c === '\n') && !inQuotes) {
            if (c === '\r' && nextC === '\n') i++;
            rows.push(row);
            row = [''];
        } else {
            row[row.length - 1] += c;
        }
        i++;
    }
    if (row.length > 1 || row[0] !== '') {
        rows.push(row);
    }
    return rows;
}

// Fetch live updates from Google Sheet 'Data' tab directly in browser (with hashtags)
async function fetchLiveGoogleSheetUpdates() {
    try {
        const res = await fetch(LIVE_GS_CSV_URL + "&_t=" + Date.now());
        if (!res.ok) return;

        const csvText = await res.text();
        const csvRows = parseRFC4180CSV(csvText);
        const parsedGS = parseGoogleSheetRows(csvRows);

        if (parsedGS && parsedGS.length > 0) {
            const byCode = new Map();
            allKaizensCache.forEach((k, i) => {
                if (k.ma_kaizen) byCode.set(k.ma_kaizen, i);
            });
            const existingTitles = new Set(allKaizensCache.map(k => (k.ten_y_tuong || '').toLowerCase().trim()));
            let newAdded = 0;
            let updatedCount = 0;

            parsedGS.forEach(item => {
                const code = item.ma_kaizen;
                const normTitle = (item.ten_y_tuong || '').toLowerCase().trim();
                if (code && byCode.has(code)) {
                    // Refresh existing record with latest status, reward, and hashtags
                    const idx = byCode.get(code);
                    allKaizensCache[idx] = { ...allKaizensCache[idx], ...item };
                    updatedCount++;
                } else if (normTitle && !existingTitles.has(normTitle)) {
                    allKaizensCache.unshift(item);
                    existingTitles.add(normTitle);
                    if (code) byCode.set(code, 0);
                    newAdded++;
                }
            });

            if (newAdded > 0 || updatedCount > 0) {
                console.log(`[Google Sheet Live Sync] +${newAdded} new, ${updatedCount} refreshed with latest hashtags/status.`);
            }
        }
    } catch (e) {
        console.warn("Live Google Sheet browser fetch note:", e);
    }
}

// Parse structured CSV rows from tab 'Data' (gid=1248666712)
function parseGoogleSheetRows(csvRows) {
    if (!csvRows || csvRows.length < 2) return [];
    const header = csvRows[0].map(h => (h || '').trim());
    const colIdx = (name) => header.findIndex(h => h === name);

    const iCode = colIdx('Mã ý tưởng');
    const iTitle = colIdx('Ý tưởng');

    // Structured 'Data' tab parser
    if (iCode !== -1 && iTitle !== -1) {
        const iAuthor = colIdx('Họ và tên');
        const iUnit = colIdx('Đơn vị');
        const iStatusQuo = colIdx('Thực trạng');
        const iSolution = colIdx('Giải pháp');
        const iBenefit = colIdx('Lợi ích mang lại');
        const iResource = colIdx('Nguồn lực sử dụng');
        const iExpand = colIdx('Cơ hội nhân rộng phát triển');
        const iStatus = colIdx('Trạng thái');
        const iRewardSt = colIdx('Tình trạng khen thưởng');
        const iDate = colIdx('Ngày gửi');
        const iNote = colIdx('Ghi chú');
        const iVal = colIdx('Giá trị làm lợi (VND)');
        const iRw = colIdx('Tiền thưởng (VND)');
        const iTk = colIdx('Trạng thái triển khai');
        const iDt = colIdx('Trạng thái duy trì/mở rộng');

        const cell = (row, idx) => {
            if (idx < 0 || idx >= row.length) return '';
            const v = (row[idx] || '').trim();
            return ['*empty*', 'nan', 'none'].includes(v.toLowerCase()) ? '' : v;
        };

        const records = [];
        for (let r = 1; r < csvRows.length; r++) {
            const row = csvRows[r];
            const code = cell(row, iCode);
            const title = cell(row, iTitle);
            if (!code || !title) continue;

            const sentDate = cell(row, iDate);
            const yearM = sentDate.match(/20\d{2}/);
            const year = yearM ? parseInt(yearM[0], 10) : 2026;
            const noteText = cell(row, iNote);
            const parsedTags = parseHashtagsJS(noteText);
            const rwVnd = parseVndJS(cell(row, iRw));
            const valVnd = parseVndJS(cell(row, iVal));

            records.push({
                ma_kaizen: code,
                nam: year,
                ten_y_tuong: title,
                don_vi: cell(row, iUnit) || 'Hệ thống mới',
                nguoi_de_xuat: cell(row, iAuthor) || 'Google Sheet Trực Tuyến',
                ngay_gui: sentDate,
                thuc_trang: cell(row, iStatusQuo),
                giai_phap: cell(row, iSolution),
                danh_gia_hieu_qua: cell(row, iBenefit),
                nguon_luc: cell(row, iResource),
                co_hoi_nhan_rong: cell(row, iExpand),
                gia_tri_lam_loi_vnd: valVnd,
                tien_thuong_vnd: rwVnd,
                tinh_trang_khen_thuong: cell(row, iRewardSt) || (rwVnd ? 'Đã khen thưởng' : ''),
                trang_thai: cell(row, iStatus) || 'Đề nghị mới',
                trang_thai_trien_khai: cell(row, iTk),
                trang_thai_duy_tri: cell(row, iDt),
                hashtags: parsedTags.all.join(' '),
                hashtags_list: parsedTags.all,
                phan_loai: 'Google Sheet Kaizen'
            });
        }
        return records;
    }

    return [];
}

function updateUIStats() {
    setElementText("stat-total", allKaizensCache.length);
    setElementText("stat-total-count", allKaizensCache.length);

    let a3Count = 0;
    const statusCounts = {};

    allKaizensCache.forEach(k => {
        const st = k.trang_thai || 'Báo cáo mới';
        statusCounts[st] = (statusCounts[st] || 0) + 1;

        if (st.includes("A3") || st.includes("hoàn thành") || st.includes("Đã triển khai") || st.includes("Duy trì")) {
            a3Count++;
        }
    });

    const statusSelect = document.getElementById("db-filter-status");
    if (statusSelect) {
        statusSelect.innerHTML = '<option value="">Tất cả Trạng thái</option>';
        Object.keys(statusCounts).forEach(st => {
            const opt = document.createElement("option");
            opt.value = st;
            opt.textContent = st;
            statusSelect.appendChild(opt);
        });
    }
}

// Tab Switcher
function switchTab(tabId) {
    document.querySelectorAll(".tab-btn").forEach(btn => btn.classList.remove("active"));
    document.querySelectorAll(".tab-content").forEach(content => content.classList.remove("active"));

    const targetContent = document.getElementById(tabId);
    if (targetContent) {
        targetContent.classList.add("active");
    }

    if (tabId === "evaluator-tab") {
        document.querySelectorAll(".tab-btn")[0]?.classList.add("active");
    } else if (tabId === "database-tab") {
        document.querySelectorAll(".tab-btn")[1]?.classList.add("active");
    } else if (tabId === "guide-tab") {
        document.querySelectorAll(".tab-btn")[2]?.classList.add("active");
    }
}

// Load Quick Samples
function loadSample(type) {
    const textarea = document.getElementById("input-content");
    if (type === 1) {
        textarea.value = `💡 Tên ý tưởng: Gia công nắp che tôn bảo vệ máng điện cẩu trục xoay
💡 Mã ý tưởng: KZ-TEST-001
⚠️ Hiện trạng và vấn đề: Khi cẩu trục xoay vận hành trong phân xưởng Đúc, máng điện thường xuyên bị va chạm dẫn đến rách hỏng máng điện, chập cháy điện gây mất an toàn và dừng máy sửa chữa.
🛠️ Giải pháp: Thiết kế và lắp đặt thanh chắn sắt bảo vệ cố định dọc hành trình cẩu trục xoay để ngăn va chạm trực tiếp với máng điện.
✨ Tính lợi ích: Triệt tiêu 100% rủi ro va chạm rách máng điện, tăng an toàn lao động và tiết kiệm chi phí sửa chữa.
💪 Nguồn lực: Tận dụng sắt phế liệu sẵn có trong phân xưởng + 2h công thợ.
HASHTAG: #AnToan #RuiRoAnToan #CauTruc #PXDuc1 #CheChanBaoVe #DeXuat`;
    } else if (type === 2) {
        textarea.value = `💡 Tên ý tưởng: Chế tạo máy mài tự động lưỡi cưa đĩa và lưỡi cưa vòng
⚠️ Hiện trạng và vấn đề: Việc mài răng cưa lưỡi cưa hiện nay công nhân thực hiện hoàn toàn bằng tay, thời gian mài lâu, rủi ro mất an toàn trượt tay đứt tay và các răng mài không đồng đều.
🛠️ Giải pháp: Thiết kế và chế tạo đồ gá kết hợp motor mài răng cưa tự động giúp mài chính xác và an toàn.
✨ Tính lợi ích: Tăng tuổi thọ lưỡi cưa lên 4-5 lần tái sử dụng, tiết kiệm chi phí mua lưỡi mới.
HASHTAG: #NangSuat #AnToan #MayMai #PXHoanThien #CheTaoDoGa #DeXuat`;
    } else if (type === 3) {
        textarea.value = `💡 Tên ý tưởng: Ứng dụng hệ thống thị giác máy tính AI tự động quét khuyết tật bề mặt sản phẩm đúc trên băng tải
⚠️ Hiện trạng và vấn đề: Công tác kiểm tra lỗi rỗ khí, nứt bề mặt sản phẩm đúc tại khu vực QC thực hiện bằng mắt thường dễ gây bỏ sót phế phẩm giao cho khách hàng.
🛠️ Giải pháp: Lắp đặt Camera IP độ phân giải cao kết hợp mô hình AI Deep Learning YOLO để phát hiện và cảnh báo tự động sản phẩm lỗi trên băng tải chuyền.
✨ Tính lợi ích: Nâng cao độ chính xác kiểm tra lên 99.8%, tự động hóa công đoạn kiểm tra QC.
HASHTAG: #ChatLuong #LoiChatLuong #BangTai #PhongKSCL #UngDungAI #DeXuat`;
    }
}

// Fetch Global Stats (Local Server)
async function fetchStats() {
    try {
        const res = await fetch("/api/stats");
        const data = await res.json();

        setElementText("stat-total", data.total_kaizens || 556);
        setElementText("stat-total-count", data.total_kaizens || 556);

        const statusSelect = document.getElementById("db-filter-status");
        if (statusSelect) {
            statusSelect.innerHTML = '<option value="">Tất cả Trạng thái</option>';
            for (const [stName, _] of Object.entries(data.status_counts || {})) {
                if (stName && stName !== "None") {
                    const opt = document.createElement("option");
                    opt.value = stName;
                    opt.textContent = stName;
                    statusSelect.appendChild(opt);
                }
            }
        }
    } catch (err) {}
}

function showLoading(title, desc) {
    const emptyElem = document.getElementById("empty-state");
    if (emptyElem) emptyElem.classList.add("hidden");
    const resElem = document.getElementById("eval-result");
    if (resElem) resElem.classList.add("hidden");
    
    const loadElem = document.getElementById("loading-state");
    if (loadElem) loadElem.classList.remove("hidden");

    setElementText("loading-title", title || "AI Đang Phân Tích & Đối Chiếu Toàn Bộ Hệ Thống...");
    setElementText("loading-desc", desc || "Đang so sánh ngữ nghĩa với các đề tài cải tiến trong CSDL VICO");
}

function hideLoading() {
    const loadElem = document.getElementById("loading-state");
    if (loadElem) loadElem.classList.add("hidden");
}

// Handle Fast Vector AI Evaluation Submit
async function handleEvaluate(e) {
    if (e) e.preventDefault();

    const contentText = document.getElementById("input-content").value.trim();
    const topK = parseInt(document.getElementById("input-topk").value);
    const scope = document.getElementById("input-scope")?.value || "eligible";

    if (!contentText) {
        alert("Vui lòng nhập nội dung ý tưởng cải tiến!");
        return;
    }

    showLoading(
        "⚡ Vector AI đang phân tích ma trận véc-tơ siêu tốc (0.01s)...",
        scope === "all"
            ? "Đang so sánh trọng số N-gram & Hashtag với toàn bộ ý tưởng trên hệ thống"
            : "Đang so sánh trọng số N-gram & Hashtag với nhóm đề tài chuẩn xét thưởng VICO"
    );

    try {
        if (isLocalServer) {
            const res = await fetch("/api/evaluate", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ content: contentText, top_k: topK, scope })
            });
            const data = await res.json();
            renderEvaluationResult(data, contentText);
        } else {
            const data = evaluateClientSide(contentText, topK, scope);
            renderEvaluationResult(data, contentText);
        }
    } catch (err) {
        console.error("Evaluation error:", err);
        const data = evaluateClientSide(contentText, topK, scope);
        renderEvaluationResult(data, contentText);
    } finally {
        hideLoading();
    }
}

// Handle Deep Gemini LLM Evaluation
async function handleGeminiEvaluate(e) {
    if (e) e.preventDefault();

    const textarea = document.getElementById("input-content");
    const contentText = textarea ? textarea.value.trim() : "";
    if (!contentText) {
        alert("Vui lòng nhập hoặc dán nội dung đề tài cải tiến cần đánh giá!");
        return;
    }

    const topKSelect = document.getElementById("input-topk");
    const topK = topKSelect ? parseInt(topKSelect.value) : 5;
    const scope = document.getElementById("input-scope")?.value || "eligible";

    showLoading(
        "🧠 Gemini AI đang phân tích ngữ nghĩa & suy luận chi tiết...",
        scope === "all"
            ? "Đang đối chiếu sâu với toàn bộ ý tưởng trên hệ thống (mọi trạng thái)"
            : "Đang đối chiếu sâu về bản chất kỹ thuật, thực trạng và giải pháp với kho Kaizen chuẩn xét thưởng"
    );

    // Prioritize Server-side endpoint reading from .env file
    if (isLocalServer) {
        try {
            const res = await fetch("/api/evaluate_gemini", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({ content: contentText, top_k: topK, scope })
            });
            if (res.ok) {
                const data = await res.json();
                hideLoading();
                renderEvaluationResult(data, contentText);
                return;
            } else {
                const errData = await res.json();
                throw new Error(errData.error || `Lỗi HTTP ${res.status}`);
            }
        } catch (sErr) {
            console.warn("Server-side Gemini evaluation error:", sErr.message);
        }
    }

    // Client-side fallback if client API key is provided
    const apiKey = getGeminiApiKey();
    if (!apiKey) {
        hideLoading();
        alert("Để đánh giá bằng Gemini LLM API, vui lòng chạy web server địa phương có file .env chứa GEMINI_API_KEY hoặc nhập API Key!");
        handleEvaluate(e);
        return;
    }

    try {
        // Step 1: Pre-filter candidate Kaizens using Vector engine
        const vectorResult = evaluateClientSide(contentText, topK, scope);
        const candidates = vectorResult.matched_kaizens || [];

        // Step 2: Format prompt for Gemini LLM (including hashtags for higher semantic precision)
        const inputTagsStr = (vectorResult.input_hashtags || []).join(' ') || 'Không có (văn bản thuần)';
        const scopeContext = vectorResult.scope === 'all'
            ? `Toàn bộ ${vectorResult.searched_count} ý tưởng trên hệ thống (bao gồm cả ý tưởng đang triển khai, xem xét, lưu ý tưởng, chưa khen thưởng — lưu ý nêu rõ trạng thái của đề tài trùng khi kết luận)`
            : `${vectorResult.searched_count} đề tài chuẩn xét thưởng (Hoàn thành / Tiền thưởng > 0)`;
        let candText = "";
        candidates.forEach((c, idx) => {
            const tagsStr = c.hashtags || 'Chưa gắn hashtag';
            const matchedTagsStr = (c.matched_hashtags || []).join(' ') || 'Không';
            candText += `\n${idx+1}. Mã Kaizen: [${c.ma_kaizen}] | Năm: ${c.nam} | Trạng thái: ${c.trang_thai || 'N/A'} | Tác giả: ${c.nguoi_de_xuat} (${c.don_vi || 'VICO'})\n   Hashtags: ${tagsStr} | Hashtag kỹ thuật khớp: ${matchedTagsStr}\n   Tên ý tưởng: ${c.ten_y_tuong}\n   Thực trạng: ${c.thuc_trang || 'N/A'}\n   Giải pháp: ${c.giai_phap || 'N/A'}\n   Thưởng gốc: ${c.tien_thuong_vnd ? formatVND(c.tien_thuong_vnd) : 'Theo quy chế VICO'}\n`;
        });

        const promptText = `Bạn là Chuyên gia Cao cấp Đánh giá Cải tiến (Senior Kaizen Specialist) của Công ty VICO.
Nhiệm vụ của bạn là đọc hiểu bản chất kỹ thuật, thực trạng, giải pháp và bộ Hashtag phân loại của đề tài mới, sau đó đối chiếu ngữ nghĩa sâu với danh sách các đề tài đã có trong CSDL VICO bên dưới.

PHẠM VI ĐỐI CHIẾU: ${scopeContext}

NỘI DUNG ĐỀ TÀI CẢI TIẾN MỚI CẦN ĐÁNH GIÁ:
"""
${contentText}
"""
HASHTAG NHẬN DIỆN TỪ BÀI MỚI: ${inputTagsStr}

DANH SÁCH ${candidates.length} ĐỀ TÀI LỊCH SỬ CÓ KHẢ NĂNG TƯƠNG ĐỒNG CAO NHẤT TRONG CSDL VICO:
${candText}

TIÊU CHÍ XÁC ĐỊNH TRÙNG LẮP (QUY ĐỊNH 8 TIÊU CHÍ [MỚI 2026] — 100 ĐIỂM, 1 ĐIỂM = 17.000 VNĐ):
- Một cải tiến CHỈ được coi là trùng lặp khi có **CÙNG mô tả giải pháp (cơ chế kỹ thuật)** VÀ **CÙNG đối tượng tác động (thiết bị, sản phẩm, công đoạn, vị trí)**.
- **KHÔNG** áp dụng quy chế thưởng mở rộng cũ hay bác bỏ thưởng máy móc. Thay vào đó, hãy đánh giá và gợi ý điều chỉnh **Tiêu chí 8 – Sáng tạo (0–15 điểm)** theo đúng thang điểm sau:
  • \`0–3 điểm\` — **Sáng tạo thấp**: Ý tưởng phổ biến, đã có cách làm tương tự; chủ yếu thực hiện hoặc thay đổi rất ít cách làm hiện tại. (Áp dụng khi trùng lặp cùng đối tượng tác động và cùng mô tả giải pháp)
  • \`4–6 điểm\` — **Có cải tiến**: Có điều chỉnh hoặc kết hợp cách làm hiện có để giải quyết vấn đề cụ thể. (Áp dụng khi giải pháp tương tự nhưng có điều chỉnh hoặc áp dụng sang đối tượng khác)
  • \`7–9 điểm\` — **Sáng tạo rõ rệt**: Có cách tiếp cận mới, khác đáng kể so với cách làm trước đây.
  • \`10–12 điểm\` — **Sáng tạo cao**: Giải pháp mới đối với đơn vị, giải quyết hiệu quả vấn đề mà cách làm cũ chưa giải quyết tốt.
  • \`13–15 điểm\` — **Sáng tạo nổi bật**: Giải pháp rất khác biệt hoặc có tính đột phá, có khả năng trở thành phương pháp chuẩn và nhân rộng.
- Lưu ý: Các hashtag chung (#NangSuat, #Muda, #DaApDung, #PXHoanThien...) KHÔNG phải bằng chứng trùng lặp.

PHÂN LOẠI KẾT QUẢ:
1. Trùng lặp (>= 70%): Cùng đối tượng tác động & cùng mô tả giải pháp → risk_code: "HIGH_DUPLICATE", risk_level: "🔴 TRÙNG LẮP (CÙNG GIẢI PHÁP & ĐỐI TƯỢNG) — Sáng tạo: 0–3 điểm", creativity_score_range: "0–3 điểm", creativity_level: "Sáng tạo thấp".
2. Tương tự / Có điều chỉnh (35%–69%): Tương tự giải pháp nhưng có điều chỉnh hoặc khác đối tượng → risk_code: "SIMILAR_SOLUTION", risk_level: "🟡 TƯƠNG TỰ / CÓ ĐIỀU CHỈNH — Sáng tạo: 4–6 điểm", creativity_score_range: "4–6 điểm", creativity_level: "Có cải tiến".
3. Ý tưởng mới (< 35%): Không trùng lặp cả đối tượng lẫn giải pháp → risk_code: "NEW_IDEA", risk_level: "🟢 Ý TƯỞNG MỚI / CHƯA PHÁT HIỆN TRÙNG — Sáng tạo: 7–15 điểm", chọn creativity_score_range phù hợp ("7–9 điểm", "10–12 điểm" hoặc "13–15 điểm").

YÊU CẦU TRẢ VỀ:
Hãy trả về DUY NHẤT một chuỗi JSON hợp lệ (không kèm Markdown code block hay text thừa) theo đúng cấu trúc:
{
  "max_similarity_pct": 45.0,
  "risk_level": "🟡 TƯƠNG TỰ / CÓ ĐIỀU CHỈNH — Sáng tạo: 4–6 điểm",
  "risk_code": "SIMILAR_SOLUTION",
  "creativity_score_range": "4–6 điểm",
  "creativity_level": "Có cải tiến",
  "reward_policy": "Viết kết luận ngắn gọn so sánh đối tượng tác động & mô tả giải pháp, và hướng dẫn điều chỉnh điểm Tiêu chí 8 (Sáng tạo) theo thang 0–15 điểm (không nhắc tới quy chế thưởng cũ).",
  "matched_analysis": [
     {
        "ma_kaizen": "Mã Kaizen",
        "similarity_pct": 45.0,
        "reasoning": "So sánh rõ (a) Đối tượng tác động và (b) Mô tả giải pháp giống/khác nhau thế nào trong 1-2 câu."
     }
  ]
}`;

        // Step 3: Call Gemini REST API with automatic model fallback & 600ms retry array
        const { geminiJson, usedModel } = await callGeminiApiWithFallback({
            contents: [{ parts: [{ text: promptText }] }]
        }, apiKey);

        const rawText = geminiJson.candidates?.[0]?.content?.parts?.[0]?.text || "";

        // Step 4: Parse LLM JSON
        let cleanedJson = rawText.replace(/```json/gi, "").replace(/```/g, "").trim();
        let parsedResult = null;
        try {
            parsedResult = JSON.parse(cleanedJson);
        } catch (pErr) {
            const jsonMatch = rawText.match(/\{[\s\S]*\}/);
            if (jsonMatch) {
                parsedResult = JSON.parse(jsonMatch[0]);
            }
        }

        if (!parsedResult) {
            throw new Error("Không thể parse phản hồi từ Gemini API.");
        }

        // Merge matched reasoning with candidates
        const mergedMatches = candidates.map(c => {
            const llmItem = (parsedResult.matched_analysis || []).find(m => m.ma_kaizen === c.ma_kaizen);
            return {
                ...c,
                overall_similarity_pct: llmItem && llmItem.similarity_pct ? llmItem.similarity_pct : c.overall_similarity_pct,
                llm_reasoning: llmItem ? llmItem.reasoning : null
            };
        });

        const finalData = {
            max_similarity_pct: parsedResult.max_similarity_pct || vectorResult.max_similarity_pct,
            risk_level: parsedResult.risk_level || vectorResult.risk_level,
            risk_code: parsedResult.risk_code || vectorResult.risk_code,
            creativity_score_range: parsedResult.creativity_score_range || vectorResult.creativity_score_range,
            creativity_level: parsedResult.creativity_level || vectorResult.creativity_level,
            scope: vectorResult.scope,
            searched_count: vectorResult.searched_count,
            input_hashtags: vectorResult.input_hashtags || [],
            input_tech_hashtags: vectorResult.input_tech_hashtags || [],
            reward_policy: `🧠 [KẾT QUẢ ĐÁNH GIÁ CHUYÊN SÂU BỞI GEMINI AI (${usedModel || 'LLM'})]\n\n` + parsedResult.reward_policy,
            matched_kaizens: mergedMatches
        };

        hideLoading();
        renderEvaluationResult(finalData, contentText);

    } catch (err) {
        hideLoading();
        console.warn("Gemini LLM high demand / fallback:", err.message);
        // Seamless fallback to Vector AI without intrusive alert modal
        const vectorResult = evaluateClientSide(contentText, topK, scope);
        vectorResult.reward_policy = `⚡ [KẾT QUẢ ĐÁNH GIÁ NHANH BẰNG VECTOR AI - CHUYỂN ĐỔI TỰ ĐỘNG KHÔNG GIÁN ĐOẠN]\n(Do hệ thống máy chủ Gemini LLM đang quá tải tạm thời)\n\n` + vectorResult.reward_policy;
        renderEvaluationResult(vectorResult, contentText);
    }
}

function isEligibleForEvaluation(rec) {
    const source = rec.phan_loai || '';
    const isOld = !source.includes('Google Sheet');
    const isGS = source.includes('Google Sheet');

    if (isOld) {
        // CSDL cũ: chỉ xem xét những ý tưởng có ghi nhận giá trị tiền thưởng
        const rw = rec.tien_thuong_vnd;
        return rw !== null && rw !== undefined && String(rw).trim() !== '' && String(rw).trim() !== 'None' && parseFloat(rw) > 0;
    }

    if (isGS) {
        // Dữ liệu Google Sheet: chỉ xem xét những ý tưởng có Trạng thái (hệ thống) là "Hoàn thành"
        const stSys = (rec.trang_thai || '').trim().toLowerCase();
        return stSys.includes('hoàn thành');
    }

    return true;
}

// Client-side Hybrid Text N-gram + Technical Hashtag Similarity Engine (Static GitHub Pages)
function evaluateClientSide(inputStr, topK = 5, scope = "eligible") {
    const t0 = performance.now();
    const scopeKey = scope === "all" ? "all" : "eligible";

    function cleanText(txt) {
        if (!txt) return "";
        return txt.replace(/#[A-Za-z0-9_]+/g, ' ').toLowerCase()
            .replace(/[^\w\sàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]/g, ' ')
            .replace(/\s+/g, ' ').trim();
    }

    function getNGrams(txt) {
        const words = cleanText(txt).split(' ').filter(w => w.length > 1);
        const ngrams = new Set();
        for (let i = 0; i < words.length; i++) {
            ngrams.add(words[i]);
            if (i < words.length - 1) ngrams.add(words[i] + ' ' + words[i+1]);
            if (i < words.length - 2) ngrams.add(words[i] + ' ' + words[i+1] + ' ' + words[i+2]);
        }
        return ngrams;
    }

    function getAsciiNGrams(txt) {
        const words = stripAccentsJS(txt).split(' ').filter(w => w.length > 1);
        const ngrams = new Set();
        for (let i = 0; i < words.length; i++) {
            ngrams.add(words[i]);
            if (i < words.length - 1) ngrams.add(words[i] + ' ' + words[i+1]);
        }
        return ngrams;
    }

    function jaccardSimilarity(setA, setB) {
        if (setA.size === 0 || setB.size === 0) return 0;
        let intersection = 0;
        setA.forEach(val => { if (setB.has(val)) intersection++; });
        const union = setA.size + setB.size - intersection;
        return intersection / union;
    }

    const pool = scopeKey === "all" ? allKaizensCache : allKaizensCache.filter(isEligibleForEvaluation);
    const inputNGrams = getNGrams(inputStr);
    const inputParsedTags = parseHashtagsJS(inputStr);
    const inputTechLower = new Set(inputParsedTags.tech.map(t => t.toLowerCase()));
    const inputUnitLower = new Set(inputParsedTags.unit.map(t => t.toLowerCase()));
    const inputAsciiBody = stripAccentsJS(inputStr.replace(/#[A-Za-z0-9_]+/g, ' '));
    const inputTagConceptText = [
        inputAsciiBody,
        ...inputParsedTags.tech.map(t => splitCamelCaseTagJS(t))
    ].join(' ');
    const inputAsciiNGrams = getAsciiNGrams(inputTagConceptText);

    // Exclude self-match if an existing code is pasted inside the input
    const inputLower = inputStr.toLowerCase();

    const scored = [];
    pool.forEach(rec => {
        const recCodeLower = String(rec.ma_kaizen || '').trim().toLowerCase();
        if (recCodeLower && recCodeLower.length > 3 && inputLower.includes(recCodeLower)) {
            return;
        }

        const recText = `${rec.ten_y_tuong || ''} ${rec.ten_y_tuong || ''} ${rec.giai_phap || ''} ${rec.giai_phap || ''} ${rec.thuc_trang || ''}`;
        const recNGrams = getNGrams(recText);
        const textSim = Math.min(0.999, jaccardSimilarity(inputNGrams, recNGrams) * 2.2);

        const solNGrams = getNGrams(rec.giai_phap || '');
        const solSim = Math.min(0.999, jaccardSimilarity(inputNGrams, solNGrams) * 2.0);

        const recParsedTags = parseHashtagsJS(rec.hashtags || '');
        const recTechMap = new Map(recParsedTags.tech.map(t => [t.toLowerCase(), t]));
        const recUnitSet = new Set(recParsedTags.unit.map(t => t.toLowerCase()));

        // Technical hashtag exact + CamelCase concept matching
        const matchedTechTags = [];
        let exactTagSim = 0;
        if (inputTechLower.size > 0 && recTechMap.size > 0) {
            let commonCount = 0;
            inputTechLower.forEach(k => {
                if (recTechMap.has(k)) {
                    matchedTechTags.push(recTechMap.get(k));
                    commonCount++;
                }
            });
            const unionCount = new Set([...inputTechLower, ...recTechMap.keys()]).size;
            exactTagSim = unionCount > 0 ? (commonCount / unionCount) : 0;
        }

        if (matchedTechTags.length === 0 && recTechMap.size > 0) {
            recTechMap.forEach((origTag) => {
                const phrase = splitCamelCaseTagJS(origTag);
                if (phrase.length >= 5 && inputAsciiBody.includes(phrase)) {
                    matchedTechTags.push(origTag);
                }
            });
        }

        let tagConceptSim = 0;
        if (recParsedTags.tech.length > 0) {
            const recTagPhraseText = recParsedTags.tech.map(t => splitCamelCaseTagJS(t)).join(' ');
            const recTagNGrams = getAsciiNGrams(recTagPhraseText);
            if (recTagNGrams.size > 0) {
                let hits = 0;
                recTagNGrams.forEach(ng => { if (inputAsciiNGrams.has(ng)) hits++; });
                tagConceptSim = Math.min(0.95, hits / Math.max(recTagNGrams.size, 2));
            }
        }

        const tagSim = Math.max(exactTagSim, tagConceptSim);
        let finalSim = textSim;
        if (recTechMap.size > 0) {
            if (inputTechLower.size > 0) {
                let blended = 0.60 * textSim + 0.40 * tagSim;
                if (matchedTechTags.length >= 2) blended = Math.min(0.99, blended + 0.08);
                finalSim = Math.max(blended, textSim * 0.92);
            } else {
                let blended = 0.78 * textSim + 0.22 * tagSim;
                if (matchedTechTags.length > 0) blended = Math.min(0.99, blended + 0.05 * Math.min(matchedTechTags.length, 2));
                finalSim = Math.max(blended, textSim);
            }
        }

        let sameUnit = null;
        if (inputUnitLower.size > 0 && recUnitSet.size > 0) {
            sameUnit = [...inputUnitLower].some(u => recUnitSet.has(u));
        }

        scored.push({
            ma_kaizen: rec.ma_kaizen,
            nam: rec.nam || 2026,
            ten_y_tuong: rec.ten_y_tuong,
            don_vi: rec.don_vi,
            nguoi_de_xuat: rec.nguoi_de_xuat,
            thuc_trang: rec.thuc_trang,
            giai_phap: rec.giai_phap,
            danh_gia_hieu_qua: rec.danh_gia_hieu_qua,
            nguon_luc: rec.nguon_luc,
            tien_thuong_vnd: rec.tien_thuong_vnd,
            gia_tri_lam_loi_vnd: rec.gia_tri_lam_loi_vnd,
            tinh_trang_khen_thuong: rec.tinh_trang_khen_thuong,
            trang_thai: rec.trang_thai,
            trang_thai_trien_khai: rec.trang_thai_trien_khai,
            trang_thai_duy_tri: rec.trang_thai_duy_tri,
            ngay_gui: rec.ngay_gui,
            hashtags: rec.hashtags || '',
            hashtags_list: recParsedTags.all,
            matched_hashtags: matchedTechTags,
            same_unit: sameUnit,
            overall_similarity_pct: Math.min(99.9, Math.round(finalSim * 1000) / 10),
            text_similarity_pct: Math.min(99.9, Math.round(textSim * 1000) / 10),
            tag_similarity_pct: Math.min(99.9, Math.round(tagSim * 1000) / 10),
            solution_similarity_pct: Math.min(99.9, Math.round(solSim * 1000) / 10)
        });
    });

    scored.sort((a, b) => b.overall_similarity_pct - a.overall_similarity_pct);
    const matches = scored.slice(0, topK);
    const maxScore = matches[0] ? matches[0].overall_similarity_pct : 0;
    const topMatch = matches[0];

    let risk_level, risk_code, reward_policy, recommendation;
    let creativity_score_range, creativity_level, creativity_desc;

    const relatedCount = matches.filter(m => m.overall_similarity_pct > 3.0).length;
    const scopeLabel = scopeKey === "all"
        ? `Phạm vi: Toàn bộ ${pool.length} ý tưởng trên hệ thống`
        : `Phạm vi: ${pool.length} đề tài chuẩn xét thưởng (Hoàn thành / Thưởng > 0)`;
    const tagNotice = (topMatch && topMatch.matched_hashtags && topMatch.matched_hashtags.length > 0)
        ? ` | Khớp hashtag kỹ thuật: ${topMatch.matched_hashtags.join(' ')}`
        : '';
    const countNotice = `🔍 Tìm thấy ${relatedCount} đề tài cải tiến có nội dung/hashtag liên quan (${scopeLabel})${tagNotice}.`;

    if (maxScore >= 70) {
        risk_level = "🔴 TRÙNG LẮP (CÙNG GIẢI PHÁP & ĐỐI TƯỢNG) — Sáng tạo: 0–3 điểm";
        risk_code = "HIGH_DUPLICATE";
        creativity_score_range = "0–3 điểm";
        creativity_level = "Sáng tạo thấp";
        creativity_desc = "Ý tưởng phổ biến, đã có cách làm tương tự; chủ yếu thực hiện hoặc thay đổi rất ít cách làm hiện tại.";
        reward_policy = `${countNotice}\n\n⚠️ PHÁT HIỆN TRÙNG LẮP CAO (${maxScore}%) VỚI [${topMatch.ma_kaizen}] (${topMatch.ten_y_tuong}).\n• Quy định đánh giá 8 tiêu chí [Mới 2026] (17.000 VNĐ/điểm): Không bác bỏ máy móc — hãy đối chiếu xem có CÙNG mô tả giải pháp VÀ CÙNG đối tượng tác động hay không.\n• Nếu trùng lặp: Chấm 7 tiêu chí còn lại theo hiệu quả thực tế và điều chỉnh Tiêu chí 8 (Sáng tạo) về mức ${creativity_score_range} – ${creativity_level}: ${creativity_desc}`;
        recommendation = `Đối chiếu cả đối tượng tác động và mô tả giải pháp với [${topMatch.ma_kaizen}] (${topMatch.ten_y_tuong}). Nếu trùng lặp, điều chỉnh Tiêu chí 8 (Sáng tạo) xuống mức ${creativity_score_range} (${creativity_level}).`;
    } else if (maxScore >= 35) {
        risk_level = "🟡 TƯƠNG TỰ / CÓ ĐIỀU CHỈNH — Sáng tạo: 4–6 điểm";
        risk_code = "SIMILAR_SOLUTION";
        creativity_score_range = "4–6 điểm";
        creativity_level = "Có cải tiến";
        creativity_desc = "Có điều chỉnh hoặc kết hợp cách làm hiện có để giải quyết vấn đề cụ thể.";
        reward_policy = `${countNotice}\n\nℹ️ PHÁT HIỆN ĐỀ TÀI TƯƠNG TỰ (${maxScore}%) VỚI [${topMatch.ma_kaizen}] (${topMatch.ten_y_tuong}).\n• Quy định đánh giá 8 tiêu chí [Mới 2026] (17.000 VNĐ/điểm): Một cải tiến chỉ coi là trùng lặp khi CÙNG mô tả giải pháp và CÙNG đối tượng tác động.\n• Gợi ý Tiêu chí 8 (Sáng tạo): ${creativity_score_range} – ${creativity_level} (${creativity_desc}) nếu có điều chỉnh/áp dụng cho đối tượng khác; hoặc hạ về 0–3 điểm (Sáng tạo thấp) nếu gần như không thay đổi.`;
        recommendation = `So sánh đối tượng tác động và mô tả giải pháp với [${topMatch.ma_kaizen}] (${topMatch.ten_y_tuong}). Gợi ý chấm Tiêu chí 8 (Sáng tạo) ở mức ${creativity_score_range} (${creativity_level}); các tiêu chí khác chấm theo thực tế.`;
    } else {
        risk_level = "🟢 Ý TƯỞNG MỚI / CHƯA PHÁT HIỆN TRÙNG — Sáng tạo: 7–15 điểm";
        risk_code = "NEW_IDEA";
        creativity_score_range = "7–15 điểm";
        creativity_level = "Sáng tạo rõ rệt / Cao / Nổi bật";
        creativity_desc = "7–9: Sáng tạo rõ rệt (cách tiếp cận mới, khác đáng kể) | 10–12: Sáng tạo cao (giải pháp mới với đơn vị) | 13–15: Sáng tạo nổi bật (đột phá, chuẩn hóa & nhân rộng).";
        reward_policy = `${countNotice}\n\n✅ CHƯA PHÁT HIỆN TRÙNG LẮP (cùng giải pháp & cùng đối tượng tác động) trong CSDL.\n• Gợi ý Tiêu chí 8 (Sáng tạo) theo bảng 8 tiêu chí [Mới 2026]: ${creativity_score_range} tùy mức độ đổi mới:\n  - 7–9 điểm (Sáng tạo rõ rệt): Có cách tiếp cận mới, khác đáng kể so với cách làm trước đây.\n  - 10–12 điểm (Sáng tạo cao): Giải pháp mới đối với đơn vị, giải quyết hiệu quả vấn đề mà cách làm cũ chưa giải quyết tốt.\n  - 13–15 điểm (Sáng tạo nổi bật): Giải pháp rất khác biệt hoặc có tính đột phá, có khả năng trở thành phương pháp chuẩn và nhân rộng.`;
        recommendation = "Chưa ghi nhận cải tiến trùng lặp cả đối tượng lẫn giải pháp trong CSDL. Đủ cơ sở chấm Tiêu chí 8 (Sáng tạo) trong khung 7–15 điểm tùy tính mới và khả năng nhân rộng.";
    }

    return {
        risk_level,
        risk_code,
        creativity_score_range,
        creativity_level,
        creativity_desc,
        max_similarity_pct: maxScore,
        related_count: relatedCount,
        scope: scopeKey,
        searched_count: pool.length,
        input_hashtags: inputParsedTags.all,
        input_tech_hashtags: inputParsedTags.tech,
        elapsed_ms: Math.round((performance.now() - t0) * 10) / 10,
        reward_policy,
        recommendation,
        matched_kaizens: matches
    };
}

// Render Results
function renderEvaluationResult(data, contentText) {
    const resElem = document.getElementById("eval-result");
    if (resElem) resElem.classList.remove("hidden");

    const score = data.max_similarity_pct || 0;
    setElementText("res-score", `${score}%`);

    const gauge = document.querySelector(".score-gauge");
    if (gauge) {
        let color = "#10b981";
        if (score >= 70) color = "#ef4444";
        else if (score >= 35) color = "#f59e0b";
        gauge.style.background = `radial-gradient(circle at center, #0f172a 60%, transparent 61%), conic-gradient(${color} ${score}%, rgba(255, 255, 255, 0.1) ${score}%)`;
    }

    const badgeElem = document.getElementById("res-risk-badge");
    if (badgeElem) {
        badgeElem.innerText = data.risk_level;
        let badgeClass = "badge-new";
        if (score >= 70) badgeClass = "badge-high";
        else if (score >= 35) badgeClass = "badge-medium";
        badgeElem.className = `risk-badge ${badgeClass}`;
    }

    const snippet = contentText.length > 100 ? contentText.substring(0, 100) + "..." : contentText;
    setElementText("res-idea-title", `Nội dung: "${snippet}"`);

    // Show detected hashtags, active scope & speed badge in summary card
    const inputTagsBar = document.getElementById("res-input-tags");
    if (inputTagsBar) {
        const inputTags = data.input_hashtags || parseHashtagsJS(contentText).all;
        const speedHtml = data.elapsed_ms !== undefined
            ? `<span class="speed-chip"><i class="fa-solid fa-gauge-high"></i> ${data.elapsed_ms} ms</span>`
            : '';
        const scopeHtml = data.searched_count !== undefined
            ? (data.scope === 'all'
                ? `<span class="scope-chip scope-all"><i class="fa-solid fa-globe"></i> Toàn bộ ${data.searched_count} ý tưởng</span>`
                : `<span class="scope-chip"><i class="fa-solid fa-award"></i> ${data.searched_count} đề tài xét thưởng</span>`)
            : '';
        const creativityHtml = data.creativity_score_range
            ? `<span class="creativity-chip"><i class="fa-solid fa-wand-magic-sparkles"></i> Tiêu chí 8 – Sáng tạo: ${escapeHtml(data.creativity_score_range)}${data.creativity_level ? ` (${escapeHtml(data.creativity_level)})` : ''}</span>`
            : '';
        if (inputTags.length > 0 || speedHtml || scopeHtml || creativityHtml) {
            const tagsHtml = inputTags.length > 0
                ? `<span class="input-tags-label"><i class="fa-solid fa-hashtag"></i> Tag nhận diện:</span> ${renderHashtagPillsHTML(inputTags, [], false, 8)}`
                : '';
            inputTagsBar.innerHTML = `${speedHtml} ${scopeHtml} ${creativityHtml} ${tagsHtml}`;
            inputTagsBar.classList.remove("hidden");
        } else {
            inputTagsBar.classList.add("hidden");
        }
    }

    // Parse policy text to preserve line breaks
    const policyElem = document.getElementById("res-policy-text");
    if (policyElem) {
        policyElem.innerText = data.reward_policy;
    }

    const listElem = document.getElementById("res-matched-list");
    if (listElem) {
        listElem.innerHTML = "";
        lastMatchedKaizensMap = {};

        if (!data.matched_kaizens || data.matched_kaizens.length === 0) {
            listElem.innerHTML = "<p>Không tìm thấy giải pháp tương tự nào trong CSDL.</p>";
            return;
        }

        data.matched_kaizens.forEach((m, idx) => {
            lastMatchedKaizensMap[m.ma_kaizen] = m;

            const origRewardFmt = formatVND(m.tien_thuong_vnd);
            const isCompleted = (m.trang_thai || '').includes('Hoàn thành') || (m.trang_thai || '').includes('A3') || (m.trang_thai || '').includes('triển khai') || (m.trang_thai || '').includes('Duy trì');

            let rewardTag = "";
            if (origRewardFmt) {
                rewardTag = `💰 Thưởng thực tế: ${origRewardFmt}`;
            } else if (isCompleted) {
                rewardTag = `💰 Thưởng thực tế: Đã hoàn thành (Theo quy chế VICO)`;
            } else {
                rewardTag = `💰 Thưởng: Theo quy chế VICO`;
            }

            const dateStr = m.ngay_gui ? `Ngày ${m.ngay_gui}` : `Năm ${m.nam || '2026'}`;
            const authorUnitStr = m.don_vi ? `${m.nguoi_de_xuat || 'Hệ thống'} (${m.don_vi})` : `${m.nguoi_de_xuat || 'Hệ thống'}`;

            const llmReasoningHtml = m.llm_reasoning ? `
                <div class="llm-reasoning-box">
                    <i class="fa-solid fa-brain"></i> <strong>Phân tích chuyên sâu từ Gemini AI:</strong> ${m.llm_reasoning}
                </div>
            ` : '';

            const tagPillsHtml = renderHashtagPillsHTML(m.hashtags_list || m.hashtags || '', m.matched_hashtags || [], false, 8);
            const hashtagsRowHtml = tagPillsHtml ? `<div class="hashtag-list">${tagPillsHtml}</div>` : '';
            const scoreBreakdown = [
                m.solution_similarity_pct !== undefined ? `Giải pháp: ${m.solution_similarity_pct}%` : '',
                m.tag_similarity_pct > 0 ? `Hashtag: ${m.tag_similarity_pct}%` : ''
            ].filter(Boolean).join(' · ');

            const statusBadgeHtml = m.trang_thai
                ? ` | <span class="status-inline-badge">📌 ${escapeHtml(m.trang_thai)}</span>`
                : '';

            const card = document.createElement("div");
            card.className = "match-item match-item-clickable";
            card.onclick = () => openDetailModal(m.ma_kaizen);
            card.title = "Nhấn để xem toàn bộ nội dung chi tiết ý tưởng này";
            card.innerHTML = `
                <div class="match-item-header">
                    <span class="match-code">${m.ma_kaizen}</span>
                    <span class="match-scores">Tương đồng: ${m.overall_similarity_pct}% ${scoreBreakdown ? `(${scoreBreakdown})` : ''}</span>
                </div>
                <div class="match-title">${idx + 1}. ${m.ten_y_tuong}</div>
                <div class="match-meta">
                    <i class="fa-solid fa-user"></i> ${authorUnitStr} | 
                    <i class="fa-solid fa-calendar"></i> ${dateStr}${statusBadgeHtml} | 
                    <span class="reward-badge">${rewardTag}</span>
                </div>
                ${hashtagsRowHtml}
                <div class="match-details">
                    <strong>Giải pháp gốc trong CSDL:</strong> ${m.giai_phap || 'N/A'}<br>
                    <strong>Thực trạng gốc:</strong> ${m.thuc_trang || 'N/A'}
                    ${llmReasoningHtml}
                </div>
                <div class="match-click-hint">
                    <i class="fa-solid fa-circle-arrow-right"></i> Nhấn vào đây để xem toàn bộ nội dung chi tiết đề tài
                </div>
            `;
            listElem.appendChild(card);
        });
    }
}

function resetForm() {
    const formElem = document.getElementById("eval-form");
    if (formElem) formElem.reset();
    const emptyElem = document.getElementById("empty-state");
    if (emptyElem) emptyElem.classList.remove("hidden");
    const resElem = document.getElementById("eval-result");
    if (resElem) resElem.classList.add("hidden");
}

// Top Technical Hashtags Bar (Tab 2)
async function fetchTopHashtags() {
    try {
        const res = await fetch("/api/hashtags?limit=16");
        if (!res.ok) return;
        const data = await res.json();
        renderTopHashtagsBar(data.hashtags || []);
    } catch (e) {}
}

function renderTopHashtagsFromCache() {
    const counts = new Map();
    const displayMap = new Map();
    allKaizensCache.forEach(k => {
        const parsed = parseHashtagsJS(k.hashtags || '');
        parsed.tech.forEach(t => {
            const low = t.toLowerCase();
            counts.set(low, (counts.get(low) || 0) + 1);
            if (!displayMap.has(low)) displayMap.set(low, t);
        });
    });
    const topTags = [...counts.entries()]
        .sort((a, b) => b[1] - a[1])
        .slice(0, 16)
        .map(([low, count]) => ({ tag: displayMap.get(low), count }));
    renderTopHashtagsBar(topTags);
}

function renderTopHashtagsBar(tags) {
    const bar = document.getElementById("db-hashtag-bar");
    if (!bar) return;
    if (!tags || tags.length === 0) {
        bar.innerHTML = "";
        return;
    }

    const activeLow = (activeHashtagFilter || "").toLowerCase();
    let html = `<span class="db-hashtag-bar-label"><i class="fa-solid fa-hashtag"></i> Lọc nhanh nhóm kỹ thuật:</span>`;
    if (activeHashtagFilter) {
        html += `<button type="button" class="db-tag-chip active" onclick="filterByHashtag('')">✕ Bỏ lọc ${escapeHtml(activeHashtagFilter)}</button>`;
    }
    tags.forEach(item => {
        const isActive = activeLow && item.tag.toLowerCase() === activeLow;
        html += `<button type="button" class="db-tag-chip ${isActive ? 'active' : ''}" onclick="filterByHashtag('${escapeHtml(item.tag)}')">${escapeHtml(item.tag)} <span class="tag-cnt">${item.count}</span></button>`;
    });
    bar.innerHTML = html;
}

function filterByHashtag(tag) {
    if (!tag || activeHashtagFilter.toLowerCase() === tag.toLowerCase()) {
        activeHashtagFilter = "";
    } else {
        activeHashtagFilter = tag;
    }
    if (isLocalServer) {
        fetchTopHashtags();
    } else {
        renderTopHashtagsFromCache();
    }
    fetchDatabase(1);
}

// Fetch / Filter Database (Tab 2)
async function fetchDatabase(page = 1) {
    if (!isLocalServer) {
        renderStaticTable(page);
        return;
    }

    currentPage = page;
    const qInput = document.getElementById("db-search-input");
    const q = qInput ? qInput.value.trim() : "";
    const statusSelect = document.getElementById("db-filter-status");
    const status = statusSelect ? statusSelect.value : "";

    try {
        const url = `/api/kaizens?q=${encodeURIComponent(q)}&status=${encodeURIComponent(status)}&tag=${encodeURIComponent(activeHashtagFilter)}&page=${page}&limit=15`;
        const res = await fetch(url);
        const data = await res.json();

        allKaizensCache = data.kaizens || [];
        renderTable(data.kaizens);

        setElementText("db-page-info", `Hiển thị ${data.kaizens.length} / Tổng ${data.total} Kaizens (Trang ${data.page}/${data.total_pages})`);
        renderPagination(data.page, data.total_pages);

    } catch (err) {
        renderStaticTable(page);
    }
}

function renderStaticTable(page = 1) {
    currentPage = page;
    const qInput = document.getElementById("db-search-input");
    const q = qInput ? qInput.value.trim().toLowerCase() : "";
    const statusSelect = document.getElementById("db-filter-status");
    const status = statusSelect ? statusSelect.value : "";
    const tagLow = (activeHashtagFilter || "").toLowerCase();

    let filtered = allKaizensCache.filter(k => {
        if (status && k.trang_thai !== status) return false;
        if (tagLow && !(k.hashtags || '').toLowerCase().includes(tagLow)) return false;
        if (q) {
            const combined = `${k.ma_kaizen} ${k.ten_y_tuong} ${k.thuc_trang} ${k.giai_phap} ${k.nguoi_de_xuat} ${k.don_vi} ${k.hashtags || ''}`.toLowerCase();
            return combined.includes(q);
        }
        return true;
    });

    const limit = 15;
    const totalPages = Math.ceil(filtered.length / limit) || 1;
    const start = (page - 1) * limit;
    const paged = filtered.slice(start, start + limit);

    renderTable(paged);

    setElementText("db-page-info", `Hiển thị ${paged.length} / Tổng ${filtered.length} Kaizens (Trang ${page}/${totalPages})`);
    renderPagination(page, totalPages);
}

function renderTable(kaizens) {
    const tbody = document.getElementById("db-table-body");
    if (!tbody) return;
    tbody.innerHTML = "";

    if (!kaizens || kaizens.length === 0) {
        tbody.innerHTML = `<tr><td colspan="6" style="text-align: center; padding: 30px;">Không tìm thấy đề tài Kaizen nào.</td></tr>`;
        return;
    }

    kaizens.forEach(k => {
        const rwFmt = formatVND(k.tien_thuong_vnd);
        const rwDisplay = rwFmt ? `<span class="reward-pill">${rwFmt}</span>` : `<span class="reward-pill-none">Theo quy chế</span>`;
        const tagPills = renderHashtagPillsHTML(k.hashtags_list || k.hashtags || '', activeHashtagFilter ? [activeHashtagFilter] : [], true, 6);
        const tagsBlock = tagPills ? `<div class="table-hashtags">${tagPills}</div>` : '';

        const tr = document.createElement("tr");
        tr.innerHTML = `
            <td><strong style="color: #60a5fa;">${k.ma_kaizen}</strong></td>
            <td>${k.nam || ''}</td>
            <td><strong>${k.ten_y_tuong}</strong>${tagsBlock}</td>
            <td>${k.nguoi_de_xuat || '-'}</td>
            <td>${rwDisplay}</td>
            <td>
                <button class="btn-view" onclick="openDetailModal('${k.ma_kaizen}')">
                    <i class="fa-solid fa-eye"></i> Xem Chi Tiết
                </button>
            </td>
        `;
        tbody.appendChild(tr);
    });
}

function renderPagination(current, totalPages) {
    const container = document.getElementById("db-page-btns");
    if (!container) return;
    container.innerHTML = "";

    if (totalPages <= 1) return;

    if (current > 1) {
        const prevBtn = document.createElement("button");
        prevBtn.className = "page-btn";
        prevBtn.innerText = "« Trước";
        prevBtn.onclick = () => fetchDatabase(current - 1);
        container.appendChild(prevBtn);
    }

    const startP = Math.max(1, current - 2);
    const endP = Math.min(totalPages, current + 2);

    for (let p = startP; p <= endP; p++) {
        const btn = document.createElement("button");
        btn.className = `page-btn ${p === current ? 'active' : ''}`;
        btn.innerText = p;
        btn.onclick = () => fetchDatabase(p);
        container.appendChild(btn);
    }

    if (current < totalPages) {
        const nextBtn = document.createElement("button");
        nextBtn.className = "page-btn";
        nextBtn.innerText = "Sau »";
        nextBtn.onclick = () => fetchDatabase(current + 1);
        container.appendChild(nextBtn);
    }
}

function debounceSearch() {
    clearTimeout(searchDebounceTimer);
    searchDebounceTimer = setTimeout(() => {
        fetchDatabase(1);
    }, 300);
}

function openDetailModal(maKaizen) {
    const k = allKaizensCache.find(item => item.ma_kaizen === maKaizen) || lastMatchedKaizensMap[maKaizen];
    if (!k) return;

    setElementText("modal-code", `MÃ KAIZEN: ${k.ma_kaizen} - ${k.ten_y_tuong}`);
    const body = document.getElementById("modal-body");
    if (!body) return;

    const rwFmt = formatVND(k.tien_thuong_vnd) || 'Theo quy định VICO';
    const profitFmt = formatVND(k.gia_tri_lam_loi_vnd) || 'Chưa định lượng';
    const modalTagsHtml = renderHashtagPillsHTML(k.hashtags_list || k.hashtags || '', k.matched_hashtags || [], false, 15);

    body.innerHTML = `
        <div style="display: flex; gap: 16px; flex-wrap: wrap; margin-bottom: 12px; color: #94a3b8; font-size: 13px;">
            <span><i class="fa-solid fa-user" style="color: #60a5fa;"></i> <strong>Tác giả / Người đề xuất:</strong> ${k.nguoi_de_xuat || 'Hệ thống'}</span>
            ${k.don_vi ? `<span><i class="fa-solid fa-building" style="color: #60a5fa;"></i> <strong>Đơn vị:</strong> ${k.don_vi}</span>` : ''}
            <span><i class="fa-solid fa-calendar" style="color: #60a5fa;"></i> <strong>Năm:</strong> ${k.nam || '2026'}${k.ngay_gui ? ` (${k.ngay_gui})` : ''}</span>
        </div>
        ${modalTagsHtml ? `<div class="hashtag-list" style="margin-bottom: 14px;">${modalTagsHtml}</div>` : ''}

        <div style="background: rgba(59, 130, 246, 0.1); border: 1px solid rgba(59, 130, 246, 0.3); padding: 14px 18px; border-radius: 8px; margin-bottom: 14px;">
            <h4 style="color: #60a5fa; margin-bottom: 8px;"><i class="fa-solid fa-square-poll-vertical"></i> 📊 Trạng Thái Đánh Giá & Triển Khai (TĐV):</h4>
            <p style="line-height: 1.6;"><strong>1. Trạng thái (hệ thống):</strong> <span class="match-code" style="font-size: 13px;">${k.trang_thai || 'Báo cáo mới'}</span></p>
            ${k.trang_thai_trien_khai ? `<p style="line-height: 1.6; margin-top: 6px;"><strong>2. Trạng thái triển khai (TĐV):</strong> <span style="color: #34d399; font-weight: 600;">${k.trang_thai_trien_khai}</span></p>` : ''}
            ${k.trang_thai_duy_tri ? `<p style="line-height: 1.6; margin-top: 6px;"><strong>3. Trạng thái duy trì/mở rộng (TĐV):</strong> <span style="color: #fbbf24; font-weight: 600;">${k.trang_thai_duy_tri}</span></p>` : ''}
        </div>
        
        <div style="background: rgba(245, 158, 11, 0.1); border: 1px solid rgba(245, 158, 11, 0.3); padding: 14px 18px; border-radius: 8px; margin-bottom: 14px;">
            <h4 style="color: #fbbf24; margin-bottom: 6px;"><i class="fa-solid fa-coins"></i> Thông Tin Khen Thưởng & Giá Trị Làm Lợi:</h4>
            <p style="line-height: 1.5;"><strong>Mức tiền thưởng khen thưởng:</strong> <span style="color: #34d399; font-weight: 700; font-size: 15px;">${rwFmt}</span></p>
            <p style="line-height: 1.5; margin-top: 4px;"><strong>Giá trị làm lợi ước tính:</strong> ${profitFmt}</p>
            ${k.tinh_trang_khen_thuong ? `<p style="line-height: 1.5; margin-top: 4px;"><strong>Tình trạng thưởng:</strong> ${k.tinh_trang_khen_thuong}</p>` : ''}
        </div>

        <div style="background: rgba(15,23,42,0.6); padding: 16px; border-radius: 8px; margin-bottom: 14px;">
            <h4 style="color: #60a5fa; margin-bottom: 6px;"><i class="fa-solid fa-triangle-exclamation"></i> ⚠️ Thực Trạng & Vấn Đề Hiện Tại (Đầy Đủ):</h4>
            <p style="line-height: 1.6; white-space: pre-line; color: #f8fafc;">${k.thuc_trang || 'Chưa cập nhật nội dung thực trạng'}</p>
        </div>
        <div style="background: rgba(15,23,42,0.6); padding: 16px; border-radius: 8px; margin-bottom: 14px;">
            <h4 style="color: #34d399; margin-bottom: 6px;"><i class="fa-solid fa-wrench"></i> 🛠️ Giải Pháp Cải Tiến Đã Thực Hiện (Đầy Đủ):</h4>
            <p style="line-height: 1.6; white-space: pre-line; color: #f8fafc;">${k.giai_phap || 'Chưa cập nhật nội dung giải pháp'}</p>
        </div>
        <div style="background: rgba(15,23,42,0.6); padding: 16px; border-radius: 8px;">
            <h4 style="color: #a78bfa; margin-bottom: 6px;"><i class="fa-solid fa-chart-line"></i> ✨ Tính Lợi Ích & Nguồn Lực Thực Hiện:</h4>
            <p style="line-height: 1.6; white-space: pre-line; color: #f8fafc;"><strong>Lợi ích:</strong> ${k.danh_gia_hieu_qua || 'Chưa cập nhật'}</p>
            <p style="line-height: 1.6; margin-top: 6px; white-space: pre-line; color: #f8fafc;"><strong>Nguồn lực:</strong> ${k.nguon_luc || 'Chưa cập nhật'}</p>
        </div>
    `;

    const modalElem = document.getElementById("detail-modal");
    if (modalElem) modalElem.classList.remove("hidden");
}

function closeModal() {
    const modalElem = document.getElementById("detail-modal");
    if (modalElem) modalElem.classList.add("hidden");
}

async function syncGoogleSheet() {
    const btn = document.getElementById("btn-sync");
    if (btn) {
        btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin"></i> Đang Đồng Bộ...`;
        btn.disabled = true;
    }

    try {
        if (isLocalServer) {
            const res = await fetch("/api/sync", { method: "POST" });
            const data = await res.json();
            alert(data.message || "Đã đồng bộ Google Sheet thành công!");
            fetchStats();
            fetchTopHashtags();
            fetchDatabase(1);
        } else {
            await fetchLiveGoogleSheetUpdates();
            updateUIStats();
            renderTopHashtagsFromCache();
            renderStaticTable(1);
            alert("Đã đồng bộ trực tuyến dữ liệu mới nhất từ Google Sheet!");
        }
    } catch (err) {
        alert("Lỗi khi đồng bộ: " + err.message);
    } finally {
        if (btn) {
            btn.innerHTML = `<i class="fa-solid fa-rotate"></i> Đồng Bộ Sheet`;
            btn.disabled = false;
        }
    }
}
