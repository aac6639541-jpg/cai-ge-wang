# 猜歌王・共用排行榜伺服器（獨立版）
# 只用 Python 標準函式庫（http.server + sqlite3 + json + urllib），不用安裝任何套件。
# 執行方式：python server.py，然後用瀏覽器打開 http://localhost:8000
# 部署到 Render：把這個資料夾上傳到 GitHub，Render 用 Start Command `python server.py` 啟動。
#
# 這個檔案在做四件事：
#   1. 把 public/ 資料夾裡的網頁（index.html）送給瀏覽器。
#   2. 出題：GET /api/questions 即時向 iTunes Search API 抓 30 秒試聽與封面，
#      依 14 類範圍、66 位歌手、年代篩選，洗牌後回傳題目與四個選項。
#      （Muse 版是固定 189 首自訂歌單；獨立版改用 iTunes 即時抓歌，
#      歌手與分類與 Muse 版相同，歌不會寫死，試聽連結也比較不會過期。）
#   3. 收到瀏覽器 POST /api/scores 來的分數，檢查沒問題後存進 scores.db。
#   4. 收到瀏覽器 GET /api/leaderboard 的要求，從資料庫讀出前 50 名回傳。

import json
import os
import random
import sqlite3
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

try:
    from zoneinfo import ZoneInfo
    TAIPEI = ZoneInfo("Asia/Taipei")
except Exception:  # 萬一系統沒有時區資料，就用 UTC+8 當作台北時間
    TAIPEI = timezone(timedelta(hours=8))

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "scores.db")
PUBLIC_DIR = os.path.join(BASE_DIR, "public")

RATE_LIMIT_MAX = 30
RATE_LIMIT_WINDOW = 60
_submits = {}

# ---- 歌手與分類（與 Muse 版相同：66 位歌手、14 類）----
ARTISTS = ["Adele", "BLACKPINK", "BTS", "Beyond", "Coldplay", "Ed Sheeran", "IVE",
           "Idina Menzel", "Justin Bieber", "Luis Fonsi", "Maroon 5", "NewJeans",
           "Official髭男dism", "OneRepublic", "Taylor Swift", "The Kid LAROI",
           "Wiz Khalifa", "YOASOBI", "五月天", "伍佰", "光良", "劉德華", "劉若英",
           "周傳雄", "周杰倫", "娃娃", "孫燕姿", "張信哲", "張國榮", "張學友",
           "張惠妹", "張韶涵", "李克勤", "李榮浩", "林俊傑", "林子祥", "林強",
           "林憶蓮", "梁靜茹", "梅艷芳", "江蕙", "沈文程", "洪一峰", "洪榮宏",
           "王心凌", "田馥甄", "米津玄師", "純純", "茄子蛋", "莫文蔚", "蔡依林",
           "蕭敬騰", "薛之謙", "許美靜", "譚詠麟", "辛曉琪", "那英", "鄧紫棋",
           "陳奕迅", "陳小雲", "陳慧嫻", "陳慧琳", "陳淑樺", "陳百強", "陳盈潔", "黃妃"]

CATEGORIES = [
    {"id": "all", "label": "全部金曲"},
    {"id": "mandarin", "label": "華語"},
    {"id": "taiwanese", "label": "台語"},
    {"id": "cantonese", "label": "粵語"},
    {"id": "western", "label": "西洋"},
    {"id": "jpkp", "label": "日韓"},
    {"id": "ost", "label": "影視主題曲"},
    {"id": "anime", "label": "動漫"},
    {"id": "rock", "label": "搖滾"},
    {"id": "rap", "label": "饒舌"},
    {"id": "love", "label": "情歌 / 婚禮"},
    {"id": "cheer", "label": "勵志打氣"},
    {"id": "duet", "label": "合唱對唱"},
    {"id": "idol", "label": "男團女團偶像"},
]

# 分類 → 歌手（用歌手出題，再由前端／出題邏輯挑歌；ost/anime 等主題類用同語系歌手池，
# 因為 iTunes 搜尋無法直接按主題篩選，題目本身仍是該語系的知名歌曲）
CATEGORY_ARTISTS = {
    "mandarin": ["周杰倫", "蔡依林", "林俊傑", "孫燕姿", "五月天", "張惠妹", "田馥甄",
                 "李榮浩", "鄧紫棋", "陳奕迅", "薛之謙", "梁靜茹", "張韶涵", "王心凌",
                 "光良", "張信哲", "劉若英", "周傳雄", "蕭敬騰", "莫文蔚", "林憶蓮", "娃娃"],
    "taiwanese": ["江蕙", "伍佰", "茄子蛋", "洪榮宏", "洪一峰", "陳盈潔", "陳小雲",
                  "黃妃", "沈文程", "林強", "純純"],
    "cantonese": ["Beyond", "陳奕迅", "張國榮", "張學友", "梅艷芳", "李克勤", "劉德華",
                  "譚詠麟", "陳百強", "陳慧嫻", "陳慧琳", "林子祥", "陳淑樺", "辛曉琪"],
    "western": ["Adele", "Coldplay", "Ed Sheeran", "Taylor Swift", "Maroon 5", "Justin Bieber",
                "Luis Fonsi", "OneRepublic", "The Kid LAROI", "Wiz Khalifa", "Idina Menzel"],
    "jpkp": ["BTS", "BLACKPINK", "NewJeans", "IVE", "YOASOBI", "米津玄師", "Official髭男dism"],
    "ost": ["周杰倫", "陳奕迅", "林俊傑", "孫燕姿", "田馥甄", "張惠妹", "五月天"],
    "anime": ["YOASOBI", "米津玄師", "Official髭男dism", "BTS", "NewJeans"],
    "rock": ["五月天", "Beyond", "伍佰", "茄子蛋", "Coldplay", "OneRepublic", "Maroon 5"],
    "rap": ["周杰倫", "李榮浩", "BTS", "The Kid LAROI", "Wiz Khalifa", "BLACKPINK"],
    "love": ["周杰倫", "林俊傑", "孫燕姿", "梁靜茹", "張惠妹", "陳奕迅", "Ed Sheeran",
             "Taylor Swift", "光良", "劉若英", "張信哲", "鄧紫棋"],
    "cheer": ["五月天", "Beyond", "周杰倫", "林俊傑", "Coldplay", "BTS", "田馥甄"],
    "duet": ["周杰倫", "蔡依林", "林俊傑", "陳奕迅", "張惠妹", "Ed Sheeran", "Taylor Swift"],
    "idol": ["BTS", "BLACKPINK", "NewJeans", "IVE", "五月天", "YOASOBI"],
}


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("""
        CREATE TABLE IF NOT EXISTS scores (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            score INTEGER NOT NULL,
            correct INTEGER NOT NULL,
            total INTEGER NOT NULL,
            mode TEXT NOT NULL DEFAULT 'normal',
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)
    conn.commit()
    return conn


def check_rate_limit(ip):
    now = time.time()
    stamps = [t for t in _submits.get(ip, []) if now - t < RATE_LIMIT_WINDOW]
    if len(stamps) >= RATE_LIMIT_MAX:
        _submits[ip] = stamps
        return False
    stamps.append(now)
    _submits[ip] = stamps
    return True


def taipei_today_start_utc():
    now_taipei = datetime.now(TAIPEI)
    start_taipei = now_taipei.replace(hour=0, minute=0, second=0, microsecond=0)
    return start_taipei.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _itunes_search(artist):
    """向 iTunes Search API 抓一位歌手的歌，回傳有試聽的曲目清單。"""
    url = ("https://itunes.apple.com/search?term=" + urllib.parse.quote(artist)
           + "&media=music&entity=song&limit=12&country=TW&lang=zh_tw")
    req = urllib.request.Request(url, headers={"User-Agent": "CaiGeWang/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return []
    out = []
    for t in data.get("results", []) or []:
        if not (t.get("previewUrl") and t.get("trackName") and t.get("artistName")):
            continue
        year = None
        rel = t.get("releaseDate") or ""
        if len(rel) >= 4 and rel[:4].isdigit():
            year = int(rel[:4])
        out.append({
            "title": t["trackName"],
            "artist": t["artistName"],
            "year": year,
            "previewUrl": t["previewUrl"],
            "artworkUrl": (t.get("artworkUrl100") or "").replace("100x100bb", "600x600bb"),
        })
    return out


def build_questions(categories, artists, year_min, year_max, count, seed, mode):
    """依篩選條件出題。seed 有值時用固定亂數（每日挑戰用台北日期當種子）。"""
    rng = random.Random(seed) if seed is not None else random.Random()
    pool_artists = []
    if artists:
        pool_artists = [a for a in artists if a in ARTISTS]
    if not pool_artists:
        cats = [c for c in categories if c in CATEGORY_ARTISTS] or ["mandarin", "cantonese", "western"]
        seen = []
        for c in cats:
            for a in CATEGORY_ARTISTS[c]:
                if a not in seen:
                    seen.append(a)
        pool_artists = seen
    rng.shuffle(pool_artists)
    # 一次最多問 6 位歌手，控制 iTunes 抓歌時間；不夠的題目再補。
    chosen = pool_artists[:6]
    tracks = []
    with ThreadPoolExecutor(max_workers=6) as ex:
        for batch in ex.map(_itunes_search, chosen):
            tracks.extend(batch)
    # 去重（歌名＋歌手）
    seen_keys = set()
    uniq = []
    for t in tracks:
        k = (t["title"] + "|" + t["artist"]).lower()
        if k in seen_keys:
            continue
        seen_keys.add(k)
        if year_min and t.get("year") and t["year"] < year_min:
            continue
        if year_max and t.get("year") and t["year"] > year_max:
            continue
        uniq.append(t)
    if len(uniq) < 4:
        raise ValueError("抓到的歌曲太少，請檢查網路或換個範圍再試。")
    rng.shuffle(uniq)
    picked = uniq[:count]
    titles = [t["title"] for t in uniq]
    questions = []
    for t in picked:
        distract = [x for x in titles if x != t["title"]]
        rng.shuffle(distract)
        options = [t["title"]] + distract[:3]
        rng.shuffle(options)
        # 隨機事件：雙倍 12%、極速 10%、寶箱 10%，每日／複習模式不給事件
        event = "none"
        if mode not in ("daily", "review"):
            r = rng.random()
            if r < 0.12:
                event = "double"
            elif r < 0.22:
                event = "speed"
            elif r < 0.32:
                event = "chest"
        questions.append({
            "title": t["title"], "artist": t["artist"], "year": t["year"],
            "previewUrl": t["previewUrl"], "artworkUrl": t["artworkUrl"],
            "options": options, "event": event,
        })
    return {"questions": questions, "poolSize": len(uniq)}


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=PUBLIC_DIR, **kwargs)

    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, status, message):
        self.send_json({"ok": False, "error": message}, status=status)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/health":
            self.send_json({"ok": True})
            return

        if path == "/api/catalog":
            self.send_json({"ok": True, "artists": ARTISTS, "categories": CATEGORIES,
                            "note": "題庫由伺服器即時向 iTunes 抓歌，歌手 66 位、分類 14 類，與 Muse 版相同；"
                                    "Muse 版另有固定 189 首自訂歌單，獨立版不寫死歌單。"})
            return

        if path == "/api/questions":
            query = parse_qs(parsed.query)
            cats = [c for c in query.get("categories", ["all"])[0].split(",") if c]
            arts = [a for a in query.get("artists", [""])[0].split(",") if a]
            try:
                year_min = int(query.get("yearMin", ["0"])[0] or 0) or None
                year_max = int(query.get("yearMax", ["0"])[0] or 0) or None
                count = int(query.get("count", ["10"])[0] or 10)
            except ValueError:
                self.send_error_json(400, "數字參數不正確。")
                return
            count = max(1, min(count, 20))
            mode = query.get("mode", ["classic"])[0]
            seed_raw = query.get("seed", [""])[0]
            seed = None
            if mode == "daily":
                seed = datetime.now(TAIPEI).strftime("%Y-%m-%d")
            elif seed_raw:
                seed = seed_raw
            try:
                data = build_questions(cats, arts, year_min, year_max, count, seed, mode)
            except ValueError as e:
                self.send_error_json(502, str(e))
                return
            except Exception:
                self.send_error_json(502, "iTunes 暫時連不上，請稍後再試。")
                return
            data["ok"] = True
            self.send_json(data)
            return

        if path == "/api/leaderboard":
            query = parse_qs(parsed.query)
            period = query.get("period", ["all"])[0]
            mode = query.get("mode", [""])[0].strip()
            if period not in ("all", "today", "week"):
                self.send_error_json(400, "period 只能是 all、today 或 week。")
                return
            where, params = [], []
            if period == "today":
                where.append("created_at >= ?")
                params.append(taipei_today_start_utc())
            elif period == "week":
                week_ago = datetime.now(timezone.utc) - timedelta(days=7)
                where.append("created_at >= ?")
                params.append(week_ago.strftime("%Y-%m-%d %H:%M:%S"))
            if mode:
                where.append("mode = ?")
                params.append(mode)
            sql = "SELECT id, name, score, correct, total, mode, created_at FROM scores"
            if where:
                sql += " WHERE " + " AND ".join(where)
            sql += " ORDER BY score DESC, created_at ASC LIMIT 50"
            conn = get_db()
            rows = conn.execute(sql, params).fetchall()
            conn.close()
            result = []
            for i, row in enumerate(rows, start=1):
                item = dict(row)
                item["rank"] = i
                result.append(item)
            self.send_json({"ok": True, "leaderboard": result})
            return

        super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/scores":
            self.send_error_json(404, "找不到這個網址。")
            return
        ip = self.client_address[0]
        if not check_rate_limit(ip):
            self.send_error_json(429, "送出太頻繁了，請等一分鐘再試。")
            return
        try:
            length = int(self.headers.get("Content-Length", 0))
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except Exception:
            self.send_error_json(400, "送來的資料不是正確的 JSON 格式。")
            return
        if not isinstance(data, dict):
            self.send_error_json(400, "送來的資料格式不正確。")
            return
        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            self.send_error_json(400, "名字不能是空的。")
            return
        name = name.strip()
        if len(name) > 20:
            self.send_error_json(400, "名字最多 20 個字。")
            return
        score = data.get("score")
        if not isinstance(score, int) or isinstance(score, bool) or score < 0 or score > 100000:
            self.send_error_json(400, "分數必須是 0 到 100000 之間的整數。")
            return
        correct = data.get("correct", 0)
        total = data.get("total", 0)
        if not isinstance(correct, int) or not isinstance(total, int) \
                or isinstance(correct, bool) or isinstance(total, bool) \
                or correct < 0 or total < 0 or correct > total:
            self.send_error_json(400, "答對題數不能比總題數多，也不能是負數。")
            return
        mode = data.get("mode", "normal")
        if not isinstance(mode, str) or not mode.strip():
            mode = "normal"
        mode = mode.strip()[:20]
        conn = get_db()
        cur = conn.execute(
            "INSERT INTO scores (name, score, correct, total, mode) VALUES (?, ?, ?, ?, ?)",
            (name, score, correct, total, mode))
        conn.commit()
        row_id = cur.lastrowid
        row = conn.execute(
            "SELECT id, name, score, correct, total, mode, created_at FROM scores WHERE id = ?",
            (row_id,)).fetchone()
        conn.close()
        self.send_json({"ok": True, "score": dict(row)}, status=201)


if __name__ == "__main__":
    get_db().close()
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"猜歌王排行榜伺服器啟動了：http://localhost:{port}")
    print("按 Ctrl+C 可以停止。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n伺服器已停止。")
