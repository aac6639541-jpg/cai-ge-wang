# 猜歌王・共用排行榜伺服器（獨立版）
# 執行方式：python server.py，然後用瀏覽器打開 http://localhost:8000
# 部署到 Render：把這個資料夾上傳到 GitHub，Render 用 Build Command
# `pip install -r requirements.txt`、Start Command `python server.py` 啟動。
#
# 分數存在哪裡（2026-12-11 改成永久資料庫）：
#   有設定環境變數 DATABASE_URL 時，用 PostgreSQL（建議用 Neon 免費方案，
#   見 README「讓分數永久保存」一節）；沒有 DATABASE_URL 時，退回本機
#   SQLite scores.db，方便本機測試。DATABASE_URL 設了但連不上（例如打錯、
#   Neon 還在喚醒）時，會印出警告並暫時退回 SQLite，網站不會因此掛掉，
#   但那段時間的分數會進 SQLite、不是 Postgres——所以部署後一定要檢查
#   /api/health 旁邊的分數有沒有真的進 Postgres（見 README）。
#   每次請求都開一個新連線、用完就關，不用長連線池（Neon 免費方案連線數
#   有限，長連線池反而容易佔滿；短連線最簡單也最穩）。
#
# 這個檔案在做四件事：
#   1. 把 public/ 資料夾裡的網頁（index.html）送給瀏覽器。
#   2. 出題：GET /api/questions 即時向 iTunes Search API 抓 30 秒試聽與封面，
#      依 14 類範圍、66 位歌手、年代篩選，洗牌後回傳題目與四個選項。
#      （Muse 版是固定 189 首自訂歌單；獨立版改用 iTunes 即時抓歌，
#      歌手與分類與 Muse 版相同，歌不會寫死，試聽連結也比較不會過期。）
#   3. 收到瀏覽器 POST /api/scores 來的分數，檢查沒問題後存進資料庫
#      （有 DATABASE_URL 時存 Postgres，沒有時存本機 scores.db）。
#   4. 收到瀏覽器 GET /api/leaderboard 的要求，從資料庫讀出全部回傳（無上限）。
#      排行榜一個名字只留最高分（先依 period／mode 篩選，再去重），避免同一個人
#      一直送分刷榜；送分本身每局都還是會存一筆，不刪舊紀錄。
#   5. 房間排行榜：scores 多一個 room 欄位（4 碼大寫英數，空字串＝全站）。
#      POST /api/scores 可帶 room；GET /api/leaderboard?room=XXXX 只回該房間，
#      沒帶 room 就是全站榜（只回 room 為空的分數，房間分數不進全站榜）。
#      房號沒有密碼，知道房號就能加入。
#   6. 歌手／年代排行榜：scores 多 artist（單一歌手時才填）、era（單一年代時才填）
#      兩個欄位；GET /api/leaderboard?artist=周杰倫 / ?era=1990s 可篩選。
#      GET /api/champion 回當日冠軍（可帶 room/artist/era/mode 篩選）。
#      GET /api/leaderboard?minutes=10 可看最近 N 分鐘的榜（房間 10 分鐘小比賽用）。
#   7. 按讚／留言：scores 多 likes 欄位；comments 資料表存留言
#      （名字 1-20 字、留言 1-50 字，空留言會被擋掉，不用登入）。
#      POST /api/scores/<id>/like、GET/POST /api/scores/<id>/comments。
#   8. 回報問題／建議：feedback 資料表存回報
#      （type 回報問題／建議增加歌手／其他建議、text 1-200 字、
#      singer 建議增加的歌手 1-50 字、context 哪一局／哪首歌出問題、
#      name 暱稱可不填）。POST /api/feedback 送出、GET /api/feedback
#      讓東東東自己查（不用密碼，但遊戲畫面上不公開列出所有回報）。
#   歌詞猜歌、歌詞填空依使用者要求暫緩未做（沒有可靠歌詞來源時不編造歌詞）。

import json
import os
import random
import re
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
# 永久資料庫連線字串：Render → Environment Variables → DATABASE_URL。
# 格式例如 postgresql://使用者:密碼@主機/資料庫?sslmode=require（Neon 會直接給你整串）。
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
_PG_FAILED_AT = 0.0  # 上次連 Postgres 失敗的時間，60 秒內不再重試，避免每個請求都卡很久
_PG_WARNED = False

ROOM_RE = re.compile(r"^[A-Z0-9]{4}$")
ERA_IDS = ["pre1990", "1990s", "2000s", "2010s", "2020s"]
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


class _PgCursor:
    """把 psycopg 的 cursor 包成 sqlite3 cursor 的樣子，讓下面的 Handler 不用改：
    - execute(sql, params)：SQLite 用 ? 當佔位符，Postgres 用 %s，這裡自動轉換。
    - INSERT 沒有 RETURNING 時自動補 RETURNING id，讓 cur.lastrowid 能拿到新編號。
    - fetchone()/fetchall() 回 dict（psycopg 的 dict_row），跟 sqlite3.Row 一樣能用 row["name"。"""

    def __init__(self, cur):
        self._cur = cur
        self.lastrowid = None

    def execute(self, sql, params=()):
        pg_sql = sql.replace("?", "%s")
        stripped = pg_sql.lstrip().upper()
        is_insert = stripped.startswith("INSERT")
        if is_insert and "RETURNING" not in stripped:
            pg_sql = pg_sql + " RETURNING id"
        self._cur.execute(pg_sql, params)
        if is_insert:
            try:
                row = self._cur.fetchone()
                if row is not None:
                    self.lastrowid = row["id"] if isinstance(row, dict) else row[0]
            except Exception:
                pass
        return self

    def fetchone(self):
        return self._cur.fetchone()

    def fetchall(self):
        return self._cur.fetchall()


class _PgConn:
    """把 psycopg 的 connection 包成 sqlite3 connection 的樣子：execute/commit/close。"""

    def __init__(self, conn):
        self._conn = conn

    def execute(self, sql, params=()):
        return _PgCursor(self._conn.cursor()).execute(sql, params)

    def commit(self):
        self._conn.commit()

    def close(self):
        try:
            self._conn.close()
        except Exception:
            pass


def _try_pg_conn():
    """連 Postgres（Neon），成功回 _PgConn，失敗回 None。每次請求開新連線。
    Neon 免費方案閒置會縮到 0（scale to zero），第一次連線要等它喚醒幾秒，
    所以 connect_timeout 給 20 秒、失敗重試 3 次；60 秒內連失敗過就先不重試，
    直接退回 SQLite，避免每個請求都卡住。"""
    global _PG_FAILED_AT, _PG_WARNED
    if not DATABASE_URL:
        return None
    if time.time() - _PG_FAILED_AT < 60:
        return None
    try:
        import psycopg
        from psycopg.rows import dict_row
    except Exception as e:
        if not _PG_WARNED:
            print(f"[警告] 有設定 DATABASE_URL，但 psycopg 沒裝（{e}），暫時退回 SQLite。", flush=True)
            _PG_WARNED = True
        _PG_FAILED_AT = time.time()
        return None
    url = DATABASE_URL
    if "sslmode" not in url:
        url += ("&" if "?" in url else "?") + "sslmode=require"
    last_err = None
    for attempt in range(3):
        try:
            conn = psycopg.connect(url, connect_timeout=20, row_factory=dict_row)
            pg = _PgConn(conn)
            # 建表：created_at 刻意用 TEXT 存 UTC 字串（跟 SQLite 一模一樣），
            # 這樣現有的 SQL（字串比大小、排序）兩邊完全不用改，也沒有時區問題。
            pg.execute("""
                CREATE TABLE IF NOT EXISTS scores (
                    id SERIAL PRIMARY KEY,
                    name TEXT NOT NULL,
                    score INTEGER NOT NULL,
                    correct INTEGER NOT NULL,
                    total INTEGER NOT NULL,
                    mode TEXT NOT NULL DEFAULT 'normal',
                    room TEXT NOT NULL DEFAULT '',
                    artist TEXT NOT NULL DEFAULT '',
                    era TEXT NOT NULL DEFAULT '',
                    likes INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
                )
            """)
            pg.execute("""
                CREATE TABLE IF NOT EXISTS comments (
                    id SERIAL PRIMARY KEY,
                    score_id INTEGER NOT NULL,
                    name TEXT NOT NULL,
                    text TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
                )
            """)
            pg.execute("""
                CREATE TABLE IF NOT EXISTS feedback (
                    id SERIAL PRIMARY KEY,
                    type TEXT NOT NULL,
                    text TEXT NOT NULL,
                    singer TEXT NOT NULL DEFAULT '',
                    context TEXT NOT NULL DEFAULT '',
                    name TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
                )
            """)
            for col, ddl in [
                ("room", "ALTER TABLE scores ADD COLUMN IF NOT EXISTS room TEXT NOT NULL DEFAULT ''"),
                ("artist", "ALTER TABLE scores ADD COLUMN IF NOT EXISTS artist TEXT NOT NULL DEFAULT ''"),
                ("era", "ALTER TABLE scores ADD COLUMN IF NOT EXISTS era TEXT NOT NULL DEFAULT ''"),
                ("likes", "ALTER TABLE scores ADD COLUMN IF NOT EXISTS likes INTEGER NOT NULL DEFAULT 0"),
            ]:
                pg.execute(ddl)
            pg.commit()
            return pg
        except Exception as e:
            last_err = e
            try:
                conn.close()
            except Exception:
                pass
            if attempt < 2:
                time.sleep(2)
    _PG_FAILED_AT = time.time()
    print(f"[警告] 連不上 Postgres（{last_err}），暫時退回 SQLite scores.db。"
          " 請檢查 Render 的 DATABASE_URL 是否正確（見 README「讓分數永久保存」）。", flush=True)
    return None


def get_db():
    pg = _try_pg_conn()
    if pg is not None:
        return pg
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
            room TEXT NOT NULL DEFAULT '',
            artist TEXT NOT NULL DEFAULT '',
            era TEXT NOT NULL DEFAULT '',
            likes INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS comments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            score_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            text TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            type TEXT NOT NULL,
            text TEXT NOT NULL,
            singer TEXT NOT NULL DEFAULT '',
            context TEXT NOT NULL DEFAULT '',
            name TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)
    # 舊資料庫沒有 room 欄位時補上（Render 上已有的 scores.db 不會被刪掉重建）
    cols = [r[1] for r in conn.execute("PRAGMA table_info(scores)")]
    if "room" not in cols:
        conn.execute("ALTER TABLE scores ADD COLUMN room TEXT NOT NULL DEFAULT ''")
    for col, ddl in [("artist", "ALTER TABLE scores ADD COLUMN artist TEXT NOT NULL DEFAULT ''"),
                     ("era", "ALTER TABLE scores ADD COLUMN era TEXT NOT NULL DEFAULT ''"),
                     ("likes", "ALTER TABLE scores ADD COLUMN likes INTEGER NOT NULL DEFAULT 0")]:
        if col not in cols:
            conn.execute(ddl)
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


_ITUNES_CACHE = {}  # artist -> (fetched_at, tracks)，10 分鐘內重開局直接用快取，縮短開始延遲
_ITUNES_CACHE_TTL = 600


def _norm_artist(s):
    """歌手名正規化：去括號註解、去空白與連字號、小寫，方便比對。"""
    s = re.sub(r"\(.*?\)|（.*?）", "", str(s or ""))
    return re.sub(r"[\s\-_・\.]", "", s).lower()


def _artist_matches(requested, returned):
    """iTunes 搜尋很寬鬆，搜「張惠妹」也可能回傳別人的歌（例如周杰倫的半島鐵盒）。
    只有回傳歌手名裡的主要歌手等於要找的歌手，才算配對成功。
    合唱／feat. 取第一位主要歌手；名字後面接的英文原名也接受。"""
    req = _norm_artist(requested)
    if not req:
        return False
    for part in re.split(r"[,、／/&+]", str(returned or "")):
        # feat./ft./with 後面是客串歌手，只看前面那位主要歌手
        part = re.split(r"\b(?:feat\.?|ft\.?|with)\b", part, flags=re.I)[0]
        p = _norm_artist(part)
        if not p:
            continue
        if p == req:
            return True
        # 「周杰倫 Jay Chou」這種：中文名相同，後面只接英文字母也算
        if p.startswith(req) and re.fullmatch(r"[a-z]+", p[len(req):] or ""):
            return True
    return False


def _itunes_search(artist):
    """向 iTunes Search API 抓一位歌手的歌，回傳有試聽、且歌手配對正確的曲目清單。"""
    now = time.time()
    cached = _ITUNES_CACHE.get(artist)
    if cached and now - cached[0] < _ITUNES_CACHE_TTL:
        return list(cached[1])
    # 一次抓 50 首：年代複選／指定歌手時範圍會變窄，抓多一點才不會動不動就「歌太少」；
    # 抓到的結果會進 10 分鐘快取，重開局不用再抓。
    url = ("https://itunes.apple.com/search?term=" + urllib.parse.quote(artist)
           + "&media=music&entity=song&limit=50&country=TW&lang=zh_tw")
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
        # 嚴格比對歌手：iTunes 回傳的歌手不是要找的歌手就整筆丟掉，
        # 不要把「張惠妹－半島鐵盒」這種錯配當題目出出去。
        if not _artist_matches(artist, t["artistName"]):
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
    _ITUNES_CACHE[artist] = (now, list(out))
    return out


def build_questions(categories, artists, year_min, year_max, count, seed, mode, year_ranges=None):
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
    # 去重（歌名本身就要唯一，否則四個選項會出現重複歌名）
    seen_keys = set()
    uniq = []
    for t in tracks:
        k = t["title"].strip().lower()
        if k in seen_keys:
            continue
        seen_keys.add(k)
        y = t.get("year")
        if y:
            if year_ranges:
                # 年代複選是不連續的區間聯集，不能只用一個 min–max
                if not any(lo <= y <= hi for lo, hi in year_ranges):
                    continue
            else:
                if year_min and y < year_min:
                    continue
                if year_max and y > year_max:
                    continue
        uniq.append(t)
    if len(uniq) < 4:
        raise ValueError("抓到的歌曲太少，請檢查網路或換個範圍再試。")
    rng.shuffle(uniq)
    picked = uniq[:count]
    titles = [t["title"] for t in uniq]
    # 選項要連歌手／年代一起回傳：前端以前只拿到歌名、歌手小字只能從「本局題目」裡查，
    # 沒被抽中的干擾選項查不到就留白，結果正確答案一定有小字、干擾選項大多空白，
    # 玩家光看有沒有小字就能刪掉一半選項。現在每個選項都帶自己的歌手／年代，不再洩漏答案。
    questions = []
    for t in picked:
        distract_tracks = [x for x in uniq if x["title"] != t["title"]]
        rng.shuffle(distract_tracks)
        opt_tracks = [t] + distract_tracks[:3]
        rng.shuffle(opt_tracks)
        options = [{"title": x["title"], "artist": x["artist"], "year": x["year"]}
                   for x in opt_tracks]
        # 隨機事件只出現在經典、生存、闖關模式：每日／複習沒有事件；
        # 前奏也沒有事件，否則雙倍事件會跟前奏 ×2 疊成 ×4、極速事件會把 5 秒前奏切成 3 秒。
        event = "none"
        if mode in ("classic", "survival", "campaign"):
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

    def _send_static(self, filename, content_type, no_cache=False, head_only=False):
        """從 public/ 讀一個靜態檔回傳（PWA 的 manifest / sw.js 用）。
        head_only=True 時只回標頭、不寫 body（HEAD 請求用）。"""
        filepath = os.path.join(PUBLIC_DIR, filename)
        try:
            with open(filepath, "rb") as f:
                body = f.read()
        except OSError:
            self.send_error_json(404, "找不到這個檔案。")
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        if no_cache:
            self.send_header("Cache-Control", "no-cache")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not head_only:
            self.wfile.write(body)

    def do_HEAD(self):
        # HEAD 請求不會走 do_GET：manifest / sw.js 也要在 HEAD 時回正確的
        # Content-Type（否則只拿到 SimpleHTTPRequestHandler 猜的 application/json，
        # sw.js 還會少 no-cache），其他路徑維持預設行為。
        parsed = urlparse(self.path)
        if parsed.path == "/manifest.json":
            self._send_static("manifest.json", "application/manifest+json; charset=utf-8", head_only=True)
            return
        if parsed.path == "/sw.js":
            self._send_static("sw.js", "text/javascript; charset=utf-8", no_cache=True, head_only=True)
            return
        super().do_HEAD()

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

        # PWA：manifest 與 Service Worker 一定要從網站根目錄、用正確的
        # Content-Type 回傳，瀏覽器才認得。sw.js 另外加 no-cache，
        # 否則瀏覽器可能一直用舊版 Service Worker。
        if path == "/manifest.json":
            self._send_static("manifest.json", "application/manifest+json; charset=utf-8")
            return
        if path == "/sw.js":
            self._send_static("sw.js", "text/javascript; charset=utf-8", no_cache=True)
            return

        if path == "/api/health":
            # 回報「實際用到的」資料庫，不是只看有沒有設 DATABASE_URL：
            # DATABASE_URL 設了但連不上時，get_db() 會退回 SQLite，這裡就要誠實回 sqlite，
            # 否則部署後看 health 以為分數進了 Postgres，其實全進了本機 SQLite、重部署就消失。
            try:
                conn = get_db()
                db = "postgres" if isinstance(conn, _PgConn) else "sqlite"
                conn.close()
            except Exception:
                db = "sqlite"
            self.send_json({"ok": True, "db": db})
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
            # 指定了歌手、但沒有一個是名單上的歌手時直接回 400，
            # 不要靜默退回分類歌手池、拿別人的歌來出題（玩家會以為自己在玩指定歌手）。
            if arts and not any(a in ARTISTS for a in arts):
                self.send_error_json(400, "沒有這個歌手。")
                return
            try:
                year_min = int(query.get("yearMin", ["0"])[0] or 0) or None
                year_max = int(query.get("yearMax", ["0"])[0] or 0) or None
                count = int(query.get("count", ["10"])[0] or 10)
                year_ranges = []
                for part in query.get("yearRanges", [""])[0].split(","):
                    part = part.strip()
                    if not part or "-" not in part:
                        continue
                    lo, hi = part.split("-", 1)
                    year_ranges.append((int(lo), int(hi)))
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
                data = build_questions(cats, arts, year_min, year_max, count, seed, mode, year_ranges or None)
            except ValueError as e:
                self.send_error_json(502, str(e))
                return
            except Exception:
                self.send_error_json(502, "iTunes 暫時連不上，請稍後再試。")
                return
            data["ok"] = True
            self.send_json(data)
            return

        if path == "/api/champion":
            # 當日冠軍：今天的第一名（先比答對率、再比總分，每人只留最高分）。
            # 可帶 room / artist / era / mode 篩選，例如房間今日冠軍、周杰倫榜今日冠軍。
            query = parse_qs(parsed.query)
            room = query.get("room", [""])[0].strip().upper()
            artist = query.get("artist", [""])[0].strip()
            era = query.get("era", [""])[0].strip()
            mode = query.get("mode", [""])[0].strip()
            if room and not ROOM_RE.match(room):
                self.send_error_json(400, "房號必須是 4 碼大寫英文字母或數字。")
                return
            if artist and artist not in ARTISTS:
                self.send_error_json(400, "沒有這個歌手。")
                return
            if era and era not in ERA_IDS:
                self.send_error_json(400, "沒有這個年代。")
                return
            where = ["created_at >= ?"]
            params = [taipei_today_start_utc()]
            if mode:
                where.append("mode = ?")
                params.append(mode)
            if artist:
                where.append("artist = ?")
                params.append(artist)
            if era:
                where.append("era = ?")
                params.append(era)
            if room:
                where.append("room = ?")
                params.append(room)
            else:
                where.append("room = ''")
            sql = ("SELECT id, name, score, correct, total, mode, room, artist, era, likes, created_at "
                   "FROM scores WHERE " + " AND ".join(where) +
                   " ORDER BY (CASE WHEN total > 0 THEN correct * 1.0 / total ELSE 0 END) DESC,"
                   " score DESC, created_at ASC, id ASC")
            conn = get_db()
            rows = conn.execute(sql, params).fetchall()
            conn.close()
            seen = set()
            champ = None
            for row in rows:
                if row["name"] in seen:
                    continue
                seen.add(row["name"])
                champ = dict(row)
                champ["rank"] = 1
                break
            self.send_json({"ok": True, "champion": champ,
                            "date": datetime.now(TAIPEI).strftime("%Y-%m-%d")})
            return

        if path == "/api/feedback":
            # 回報／建議清單：只給東東東自己用 API 查（不用密碼），
            # 遊戲畫面上不公開列出所有回報；最新 100 則。
            conn = get_db()
            rows = conn.execute(
                "SELECT id, type, text, singer, context, name, created_at FROM feedback "
                "ORDER BY created_at DESC, id DESC LIMIT 100").fetchall()
            conn.close()
            self.send_json({"ok": True, "feedback": [dict(r) for r in rows]})
            return

        if path == "/api/leaderboard":
            query = parse_qs(parsed.query)
            period = query.get("period", ["all"])[0]
            mode = query.get("mode", [""])[0].strip()
            room = query.get("room", [""])[0].strip().upper()
            artist = query.get("artist", [""])[0].strip()
            era = query.get("era", [""])[0].strip()
            minutes_raw = query.get("minutes", [""])[0].strip()
            if room and not ROOM_RE.match(room):
                self.send_error_json(400, "房號必須是 4 碼大寫英文字母或數字。")
                return
            if artist and artist not in ARTISTS:
                self.send_error_json(400, "沒有這個歌手。")
                return
            if era and era not in ERA_IDS:
                self.send_error_json(400, "沒有這個年代。")
                return
            minutes = None
            if minutes_raw:
                try:
                    minutes = int(minutes_raw)
                except ValueError:
                    self.send_error_json(400, "minutes 必須是整數。")
                    return
                if minutes < 1 or minutes > 1440:
                    self.send_error_json(400, "minutes 只能是 1 到 1440。")
                    return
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
            if minutes is not None:
                since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
                where.append("created_at >= ?")
                params.append(since.strftime("%Y-%m-%d %H:%M:%S"))
            if mode:
                where.append("mode = ?")
                params.append(mode)
            if artist:
                where.append("artist = ?")
                params.append(artist)
            if era:
                where.append("era = ?")
                params.append(era)
            if room:
                where.append("room = ?")
                params.append(room)
            else:
                # 全站榜只看沒加入房間的分數：房間分數只在房間裡比，不進全站榜
                where.append("room = ''")
            sql = "SELECT id, name, score, correct, total, mode, room, artist, era, likes, created_at FROM scores"
            if where:
                sql += " WHERE " + " AND ".join(where)
            # 排行榜先比答對率、再比總分：全對一定排在沒全對前面，
            # 同答對率再比速度／連擊堆出來的總分，最後同分取最早那局。
            # 再一個名字只留第一筆（該名字答對率最高、總分最高那局），
            # 排行榜無上限，全部列出、重新編號 rank。
            # 注意：去重一定要在 period／mode／room 篩選之後做，今天榜就只看今天的最高分，
            # 房間榜也只看該房間裡的最高分；全站榜只看沒房號的分數。
            sql += (" ORDER BY (CASE WHEN total > 0 THEN correct * 1.0 / total ELSE 0 END) DESC,"
                    " score DESC, created_at ASC, id ASC")
            conn = get_db()
            rows = conn.execute(sql, params).fetchall()
            conn.close()
            result = []
            seen_names = set()
            for row in rows:
                if row["name"] in seen_names:
                    continue
                seen_names.add(row["name"])
                item = dict(row)
                item["rank"] = len(result) + 1
                result.append(item)
            self.send_json({"ok": True, "leaderboard": result})
            return

        if path.startswith("/api/scores/") and path.endswith("/comments"):
            # GET /api/scores/<id>/comments：看某筆分數的留言（最新 50 則）
            try:
                score_id = int(path.split("/")[3])
            except Exception:
                self.send_error_json(400, "分數編號不正確。")
                return
            conn = get_db()
            row = conn.execute("SELECT id FROM scores WHERE id = ?", (score_id,)).fetchone()
            if not row:
                conn.close()
                self.send_error_json(404, "找不到這筆分數。")
                return
            rows = conn.execute(
                "SELECT id, name, text, created_at FROM comments WHERE score_id = ? "
                "ORDER BY created_at DESC, id DESC LIMIT 50", (score_id,)).fetchall()
            conn.close()
            self.send_json({"ok": True, "comments": [dict(r) for r in rows]})
            return

        super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        parts = [x for x in parsed.path.split("/") if x]
        # POST /api/scores/<id>/like：幫某筆分數按讚（+1，不用登入）
        # POST /api/scores/<id>/comments：幫某筆分數留一句話
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "scores" and parts[3] in ("like", "comments"):
            try:
                score_id = int(parts[2])
            except Exception:
                self.send_error_json(400, "分數編號不正確。")
                return
            try:
                length = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(length) if length else b"{}"
                data = json.loads(raw.decode("utf-8")) if raw else {}
            except Exception:
                self.send_error_json(400, "送來的資料不是正確的 JSON 格式。")
                return
            if not isinstance(data, dict):
                self.send_error_json(400, "送來的資料格式不正確。")
                return
            conn = get_db()
            row = conn.execute("SELECT id, likes FROM scores WHERE id = ?", (score_id,)).fetchone()
            if not row:
                conn.close()
                self.send_error_json(404, "找不到這筆分數。")
                return
            if parts[3] == "like":
                conn.execute("UPDATE scores SET likes = likes + 1 WHERE id = ?", (score_id,))
                conn.commit()
                new_likes = conn.execute("SELECT likes FROM scores WHERE id = ?", (score_id,)).fetchone()["likes"]
                conn.close()
                self.send_json({"ok": True, "likes": new_likes})
                return
            # comments
            name = data.get("name")
            text = data.get("text")
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 20:
                conn.close()
                self.send_error_json(400, "留言名字不能是空的，最多 20 個字。")
                return
            if not isinstance(text, str) or not text.strip() or len(text.strip()) > 50:
                conn.close()
                self.send_error_json(400, "留言不能是空的，最多 50 個字。")
                return
            cur = conn.execute("INSERT INTO comments (score_id, name, text) VALUES (?, ?, ?)",
                               (score_id, name.strip(), text.strip()))
            conn.commit()
            cid = cur.lastrowid
            item = conn.execute("SELECT id, name, text, created_at FROM comments WHERE id = ?",
                                (cid,)).fetchone()
            conn.close()
            self.send_json({"ok": True, "comment": dict(item)}, status=201)
            return
        if parsed.path == "/api/feedback":
            # 回報問題／建議：type 只能是 bug（回報問題）／singer（建議增加歌手）／other（其他建議）。
            # text 1-200 字；建議增加歌手時 singer 必填 1-50 字；回報問題時 context
            #（哪一局／哪首歌出問題）可不填，填了最多 100 字；名字可不填，最多 20 字。
            ip = self.client_address[0]
            if not check_rate_limit(ip):
                self.send_error_json(429, "送出太頻繁了，請等一分鐘再試。")
                return
            try:
                length = int(self.headers.get("Content-Length", 0))
                data = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
            except Exception:
                self.send_error_json(400, "送來的資料不是正確的 JSON 格式。")
                return
            if not isinstance(data, dict):
                self.send_error_json(400, "送來的資料格式不正確。")
                return
            ftype = data.get("type", "")
            if ftype not in ("bug", "singer", "other"):
                self.send_error_json(400, "回報種類只能是回報問題、建議增加歌手或其他建議。")
                return
            text = data.get("text", "")
            if not isinstance(text, str) or not text.strip() or len(text.strip()) > 200:
                self.send_error_json(400, "回報內容不能是空的，最多 200 個字。")
                return
            singer = data.get("singer", "")
            if singer is None:
                singer = ""
            if not isinstance(singer, str):
                self.send_error_json(400, "歌手名字格式不正確。")
                return
            singer = singer.strip()
            if ftype == "singer" and (not singer or len(singer) > 50):
                self.send_error_json(400, "建議增加歌手時，請填想加的歌手名字，最多 50 個字。")
                return
            if len(singer) > 50:
                self.send_error_json(400, "歌手名字最多 50 個字。")
                return
            context = data.get("context", "")
            if context is None:
                context = ""
            if not isinstance(context, str):
                self.send_error_json(400, "問題出處格式不正確。")
                return
            context = context.strip()
            if len(context) > 100:
                self.send_error_json(400, "問題出處最多 100 個字。")
                return
            name = data.get("name", "")
            if name is None:
                name = ""
            if not isinstance(name, str):
                self.send_error_json(400, "名字格式不正確。")
                return
            name = name.strip()
            if len(name) > 20:
                self.send_error_json(400, "名字最多 20 個字。")
                return
            conn = get_db()
            cur = conn.execute(
                "INSERT INTO feedback (type, text, singer, context, name) VALUES (?, ?, ?, ?, ?)",
                (ftype, text.strip(), singer, context, name))
            conn.commit()
            fid = cur.lastrowid
            item = conn.execute(
                "SELECT id, type, text, singer, context, name, created_at FROM feedback WHERE id = ?",
                (fid,)).fetchone()
            conn.close()
            self.send_json({"ok": True, "feedback": dict(item)}, status=201)
            return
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
        # 複習挑戰不計入排行榜：題目是玩家自己的錯題、答案已知，
        # 以前只靠前端不送分，直接打 API 還是能把複習分數刷上榜，現在伺服器端也擋掉。
        if mode == "review":
            self.send_error_json(400, "複習挑戰不計入排行榜。")
            return
        # 歌手／年代榜用：只有「單一歌手」或「單一年代」開局才填，
        # 多選或全部時留空，不進歌手榜／年代榜（避免一局同時算進多個榜）。
        artist = data.get("artist", "")
        if not isinstance(artist, str):
            artist = ""
        artist = artist.strip()
        if artist and artist not in ARTISTS:
            self.send_error_json(400, "沒有這個歌手。")
            return
        era = data.get("era", "")
        if not isinstance(era, str):
            era = ""
        era = era.strip()
        if era and era not in ERA_IDS:
            self.send_error_json(400, "沒有這個年代。")
            return
        room = data.get("room", "")
        if room is None:
            room = ""
        if not isinstance(room, str):
            self.send_error_json(400, "房號格式不正確。")
            return
        room = room.strip().upper()
        if room and not ROOM_RE.match(room):
            self.send_error_json(400, "房號必須是 4 碼大寫英文字母或數字。")
            return
        conn = get_db()
        cur = conn.execute(
            "INSERT INTO scores (name, score, correct, total, mode, room, artist, era) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (name, score, correct, total, mode, room, artist, era))
        conn.commit()
        row_id = cur.lastrowid
        row = conn.execute(
            "SELECT id, name, score, correct, total, mode, room, artist, era, likes, created_at FROM scores WHERE id = ?",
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
