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
# 這個檔案在做四件事（2026-12-11 P0 防作弊改版後）：
#   1. 把 public/ 資料夾裡的網頁（index.html）送給瀏覽器。
#   2. 出題與判分（伺服器端）：POST /api/games 開局，伺服器用 build_questions()
#      即時向 iTunes Search API 抓 30 秒試聽與封面，依 14 類範圍、66 位歌手、
#      年代篩選，洗牌後只回傳每題的 question_id、previewUrl、
#      options（歌名+歌手+年代，選項用隨機 option_id 識別）——絕不回傳正確答案
#      的 title/artist，也不在作答前回傳 artworkUrl（封面可能印有歌名；答完該題
#      後 answer 回應才回傳真實封面）。正確答案只存在伺服器的 game_sessions 表裡。
#      POST /api/games/<id>/answer 由伺服器判斷對錯、計時、計分；每題只能提交
#      一次，跳題、跨場、重複提交都回 400。GET /api/questions 已停用（410），
#      因為它會直接洩漏正確答案。舊的 POST /api/scores 也已停用（410，
#      「請用新版遊戲流程上榜」），不再接受前端算好的分數。
#   3. 結算與上榜：POST /api/games/<id>/finish 由伺服器直接寫入排行榜，
#      只能結算一次（搶佔狀態＋scores.game_id 唯一約束＋冪等回放，重複或併發
#      呼叫只寫一筆）。未完成不能上榜；複習模式走同一流程但不寫入排行榜。
#   4. 收到瀏覽器 GET /api/leaderboard 的要求，從資料庫讀出回傳（無上限）。
#      排行榜預設是正式榜（verified=1，經伺服器驗證的成績），可切換看舊版紀錄
#      （verified=0）；一個玩家（player_id）只留最高分，舊資料 player_id 為空
#      時沿用同暱稱只留最高分。去重在篩選（mode／difficulty／answer_mode／
#      room／artist／era／period）之後才做；排名規則：經典／每日／前奏先比答對率
#      再比總分，生存先比答對題數再比總分，闖關先比最高通關關卡再比總分，同分取最早。
#      P1：排行榜改用 scope_key 完全比對組合（歌手清單＋類別清單＋年代排序後的
#      標準化字串），複選組合不同、單一與複選、全部之間互不混榜（見 MIGRATION-P1.md）。
#   5. 房間排行榜：scores 多一個 room 欄位（4 碼大寫英數，空字串＝全站）。
#      POST /api/games 可帶 room；GET /api/leaderboard?room=XXXX 只回該房間，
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
#   9. 玩家身分（P0，無登入）：POST /api/session 簽發 player_id（UUID）＋
#      session token（256-bit 隨機，伺服器端只存 SHA-256 雜湊，不存明文），
#      有效 90 天滑動續期；前端每次開局／作答／結算都要帶 player_id + token，
#      伺服器驗證配對才放行；每場 game session 綁定建立它的 player_id，別人拿
#      game_id 也答不了。token 被偷仍可冒用，這是無密碼架構的固有限制（見
#      MIGRATION-P0.md）；players 表預留 account_id / auth_provider 欄位，
#      將來接帳號綁定時用。每日挑戰由伺服器端強制鎖定設定（5 首、普通、選擇題、
#      全部歌手、無隨機事件；道具／聽長一點折扣／最後一首 ×2 維持舊玩法不改）。
#   10. 玩家積分與段位（P3，見 MIGRATION-P3.md）：經驗值與單局分數分開算，
#      由伺服器在 finish 結算時算好、跟寫榜綁在同一筆交易裡發放（players.xp
#      累積＋xp_ledger 流水，game_id 唯一約束保證一局只發一次）；複習 0 經驗值；
#      同步對戰每人各自發。段位：初入樂壇 0／旋律新秀 1000／金曲達人 2500／
#      實力唱將 5000／殿堂歌王 8000／華語樂神 12000。POST /api/player 查段位。
#      本次不做段位排行榜。
#   11. 好友挑戰（P4，見 MIGRATION-P4.md）：POST /api/challenges 用一局已結算的
#      單人局生成 8 碼挑戰碼（隨機、唯一、不含易混淆字元），題目快照與設定存在
#      challenges 表；朋友用 POST /api/challenges/<code>/start 開一局挑戰局，
#      玩的是同一組題目、同一順序、同一難度與作答方式，題目與答案只存伺服器端。
#      挑戰局走正常 game session 流程（伺服器計分、finish 結算）；同一挑戰同一玩家
#      只算第一次完成的那局——重複挑戰不寫榜、不給經驗值、不更新挑戰紀錄。
#      挑戰沒有有效期限。挑戰成績進正常排行榜（同模式／難度／範圍的榜）、
#      經驗值按 P3 公式給（挑戰局的 mode 就是原局 mode）。
#   12. 個人數據與每週歌王（P5，見 MIGRATION-P5.md）：POST /api/player/stats
#      用 scores 表 verified=1 的成績按 player_id 彙總（場次、答對率、最高分、
#      平均分、擅長歌手／類別、最近成績、每週趨勢）；GET /api/weekly 依台北週次
#      （週一 00:00–下週一 00:00）算每週榜，每週競賽固定設定為經典・普通・
#      選擇題・全部金曲・全站，每人只取最佳一局（先比答對率、再比總分），
#      冠軍即時算出；已結束的週第一次被查詢時把冠軍寫進 weekly_champions 表
#      （名人堂），本週冠軍只是暫定、不寫入。舊的 localStorage 歷史前端只當
#      「本機紀錄」顯示，不跟伺服器戰績混在一起。
#   schema 初始化每進程只做一次（_ensure_init）：_init_db 裡的 ALTER TABLE /
#   CREATE INDEX 在 Postgres 上會拿 ACCESS EXCLUSIVE 鎖，每個請求都跑一次的
#   話，併發時會卡住等鎖（2026-12-11 本機測試抓到並修掉）。

import hashlib
import json
import math
import os
import random
import re
import secrets
import sqlite3
import threading
import time
import unicodedata
import urllib.parse
import urllib.request
import uuid
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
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

ALL_SCOPE_KEY = "a:|c:all|e:"  # 全部歌手／全部金曲／全部年代的局，scope_key 就是這個


def _scope_key(artists, categories, era, year_ranges):
    """P1：把一局的出題範圍做成標準化組合鍵，選擇順序不影響結果。
    artists/categories 都先排序再組合；categories 為空或 ['all'] 時記 'all'；
    era 有單一年代 id 時用它，否則用排序後的年代區間（例如 '1990-1999,2000-2009'）。
    空值代表全部：全部歌手＋全部金曲＋全部年代就是 ALL_SCOPE_KEY。"""
    arts = sorted({a for a in (artists or []) if a})
    cats_in = [c for c in (categories or []) if c]
    cats = ["all"] if (not cats_in or cats_in == ["all"]) else sorted(set(cats_in))
    if era:
        era_s = str(era)
    elif year_ranges:
        era_s = ",".join(f"{lo}-{hi}" for lo, hi in sorted(year_ranges))
    else:
        era_s = ""
    return f"a:{','.join(arts)}|c:{','.join(cats)}|e:{era_s}"


def _scope_key_from_game(game):
    arts = [a for a in (game.get("artists") or "").split(",") if a]
    cats = [c for c in (game.get("categories") or "").split(",") if c]
    yr = []
    for part in (game.get("year_ranges") or "").split(","):
        if "-" in part:
            try:
                lo, hi = part.split("-", 1)
                yr.append((int(lo), int(hi)))
            except Exception:
                pass
    return _scope_key(arts, cats, game.get("era") or "", yr)


def _scope_where(scope_key, artist, artists_param, categories, era, scope):
    """P1：排行榜 scope 篩選（完全比對組合鍵）。
    - 傳 scope_key：直接完全比對該鍵。
    - 傳 artist/artists/categories/era 任一：組合成 scope_key 後完全比對
      （例如 artist=周杰倫＋categories=all → 只收「單一該歌手＋全部金曲」的局；
      categories=mandarin,cantonese → 只收這兩個範圍一起出的局）。
    - 都沒傳、只有 scope=all：只收 ALL_SCOPE_KEY 的局。
    - 都沒傳、scope=any（預設）：不過濾（衝分賽 minutes 榜等活動榜用）。
    回傳 (where_sql_or_None, params, error_or_None)。"""
    if scope_key:
        return "scope_key = ?", [scope_key], None
    arts = []
    if artists_param:
        arts.extend(a.strip() for a in str(artists_param).split(",") if a.strip())
    if artist:
        arts.append(artist)
    arts = sorted(set(arts))
    for a in arts:
        if a not in ARTISTS:
            return None, [], "沒有這個歌手。"
    cats = None
    if categories:
        raw = [c.strip() for c in str(categories).split(",") if c.strip()]
        if raw == ["all"]:
            cats = ["all"]
        else:
            valid = [c["id"] for c in CATEGORIES if c["id"] != "all"]
            for c in raw:
                if c not in valid:
                    return None, [], "出題範圍不正確。"
            cats = sorted(set(raw))
    if era and era not in ERA_IDS:
        return None, [], "沒有這個年代。"
    if not arts and cats is None and not era:
        if scope == "all":
            return "scope_key = ?", [ALL_SCOPE_KEY], None
        return None, [], None
    key = _scope_key(arts, cats if cats is not None else ["all"], era or "", None)
    return "scope_key = ?", [key], None


ROOM_RE = re.compile(r"^[A-Z0-9]{4}$")
ERA_IDS = ["pre1990", "1990s", "2000s", "2010s", "2020s"]
RATE_LIMIT_MAX = 30
RATE_LIMIT_WINDOW = 60
_submits = {}
# ---- P0：玩家身分 session token ----
# token 本身是 256-bit 隨機值（secrets.token_hex(32)），只在簽發當下回傳一次；
# 伺服器端只存 SHA-256 雜湊，絕對不存明文。有效期 90 天，每次驗證通過就順延 90 天。
SESSION_TTL_SECONDS = 90 * 24 * 3600
GAME_TTL_SECONDS = 2 * 3600  # game session 開局後 2 小時內有效，逾時作廢

# ---- P2：多人同步對戰（短輪詢＋伺服器端狀態機，詳見 MIGRATION-P2.md）----
SYNC_POLL_MAX_PER_MIN = 120  # 按玩家限速（同一 Wi-Fi 的多人共用 IP，不能按 IP 擋）
SYNC_ANSWER_MAX_PER_MIN = 60
SYNC_COUNTDOWN_MS = 5000     # 房主開始後倒數 5 秒，全房間一起開局
SYNC_REVEAL_MS = 5000        # 每題公布期 5 秒：正確答案＋封面＋每人得分＋排名，再進下一題
SYNC_PLAYER_TIMEOUT_MS = 90000  # 超過 90 秒沒輪詢就不算在「要等的人」裡，避免一人斷線卡住整房
SYNC_ROOM_TTL_SECONDS = 2 * 3600
SYNC_MAX_PLAYERS = 8
SYNC_MIN_PLAYERS = 2
SYNC_COUNTS = (5, 10, 15, 20)
SYNC_ANSWER_SECONDS = (20, 30, 45, 60)
SYNC_MAX_REPLACEMENTS = 3    # 一局全房間統一換題最多 3 次
_SYNC_LOCK = threading.Lock()  # 同步對戰的併發保護：Render 免費方案只有一個實例，行程內鎖夠用；
# 若未來變多實例，要改成資料庫行鎖／樂觀鎖（見 MIGRATION-P2.md 第 8 節第 6 項）
_SYNC_ROOM_CHARS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # 房號不含易混淆的 I/O/0/1
# ---- P4：好友挑戰（詳見 MIGRATION-P4.md）----
# 挑戰碼 8 碼：跟同步房號同一組字元（不含 I/O/0/1），但長度 8 碼、存在 challenges 表，
# 不是流水號、猜不到；同一原局只生成一個挑戰碼（origin_game_id 唯一，重複生成回傳舊碼）。
# 挑戰沒有有效期限；同一挑戰同一玩家只算第一次完成的那局（challenge_attempts
# 對 (challenge_id, player_id) 唯一），重複挑戰不寫榜、不給經驗值。
CHALLENGE_CODE_RE = re.compile(r"^[A-Z0-9]{8}$")
_CHALLENGE_CHARS = _SYNC_ROOM_CHARS
CHALLENGE_MODES = ["classic", "daily", "survival", "campaign", "prelude"]


def _gen_challenge_code(conn):
    """產生一個沒被佔用的 8 碼挑戰碼（secrets 隨機，不是流水號）。"""
    for _ in range(20):
        code = "".join(secrets.choice(_CHALLENGE_CHARS) for _ in range(8))
        row = conn.execute("SELECT challenge_id FROM challenges WHERE challenge_id = ?", (code,)).fetchone()
        if not row:
            return code
    return None


def _load_challenge(conn, code):
    if not isinstance(code, str) or not CHALLENGE_CODE_RE.match(code or ""):
        return None
    row = conn.execute("SELECT * FROM challenges WHERE challenge_id = ?", (code,)).fetchone()
    return dict(row) if row else None


def _challenge_cmp(correct, total, score):
    """挑戰勝負比較鍵：先比答對率、再比總分（跟排行榜同一規則）。"""
    return ((correct / total) if total else 0, score)


def _challenge_leader(chal, attempts):
    """挑戰目前的領先者：原玩家成績 vs 各挑戰者的最佳成績，取答對率／總分較高者；
    完全相同時取最早的那一方（原玩家先）。回傳 dict（type/name/score/correct/total）。"""
    best = {"type": "origin", "name": chal["origin_name"], "score": int(chal["origin_score"]),
            "correct": int(chal["origin_correct"]), "total": int(chal["origin_total"])}
    best_key = _challenge_cmp(best["correct"], best["total"], best["score"])
    for a in attempts:
        k = _challenge_cmp(int(a["correct"]), int(a["total"]), int(a["score"]))
        if k > best_key:
            best_key = k
            best = {"type": "challenger", "name": a["name"], "score": int(a["score"]),
                    "correct": int(a["correct"]), "total": int(a["total"])}
    return best
PLAYER_ID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
TOKEN_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_session_issued = {}  # ip -> [timestamps]，每小時最多簽發 10 個新身分，防刷身分
# ---- P3：玩家積分與段位（詳見 MIGRATION-P3.md）----
# 經驗值與單局排行榜分數分開算：分數是該局表現（答多快、分數倍率），
# 經驗值是長期累積（只看答對題數、難度、模式、答對率），由伺服器在結算時算好、
# 跟 finish 寫榜綁在同一筆交易裡發放，xp_ledger.game_id 唯一約束保證只發一次。
XP_RANKS = [(0, "初入樂壇"), (1000, "旋律新秀"), (2500, "金曲達人"),
            (5000, "實力唱將"), (8000, "殿堂歌王"), (12000, "華語樂神")]
XP_DIFF_WEIGHT = {"easy": 1.0, "normal": 1.2, "hell": 1.5}  # 難度加權
XP_MODE_WEIGHT = {"classic": 1.0, "daily": 1.0, "survival": 1.2,
                  "campaign": 1.0, "prelude": 1.5, "sync": 1.0}  # 模式加權
# schema 初始化每進程只做一次：_init_db 裡的 ALTER TABLE / CREATE INDEX 在 PG 上
# 會拿 ACCESS EXCLUSIVE 鎖，每個請求都跑一次的話，只要有另一個連線拿著 scores 的
# 鎖（哪怕只是 SELECT 後還沒關），下一個請求就會卡住等鎖。失敗時不設旗標，下次重試。
_PG_INIT_DONE = False
_SQLITE_INIT_DONE = False
_INIT_LOCK = threading.Lock()


def _ensure_init(conn, is_pg):
    global _PG_INIT_DONE, _SQLITE_INIT_DONE
    if (_PG_INIT_DONE if is_pg else _SQLITE_INIT_DONE):
        return
    with _INIT_LOCK:
        if (_PG_INIT_DONE if is_pg else _SQLITE_INIT_DONE):
            return
        _init_db(conn, is_pg)
        if is_pg:
            _PG_INIT_DONE = True
        else:
            _SQLITE_INIT_DONE = True
DIFFICULTIES = ["easy", "normal", "hell"]
ANSWER_MODES = ["choice", "typing"]
GAME_MODES = ["classic", "daily", "survival", "campaign", "prelude", "review"]
CAMPAIGN_TARGETS = [2000, 2250, 2500, 2750, 3000, 3250, 3500, 3750, 4000, 4250]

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

    @property
    def rowcount(self):
        return self._cur.rowcount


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



def _utcnow_str():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _sha256(s):
    return hashlib.sha256(str(s or "").encode("utf-8")).hexdigest()


def _is_uuid(s):
    return isinstance(s, str) and bool(PLAYER_ID_RE.match(s.lower()))


def _fingerprint(ip, ua):
    """軟性指紋：IP + User-Agent 的雜湊，只做稽核參考，不當作身分驗證。
    行動網路 IP 常變、共用 IP 也很多，所以指紋不同不會擋下請求。"""
    return _sha256(f"{ip or ''}|{ua or ''}")


def _norm_text(s):
    """打字判定用：NFKC、全形轉半形、去空白與標點、小寫、去掉「繁」字。
    與前端舊版 norm() 的行為對齊（前端也是去空白標點＋小寫＋去繁）。"""
    s = unicodedata.normalize("NFKC", str(s or ""))
    s = "".join(ch for ch in s if not ch.isspace() and unicodedata.category(ch)[0] != "P")
    return s.lower().replace("繁", "")


def _lev(a, b):
    m, n = len(a), len(b)
    if not m:
        return n
    if not n:
        return m
    prev = list(range(n + 1))
    for i in range(1, m + 1):
        cur = [i] + [0] * n
        for j in range(1, n + 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (0 if a[i - 1] == b[j - 1] else 1))
        prev = cur
    return prev[n]


def _js_round(x):
    """JS Math.round：.5 往上進位（Python round 是銀行家進位，不一樣）。"""
    return int(math.floor(x + 0.5))


def _clip_seconds(mode, difficulty, event, correct_before):
    """每題片段秒數（伺服器端計分上限用，與前端 clipSeconds() 同規則）。"""
    if mode == "prelude":
        return 5
    base = {"easy": 25, "normal": 15, "hell": 10}[difficulty]
    if mode == "survival":
        base = max(3, base - correct_before // 5)
    if event == "speed":
        base = max(3, base // 2)
    return base


def _score_gain(mode, difficulty, answer_mode, event, elapsed, listen_level,
                is_last, combo_before, correct_before):
    """伺服器端計分（沿用舊版公式，只是計算權移到伺服器）。
    基礎分 1000 − 秒數×25（最低 500）；聽長一點 ×0.6／×0.35；打字 ×1.6；
    雙倍題 ×2、極速題 ×1.5、前奏 ×2、最後一首 ×2（生存／複習／前奏除外）；
    連擊每首 +100（上限 300）。回傳 (gained, new_combo)。"""
    gained = max(500, 1000 - int(math.floor(elapsed * 25)))
    if listen_level == 1:
        gained = _js_round(gained * 0.6)
    elif listen_level >= 2:
        gained = _js_round(gained * 0.35)
    if answer_mode == "typing":
        gained = _js_round(gained * 1.6)
    if event == "double":
        gained *= 2
    if event == "speed":
        gained = _js_round(gained * 1.5)
    if mode == "prelude":
        gained *= 2
    if is_last and mode not in ("survival", "review", "prelude"):
        gained *= 2
    combo = combo_before + 1
    if combo >= 2:
        gained += min(combo * 100, 300)
    return gained, combo


def _lives_for(mode, correct, total_answered):
    """生存模式命數：3 條命起跳，每答對 10 首多 1 條（最多 5 條），答錯扣 1 條。"""
    if mode != "survival":
        return None
    wrongs = total_answered - correct
    return min(5, 3 + correct // 10 - wrongs)


def _rank_for(xp):
    """P3：經驗值對應的段位（回傳 (門檻, 名稱)）。"""
    cur = XP_RANKS[0]
    for r in XP_RANKS:
        if xp >= r[0]:
            cur = r
    return cur


def _calc_xp(mode, difficulty, correct, total):
    """P3：本局經驗值（伺服器算，與單局排行榜分數分開）。

    公式：答對題數 × 10 × 難度加權 × 模式加權（四捨五入）＋ 完成一局 10 ＋ 答對率加成。
    - 難度加權：輕鬆 1.0／普通 1.2／地獄 1.5。
    - 模式加權：經典 1.0／每日 1.0／生存 1.2／闖關 1.0／極限 1.5／同步 1.0。
      （生存片段越答越短、極限只播 5 秒，比較難，所以加權較高；同步沒有道具與隨機事件，與經典同權重。）
    - 答對率加成：全對 +20／≥80% +10／≥50% +5／否則 +0。
    - 完成一局獎勵 +10：答完所有題目（或生存命用完）結算就有，答對 0 題也有 10。
    - 複習模式 0：題目是自己的錯題、答案已知，不給經驗值（也不上榜）。
    - 不看單局分數：分數裡的倍率（打字 ×1.6、雙倍、連擊、最後一首 ×2）都不影響經驗值，
      所以刷高分的手法刷不了經驗值；經驗值只認「答對幾題、什麼難度、什麼模式、答對率」。
    例：經典・普通 10/10 → 10×10×1.2×1.0=120＋10＋20＝150；經典・地獄 10/10 → 180；
    每日・普通 5/5 → 60＋10＋20＝90；同步・普通 8/10 → 96＋10＋10＝116。"""
    if mode == "review" or total is None or total <= 0:
        return 0
    dw = XP_DIFF_WEIGHT.get(difficulty, 1.2)
    mw = XP_MODE_WEIGHT.get(mode, 1.0)
    base = _js_round(correct * 10 * dw * mw)
    acc = correct / total
    bonus = 20 if acc >= 1.0 else 10 if acc >= 0.8 else 5 if acc >= 0.5 else 0
    return base + 10 + bonus


def _xp_info(xp_total, xp_gained):
    """P3：把累積經驗值包成前端直接能顯示的段位資訊。"""
    rank = _rank_for(xp_total)
    before = _rank_for(xp_total - xp_gained)
    nxt = next((r for r in XP_RANKS if r[0] > xp_total), None)
    return {"xp_gained": xp_gained, "xp_total": xp_total, "rank": rank[1],
            "rank_before": before[1], "leveled_up": before[0] != rank[0],
            "next_rank": nxt[1] if nxt else None,
            "next_rank_min": nxt[0] if nxt else None,
            "xp_to_next": (nxt[0] - xp_total) if nxt else 0}


def _get_player_xp(conn, player_id):
    """P3：讀某玩家的累積經驗值（沒有 players 紀錄就是 0，舊玩家從 0 開始）。"""
    try:
        row = conn.execute("SELECT xp FROM players WHERE player_id = ?", (player_id,)).fetchone()
    except Exception:
        return 0
    if not row:
        return 0
    try:
        return int(row["xp"] or 0)
    except Exception:
        return 0


def _award_xp(conn, player_id, name, game_id, mode, difficulty, correct, total):
    """P3：發本局經驗值。呼叫方必須已在結算交易內（單人 finish 已搶佔 status='finishing'、
    同步在 _SYNC_LOCK 內且 _sync_finish 只跑一次），本函式不 commit，由呼叫方一起提交，
    所以經驗值寫入跟 finish 寫榜／標記結算要嘛一起成功、要嘛一起 rollback。
    同一 game_id 只發一次：先查 xp_ledger，有紀錄就直接回傳舊的（不重複加）；
    寫入時 game_id 唯一約束是最後防線（INSERT 用 SAVEPOINT 包著，撞到唯一約束時
    回滾到存檔點再讀一次舊紀錄，不會把整筆結算交易炸掉）。複習不發（回 None）。"""
    if mode == "review" or total is None or total <= 0:
        return None
    gained = _calc_xp(mode, difficulty, correct, total)
    row = conn.execute("SELECT xp, xp_total_after FROM xp_ledger WHERE game_id = ?",
                       (game_id,)).fetchone()
    if row:
        return _xp_info(int(row["xp_total_after"]), int(row["xp"]))
    before = _get_player_xp(conn, player_id)
    total_after = before + gained
    conn.execute("SAVEPOINT xp_award")
    try:
        conn.execute("INSERT INTO xp_ledger (player_id, game_id, mode, difficulty, correct, "
                     "total, xp, xp_total_after) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (player_id, game_id, mode, difficulty, correct, total, gained, total_after))
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT xp_award")
        conn.execute("RELEASE SAVEPOINT xp_award")
        row = conn.execute("SELECT xp, xp_total_after FROM xp_ledger WHERE game_id = ?",
                           (game_id,)).fetchone()
        if row:
            return _xp_info(int(row["xp_total_after"]), int(row["xp"]))
        raise
    conn.execute("RELEASE SAVEPOINT xp_award")
    cur = conn.execute("UPDATE players SET xp = xp + ? WHERE player_id = ?",
                       (gained, player_id))
    if cur.rowcount == 0:
        # 該玩家在 players 表還沒有紀錄（例如同步玩家只在 sync_players 有紀錄）：
        # 直接建一筆，經驗值就是本局所得；舊玩家一律從 0 開始，不憑暱稱認領。
        conn.execute("INSERT INTO players (player_id, name, xp) VALUES (?, ?, ?)",
                     (player_id, name or "", gained))
    return _xp_info(total_after, gained)


def _backfill_scope_keys(conn):
    """P1：舊成績補 scope_key（只補空的，不改其他欄位）。
    舊局 categories='' 視為全部金曲；artist/era 有值就照實組合。
    補完之後舊局也能用完全比對進正確的榜（例如舊的華語限定局進華語榜）。"""
    try:
        rows = conn.execute("SELECT id, artist, era, categories, scope_key FROM scores").fetchall()
    except Exception:
        return
    for r in rows:
        r = dict(r)
        if r.get("scope_key"):
            continue
        arts = [r.get("artist")] if r.get("artist") else []
        cats = [c for c in (r.get("categories") or "").split(",") if c]
        key = _scope_key(arts, cats, r.get("era") or "", None)
        try:
            conn.execute("UPDATE scores SET scope_key = ? WHERE id = ?", (key, r["id"]))
        except Exception:
            pass
    try:
        conn.commit()
    except Exception:
        pass


def _init_db(conn, is_pg):
    """建表＋補欄位（Postgres 與 SQLite 共用）。每次請求都會跑一次，
    CREATE TABLE IF NOT EXISTS / ADD COLUMN IF NOT EXISTS 都是冪等的。"""
    if is_pg:
        conn.execute("""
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
                categories TEXT NOT NULL DEFAULT '',
                likes INTEGER NOT NULL DEFAULT 0,
                player_id TEXT NOT NULL DEFAULT '',
                verified INTEGER NOT NULL DEFAULT 0,
                difficulty TEXT NOT NULL DEFAULT '',
                answer_mode TEXT NOT NULL DEFAULT '',
                question_count INTEGER NOT NULL DEFAULT 0,
                campaign_level INTEGER NOT NULL DEFAULT 0,
                game_id TEXT,
                scope_key TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS comments (
                id SERIAL PRIMARY KEY,
                score_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                text TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
            )
        """)
        conn.execute("""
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
        conn.execute("""
            CREATE TABLE IF NOT EXISTS players (
                id SERIAL PRIMARY KEY,
                player_id TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL DEFAULT '',
                ip_hash TEXT NOT NULL DEFAULT '',
                ua_hash TEXT NOT NULL DEFAULT '',
                account_id TEXT,
                auth_provider TEXT,
                xp INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
                updated_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sessions (
                id SERIAL PRIMARY KEY,
                player_id TEXT NOT NULL,
                token_hash TEXT NOT NULL UNIQUE,
                ip_hash TEXT NOT NULL DEFAULT '',
                ua_hash TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
                last_seen_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
                expires_at TEXT NOT NULL,
                revoked INTEGER NOT NULL DEFAULT 0
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS game_sessions (
                id SERIAL PRIMARY KEY,
                game_id TEXT NOT NULL UNIQUE,
                player_id TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                mode TEXT NOT NULL,
                difficulty TEXT NOT NULL DEFAULT 'normal',
                answer_mode TEXT NOT NULL DEFAULT 'choice',
                room TEXT NOT NULL DEFAULT '',
                artist TEXT NOT NULL DEFAULT '',
                era TEXT NOT NULL DEFAULT '',
                campaign_level INTEGER NOT NULL DEFAULT 0,
                categories TEXT NOT NULL DEFAULT '',
                artists TEXT NOT NULL DEFAULT '',
                year_ranges TEXT NOT NULL DEFAULT '',
                count INTEGER NOT NULL DEFAULT 10,
                seed TEXT NOT NULL DEFAULT '',
                sprint INTEGER NOT NULL DEFAULT 0,
                questions_json TEXT NOT NULL DEFAULT '[]',
                answers_json TEXT NOT NULL DEFAULT '{}',
                starts_json TEXT NOT NULL DEFAULT '{}',
                hints_json TEXT NOT NULL DEFAULT '{}',
                items_json TEXT NOT NULL DEFAULT '{"half": 1, "extend": 1, "change": 1}',
                score INTEGER NOT NULL DEFAULT 0,
                correct INTEGER NOT NULL DEFAULT 0,
                combo INTEGER NOT NULL DEFAULT 0,
                max_combo INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
                expires_at TEXT NOT NULL,
                finished_at TEXT,
                score_id INTEGER,
                replacements INTEGER NOT NULL DEFAULT 0,
                challenge_id TEXT NOT NULL DEFAULT '',
                finished_result_json TEXT
            )
        """)
        # ---- P4：好友挑戰 ----
        # challenges：一個挑戰碼對應一局已結算的原局，題目快照（questions_json）與設定
        # （mode／難度／作答方式／範圍／年代／關卡）都存在這裡，挑戰者玩同一組題目；
        # origin_game_id 唯一——同一原局只生成一個挑戰碼，重複生成回傳舊碼。
        # challenge_attempts：每位挑戰者只留第一次完成的那局
        # （UNIQUE(challenge_id, player_id)，重複挑戰不更新、不重複計分／經驗值）。
        # 挑戰沒有有效期限（expires_at 欄位不設，本次使用者沒要求期限）。
        conn.execute("""
            CREATE TABLE IF NOT EXISTS challenges (
                id SERIAL PRIMARY KEY,
                challenge_id TEXT NOT NULL UNIQUE,
                origin_game_id TEXT NOT NULL UNIQUE,
                origin_player_id TEXT NOT NULL,
                origin_name TEXT NOT NULL DEFAULT '',
                origin_score INTEGER NOT NULL DEFAULT 0,
                origin_correct INTEGER NOT NULL DEFAULT 0,
                origin_total INTEGER NOT NULL DEFAULT 0,
                mode TEXT NOT NULL,
                difficulty TEXT NOT NULL DEFAULT 'normal',
                answer_mode TEXT NOT NULL DEFAULT 'choice',
                campaign_level INTEGER NOT NULL DEFAULT 1,
                categories TEXT NOT NULL DEFAULT '',
                artists TEXT NOT NULL DEFAULT '',
                artist TEXT NOT NULL DEFAULT '',
                year_ranges TEXT NOT NULL DEFAULT '',
                era TEXT NOT NULL DEFAULT '',
                questions_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS challenge_attempts (
                id SERIAL PRIMARY KEY,
                challenge_id TEXT NOT NULL,
                player_id TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                game_id TEXT NOT NULL UNIQUE,
                score INTEGER NOT NULL DEFAULT 0,
                correct INTEGER NOT NULL DEFAULT 0,
                total INTEGER NOT NULL DEFAULT 0,
                xp INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
                UNIQUE(challenge_id, player_id)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_challenge_attempts_ch ON challenge_attempts(challenge_id)")
        # ---- P2：同步對戰 ----
        # sync_rooms：同步房間（大廳狀態＋規則快照）；sync_players：房內玩家（準備／斷線／離開）；
        # sync_games：一場同步對戰（同一題庫、同一順序、伺服器端狀態機＋每人分數）。
        # last_seen_at 存「毫秒 epoch 的字串」（輪詢時更新，90 秒沒輪詢就不算在要等的人裡）。
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sync_rooms (
                id SERIAL PRIMARY KEY,
                room_code TEXT NOT NULL UNIQUE,
                host_player_id TEXT NOT NULL,
                host_name TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'lobby',
                settings_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
                expires_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sync_players (
                id SERIAL PRIMARY KEY,
                room_code TEXT NOT NULL,
                player_id TEXT NOT NULL,
                name TEXT NOT NULL DEFAULT '',
                ready INTEGER NOT NULL DEFAULT 0,
                joined_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
                last_seen_at TEXT NOT NULL DEFAULT '',
                left_flag INTEGER NOT NULL DEFAULT 0,
                UNIQUE(room_code, player_id)
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sync_games (
                id SERIAL PRIMARY KEY,
                sync_id TEXT NOT NULL UNIQUE,
                room_code TEXT NOT NULL,
                host_player_id TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'countdown',
                settings_json TEXT NOT NULL DEFAULT '{}',
                questions_json TEXT NOT NULL DEFAULT '[]',
                state_json TEXT NOT NULL DEFAULT '{}',
                scores_json TEXT NOT NULL DEFAULT '{}',
                artists TEXT NOT NULL DEFAULT '',
                categories TEXT NOT NULL DEFAULT '',
                era TEXT NOT NULL DEFAULT '',
                year_ranges TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
                expires_at TEXT NOT NULL,
                finished_at TEXT,
                finished_result_json TEXT
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sync_players_room ON sync_players(room_code)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sync_games_room ON sync_games(room_code)")
        for col, ddl in [
            ("scope_key", "ALTER TABLE scores ADD COLUMN IF NOT EXISTS scope_key TEXT NOT NULL DEFAULT ''"),
            ("player_id", "ALTER TABLE scores ADD COLUMN IF NOT EXISTS player_id TEXT NOT NULL DEFAULT ''"),
            ("verified", "ALTER TABLE scores ADD COLUMN IF NOT EXISTS verified INTEGER NOT NULL DEFAULT 0"),
            ("difficulty", "ALTER TABLE scores ADD COLUMN IF NOT EXISTS difficulty TEXT NOT NULL DEFAULT ''"),
            ("answer_mode", "ALTER TABLE scores ADD COLUMN IF NOT EXISTS answer_mode TEXT NOT NULL DEFAULT ''"),
            ("question_count", "ALTER TABLE scores ADD COLUMN IF NOT EXISTS question_count INTEGER NOT NULL DEFAULT 0"),
            ("campaign_level", "ALTER TABLE scores ADD COLUMN IF NOT EXISTS campaign_level INTEGER NOT NULL DEFAULT 0"),
            ("game_id", "ALTER TABLE scores ADD COLUMN IF NOT EXISTS game_id TEXT"),
            ("categories", "ALTER TABLE scores ADD COLUMN IF NOT EXISTS categories TEXT NOT NULL DEFAULT ''"),
        ]:
            conn.execute(ddl)
        # P0 收尾：舊局沒有 items_json 時補預設值（各 1 個）；categories 同上。
        conn.execute("ALTER TABLE game_sessions ADD COLUMN IF NOT EXISTS items_json TEXT NOT NULL DEFAULT '{\"half\": 1, \"extend\": 1, \"change\": 1}'")
        conn.execute("ALTER TABLE game_sessions ADD COLUMN IF NOT EXISTS categories TEXT NOT NULL DEFAULT ''")
        conn.execute("ALTER TABLE game_sessions ADD COLUMN IF NOT EXISTS replacements INTEGER NOT NULL DEFAULT 0")
        conn.execute("ALTER TABLE game_sessions ADD COLUMN IF NOT EXISTS challenge_id TEXT NOT NULL DEFAULT ''")
        # P3：玩家累積經驗值（舊玩家從 0 開始，不憑暱稱認領舊經驗值）＋
        # 每局經驗值流水（game_id 唯一約束，同一局只發一次經驗值，是冪等的最後防線）。
        conn.execute("ALTER TABLE players ADD COLUMN IF NOT EXISTS xp INTEGER NOT NULL DEFAULT 0")
        conn.execute("""
            CREATE TABLE IF NOT EXISTS xp_ledger (
                id SERIAL PRIMARY KEY,
                player_id TEXT NOT NULL,
                game_id TEXT NOT NULL UNIQUE,
                mode TEXT NOT NULL DEFAULT '',
                difficulty TEXT NOT NULL DEFAULT 'normal',
                correct INTEGER NOT NULL DEFAULT 0,
                total INTEGER NOT NULL DEFAULT 0,
                xp INTEGER NOT NULL DEFAULT 0,
                xp_total_after INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
            )
        """)
        # P5：每週歌王名人堂（詳見 MIGRATION-P5.md）。已結束的週第一次被查詢時，
        # 把該週冠軍（固定競賽設定：經典・普通・選擇題・全部金曲・全站）寫進來；
        # (week_key, mode, difficulty, answer_mode, scope_key) 唯一，一週只記一次，
        # 之後再查也不會改寫（該週成績已定型，不會再變）。本週冠軍只是暫定，不寫入。
        conn.execute("""
            CREATE TABLE IF NOT EXISTS weekly_champions (
                id SERIAL PRIMARY KEY,
                week_key TEXT NOT NULL,
                week_start TEXT NOT NULL DEFAULT '',
                week_end TEXT NOT NULL DEFAULT '',
                mode TEXT NOT NULL DEFAULT 'classic',
                difficulty TEXT NOT NULL DEFAULT 'normal',
                answer_mode TEXT NOT NULL DEFAULT 'choice',
                scope_key TEXT NOT NULL DEFAULT '',
                champion_player_id TEXT NOT NULL DEFAULT '',
                champion_name TEXT NOT NULL DEFAULT '',
                champion_score INTEGER NOT NULL DEFAULT 0,
                champion_correct INTEGER NOT NULL DEFAULT 0,
                champion_total INTEGER NOT NULL DEFAULT 0,
                score_id INTEGER,
                created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
                UNIQUE(week_key, mode, difficulty, answer_mode, scope_key)
            )
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_weekly_champions_week ON weekly_champions(week_key)")
        _backfill_scope_keys(conn)
        # 一場遊戲只能有一筆正式成績：game_id 唯一約束是 finish 併發的最後防線。
        # NULL 不算重複，舊資料 game_id 都是 NULL，不受影響。
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_scores_game_id ON scores(game_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_token ON sessions(token_hash)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_games_player ON game_sessions(player_id)")
        conn.commit()
        return
    # ---- SQLite ----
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
            categories TEXT NOT NULL DEFAULT '',
            likes INTEGER NOT NULL DEFAULT 0,
            player_id TEXT NOT NULL DEFAULT '',
            verified INTEGER NOT NULL DEFAULT 0,
            difficulty TEXT NOT NULL DEFAULT '',
            answer_mode TEXT NOT NULL DEFAULT '',
            question_count INTEGER NOT NULL DEFAULT 0,
            campaign_level INTEGER NOT NULL DEFAULT 0,
            game_id TEXT,
            scope_key TEXT NOT NULL DEFAULT '',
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
    conn.execute("""
        CREATE TABLE IF NOT EXISTS players (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            player_id TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL DEFAULT '',
            ip_hash TEXT NOT NULL DEFAULT '',
            ua_hash TEXT NOT NULL DEFAULT '',
            account_id TEXT,
            auth_provider TEXT,
            xp INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            player_id TEXT NOT NULL,
            token_hash TEXT NOT NULL UNIQUE,
            ip_hash TEXT NOT NULL DEFAULT '',
            ua_hash TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            last_seen_at TEXT NOT NULL DEFAULT (datetime('now')),
            expires_at TEXT NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS game_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            game_id TEXT NOT NULL UNIQUE,
            player_id TEXT NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            mode TEXT NOT NULL,
            difficulty TEXT NOT NULL DEFAULT 'normal',
            answer_mode TEXT NOT NULL DEFAULT 'choice',
            room TEXT NOT NULL DEFAULT '',
            artist TEXT NOT NULL DEFAULT '',
            era TEXT NOT NULL DEFAULT '',
            campaign_level INTEGER NOT NULL DEFAULT 0,
            categories TEXT NOT NULL DEFAULT '',
            artists TEXT NOT NULL DEFAULT '',
            year_ranges TEXT NOT NULL DEFAULT '',
            count INTEGER NOT NULL DEFAULT 10,
            seed TEXT NOT NULL DEFAULT '',
            sprint INTEGER NOT NULL DEFAULT 0,
            questions_json TEXT NOT NULL DEFAULT '[]',
            answers_json TEXT NOT NULL DEFAULT '{}',
            starts_json TEXT NOT NULL DEFAULT '{}',
            hints_json TEXT NOT NULL DEFAULT '{}',
            items_json TEXT NOT NULL DEFAULT '{"half": 1, "extend": 1, "change": 1}',
            score INTEGER NOT NULL DEFAULT 0,
            correct INTEGER NOT NULL DEFAULT 0,
            combo INTEGER NOT NULL DEFAULT 0,
            max_combo INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            expires_at TEXT NOT NULL,
            finished_at TEXT,
            score_id INTEGER,
            replacements INTEGER NOT NULL DEFAULT 0,
            challenge_id TEXT NOT NULL DEFAULT '',
            finished_result_json TEXT
        )
    """)
    cols = [r[1] for r in conn.execute("PRAGMA table_info(scores)")]
    for col, ddl in [("player_id", "ALTER TABLE scores ADD COLUMN player_id TEXT NOT NULL DEFAULT ''"),
                     ("verified", "ALTER TABLE scores ADD COLUMN verified INTEGER NOT NULL DEFAULT 0"),
                     ("difficulty", "ALTER TABLE scores ADD COLUMN difficulty TEXT NOT NULL DEFAULT ''"),
                     ("answer_mode", "ALTER TABLE scores ADD COLUMN answer_mode TEXT NOT NULL DEFAULT ''"),
                     ("question_count", "ALTER TABLE scores ADD COLUMN question_count INTEGER NOT NULL DEFAULT 0"),
                     ("campaign_level", "ALTER TABLE scores ADD COLUMN campaign_level INTEGER NOT NULL DEFAULT 0"),
                     ("game_id", "ALTER TABLE scores ADD COLUMN game_id TEXT"),
                     ("categories", "ALTER TABLE scores ADD COLUMN categories TEXT NOT NULL DEFAULT ''"),
                     ("scope_key", "ALTER TABLE scores ADD COLUMN scope_key TEXT NOT NULL DEFAULT ''"),
                     ("room", "ALTER TABLE scores ADD COLUMN room TEXT NOT NULL DEFAULT ''"),
                     ("artist", "ALTER TABLE scores ADD COLUMN artist TEXT NOT NULL DEFAULT ''"),
                     ("era", "ALTER TABLE scores ADD COLUMN era TEXT NOT NULL DEFAULT ''"),
                     ("likes", "ALTER TABLE scores ADD COLUMN likes INTEGER NOT NULL DEFAULT 0")]:
        if col not in cols:
            conn.execute(ddl)
    gcols = [r[1] for r in conn.execute("PRAGMA table_info(game_sessions)")]
    if "items_json" not in gcols:
        conn.execute("ALTER TABLE game_sessions ADD COLUMN items_json TEXT NOT NULL DEFAULT '{\"half\": 1, \"extend\": 1, \"change\": 1}'")
    if "replacements" not in gcols:
        conn.execute("ALTER TABLE game_sessions ADD COLUMN replacements INTEGER NOT NULL DEFAULT 0")
    if "challenge_id" not in gcols:
        conn.execute("ALTER TABLE game_sessions ADD COLUMN challenge_id TEXT NOT NULL DEFAULT ''")
    # P4：好友挑戰（SQLite 版，與上面 Postgres 版同結構）。
    conn.execute("""
        CREATE TABLE IF NOT EXISTS challenges (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            challenge_id TEXT NOT NULL UNIQUE,
            origin_game_id TEXT NOT NULL UNIQUE,
            origin_player_id TEXT NOT NULL,
            origin_name TEXT NOT NULL DEFAULT '',
            origin_score INTEGER NOT NULL DEFAULT 0,
            origin_correct INTEGER NOT NULL DEFAULT 0,
            origin_total INTEGER NOT NULL DEFAULT 0,
            mode TEXT NOT NULL,
            difficulty TEXT NOT NULL DEFAULT 'normal',
            answer_mode TEXT NOT NULL DEFAULT 'choice',
            campaign_level INTEGER NOT NULL DEFAULT 1,
            categories TEXT NOT NULL DEFAULT '',
            artists TEXT NOT NULL DEFAULT '',
            artist TEXT NOT NULL DEFAULT '',
            year_ranges TEXT NOT NULL DEFAULT '',
            era TEXT NOT NULL DEFAULT '',
            questions_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS challenge_attempts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            challenge_id TEXT NOT NULL,
            player_id TEXT NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            game_id TEXT NOT NULL UNIQUE,
            score INTEGER NOT NULL DEFAULT 0,
            correct INTEGER NOT NULL DEFAULT 0,
            total INTEGER NOT NULL DEFAULT 0,
            xp INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(challenge_id, player_id)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_challenge_attempts_ch ON challenge_attempts(challenge_id)")
    # P3：players 補 xp 欄位（舊玩家從 0 開始）＋ xp_ledger 流水表（game_id 唯一）。
    pcols = [r[1] for r in conn.execute("PRAGMA table_info(players)")]
    if "xp" not in pcols:
        conn.execute("ALTER TABLE players ADD COLUMN xp INTEGER NOT NULL DEFAULT 0")
    conn.execute("""
        CREATE TABLE IF NOT EXISTS xp_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            player_id TEXT NOT NULL,
            game_id TEXT NOT NULL UNIQUE,
            mode TEXT NOT NULL DEFAULT '',
            difficulty TEXT NOT NULL DEFAULT 'normal',
            correct INTEGER NOT NULL DEFAULT 0,
            total INTEGER NOT NULL DEFAULT 0,
            xp INTEGER NOT NULL DEFAULT 0,
            xp_total_after INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        )
    """)
    # P5：每週歌王名人堂（SQLite 版，與上面 Postgres 版同結構）。
    conn.execute("""
        CREATE TABLE IF NOT EXISTS weekly_champions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            week_key TEXT NOT NULL,
            week_start TEXT NOT NULL DEFAULT '',
            week_end TEXT NOT NULL DEFAULT '',
            mode TEXT NOT NULL DEFAULT 'classic',
            difficulty TEXT NOT NULL DEFAULT 'normal',
            answer_mode TEXT NOT NULL DEFAULT 'choice',
            scope_key TEXT NOT NULL DEFAULT '',
            champion_player_id TEXT NOT NULL DEFAULT '',
            champion_name TEXT NOT NULL DEFAULT '',
            champion_score INTEGER NOT NULL DEFAULT 0,
            champion_correct INTEGER NOT NULL DEFAULT 0,
            champion_total INTEGER NOT NULL DEFAULT 0,
            score_id INTEGER,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            UNIQUE(week_key, mode, difficulty, answer_mode, scope_key)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_weekly_champions_week ON weekly_champions(week_key)")
    # ---- P2：同步對戰（SQLite 版，與上面 Postgres 版同結構）----
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sync_rooms (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            room_code TEXT NOT NULL UNIQUE,
            host_player_id TEXT NOT NULL,
            host_name TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'lobby',
            settings_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            expires_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sync_players (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            room_code TEXT NOT NULL,
            player_id TEXT NOT NULL,
            name TEXT NOT NULL DEFAULT '',
            ready INTEGER NOT NULL DEFAULT 0,
            joined_at TEXT NOT NULL DEFAULT (datetime('now')),
            last_seen_at TEXT NOT NULL DEFAULT '',
            left_flag INTEGER NOT NULL DEFAULT 0,
            UNIQUE(room_code, player_id)
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sync_games (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sync_id TEXT NOT NULL UNIQUE,
            room_code TEXT NOT NULL,
            host_player_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'countdown',
            settings_json TEXT NOT NULL DEFAULT '{}',
            questions_json TEXT NOT NULL DEFAULT '[]',
            state_json TEXT NOT NULL DEFAULT '{}',
            scores_json TEXT NOT NULL DEFAULT '{}',
            artists TEXT NOT NULL DEFAULT '',
            categories TEXT NOT NULL DEFAULT '',
            era TEXT NOT NULL DEFAULT '',
            year_ranges TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            expires_at TEXT NOT NULL,
            finished_at TEXT,
            finished_result_json TEXT
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sync_players_room ON sync_players(room_code)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sync_games_room ON sync_games(room_code)")
    _backfill_scope_keys(conn)
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_scores_game_id ON scores(game_id)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_token ON sessions(token_hash)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_games_player ON game_sessions(player_id)")
    conn.commit()


def _verify_session(conn, player_id, token, ip, ua):
    """驗證 player_id + session token 是否配對、未撤銷、未過期。
    通過時順延有效期 90 天（滑動有效期）並更新 last_seen；不通過回 None。
    注意：token 被偷走仍可冒用，這是無密碼架構的固有限制，不是登入驗證。"""
    if not _is_uuid(player_id) or not isinstance(token, str) or not TOKEN_HEX_RE.match(token):
        return None
    row = conn.execute(
        "SELECT id, player_id, expires_at, revoked FROM sessions WHERE token_hash = ?",
        (_sha256(token),)).fetchone()
    if not row or row["player_id"] != player_id or row["revoked"]:
        return None
    if (row["expires_at"] or "") < _utcnow_str():
        return None
    now = _utcnow_str()
    try:
        from datetime import timedelta as _td
        new_exp = (datetime.now(timezone.utc) + timedelta(seconds=SESSION_TTL_SECONDS)).strftime("%Y-%m-%d %H:%M:%S")
        conn.execute("UPDATE sessions SET last_seen_at = ?, expires_at = ? WHERE id = ?",
                     (now, new_exp, row["id"]))
        conn.commit()
    except Exception:
        pass
    return row


def _load_game(conn, game_id):
    if not isinstance(game_id, str) or not game_id:
        return None
    row = conn.execute("SELECT * FROM game_sessions WHERE game_id = ?", (game_id,)).fetchone()
    return dict(row) if row else None


def _game_questions(game):
    try:
        return json.loads(game.get("questions_json") or "[]")
    except Exception:
        return []


def _game_answers(game):
    try:
        return json.loads(game.get("answers_json") or "{}")
    except Exception:
        return {}


def _public_question(q, reveal_artwork=False):
    """回傳給前端的題目：只有作答需要的欄位，絕對沒有正確答案 title/artist。
    選項用 option_id 識別（隨機 UUID），前端不再用歌名比對答案。
    P0 收尾：作答前不回傳 artworkUrl（封面可能印有歌名），只在該題答完後
    由 answer 回應或續玩時（該題已答過）才回傳真實封面；前端作答前統一顯示黑膠 ♪。"""
    out = {
        "question_id": q["question_id"],
        "previewUrl": q["previewUrl"],
        "year": q.get("year"),
        "event": q.get("event", "none"),
        "options": [{"option_id": o["option_id"], "title": o["title"],
                     "artist": o["artist"], "year": o["year"]} for o in q["options"]],
    }
    if reveal_artwork:
        out["artworkUrl"] = q.get("artworkUrl", "")
    return out


def _game_items(game):
    """本局道具剩餘次數（伺服器端唯一真相）：刪一半 half／免費延長 extend／換一首 change，
    每局各 1 個；寶箱題答對時伺服器會再加 1 個。舊局（P0 部署前建立的）沒有 items_json 時預設各 1 個。"""
    try:
        items = json.loads(game.get("items_json") or "{}")
    except Exception:
        items = {}
    return {"half": int(items.get("half", 1)), "extend": int(items.get("extend", 1)),
            "change": int(items.get("change", 1))}


def _claim_item(conn, game, item):
    """原子扣道具：用 items_json 舊值比對（樂觀鎖）搶扣 1 次。
    搶到的回 (new_items, True)，搶不到（已用完或併發輸了）回 (None, False)。
    呼叫方在全部寫入完成後再一次 commit，不要在中間 commit。"""
    items = _game_items(game)
    if items.get(item, 0) <= 0:
        return None, False
    new_items = dict(items)
    new_items[item] -= 1
    old_json = game.get("items_json") or "{}"
    cur = conn.execute(
        "UPDATE game_sessions SET items_json = ? WHERE game_id = ? AND items_json = ? AND status = 'active'",
        (json.dumps(new_items), game["game_id"], old_json))
    if cur.rowcount != 1:
        return None, False
    return new_items, True


def _public_game(game):
    qs = _game_questions(game)
    answers = _game_answers(game)
    return {
        "ok": True,
        "game_id": game["game_id"],
        "mode": game["mode"],
        "difficulty": game["difficulty"],
        "answer_mode": game["answer_mode"],
        "room": game["room"],
        "campaign_level": game["campaign_level"],
        "count": game["count"],
        "status": game["status"],
        "score": game["score"],
        "correct": game["correct"],
        "combo": game["combo"],
        "max_combo": game["max_combo"],
        "next_index": len(answers),
        "scope_key": _scope_key_from_game(game),
        "challenge_id": game.get("challenge_id") or "",
        "lives": _lives_for(game["mode"], game["correct"], len(answers)),
        "items": _game_items(game),
        # 封面只給已答過的題目：續玩時已答題目可顯示封面，未答的仍不顯示。
        "questions": [_public_question(q, reveal_artwork=(q["question_id"] in answers)) for q in qs],
        "answers": {qid: {"picked": a.get("picked", ""), "right": a.get("right", False),
                          "gained": a.get("gained", 0), "secs": a.get("secs", 0),
                          "title": a.get("title", ""), "artist": a.get("artist", "")}
                    for qid, a in answers.items()},
        "expires_at": game["expires_at"],
    }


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
            _ensure_init(pg, True)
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


def _maybe_backfill_scope_keys(conn):
    """P1 防線：啟動遷移（_init_db）只在進程第一次連線時補 scope_key；
    若有舊列是之後才寫入、或遷移時還沒補到（例如直接用 SQL 插的舊成績），
    這裡在每次取連線時檢查一次，有空的才補填（平時只有一條 LIMIT 1 查詢，
    榜很小，成本可忽略），保證舊成績不會因為 scope_key 留空而在榜上消失。"""
    try:
        row = conn.execute("SELECT 1 FROM scores WHERE scope_key = '' LIMIT 1").fetchone()
    except Exception:
        return
    if row:
        _backfill_scope_keys(conn)


def get_db():
    pg = _try_pg_conn()
    if pg is not None:
        _maybe_backfill_scope_keys(pg)
        return pg
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    _ensure_init(conn, False)
    _maybe_backfill_scope_keys(conn)
    return conn


def check_rate_limit(ip, scope="default", max_n=RATE_LIMIT_MAX, window=RATE_LIMIT_WINDOW):
    """依端點分桶限速：開局 10/分鐘、作答 120/分鐘（衝分賽一局 10 題，連玩多局也夠）、
    結算等其他遊戲操作 20/分鐘、回報 30/分鐘。同一 IP（例如同一家 Wi-Fi）多人玩也不會互相卡死。"""
    now = time.time()
    key = (scope, ip)
    stamps = [t for t in _submits.get(key, []) if now - t < window]
    if len(stamps) >= max_n:
        _submits[key] = stamps
        return False
    stamps.append(now)
    _submits[key] = stamps
    return True


def taipei_today_start_utc():
    now_taipei = datetime.now(TAIPEI)
    start_taipei = now_taipei.replace(hour=0, minute=0, second=0, microsecond=0)
    return start_taipei.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


# ---- P5：個人數據與每週歌王（詳見 MIGRATION-P5.md）----
# 每週 = 台北時間週一 00:00 到下週一 00:00（ISO 週，週一是一週的第一天）。
# 週 key 是 ISO 週 "YYYY-Www"（例如 2026-12-07 那週是 2026-W50）。
# 每週競賽固定設定：經典・普通・選擇題・全部金曲・全站（跟排行榜預設同一張榜），
# 每人只取最佳一局（先比答對率、再比總分，同分取最早），所以冠軍比的是實力、
# 不是誰玩最多局；每週結束（下週一 00:00 台北時間）就結算，不清除歷史成就。
WEEK_RE = re.compile(r"^(\d{4})-W(\d{2})$")
WEEKLY_MODE = "classic"
WEEKLY_DIFFICULTY = "normal"
WEEKLY_ANSWER_MODE = "choice"


def _taipei_monday(d):
    """某個台北日期所在週的週一（date）。"""
    return d - timedelta(days=d.weekday())


def _week_key_of_monday(monday):
    iso = monday.isocalendar()
    return "%04d-W%02d" % (iso.year, iso.week)


def _utc_str(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _week_range(week_param):
    """解析 week 參數（"YYYY-Www"，不傳就是本週）。
    回傳 (info_dict, error_or_None)；info 有 week、week_start（週一日期）、
    week_end、start_utc、end_utc（UTC 字串，scores.created_at 就是 UTC）、
    is_current、is_past。未來的週回錯誤（還沒開始，不能看）。"""
    now_tp = datetime.now(TAIPEI)
    cur_monday = _taipei_monday(now_tp.date())
    if not week_param:
        monday = cur_monday
    else:
        m = WEEK_RE.match(str(week_param).strip())
        if not m:
            return None, "week 格式不正確，請用 YYYY-Www，例如 2026-W50。"
        try:
            monday = date.fromisocalendar(int(m.group(1)), int(m.group(2)), 1)
        except Exception:
            return None, "week 不正確，沒有這一週。"
    if monday > cur_monday:
        return None, "這一週還沒開始。"
    start_tp = datetime(monday.year, monday.month, monday.day, tzinfo=TAIPEI)
    end_tp = start_tp + timedelta(days=7)
    return {"week": _week_key_of_monday(monday), "week_start": monday.isoformat(),
            "week_end": (monday + timedelta(days=7)).isoformat(),
            "start_utc": _utc_str(start_tp), "end_utc": _utc_str(end_tp),
            "is_current": monday == cur_monday, "is_past": end_tp <= now_tp}, None


def _parse_utc_created(s):
    """scores.created_at（UTC 字串）轉成台北時間的 datetime，轉不動回 None。"""
    try:
        return datetime.strptime(str(s or "")[:19], "%Y-%m-%d %H:%M:%S").replace(
            tzinfo=timezone.utc).astimezone(TAIPEI)
    except Exception:
        return None


def _player_stats(conn, player_id):
    """P5：個人數據。只用 scores 表 verified=1（伺服器驗證過）的成績、
    按 player_id 彙總；舊版未驗證成績（verified=0）不算，闖關／複習本來就
    不寫榜、也不在這裡（闖關有經驗值但無成績，見限制）。
    算法（公開寫在頁面與 MIGRATION-P5.md）：
    - 場次＝verified 成績筆數；答對率＝總答對 ÷ 總題數（加權平均，不是每局
      答對率再平均）；最高分＝MAX(score)；平均分＝AVG(score)（四捨五入到小數 1 位）。
    - 擅長歌手／類別：該歌手／類別至少玩過 3 局才列入，先比答對率、再比局數，
      各取前 3 名（局數太少時 100% 沒有參考價值，所以設 3 局門檻）。
      歌手只看 scores.artist 有值的那局（單一歌手局才填）；類別看 scores.categories
      拆開後的每一項（'all' 不算一類，複選局同時計入每個選到的類別）。
    - 歷史成績：最近 20 局（新到舊），含模式、答對率、分數、台北日期。
    - 進步趨勢：最近 8 個台北週（週一到週日），每週局數、每週平均答對率
      （該週總答對 ÷ 該週總題數）、每週平均分；沒玩的週補 0 局（不跳過，
      趨勢才看得出中斷）；trend_change 拿最近兩個「有玩」的週比較
      （答對率差幾個百分點、分數差幾分）。"""
    rows = conn.execute(
        "SELECT id, name, score, correct, total, mode, difficulty, answer_mode, "
        "artist, era, categories, created_at FROM scores "
        "WHERE player_id = ? AND verified = 1 ORDER BY created_at DESC, id DESC",
        (player_id,)).fetchall()
    games = [dict(r) for r in rows]
    total_correct = sum(g["correct"] for g in games)
    total_q = sum(g["total"] for g in games)
    best = max(games, key=lambda g: (g["score"], -g["id"])) if games else None
    by_mode = {}
    for g in games:
        e = by_mode.setdefault(g["mode"], {"mode": g["mode"], "games": 0,
                                           "correct": 0, "total": 0, "best": 0,
                                           "score_sum": 0})
        e["games"] += 1
        e["correct"] += int(g["correct"])
        e["total"] += int(g["total"])
        e["best"] = max(e["best"], int(g["score"]))
        e["score_sum"] += int(g["score"])
    mode_list = []
    for e in sorted(by_mode.values(), key=lambda x: -x["games"]):
        mode_list.append({"mode": e["mode"], "games": e["games"],
                          "accuracy": round(100.0 * e["correct"] / e["total"], 1) if e["total"] else 0,
                          "best": e["best"],
                          "avg_score": round(e["score_sum"] / e["games"], 1)})

    def _top_by(group_key, min_games):
        agg = {}
        for g in games:
            keys = group_key(g)
            for k in keys:
                e = agg.setdefault(k, {"games": 0, "correct": 0, "total": 0, "best": 0})
                e["games"] += 1
                e["correct"] += int(g["correct"])
                e["total"] += int(g["total"])
                e["best"] = max(e["best"], int(g["score"]))
        out = []
        for k, e in agg.items():
            if e["games"] < min_games or not e["total"]:
                continue
            out.append({"name": k, "games": e["games"],
                        "accuracy": round(100.0 * e["correct"] / e["total"], 1),
                        "best": e["best"]})
        out.sort(key=lambda x: (-x["accuracy"], -x["games"], x["name"]))
        return out[:3]

    top_artists = _top_by(lambda g: [g["artist"]] if g.get("artist") else [], 3)
    top_cats = _top_by(
        lambda g: [c for c in (g.get("categories") or "").split(",") if c and c != "all"], 3)
    history = []
    for g in games[:20]:
        tp = _parse_utc_created(g.get("created_at"))
        history.append({"id": g["id"], "score": int(g["score"]),
                        "correct": int(g["correct"]), "total": int(g["total"]),
                        "accuracy": round(100.0 * g["correct"] / g["total"], 1) if g["total"] else 0,
                        "mode": g["mode"], "difficulty": g.get("difficulty") or "",
                        "answer_mode": g.get("answer_mode") or "",
                        "date": tp.strftime("%Y-%m-%d") if tp else (g.get("created_at") or "")[:10]})
    # 進步趨勢：最近 8 個台北週（含本週），週一為一週開頭。
    now_tp = datetime.now(TAIPEI)
    mondays = [_taipei_monday(now_tp.date()) - timedelta(days=7 * i) for i in range(7, -1, -1)]
    trend = []
    for mon in mondays:
        gs = [g for g in games
              if (lambda tp: tp and _taipei_monday(tp.date()) == mon)(_parse_utc_created(g.get("created_at")))]
        c = sum(g["correct"] for g in gs)
        t = sum(g["total"] for g in gs)
        trend.append({"week": _week_key_of_monday(mon), "week_start": mon.isoformat(),
                      "games": len(gs),
                      "accuracy": round(100.0 * c / t, 1) if t else 0,
                      "avg_score": round(sum(g["score"] for g in gs) / len(gs), 1) if gs else 0})
    played = [w for w in trend if w["games"]]
    change = None
    if len(played) >= 2:
        cur, prev = played[-1], played[-2]
        change = {"week": cur["week"], "prev_week": prev["week"],
                  "accuracy_change": round(cur["accuracy"] - prev["accuracy"], 1),
                  "score_change": round(cur["avg_score"] - prev["avg_score"], 1)}
    return {"games": len(games), "total_correct": total_correct, "total_questions": total_q,
            "accuracy": round(100.0 * total_correct / total_q, 1) if total_q else 0,
            "best_score": int(best["score"]) if best else 0,
            "avg_score": round(sum(g["score"] for g in games) / len(games), 1) if games else 0,
            "best_game": ({"id": best["id"], "score": int(best["score"]),
                           "correct": int(best["correct"]), "total": int(best["total"]),
                           "mode": best["mode"],
                           "date": (history and next((h["date"] for h in history if h["id"] == best["id"]), "")) or ""}
                          if best else None),
            "by_mode": mode_list, "top_artists": top_artists,
            "top_categories": top_cats, "history": history,
            "trend": trend, "trend_change": change}


def _weekly_board(conn, info, mode, difficulty, answer_mode, scope_where, scope_params,
                  room, qc):
    """P5：某一週的榜。只看 verified=1、該週內（台北週一 00:00–下週一 00:00，
    換算成 UTC 比對 created_at）的成績；每人只取最佳一局（_dedup_board，
    排序先比答對率、再比總分，同分取最早——跟排行榜同一規則）。"""
    where = ["verified = 1", "created_at >= ?", "created_at < ?"]
    params = [info["start_utc"], info["end_utc"]]
    if mode:
        where.append("mode = ?")
        params.append(mode)
    if qc is not None:
        where.append("question_count = ?")
        params.append(qc)
    if difficulty:
        where.append("difficulty = ?")
        params.append(difficulty)
    if answer_mode:
        where.append("answer_mode = ?")
        params.append(answer_mode)
    if scope_where:
        where.append(scope_where)
        params.extend(scope_params)
    if room:
        where.append("room = ?")
        params.append(room)
    elif mode != "sync":
        where.append("room = ''")
    sql = ("SELECT " + SCORE_COLS + " FROM scores WHERE " + " AND ".join(where) +
           " ORDER BY" + _board_order_sql(mode))
    rows = conn.execute(sql, params).fetchall()
    return _dedup_board(rows)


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
            "trackId": t.get("trackId"),
            "title": t["trackName"],
            "artist": t["artistName"],
            "collectionName": t.get("collectionName") or "",
            "year": year,
            "previewUrl": t["previewUrl"],
            "artworkUrl": (t.get("artworkUrl100") or "").replace("100x100bb", "600x600bb"),
        })
    _ITUNES_CACHE[artist] = (now, list(out))
    return out


# ---- P1：題庫去重與版本過濾 ----
# iTunes Search API 回傳的欄位裡沒有「是不是演唱會版／翻唱版」的旗標
# （欄位只有 trackId/trackName/artistName/collectionName/releaseDate/previewUrl
# 等，見 MIGRATION-P1.md），只能從 trackName＋collectionName 的文字判斷。
_VERSION_WORDS = ["live", "concert", "remix", "instrumental", "karaoke",
                  "acoustic", "unplugged", "demo", "medley", "version"]
_VERSION_CN = ["演唱會", "翻唱", "伴奏", "卡拉", "純音樂", "組曲", "串燒",
               "現場版", "現場錄音"]
_VERSION_RE = re.compile(r"(?<![a-z])(" + "|".join(_VERSION_WORDS) + r")(?![a-z])", re.I)


def _version_filter_reason(t):
    """回傳過濾原因（字串），不用過濾回 None。
    檢查 trackName＋collectionName：中文關鍵字用子字串、英文用「前後不是英文字母」
    的比對（避免把 'Alive' 誤判成 live）。括號備註裡的 version/live/remix 等也算。
    注意：'(國)'/'(粵)' 這種語言標記不算版本，不會被過濾，改由 _base_title 去重合併；
    專輯名是演唱會、但歌名本身乾淨的曲子也可能被誤濾，見 MIGRATION-P1.md 限制，
    歌太少時會放寬過濾（build_questions 的後備做法）。"""
    text = f"{t.get('title') or ''} {t.get('collectionName') or ''}"
    low = text.casefold()
    for kw in _VERSION_CN:
        if kw in low:
            return kw
    if _VERSION_RE.search(low):
        return _VERSION_RE.search(low).group(1).lower()
    return None


def _base_title(title):
    """歌名去括號／feat. 後的「本體」：同一首歌不同版本要合併成一首。
    例如 '珊瑚海 (feat. 梁心頤)'→'珊瑚海'、'愛情轉移 (國)'→'愛情轉移'、
    'K歌之王 AIR (Night Version)'→'K歌之王 AIR'。"""
    s = str(title or "")
    prev = None
    while s != prev:
        prev = s
        s = re.sub(r"\s*[\(\[\uff08][^\(\)\[\]（）]*[\)\]\uff09]\s*$", "", s)
    s = re.sub(r"\s*(feat\.?|ft\.?|with)\b.*$", "", s, flags=re.I)
    s = unicodedata.normalize("NFKC", s)
    s = "".join(ch for ch in s if not ch.isspace() and unicodedata.category(ch)[0] != "P")
    return s.lower()


def _main_artist(artist_name):
    """主要歌手：合唱／feat. 只取第一位（例如 '周杰倫 & 派偉俊'→'周杰倫'）。"""
    first = re.split(r"[,\u3001\uff0f/&+]", str(artist_name or ""))[0]
    first = re.split(r"\b(?:feat\.?|ft\.?|with)\b", first, flags=re.I)[0]
    return _norm_artist(first)


def _dedup_tracks(tracks):
    """去重規則（P1）：
    1. 同一 trackId 只留一筆（同一首歌被兩個歌手搜尋都抓到時，例如合唱曲）。
    2. 同一主要歌手＋同一本體歌名只留一首（同一首歌不同專輯／不同版本，例如
       錄音室版與 Live 版、'(國)' 與原版）；優先留歌名乾淨、沒有括號備註的那筆，
       再依 iTunes 回傳順序（通常是熱門順序）。
    3. 同一歌名、不同主要歌手是不同首歌，分開留（例如不同歌手都唱過的同名歌）。
    回傳去重後的清單。"""
    by_id = {}
    for t in tracks:
        tid = t.get("trackId")
        if tid is not None:
            by_id.setdefault(tid, t)
        else:
            by_id.setdefault(("no-id", t.get("title"), t.get("artist")), t)
    best = {}
    order = []
    for t in by_id.values():
        key = (_main_artist(t.get("artist")), _base_title(t.get("title")))
        if key not in best:
            best[key] = t
            order.append(key)
            continue
        cur = best[key]
        # 歌名乾淨（本體＝全名，沒被括號／feat. 削掉東西）的優先
        cur_clean = _base_title(cur.get("title")) == "".join(
            ch for ch in unicodedata.normalize("NFKC", str(cur.get("title") or ""))
            if not ch.isspace() and unicodedata.category(ch)[0] != "P").lower()
        new_clean = _base_title(t.get("title")) == "".join(
            ch for ch in unicodedata.normalize("NFKC", str(t.get("title") or ""))
            if not ch.isspace() and unicodedata.category(ch)[0] != "P").lower()
        if new_clean and not cur_clean:
            best[key] = t
    return [best[k] for k in order]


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
    # P1 去重＋版本過濾：先用 trackId／本體歌名去重，再濾掉演唱會／翻唱／伴奏版，
    # 最後才按年代篩選。過濾掉的曲子不進題庫（同一局也不會重複出現同一首歌，
    # 因為 picked 是從去重後的 uniq 裡抽的，trackId 一定唯一）。
    def _year_ok(t):
        y = t.get("year")
        if not y:
            return True
        if year_ranges:
            # 年代複選是不連續的區間聯集，不能只用一個 min–max
            return any(lo <= y <= hi for lo, hi in year_ranges)
        if year_min and y < year_min:
            return False
        if year_max and y > year_max:
            return False
        return True

    deduped = _dedup_tracks(tracks)
    filtered_out = [t for t in deduped if _version_filter_reason(t)]
    kept = [t for t in deduped if not _version_filter_reason(t)]
    uniq = [t for t in kept if _year_ok(t)]
    relaxed = False
    if len(uniq) < 4:
        # 後備做法：過濾後歌太少時放寬過濾（只做 trackId／本體歌名去重，
        # 不濾版本），寧可出演唱會版也不要開不了局；還是少於 4 首才報錯。
        uniq_relaxed = [t for t in deduped if _year_ok(t)]
        if len(uniq_relaxed) > len(uniq):
            uniq = uniq_relaxed
            relaxed = True
    if len(uniq) < 4:
        raise ValueError("抓到的歌曲太少，請檢查網路或換個範圍再試。")
    rng.shuffle(uniq)
    picked = uniq[:count]
    # 同一局不重複：picked 來自去重後的 uniq，trackId 一定唯一
    assert len({t.get("trackId") or t["title"] for t in picked}) == len(picked)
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
            "trackId": t.get("trackId"),
            "title": t["title"], "artist": t["artist"], "year": t["year"],
            "previewUrl": t["previewUrl"], "artworkUrl": t["artworkUrl"],
            "options": options, "event": event,
        })
    return {"questions": questions, "poolSize": len(uniq),
            "filtered_out": len(filtered_out), "relaxed_filter": relaxed}



def _post_json(handler):
    """讀 POST JSON body，格式不對就回 400 並回 None。"""
    try:
        length = int(handler.headers.get("Content-Length", 0))
        raw = handler.rfile.read(length) if length else b"{}"
        data = json.loads(raw.decode("utf-8")) if raw else {}
    except Exception:
        handler.send_error_json(400, "送來的資料不是正確的 JSON 格式。")
        return None
    if not isinstance(data, dict):
        handler.send_error_json(400, "送來的資料格式不正確。")
        return None
    return data


def _check_session_issuance(ip):
    """新身分簽發限速：同一 IP 每小時最多 10 個，避免有人狂刷玩家 ID。"""
    now = time.time()
    stamps = [t for t in _session_issued.get(ip, []) if now - t < 3600]
    if len(stamps) >= 10:
        _session_issued[ip] = stamps
        return False
    stamps.append(now)
    _session_issued[ip] = stamps
    return True


def _board_order_sql(mode):
    """各模式排名規則：生存先比答對題數、闖關先比最高通關關卡、
    其他先比答對率；再比總分，同分取最早那局。"""
    if mode == "survival":
        return " correct DESC, score DESC, created_at ASC, id ASC"
    if mode == "campaign":
        return " campaign_level DESC, score DESC, created_at ASC, id ASC"
    return (" (CASE WHEN total > 0 THEN correct * 1.0 / total ELSE 0 END) DESC,"
            " score DESC, created_at ASC, id ASC")


SCORE_COLS = ("id, name, score, correct, total, mode, room, artist, era, categories, likes, "
              "player_id, verified, difficulty, answer_mode, question_count, "
              "campaign_level, game_id, scope_key, created_at")


def _categories_where(categories):
    """P0 收尾的舊篩選（LIKE 比對）已由 P1 的 scope_key 完全比對取代，
    保留這個名字只是避免舊的呼叫漏改時直接炸掉——實際篩選請用 _scope_where。
    單一類別傳進來時，回傳該單一類別的完整組合鍵條件。"""
    if not categories:
        return None, []
    return _scope_where("", "", "", categories, "", "any")[:2]


def _dedup_board(rows):
    """去重：有 player_id 的認 player_id（同一玩家只留最高分那局），
    舊資料 player_id 為空的才退回認暱稱。"""
    result, seen = [], set()
    for row in rows:
        row = dict(row)
        key = ("pid:" + row["player_id"]) if row.get("player_id") else ("name:" + row["name"])
        if key in seen:
            continue
        seen.add(key)
        item = dict(row)
        item["rank"] = len(result) + 1
        result.append(item)
    return result


def _parse_question_count(raw, mode):
    """P2 結案：同步榜依題數分開。question_count 只接受 5／10／15／20；
    mode=sync 且沒傳時預設 10（與同步房間預設題數一致），其他模式沒傳時不過濾。
    回傳 (題數或 None, 錯誤訊息或 None)。"""
    if raw:
        try:
            qc = int(raw)
        except ValueError:
            return None, "question_count 只能是 5、10、15 或 20。"
        if qc not in (5, 10, 15, 20):
            return None, "question_count 只能是 5、10、15 或 20。"
        return qc, None
    if mode == "sync":
        return 10, None
    return None, None


def _build_game_questions(mode, categories, artists, year_ranges, count, seed, review_items):
    """出題並做成伺服器端保存的題目結構（帶正確答案，只存伺服器端，絕不回傳前端）。
    每題、每個選項都有隨機 UUID 當 ID，前端用 option_id 作答，不用歌名比對。"""
    if mode == "review":
        # 複習：題目是玩家自己的錯題本，答案本來就是玩家已知的；
        # 伺服器只拿它來判分、不寫入排行榜。選項從錯題歌名裡出。
        items = review_items
        titles = [w["title"] for w in items]
        by_title = {w["title"]: w for w in items}
        questions = []
        for w in items:
            distract = [t for t in titles if t != w["title"]]
            rng = random.Random()
            rng.shuffle(distract)
            opts = [w] + [by_title[t] for t in distract[:3]]
            rng.shuffle(opts)
            questions.append({
                "question_id": uuid.uuid4().hex,
                "title": w["title"], "artist": w["artist"], "year": w.get("year"),
                "previewUrl": w.get("previewUrl", ""), "artworkUrl": w.get("artworkUrl", ""),
                "event": "none",
                "options": [{"option_id": uuid.uuid4().hex, "title": o["title"],
                             "artist": o["artist"], "year": o.get("year")} for o in opts],
            })
        return questions
    data = build_questions(categories, artists, None, None, count, seed, mode, year_ranges or None)
    return [_make_server_question(q) for q in data["questions"]]


def _make_server_question(q):
    """把 build_questions 出的一題包成伺服器端保存的題目（含正確答案與 trackId，
    只存伺服器端，絕不回傳前端；trackId 用來換題時避開本局已出過的歌）。"""
    return {
        "question_id": uuid.uuid4().hex,
        "trackId": q.get("trackId"),
        "title": q["title"], "artist": q["artist"], "year": q["year"],
        "previewUrl": q["previewUrl"], "artworkUrl": q["artworkUrl"],
        "event": q.get("event", "none"),
        "options": [{"option_id": uuid.uuid4().hex, "title": o["title"],
                     "artist": o["artist"], "year": o["year"]} for o in q["options"]],
    }


def _fetch_replacement_question(game):
    """P1：為換題抓一首本局還沒出過的新歌（trackId 與歌名本體都避開）。
    回傳 _make_server_question 包好的題目，抓不到（iTunes 連不上／池子沒新歌）回 None。
    換題走伺服器、題目順序寫回 game_sessions，玩家不能靠重新整理刷題。"""
    questions = _game_questions(game)
    used_ids = {q.get("trackId") for q in questions if q.get("trackId")}
    used_titles = {_base_title(q.get("title")) for q in questions}
    cats = [c for c in (game.get("categories") or "").split(",") if c] or ["all"]
    arts = [a for a in (game.get("artists") or "").split(",") if a]
    yr = []
    for part in (game.get("year_ranges") or "").split(","):
        if "-" in part:
            try:
                lo, hi = part.split("-", 1)
                yr.append((int(lo), int(hi)))
            except Exception:
                pass
    try:
        data = build_questions(cats, arts, None, None, 10, None, game["mode"], yr or None)
    except Exception:
        return None
    for raw in data["questions"]:
        if raw.get("trackId") in used_ids:
            continue
        if _base_title(raw.get("title")) in used_titles:
            continue
        return _make_server_question(raw)
    return None


def _sync_now_ms():
    return int(time.time() * 1000)


def _sync_check_rate(player_id, scope, max_n, window=60):
    """同步對戰限速：按玩家 ID 算，不按 IP（同一 Wi-Fi 的多人共用 IP）。"""
    now = time.time()
    key = ("sync:" + scope, player_id)
    stamps = [t for t in _submits.get(key, []) if now - t < window]
    if len(stamps) >= max_n:
        _submits[key] = stamps
        return False
    stamps.append(now)
    _submits[key] = stamps
    return True


def _sync_gen_code(conn):
    """產生一個沒被佔用的 4 碼同步房號（跟非同步房間是不同的表，不會互撞也互不影響）。"""
    for _ in range(20):
        code = "".join(secrets.choice(_SYNC_ROOM_CHARS) for _ in range(4))
        row = conn.execute("SELECT room_code FROM sync_rooms WHERE room_code = ?", (code,)).fetchone()
        if not row:
            return code
    return None


def _sync_load_room(conn, code):
    if not isinstance(code, str) or not ROOM_RE.match(code or ""):
        return None
    row = conn.execute("SELECT * FROM sync_rooms WHERE room_code = ?", (code,)).fetchone()
    return dict(row) if row else None


def _sync_load_game(conn, sync_id):
    if not isinstance(sync_id, str) or not sync_id:
        return None
    row = conn.execute("SELECT * FROM sync_games WHERE sync_id = ?", (sync_id,)).fetchone()
    return dict(row) if row else None


def _sync_players(conn, room_code):
    rows = conn.execute(
        "SELECT * FROM sync_players WHERE room_code = ? ORDER BY joined_at ASC, id ASC",
        (room_code,)).fetchall()
    return [dict(r) for r in rows]


def _sync_settings(game):
    try:
        return json.loads(game.get("settings_json") or "{}")
    except Exception:
        return {}


def _sync_state(game):
    try:
        return json.loads(game.get("state_json") or "{}")
    except Exception:
        return {}


def _sync_scores(game):
    try:
        return json.loads(game.get("scores_json") or "{}")
    except Exception:
        return {}


def _sync_new_entry(name):
    return {"name": name, "score": 0, "correct": 0, "combo": 0, "max_combo": 0,
            "left": 0, "answers": {}}


def _sync_recompute(entry, questions):
    """用剩餘的作答紀錄重算一位玩家的分數／答對數／連擊（統一換題作廢舊題答案時用）。
    規則與單人相同：答對加分（地獄答錯 −200，總分每步不低於 0），答錯連擊歸 0。"""
    score, correct, combo, max_combo = 0, 0, 0, 0
    for q in questions:
        a = (entry.get("answers") or {}).get(q["question_id"])
        if not a:
            continue
        if a.get("right"):
            score = max(0, score + int(a.get("gained") or 0))
            correct += 1
            combo += 1
            max_combo = max(max_combo, combo)
        else:
            combo = 0
            if int(a.get("gained") or 0) < 0:
                score = max(0, score + int(a.get("gained") or 0))
    entry["score"] = score
    entry["correct"] = correct
    entry["combo"] = combo
    entry["max_combo"] = max_combo
    return entry


def _sync_active_players(players, now_ms):
    """還在等的人：已加入、沒離開、90 秒內有輪詢。斷線太久的人不卡住整房，
    但截止時間一到還是會公布，不會無限等。"""
    out = []
    for p in players:
        if p.get("left_flag"):
            continue
        try:
            last = int(p.get("last_seen_at") or 0)
        except Exception:
            last = 0
        if now_ms - last <= SYNC_PLAYER_TIMEOUT_MS:
            out.append(p)
    return out


def _sync_standings(scores):
    """即時排名：先比總分、再比答對數（同步局題數相同，總分就是主要比較）。"""
    rows = []
    for pid, e in (scores or {}).items():
        rows.append({"player_id": pid, "name": e.get("name", ""), "score": e.get("score", 0),
                     "correct": e.get("correct", 0), "left": bool(e.get("left"))})
    rows.sort(key=lambda r: (-r["score"], -r["correct"], r["name"]))
    for i, r in enumerate(rows):
        r["rank"] = i + 1
    return rows


def _sync_save_game(conn, game, state, scores, status=None, finished_at=None, finished_result=None):
    """把 tick／作答後的狀態寫回 sync_games（呼叫方需已持有 _SYNC_LOCK）。"""
    conn.execute(
        "UPDATE sync_games SET state_json = ?, scores_json = ?, status = ?, "
        "finished_at = ?, finished_result_json = ? WHERE sync_id = ?",
        (json.dumps(state, ensure_ascii=False), json.dumps(scores, ensure_ascii=False),
         status if status is not None else game["status"],
         finished_at if finished_at is not None else game.get("finished_at"),
         json.dumps(finished_result, ensure_ascii=False) if finished_result is not None else game.get("finished_result_json"),
         game["sync_id"]))
    conn.commit()


def _sync_write_scores(conn, game, state, scores):
    """結算寫入排行榜：每位至少答過 1 題的玩家各一筆，mode='sync'（獨立同步榜）。
    只寫一次（scores_written 旗標）；game_id 用 sync_id＋player_id，唯一約束是最後防線。
    P3：同時發每位玩家的經驗值（模式 sync、難度取房主設定，同一 game_id 只發一次，
    見 _award_xp）。回傳 (score_ids, xp_map)，xp_map 以 player_id 為鍵。"""
    if state.get("scores_written"):
        return {}, {}
    settings = _sync_settings(game)
    questions = _game_questions(game)
    total = len(questions) - len(state.get("skipped") or [])
    scope_key = _scope_key_from_game({
        "artists": game.get("artists") or "", "categories": game.get("categories") or "",
        "era": game.get("era") or "", "year_ranges": game.get("year_ranges") or ""})
    out = {}
    xp_map = {}
    for pid, e in (scores or {}).items():
        if not (e.get("answers") or {}):
            continue
        gid = "sync:%s:%s" % (game["sync_id"], pid)
        try:
            cur = conn.execute(
                "INSERT INTO scores (name, score, correct, total, mode, room, artist, era, "
                "categories, player_id, verified, difficulty, answer_mode, question_count, "
                "campaign_level, game_id, scope_key) VALUES (?, ?, ?, ?, 'sync', ?, ?, ?, ?, ?, 1, ?, ?, ?, 0, ?, ?)",
                (e.get("name", ""), e.get("score", 0), e.get("correct", 0), total,
                 game.get("room_code", ""), settings.get("artist", ""), settings.get("era", ""),
                 game.get("categories") or "", pid,
                 settings.get("difficulty") or "normal", settings.get("answer_mode") or "choice",
                 total, gid, scope_key))
            out[pid] = cur.lastrowid
        except Exception:
            row = conn.execute("SELECT id FROM scores WHERE game_id = ?", (gid,)).fetchone()
            if row:
                out[pid] = row["id"]
        xp_info = _award_xp(conn, pid, e.get("name", ""), gid, "sync",
                            settings.get("difficulty") or "normal",
                            e.get("correct", 0), total)
        if xp_info:
            xp_map[pid] = xp_info
    state["scores_written"] = True
    return out, xp_map


def _sync_finish(conn, game, state, scores):
    """最後一題公布完：寫入排行榜、標記結算、回傳結算結果（冪等：重複呼叫直接回第一次的結果）。"""
    if game.get("finished_result_json"):
        try:
            return json.loads(game["finished_result_json"])
        except Exception:
            pass
    score_ids, xp_map = _sync_write_scores(conn, game, state, scores)
    standings = _sync_standings(scores)
    result = {"ok": True, "finished": True, "sync_id": game["sync_id"],
              "room_code": game.get("room_code", ""), "standings": standings,
              "score_ids": score_ids, "xp": xp_map}
    now = _utcnow_str()
    _sync_save_game(conn, game, state, scores, status="finished",
                    finished_at=now, finished_result=result)
    return result


def _sync_tick(conn, game):
    """同步狀態機：全部轉換由伺服器時間驅動，呼叫方需已持有 _SYNC_LOCK。
    倒數到點 → 開始第 1 題；全部在場的人答完或時間到 → 公布 5 秒；
    公布完 → 下一題；最後一題公布完 → 結算。回傳最新的 game dict。"""
    if game["status"] not in ("countdown", "playing"):
        return game
    now = _sync_now_ms()
    state = _sync_state(game)
    scores = _sync_scores(game)
    settings = _sync_settings(game)
    questions = _game_questions(game)
    answer_seconds = int(settings.get("answer_seconds") or 30)
    changed = False
    new_status = None
    if game["status"] == "countdown":
        if now >= int(state.get("countdown_ends_at_ms") or 0):
            state["phase"] = "playing"
            state["current_index"] = 0
            state["question_started_at_ms"] = now
            state["deadline_ms"] = now + answer_seconds * 1000
            state["failure_reports"] = []
            state["reveal"] = None
            new_status = "playing"  # 狀態也要跟著翻，否則前端永遠看到 countdown
            changed = True
    elif state.get("phase") == "playing":
        idx = int(state.get("current_index") or 0)
        if idx < len(questions):
            q = questions[idx]
            players = _sync_players(conn, game["room_code"])
            active = _sync_active_players(players, now)
            qid = q["question_id"]
            answered = [p["player_id"] for p in active
                        if qid in (scores.get(p["player_id"], {}).get("answers") or {})]
            if (active and len(answered) >= len(active)) or now >= int(state.get("deadline_ms") or 0):
                # 關題：還沒答的在場玩家記一筆「沒答」（不扣分、連擊歸 0，之後重算）。
                for p in active:
                    ent = scores.setdefault(p["player_id"], _sync_new_entry(p.get("name", "")))
                    if qid not in (ent.get("answers") or {}):
                        ent.setdefault("answers", {})[qid] = {
                            "picked": "", "right": False, "gained": 0, "secs": 0, "missed": True}
                for pid in list(scores.keys()):
                    _sync_recompute(scores[pid], questions)
                reveal_answers = {}
                for pid, e in scores.items():
                    a = (e.get("answers") or {}).get(qid) or {}
                    reveal_answers[pid] = {"right": bool(a.get("right")),
                                           "gained": int(a.get("gained") or 0),
                                           "picked": a.get("picked", "")}
                state["phase"] = "reveal"
                state["reveal_started_at_ms"] = now
                state["reveal"] = {"question_id": qid, "correct_title": q.get("title", ""),
                                   "correct_artist": q.get("artist", ""),
                                   "artworkUrl": q.get("artworkUrl", ""), "skipped": False,
                                   "answers": reveal_answers}
                changed = True
    elif state.get("phase") == "reveal":
        if now >= int(state.get("reveal_started_at_ms") or 0) + SYNC_REVEAL_MS:
            idx = int(state.get("current_index") or 0) + 1
            if idx >= len(questions):
                _sync_finish(conn, game, state, scores)
                return _sync_load_game(conn, game["sync_id"])
            state["current_index"] = idx
            state["phase"] = "playing"
            state["question_started_at_ms"] = now
            state["deadline_ms"] = now + answer_seconds * 1000
            state["failure_reports"] = []
            state["reveal"] = None
            changed = True
    if changed:
        _sync_save_game(conn, game, state, scores, status=new_status)
        return _sync_load_game(conn, game["sync_id"])
    return game


def _sync_public_state(conn, game, me_pid):
    """回傳給前端的同步狀態：目前題目只有作答需要的欄位（無正確答案、無封面），
    正確答案與封面只在公布期回傳該題的。"""
    players = _sync_players(conn, game["room_code"])
    scores = _sync_scores(game)
    state = _sync_state(game)
    settings = _sync_settings(game)
    questions = _game_questions(game)
    now = _sync_now_ms()
    phase = state.get("phase", "countdown") if game["status"] == "playing" else game["status"]
    if game["status"] == "countdown":
        phase = "countdown"
    plist = []
    for p in players:
        pid = p["player_id"]
        e = scores.get(pid) or {}
        cur_qid = None
        if phase in ("playing", "reveal") and questions:
            idx = int(state.get("current_index") or 0)
            if 0 <= idx < len(questions):
                cur_qid = questions[idx]["question_id"]
        plist.append({"player_id": pid, "name": p.get("name", ""), "ready": bool(p.get("ready")),
                      "is_host": pid == game.get("host_player_id"),
                      "is_me": pid == me_pid, "left": bool(p.get("left_flag")),
                      "score": e.get("score", 0), "correct": e.get("correct", 0),
                      "answered": (cur_qid in (e.get("answers") or {})) if cur_qid else None})
    out = {"ok": True, "sync_id": game["sync_id"], "room_code": game.get("room_code", ""),
           "status": game["status"], "phase": phase, "server_now_ms": now,
           "count": len(questions), "current_index": int(state.get("current_index") or 0),
           "countdown_ends_at_ms": state.get("countdown_ends_at_ms"),
           "question_started_at_ms": state.get("question_started_at_ms"),
           "deadline_ms": state.get("deadline_ms"),
           "reveal_started_at_ms": state.get("reveal_started_at_ms"),
           "replacements_left": SYNC_MAX_REPLACEMENTS - int(state.get("replacements") or 0),
           "settings": settings, "players": plist,
           "standings": _sync_standings(scores)}
    if phase == "playing" and questions:
        idx = int(state.get("current_index") or 0)
        if 0 <= idx < len(questions):
            out["question"] = _public_question(questions[idx])
    if phase == "reveal":
        out["reveal"] = state.get("reveal")
    if game["status"] == "finished" and game.get("finished_result_json"):
        try:
            out["finished"] = json.loads(game["finished_result_json"])
        except Exception:
            out["finished"] = {"standings": out["standings"]}
    return out


def _sync_lobby_state(conn, room, me_pid):
    """大廳狀態：玩家清單、準備狀態、房主、規則、是否已開局（有進行中的局就回 sync_id）。"""
    players = _sync_players(conn, room["room_code"])
    try:
        settings = json.loads(room.get("settings_json") or "{}")
    except Exception:
        settings = {}
    game = None
    if room.get("status") == "playing":
        row = conn.execute(
            "SELECT * FROM sync_games WHERE room_code = ? AND status IN ('countdown', 'playing') "
            "ORDER BY id DESC LIMIT 1", (room["room_code"],)).fetchone()
        game = dict(row) if row else None
    return {"ok": True, "room_code": room["room_code"], "status": room.get("status", "lobby"),
            "host_player_id": room.get("host_player_id", ""),
            "settings": settings, "server_now_ms": _sync_now_ms(),
            "sync_id": game["sync_id"] if game else None,
            "players": [{"player_id": p["player_id"], "name": p.get("name", ""),
                         "ready": bool(p.get("ready")), "is_host": p["player_id"] == room.get("host_player_id"),
                         "is_me": p["player_id"] == me_pid,
                         "left": bool(p.get("left_flag"))} for p in players]}


def _sync_validate_settings(data):
    """驗證房主的同步規則，錯誤回 (None, 錯誤訊息），正確回 (settings, None)。
    題數／範圍／歌手／年代／難度／作答方式與單人相同；每題作答時間是同步專屬設定。"""
    try:
        count = int(data.get("count", 10))
    except Exception:
        return None, "題數不正確。"
    if count not in SYNC_COUNTS:
        return None, "題數只能是 5、10、15、20 首。"
    try:
        answer_seconds = int(data.get("answer_seconds", 30))
    except Exception:
        return None, "每題作答時間不正確。"
    if answer_seconds not in SYNC_ANSWER_SECONDS:
        return None, "每題作答時間只能是 20、30、45、60 秒。"
    difficulty = data.get("difficulty", "normal")
    answer_mode = data.get("answer_mode", "choice")
    if difficulty not in DIFFICULTIES or answer_mode not in ANSWER_MODES:
        return None, "難度或作答方式不正確。"
    cats = [c for c in (data.get("categories") or ["all"]) if isinstance(c, str)]
    if not cats:
        cats = ["all"]
    arts = [a for a in (data.get("artists") or []) if a in ARTISTS]
    if data.get("artists") and not arts:
        return None, "沒有這個歌手。"
    yr_raw = data.get("year_ranges") or []
    year_ranges = []
    for part in yr_raw:
        try:
            if isinstance(part, (list, tuple)) and len(part) == 2:
                year_ranges.append((int(part[0]), int(part[1])))
            elif isinstance(part, str) and "-" in part:
                lo, hi = part.split("-", 1)
                year_ranges.append((int(lo), int(hi)))
        except Exception:
            pass
    era = data.get("era", "") or ""
    if era and era not in ERA_IDS:
        return None, "沒有這個年代。"
    settings = {"count": count, "answer_seconds": answer_seconds, "difficulty": difficulty,
                "answer_mode": answer_mode, "categories": cats, "artists": arts,
                "year_ranges": year_ranges, "era": era,
                "artist": arts[0] if len(arts) == 1 else ""}
    return settings, None


def _sync_dispatch(handler, parts):
    """同步對戰的路由（do_POST 轉進來）。全部 POST、JSON body 帶 player_id＋session_token。
    讀取／寫入同步狀態時持有 _SYNC_LOCK（單一實例假設，見 MIGRATION-P2.md）；
    向 iTunes 抓歌（開局、統一換題）不在鎖內做，避免拖住其他人的輪詢。"""
    ip = handler.client_address[0]
    data = _post_json(handler)
    if data is None:
        return
    conn = get_db()
    player_id, token = data.get("player_id", ""), data.get("session_token", "")
    if not _verify_session(conn, player_id, token, ip, handler.headers.get("User-Agent", "")):
        conn.close()
        handler.send_error_json(403, "身分驗證失敗，請重新建立玩家身分。")
        return
    name = (data.get("name", "") or "").strip()
    # 建立房間：POST /api/sync/rooms
    if len(parts) == 3 and parts[2] == "rooms":
        if not check_rate_limit(ip, "sync-create", 10, 60):
            conn.close()
            handler.send_error_json(429, "建立房間太頻繁了，請等一分鐘再試。")
            return
        if not name or len(name) > 20:
            conn.close()
            handler.send_error_json(400, "名字不能是空的，最多 20 個字。")
            return
        settings, err = _sync_validate_settings(data.get("settings") or data)
        if err:
            conn.close()
            handler.send_error_json(400, err)
            return
        with _SYNC_LOCK:
            code = _sync_gen_code(conn)
            if not code:
                conn.close()
                handler.send_error_json(500, "房號產生失敗，請再試一次。")
                return
            now = _utcnow_str()
            exp = (datetime.now(timezone.utc) + timedelta(seconds=SYNC_ROOM_TTL_SECONDS)).strftime("%Y-%m-%d %H:%M:%S")
            conn.execute(
                "INSERT INTO sync_rooms (room_code, host_player_id, host_name, status, settings_json, created_at, expires_at) "
                "VALUES (?, ?, ?, 'lobby', ?, ?, ?)",
                (code, player_id, name, json.dumps(settings, ensure_ascii=False), now, exp))
            conn.execute(
                "INSERT INTO sync_players (room_code, player_id, name, ready, joined_at, last_seen_at, left_flag) "
                "VALUES (?, ?, ?, 0, ?, ?, 0)",
                (code, player_id, name, now, str(_sync_now_ms())))
            conn.commit()
            room = _sync_load_room(conn, code)
        conn.close()
        handler.send_json({"ok": True, "room_code": code, "status": "lobby",
                           "host_player_id": player_id, "settings": settings}, status=201)
        return
    # 房間操作：/api/sync/rooms/<code>/<action>
    # 注意：start 要先在鎖外向 iTunes 抓歌（可能要幾秒），再在鎖內重新驗證並建立對戰；
    # 不能把抓歌包在鎖內，否則其他人的輪詢會被拖住；也不能在已持鎖時再加鎖（會死鎖）。
    if len(parts) == 5 and parts[1] == "sync" and parts[2] == "rooms":
        code, action = parts[3], parts[4]
        if action not in ("join", "ready", "leave", "state", "start"):
            conn.close()
            handler.send_error_json(404, "找不到這個網址。")
            return
        if not _sync_check_rate(player_id, "room", SYNC_POLL_MAX_PER_MIN, 60):
            conn.close()
            handler.send_error_json(429, "請求太頻繁了，請等一下再試。")
            return
        if action == "start":
            room = _sync_load_room(conn, code)
            if not room:
                conn.close()
                handler.send_error_json(404, "找不到這個房間。")
                return
            if room.get("host_player_id") != player_id:
                conn.close()
                handler.send_error_json(403, "只有房主可以開始遊戲。")
                return
            if room.get("status") != "lobby":
                conn.close()
                handler.send_error_json(400, "這間房已經開局了。")
                return
            settings = json.loads(room.get("settings_json") or "{}")
            conn.close()
            try:
                questions = _build_game_questions(
                    "sync", settings.get("categories") or ["all"],
                    settings.get("artists") or [], settings.get("year_ranges") or [],
                    int(settings.get("count") or 10), None, [])
            except ValueError as e:
                handler.send_error_json(502, str(e))
                return
            except Exception:
                handler.send_error_json(502, "iTunes 暫時連不上，請稍後再試。")
                return
            conn = get_db()
            with _SYNC_LOCK:
                room = _sync_load_room(conn, code)
                if not room or room.get("status") != "lobby":
                    conn.close()
                    handler.send_error_json(400, "這間房已經開局了。")
                    return
                players = [p for p in _sync_players(conn, code) if not p.get("left_flag")]
                if len(players) < SYNC_MIN_PLAYERS:
                    conn.close()
                    handler.send_error_json(400, "同步對戰至少要 2 個人才能開始。")
                    return
                if any(not p.get("ready") for p in players):
                    conn.close()
                    handler.send_error_json(400, "還有人沒準備好，請等大家都按準備。")
                    return
                sync_id = uuid.uuid4().hex
                now = _utcnow_str()
                exp = (datetime.now(timezone.utc) + timedelta(seconds=SYNC_ROOM_TTL_SECONDS)).strftime("%Y-%m-%d %H:%M:%S")
                state = {"phase": "countdown", "current_index": 0,
                         "countdown_ends_at_ms": _sync_now_ms() + SYNC_COUNTDOWN_MS,
                         "question_started_at_ms": None, "deadline_ms": None,
                         "reveal_started_at_ms": None, "reveal": None,
                         "skipped": [], "failure_reports": [], "replacements": 0,
                         "scores_written": False}
                scores = {p["player_id"]: _sync_new_entry(p.get("name", "")) for p in players}
                conn.execute(
                    "INSERT INTO sync_games (sync_id, room_code, host_player_id, status, settings_json, "
                    "questions_json, state_json, scores_json, artists, categories, era, year_ranges, "
                    "created_at, expires_at) VALUES (?, ?, ?, 'countdown', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (sync_id, code, player_id, json.dumps(settings, ensure_ascii=False),
                     json.dumps(questions, ensure_ascii=False), json.dumps(state, ensure_ascii=False),
                     json.dumps(scores, ensure_ascii=False),
                     ",".join(settings.get("artists") or ""), ",".join(settings.get("categories") or ["all"]),
                     settings.get("era") or "",
                     ",".join(f"{lo}-{hi}" for lo, hi in (settings.get("year_ranges") or [])),
                     now, exp))
                conn.execute("UPDATE sync_rooms SET status = 'playing' WHERE room_code = ?", (code,))
                conn.commit()
            conn.close()
            handler.send_json({"ok": True, "sync_id": sync_id, "room_code": code,
                               "status": "countdown",
                               "countdown_ends_at_ms": state["countdown_ends_at_ms"]}, status=201)
            return
        with _SYNC_LOCK:
            room = _sync_load_room(conn, code)
            if not room:
                conn.close()
                handler.send_error_json(404, "找不到這個房間。")
                return
            players = _sync_players(conn, code)
            me = next((p for p in players if p["player_id"] == player_id), None)
            if action == "join":
                if not name or len(name) > 20:
                    conn.close()
                    handler.send_error_json(400, "名字不能是空的，最多 20 個字。")
                    return
                if room.get("status") != "lobby":
                    conn.close()
                    handler.send_error_json(400, "這間房已經開局了，不能中途加入，請等下一局。")
                    return
                if me:
                    if me.get("left_flag"):
                        # 離開後重新加入：把 left／ready 清掉，回到大廳（不是旁觀舊局）。
                        conn.execute("UPDATE sync_players SET left_flag = 0, ready = 0, last_seen_at = ? "
                                     "WHERE room_code = ? AND player_id = ?",
                                     (str(_sync_now_ms()), code, player_id))
                        conn.commit()
                    out = _sync_lobby_state(conn, room, player_id)
                    conn.close()
                    handler.send_json(out)
                    return
                if len([p for p in players if not p.get("left_flag")]) >= SYNC_MAX_PLAYERS:
                    conn.close()
                    handler.send_error_json(400, "房間滿了（最多 8 人）。")
                    return
                now = _utcnow_str()
                conn.execute(
                    "INSERT INTO sync_players (room_code, player_id, name, ready, joined_at, last_seen_at, left_flag) "
                    "VALUES (?, ?, ?, 0, ?, ?, 0)",
                    (code, player_id, name, now, str(_sync_now_ms())))
                conn.commit()
                room = _sync_load_room(conn, code)
                out = _sync_lobby_state(conn, room, player_id)
                conn.close()
                handler.send_json(out)
                return
            if not me:
                conn.close()
                handler.send_error_json(403, "你不在這個房間，請先加入。")
                return
            if action == "state":
                conn.execute("UPDATE sync_players SET last_seen_at = ? WHERE room_code = ? AND player_id = ?",
                             (str(_sync_now_ms()), code, player_id))
                conn.commit()
                out = _sync_lobby_state(conn, room, player_id)
                conn.close()
                handler.send_json(out)
                return
            if action == "ready":
                ready = 1 if data.get("ready") else 0
                conn.execute("UPDATE sync_players SET ready = ?, last_seen_at = ? WHERE room_code = ? AND player_id = ?",
                             (ready, str(_sync_now_ms()), code, player_id))
                conn.commit()
                out = _sync_lobby_state(conn, room, player_id)
                conn.close()
                handler.send_json(out)
                return
            if action == "leave":
                conn.execute("DELETE FROM sync_players WHERE room_code = ? AND player_id = ?",
                             (code, player_id))
                left_players = _sync_players(conn, code)
                if not left_players:
                    conn.execute("DELETE FROM sync_rooms WHERE room_code = ?", (code,))
                    conn.commit()
                    conn.close()
                    handler.send_json({"ok": True, "left": True, "room_gone": True})
                    return
                if room.get("host_player_id") == player_id:
                    new_host = left_players[0]
                    conn.execute("UPDATE sync_rooms SET host_player_id = ?, host_name = ? WHERE room_code = ?",
                                 (new_host["player_id"], new_host.get("name", ""), code))
                conn.commit()
                conn.close()
                handler.send_json({"ok": True, "left": True})
                return
        conn.close()
        handler.send_error_json(404, "找不到這個網址。")
        return
    # 對戰操作：/api/sync/<sync_id>/<action>
    if len(parts) == 4 and parts[1] == "sync":
        sync_id, action = parts[2], parts[3]
        if action not in ("state", "answer", "report-failure", "leave", "rematch"):
            conn.close()
            handler.send_error_json(404, "找不到這個網址。")
            return
        max_n = SYNC_POLL_MAX_PER_MIN if action == "state" else SYNC_ANSWER_MAX_PER_MIN
        if not _sync_check_rate(player_id, action, max_n, 60):
            conn.close()
            handler.send_error_json(429, "請求太頻繁了，請等一下再試。")
            return
        # 回報播放失敗要先在鎖外抓替代題目（iTunes 可能要幾秒），抓到再進鎖內套用；
        # 其他操作直接進鎖內處理。
        replacement = None
        replacement_failed = False
        if action == "report-failure":
            game0 = _sync_load_game(conn, sync_id)
            if game0 and game0["status"] == "playing":
                st0 = _sync_state(game0)
                if st0.get("phase") == "playing" and int(st0.get("replacements") or 0) < SYNC_MAX_REPLACEMENTS:
                    fake = {"categories": game0.get("categories") or "",
                            "artists": game0.get("artists") or "",
                            "year_ranges": game0.get("year_ranges") or "",
                            "mode": "sync", "questions_json": game0.get("questions_json") or "[]"}
                    try:
                        replacement = _fetch_replacement_question(fake)
                    except Exception:
                        replacement = None
                    replacement_failed = replacement is None
            conn.close()
            conn = get_db()
        with _SYNC_LOCK:
            game = _sync_load_game(conn, sync_id)
            if not game:
                conn.close()
                handler.send_error_json(404, "找不到這場同步對戰。")
                return
            players = _sync_players(conn, game["room_code"])
            me = next((p for p in players if p["player_id"] == player_id), None)
            if not me:
                conn.close()
                handler.send_error_json(403, "你不在這場對戰的房間裡。")
                return
            if action == "state":
                if not me.get("left_flag"):
                    conn.execute("UPDATE sync_players SET last_seen_at = ? WHERE room_code = ? AND player_id = ?",
                                 (str(_sync_now_ms()), game["room_code"], player_id))
                    conn.commit()
                game = _sync_tick(conn, game)
                out = _sync_public_state(conn, game, player_id)
                conn.close()
                handler.send_json(out)
                return
            if action == "leave":
                conn.execute("UPDATE sync_players SET left_flag = 1 WHERE room_code = ? AND player_id = ?",
                             (game["room_code"], player_id))
                scores = _sync_scores(game)
                if player_id in scores:
                    scores[player_id]["left"] = 1
                    conn.execute("UPDATE sync_games SET scores_json = ? WHERE sync_id = ?",
                                 (json.dumps(scores, ensure_ascii=False), sync_id))
                if game.get("host_player_id") == player_id:
                    rest = [p for p in players if p["player_id"] != player_id and not p.get("left_flag")]
                    if rest:
                        conn.execute("UPDATE sync_games SET host_player_id = ? WHERE sync_id = ?",
                                     (rest[0]["player_id"], sync_id))
                        conn.execute("UPDATE sync_rooms SET host_player_id = ?, host_name = ? WHERE room_code = ?",
                                     (rest[0]["player_id"], rest[0].get("name", ""), game["room_code"]))
                conn.commit()
                conn.close()
                handler.send_json({"ok": True, "left": True})
                return
            if action == "rematch":
                if game.get("host_player_id") != player_id:
                    conn.close()
                    handler.send_error_json(403, "只有房主可以再戰一局。")
                    return
                if game["status"] != "finished":
                    conn.close()
                    handler.send_error_json(400, "這場還沒打完，不能再戰一局。")
                    return
                conn.execute("UPDATE sync_rooms SET status = 'lobby' WHERE room_code = ?",
                             (game["room_code"],))
                conn.execute("UPDATE sync_players SET ready = 0 WHERE room_code = ? AND left_flag = 0",
                             (game["room_code"],))
                conn.commit()
                room = _sync_load_room(conn, game["room_code"])
                out = _sync_lobby_state(conn, room, player_id)
                conn.close()
                handler.send_json(out)
                return
            # 以下都要是進行中的局，且玩家還沒離開。
            if me.get("left_flag"):
                conn.close()
                handler.send_error_json(400, "你已經離開這場對戰了。")
                return
            game = _sync_tick(conn, game)
            if game["status"] != "playing":
                conn.close()
                handler.send_error_json(400, "這場對戰已經結束了。")
                return
            state = _sync_state(game)
            scores = _sync_scores(game)
            settings = _sync_settings(game)
            questions = _game_questions(game)
            if action == "report-failure":
                if state.get("phase") != "playing":
                    conn.close()
                    handler.send_error_json(400, "現在不是作答時間，不能回報播放問題。")
                    return
                idx = int(state.get("current_index") or 0)
                if idx >= len(questions):
                    conn.close()
                    handler.send_error_json(400, "已經沒有題目了。")
                    return
                q = questions[idx]
                if data.get("question_id", "") != q["question_id"]:
                    conn.close()
                    handler.send_error_json(400, "只能回報目前這一題。")
                    return
                reports = list(state.get("failure_reports") or [])
                if player_id in reports:
                    conn.close()
                    handler.send_json({"ok": True, "already_reported": True,
                                       "replacements_left": SYNC_MAX_REPLACEMENTS - int(state.get("replacements") or 0)})
                    return
                reports.append(player_id)
                state["failure_reports"] = reports
                if int(state.get("replacements") or 0) >= SYNC_MAX_REPLACEMENTS or replacement_failed or replacement is None:
                    # 換題次數用完或 iTunes 抓不到新歌：全房間統一跳過該題（不計分、不計錯）。
                    skipped = list(state.get("skipped") or [])
                    skipped.append(q["question_id"])
                    state["skipped"] = skipped
                    state["phase"] = "reveal"
                    state["reveal_started_at_ms"] = _sync_now_ms()
                    state["reveal"] = {"question_id": q["question_id"], "correct_title": q.get("title", ""),
                                       "correct_artist": q.get("artist", ""),
                                       "artworkUrl": q.get("artworkUrl", ""), "skipped": True, "answers": {}}
                    _sync_save_game(conn, game, state, scores)
                    conn.close()
                    handler.send_json({"ok": True, "skipped": True,
                                       "message": "這題全房間統一跳過（不計分、不計錯）。"})
                    return
                # 全房間統一換題：舊題作答作廢（分數用剩餘題目重算），計時重算。
                new_qs = list(questions)
                new_qs[idx] = replacement
                for pid in list(scores.keys()):
                    ent = scores[pid]
                    (ent.get("answers") or {}).pop(q["question_id"], None)
                    _sync_recompute(ent, new_qs)
                state["replacements"] = int(state.get("replacements") or 0) + 1
                state["failure_reports"] = []
                state["question_started_at_ms"] = _sync_now_ms()
                state["deadline_ms"] = state["question_started_at_ms"] + int(settings.get("answer_seconds") or 30) * 1000
                conn.execute(
                    "UPDATE sync_games SET questions_json = ? WHERE sync_id = ?",
                    (json.dumps(new_qs, ensure_ascii=False), sync_id))
                game["questions_json"] = json.dumps(new_qs, ensure_ascii=False)
                _sync_save_game(conn, game, state, scores)
                conn.close()
                handler.send_json({"ok": True, "replaced": True,
                                   "question": _public_question(replacement),
                                   "replacements_left": SYNC_MAX_REPLACEMENTS - int(state.get("replacements") or 0)})
                return
            # action == "answer"
            if state.get("phase") != "playing":
                conn.close()
                handler.send_error_json(400, "現在不是作答時間（可能已經公布答案了）。")
                return
            idx = int(state.get("current_index") or 0)
            if idx >= len(questions):
                conn.close()
                handler.send_error_json(400, "已經沒有題目了。")
                return
            q = questions[idx]
            if data.get("question_id", "") != q["question_id"]:
                conn.close()
                handler.send_error_json(400, "請按順序作答，不能跳題。")
                return
            ent = scores.setdefault(player_id, _sync_new_entry(name or me.get("name", "")))
            if q["question_id"] in (ent.get("answers") or {}):
                conn.close()
                handler.send_error_json(400, "這題已經答過了，不能重複計分。")
                return
            now_ms = _sync_now_ms()
            if now_ms > int(state.get("deadline_ms") or 0):
                conn.close()
                handler.send_error_json(400, "時間到，這題不能再作答了。")
                return
            # 難度／作答方式存在 settings_json 裡（sync_games 表沒有這兩欄），
            # 一律從 settings 讀，不要讀 game 欄位（讀不到會誤判成打字／地獄）。
            difficulty = settings.get("difficulty") or "normal"
            answer_mode = settings.get("answer_mode") or "choice"
            clip = _clip_seconds("sync", difficulty, "none", 0)
            elapsed = min(max(0.0, (now_ms - int(state.get("question_started_at_ms") or now_ms)) / 1000.0), float(clip))
            picked, is_right, close = "", False, False
            if data.get("giveup"):
                picked, is_right = "", False
            elif answer_mode == "choice":
                opt_id = data.get("option_id", "")
                opt = next((o for o in q["options"] if o["option_id"] == opt_id), None)
                if opt is None:
                    conn.close()
                    handler.send_error_json(400, "選項不正確。")
                    return
                picked = opt["title"]
                is_right = picked == q["title"]
            else:
                text = data.get("answer_text", "")
                if not isinstance(text, str) or not text.strip() or len(text.strip()) > 50:
                    conn.close()
                    handler.send_error_json(400, "打字答案不能是空的，最多 50 個字。")
                    return
                picked = text.strip()
                a, b = _norm_text(picked), _norm_text(q["title"])
                allow = 2 if len(q["title"]) >= 5 else 1
                dist = _lev(a, b)
                is_right = (a == b) or dist <= allow
                if not is_right and dist <= allow + 2:
                    # 差一點點：跟單人一樣讓玩家再試一次，這次不計分、不算答過。
                    conn.close()
                    handler.send_json({"ok": True, "correct": False, "close": True, "answered": False,
                                       "gained": 0, "score": ent.get("score", 0),
                                       "correct_count": ent.get("correct", 0),
                                       "combo": ent.get("combo", 0)})
                    return
            # 作答正確答案不立刻公布：answer 回應只說對錯與分數，正確歌名等公布期全房間一起看，
            # 避免先答完的人把答案傳給還沒答的人。
            gained = 0
            if is_right:
                gained, new_combo = _score_gain(
                    "sync", difficulty, answer_mode,
                    "none", elapsed, 0, idx == len(questions) - 1,
                    ent.get("combo", 0), ent.get("correct", 0))
            else:
                new_combo = 0
                if difficulty == "hell":
                    gained = -200
            ent.setdefault("answers", {})[q["question_id"]] = {
                "picked": picked, "right": is_right,
                "gained": gained if is_right else (gained if gained < 0 else 0),
                "secs": round(elapsed, 1)}
            _sync_recompute(ent, questions)
            _sync_save_game(conn, game, state, scores)
            game = _sync_tick(conn, game)
            out = {"ok": True, "correct": is_right, "close": False, "answered": True,
                   "gained": gained if is_right else 0, "score": ent.get("score", 0),
                   "correct_count": ent.get("correct", 0), "combo": ent.get("combo", 0),
                   "max_combo": ent.get("max_combo", 0)}
            conn.close()
            handler.send_json(out)
            return
        conn.close()
        handler.send_error_json(404, "找不到這個網址。")
        return
    conn.close()
    handler.send_error_json(404, "找不到這個網址。")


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

        if path in ("/", "/index.html"):
            # P0 收尾：首頁 HTML 一律 no-cache，避免瀏覽器用舊版 HTML 呼叫已停用的 API
            #（舊版 HTML 會打 POST /api/scores、GET /api/questions，部署後都會回 410 而無法遊玩）。
            # 靜態圖示／manifest 仍可快取，只有 HTML 每次都跟伺服器拿最新版。
            self._send_static("index.html", "text/html; charset=utf-8", no_cache=True)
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
            # P0：舊版出題 API 會直接回傳正確答案 title，已停用。
            # 請改用 POST /api/games 開局，伺服器只回作答需要的欄位。
            self.send_error_json(410, "出題 API 已停用，請改用新版遊戲流程（POST /api/games 開局）。")
            return

        if path == "/api/champion":
            # 當日冠軍：預設只看伺服器驗證過的正式成績（verified=1），舊資料不算。
            # P1：範圍篩選改用 scope_key 完全比對（_scope_where），冠軍跟著目前看的榜走。
            query = parse_qs(parsed.query)
            room = query.get("room", [""])[0].strip().upper()
            artist = query.get("artist", [""])[0].strip()
            artists_param = query.get("artists", [""])[0].strip()
            era = query.get("era", [""])[0].strip()
            mode = query.get("mode", [""])[0].strip()
            difficulty = query.get("difficulty", [""])[0].strip()
            answer_mode = query.get("answer_mode", [""])[0].strip()
            categories = query.get("categories", [""])[0].strip()
            scope_key_param = query.get("scope_key", [""])[0].strip()
            scope_param = query.get("scope", ["any"])[0].strip()
            verified = query.get("verified", ["1"])[0].strip()
            if room and not ROOM_RE.match(room):
                self.send_error_json(400, "房號格式不正確。")
                return
            if difficulty and difficulty not in DIFFICULTIES:
                self.send_error_json(400, "難度只能是 easy、normal 或 hell。")
                return
            if answer_mode and answer_mode not in ANSWER_MODES:
                self.send_error_json(400, "作答方式只能是 choice 或 typing。")
                return
            if scope_param not in ("any", "all"):
                self.send_error_json(400, "scope 只能是 any 或 all。")
                return
            if verified not in ("0", "1", "all"):
                self.send_error_json(400, "verified 只能是 0、1 或 all。")
                return
            qc, qc_err = _parse_question_count(
                query.get("question_count", [""])[0].strip(), mode)
            if qc_err:
                self.send_error_json(400, qc_err)
                return
            scope_where, scope_params, scope_err = _scope_where(
                scope_key_param, artist, artists_param, categories, era, scope_param)
            if scope_err:
                self.send_error_json(400, scope_err)
                return
            if mode == "daily":
                difficulty, answer_mode = "normal", "choice"
            where = ["created_at >= ?"]
            params = [taipei_today_start_utc()]
            if verified == "1":
                where.append("verified = 1")
            elif verified == "0":
                where.append("verified = 0")
            if mode:
                where.append("mode = ?")
                params.append(mode)
            if qc is not None:
                where.append("question_count = ?")
                params.append(qc)
            if difficulty:
                where.append("difficulty = ?")
                params.append(difficulty)
            if answer_mode:
                where.append("answer_mode = ?")
                params.append(answer_mode)
            if scope_where:
                where.append(scope_where)
                params.extend(scope_params)
            if room:
                where.append("room = ?")
                params.append(room)
            elif mode != "sync":
                # 同步榜就是全部同步房間的彙總（同步局一定有房號）；
                # mode=sync 且沒傳 room 時不過濾房間，否則同步冠軍永遠讀不到。
                where.append("room = ''")
            sql = ("SELECT " + SCORE_COLS + " FROM scores WHERE " + " AND ".join(where) +
                   " ORDER BY" + _board_order_sql(mode))
            conn = get_db()
            rows = conn.execute(sql, params).fetchall()
            conn.close()
            champ = _dedup_board(rows)
            champ = champ[0] if champ else None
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

        if path in ("/api/weekly", "/api/weekly/hall"):
            # P5：每週歌王。/api/weekly?week=YYYY-Www（不傳就是本週）：
            # 依台北週次算每週榜，冠軍即時算出；已結束的週第一次被查詢時，
            # 把固定競賽設定（經典・普通・選擇題・全部金曲・全站）的冠軍寫進
            # weekly_champions（名人堂），一週只記一次，之後不再改寫。
            # /api/weekly/hall：歷代冠軍（已結算的週）＋本週暫定冠軍（還沒寫入）。
            query = parse_qs(parsed.query)
            conn = get_db()
            info, err = _week_range("")
            if err:
                conn.close()
                self.send_error_json(400, err)
                return
            scope_where_d, scope_params_d, _ = _scope_where("", "", "", "", "", "all")
            cur_board = _weekly_board(conn, info, WEEKLY_MODE, WEEKLY_DIFFICULTY,
                                      WEEKLY_ANSWER_MODE, scope_where_d, scope_params_d,
                                      "", None)
            cur_champ = cur_board[0] if cur_board else None
            if path == "/api/weekly/hall":
                rows = conn.execute(
                    "SELECT week_key, week_start, week_end, mode, difficulty, answer_mode, "
                    "scope_key, champion_player_id, champion_name, champion_score, "
                    "champion_correct, champion_total, score_id, created_at "
                    "FROM weekly_champions ORDER BY week_key DESC").fetchall()
                conn.close()
                self.send_json({"ok": True,
                                "hall": [dict(r) for r in rows],
                                "current": {"week": info["week"],
                                            "week_start": info["week_start"],
                                            "week_end": info["week_end"],
                                            "champion": cur_champ,
                                            "provisional": True}})
                return
            week_param = query.get("week", [""])[0].strip()
            info, err = _week_range(week_param)
            if err:
                conn.close()
                self.send_error_json(400, err)
                return
            mode = query.get("mode", [WEEKLY_MODE])[0].strip() or WEEKLY_MODE
            difficulty = query.get("difficulty", [WEEKLY_DIFFICULTY])[0].strip() or WEEKLY_DIFFICULTY
            answer_mode = query.get("answer_mode", [WEEKLY_ANSWER_MODE])[0].strip() or WEEKLY_ANSWER_MODE
            room = query.get("room", [""])[0].strip().upper()
            artist = query.get("artist", [""])[0].strip()
            artists_param = query.get("artists", [""])[0].strip()
            era = query.get("era", [""])[0].strip()
            categories = query.get("categories", [""])[0].strip()
            scope_key_param = query.get("scope_key", [""])[0].strip()
            scope_param = query.get("scope", ["all"])[0].strip()
            if mode not in GAME_MODES and mode != "sync":
                conn.close()
                self.send_error_json(400, "遊戲模式不正確。")
                return
            if room and not ROOM_RE.match(room):
                conn.close()
                self.send_error_json(400, "房號格式不正確。")
                return
            if difficulty and difficulty not in DIFFICULTIES:
                conn.close()
                self.send_error_json(400, "難度只能是 easy、normal 或 hell。")
                return
            if answer_mode and answer_mode not in ANSWER_MODES:
                conn.close()
                self.send_error_json(400, "作答方式只能是 choice 或 typing。")
                return
            if scope_param not in ("any", "all"):
                conn.close()
                self.send_error_json(400, "scope 只能是 any 或 all。")
                return
            qc, qc_err = _parse_question_count(
                query.get("question_count", [""])[0].strip(), mode)
            if qc_err:
                conn.close()
                self.send_error_json(400, qc_err)
                return
            scope_where, scope_params, scope_err = _scope_where(
                scope_key_param, artist, artists_param, categories, era, scope_param)
            if scope_err:
                conn.close()
                self.send_error_json(400, scope_err)
                return
            if mode == "daily":
                difficulty, answer_mode = "normal", "choice"
            board = _weekly_board(conn, info, mode, difficulty, answer_mode,
                                  scope_where, scope_params, room, qc)
            champ = board[0] if board else None
            is_default = (mode == WEEKLY_MODE and difficulty == WEEKLY_DIFFICULTY
                          and answer_mode == WEEKLY_ANSWER_MODE and not room
                          and qc is None and scope_where == "scope_key = ?"
                          and scope_params == [ALL_SCOPE_KEY])
            if info["is_past"] and is_default and champ:
                # 已結束的週：第一次查詢時把冠軍寫進名人堂（唯一約束保證一週只記一次）。
                try:
                    if isinstance(conn, _PgConn):
                        conn.execute(
                            "INSERT INTO weekly_champions (week_key, week_start, week_end, mode, "
                            "difficulty, answer_mode, scope_key, champion_player_id, champion_name, "
                            "champion_score, champion_correct, champion_total, score_id) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                            "ON CONFLICT (week_key, mode, difficulty, answer_mode, scope_key) DO NOTHING",
                            (info["week"], info["week_start"], info["week_end"], mode,
                             difficulty, answer_mode, ALL_SCOPE_KEY,
                             champ.get("player_id") or "", champ.get("name") or "",
                             int(champ.get("score") or 0), int(champ.get("correct") or 0),
                             int(champ.get("total") or 0), champ.get("id")))
                    else:
                        conn.execute(
                            "INSERT OR IGNORE INTO weekly_champions (week_key, week_start, week_end, "
                            "mode, difficulty, answer_mode, scope_key, champion_player_id, "
                            "champion_name, champion_score, champion_correct, champion_total, score_id) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (info["week"], info["week_start"], info["week_end"], mode,
                             difficulty, answer_mode, ALL_SCOPE_KEY,
                             champ.get("player_id") or "", champ.get("name") or "",
                             int(champ.get("score") or 0), int(champ.get("correct") or 0),
                             int(champ.get("total") or 0), champ.get("id")))
                    conn.commit()
                except Exception:
                    try:
                        if isinstance(conn, _PgConn):
                            conn._conn.rollback()
                        else:
                            conn.rollback()
                    except Exception:
                        pass
            conn.close()
            self.send_json({"ok": True, "week": info["week"],
                            "week_start": info["week_start"], "week_end": info["week_end"],
                            "is_current": info["is_current"], "is_past": info["is_past"],
                            "champion": champ, "board": board,
                            "rules": {"mode": mode, "difficulty": difficulty,
                                      "answer_mode": answer_mode,
                                      "scope": "全部金曲・全站",
                                      "best_one_per_player": True,
                                      "order": "每人只取最佳一局，先比答對率、再比總分，同分取最早",
                                      "settlement": "每週一 00:00 台北時間結算上一週；本週冠軍為暫定，週結束後寫入歷代歌王名人堂，歷史成就保留、不清除"}})
            return

        if path == "/api/leaderboard":
            query = parse_qs(parsed.query)
            period = query.get("period", ["all"])[0]
            mode = query.get("mode", [""])[0].strip()
            room = query.get("room", [""])[0].strip().upper()
            artist = query.get("artist", [""])[0].strip()
            artists_param = query.get("artists", [""])[0].strip()
            era = query.get("era", [""])[0].strip()
            difficulty = query.get("difficulty", [""])[0].strip()
            answer_mode = query.get("answer_mode", [""])[0].strip()
            categories = query.get("categories", [""])[0].strip()
            verified = query.get("verified", ["1"])[0].strip()
            scope = query.get("scope", ["any"])[0].strip()
            scope_key_param = query.get("scope_key", [""])[0].strip()
            minutes_raw = query.get("minutes", [""])[0].strip()
            if room and not ROOM_RE.match(room):
                self.send_error_json(400, "房號格式不正確。")
                return
            if difficulty and difficulty not in DIFFICULTIES:
                self.send_error_json(400, "難度只能是 easy、normal 或 hell。")
                return
            if answer_mode and answer_mode not in ANSWER_MODES:
                self.send_error_json(400, "作答方式只能是 choice 或 typing。")
                return
            if verified not in ("0", "1", "all"):
                self.send_error_json(400, "verified 只能是 0、1 或 all。")
                return
            if scope not in ("any", "all"):
                self.send_error_json(400, "scope 只能是 any 或 all。")
                return
            qc, qc_err = _parse_question_count(
                query.get("question_count", [""])[0].strip(), mode)
            if qc_err:
                self.send_error_json(400, qc_err)
                return
            scope_where, scope_params, scope_err = _scope_where(
                scope_key_param, artist, artists_param, categories, era, scope)
            if scope_err:
                self.send_error_json(400, scope_err)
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
            # 每日挑戰是固定競賽設定：不管前端傳什麼，都以 normal／choice 為準。
            if mode == "daily":
                difficulty, answer_mode = "normal", "choice"
            where, params = [], []
            if verified == "1":
                where.append("verified = 1")
            elif verified == "0":
                where.append("verified = 0")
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
            if qc is not None:
                where.append("question_count = ?")
                params.append(qc)
            if difficulty:
                where.append("difficulty = ?")
                params.append(difficulty)
            if answer_mode:
                where.append("answer_mode = ?")
                params.append(answer_mode)
            if scope_where:
                where.append(scope_where)
                params.extend(scope_params)
            if room:
                where.append("room = ?")
                params.append(room)
            elif mode != "sync":
                # 全站榜只看沒加入房間的分數：房間分數只在房間裡比，不進全站榜。
                # 同步對戰例外：同步局一定在房間裡打，同步榜就是全部同步房間的成績彙總，
                # 不傳 room 時不過濾房間；傳 room 時只看該房間。
                where.append("room = ''")
            sql = "SELECT " + SCORE_COLS + " FROM scores"
            if where:
                sql += " WHERE " + " AND ".join(where)
            sql += " ORDER BY" + _board_order_sql(mode)
            conn = get_db()
            rows = conn.execute(sql, params).fetchall()
            conn.close()
            result = _dedup_board(rows)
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

        if len(parts := [x for x in path.split("/") if x]) == 3 and parts[0] == "api" and parts[1] == "games":
            # P0 收尾：舊版 GET 續玩會把 session token 放在網址 query 裡，
            # token 會進瀏覽器紀錄、伺服器 log 與 Referer，有洩漏風險，已停用。
            # 請改用 POST /api/games/<id>/resume（token 走 JSON body）。
            self.send_error_json(410, "續玩請用新版流程（POST /api/games/<id>/resume），請重新整理頁面取得新版。")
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
        # ---------- P0：玩家身分 ----------
        if parsed.path == "/api/session":
            # 簽發玩家身分：player_id（UUID）+ session_token（256-bit 隨機）。
            # token 只在這裡回傳一次；伺服器端只存 SHA-256 雜湊，不存明文。
            # 已有有效 token 時（帶舊的 player_id + token 來）直接延用，不發新身分。
            ip = self.client_address[0]
            data = _post_json(self)
            if data is None:
                return
            conn = get_db()
            old_pid, old_tok = data.get("player_id", ""), data.get("session_token", "")
            if _is_uuid(old_pid) and isinstance(old_tok, str) and TOKEN_HEX_RE.match(old_tok):
                row = _verify_session(conn, old_pid, old_tok, ip,
                                      self.headers.get("User-Agent", ""))
                if row:
                    conn.close()
                    self.send_json({"ok": True, "player_id": old_pid,
                                    "session_token": old_tok, "renewed": True})
                    return
            if not _check_session_issuance(ip):
                conn.close()
                self.send_error_json(429, "建立身分太頻繁了，請稍後再試。")
                return
            name = data.get("name", "")
            if not isinstance(name, str):
                name = ""
            name = name.strip()[:20]
            player_id = str(uuid.uuid4())
            token = secrets.token_hex(32)  # 256-bit
            now = _utcnow_str()
            exp = (datetime.now(timezone.utc) + timedelta(seconds=SESSION_TTL_SECONDS)).strftime("%Y-%m-%d %H:%M:%S")
            ua = self.headers.get("User-Agent", "")
            conn.execute("INSERT INTO players (player_id, name, ip_hash, ua_hash, created_at, updated_at) "
                         "VALUES (?, ?, ?, ?, ?, ?)",
                         (player_id, name, _sha256(ip), _sha256(ua), now, now))
            conn.execute("INSERT INTO sessions (player_id, token_hash, ip_hash, ua_hash, created_at, "
                         "last_seen_at, expires_at, revoked) VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
                         (player_id, _sha256(token), _sha256(ip), _sha256(ua), now, now, exp))
            conn.commit()
            conn.close()
            self.send_json({"ok": True, "player_id": player_id,
                            "session_token": token, "expires_at": exp}, status=201)
            return

        # ---------- P3：玩家段位查詢 ----------
        # POST /api/player：帶 player_id＋session_token（放 JSON body，不走 URL query），
        # 回傳該玩家的累積經驗值、目前段位、下一段位門檻與進度。舊玩家從 0 開始，
        # 不憑暱稱認領舊經驗值；沒有 players 紀錄也回 0（不報錯）。不做段位排行榜。
        if parsed.path == "/api/player":
            ip = self.client_address[0]
            if not check_rate_limit(ip, "player", 60, 60):
                self.send_error_json(429, "查詢太頻繁了，請等一分鐘再試。")
                return
            data = _post_json(self)
            if data is None:
                return
            conn = get_db()
            player_id, token = data.get("player_id", ""), data.get("session_token", "")
            if not _verify_session(conn, player_id, token, ip,
                                   self.headers.get("User-Agent", "")):
                conn.close()
                self.send_error_json(403, "身分驗證失敗，請重新建立玩家身分。")
                return
            row = conn.execute("SELECT name, xp FROM players WHERE player_id = ?",
                               (player_id,)).fetchone()
            xp = int(row["xp"] or 0) if row else 0
            name = row["name"] if row else ""
            cnt = conn.execute("SELECT COUNT(*) AS c FROM xp_ledger WHERE player_id = ?",
                               (player_id,)).fetchone()
            conn.close()
            info = _xp_info(xp, 0)
            self.send_json({"ok": True, "player_id": player_id, "name": name, "xp": xp,
                            "rank": info["rank"], "rank_min": _rank_for(xp)[0],
                            "next_rank": info["next_rank"],
                            "next_rank_min": info["next_rank_min"],
                            "xp_to_next": info["xp_to_next"],
                            "games_with_xp": int(cnt["c"]) if cnt else 0,
                            "ranks": [{"min": m, "name": n} for m, n in XP_RANKS]})
            return

        # ---------- P5：個人數據 ----------
        # POST /api/player/stats：帶 player_id＋session_token（放 JSON body，不走
        # URL query，token 不進網址——跟 /api/player 同一做法；任務說的 GET 只是舉例，
        # 用 POST 才不會把 token 留在瀏覽器紀錄與伺服器 log 裡）。
        # 只用 scores 表 verified=1 的成績按 player_id 彙總（見 _player_stats 的算法說明）；
        # 舊的 localStorage 歷史前端只當「本機紀錄」顯示，不跟這裡的伺服器戰績混在一起。
        if parsed.path == "/api/player/stats":
            ip = self.client_address[0]
            if not check_rate_limit(ip, "player_stats", 60, 60):
                self.send_error_json(429, "查詢太頻繁了，請等一分鐘再試。")
                return
            data = _post_json(self)
            if data is None:
                return
            conn = get_db()
            player_id, token = data.get("player_id", ""), data.get("session_token", "")
            if not _verify_session(conn, player_id, token, ip,
                                   self.headers.get("User-Agent", "")):
                conn.close()
                self.send_error_json(403, "身分驗證失敗，請重新建立玩家身分。")
                return
            row = conn.execute("SELECT name, xp FROM players WHERE player_id = ?",
                               (player_id,)).fetchone()
            xp = int(row["xp"] or 0) if row else 0
            name = row["name"] if row else ""
            cnt = conn.execute("SELECT COUNT(*) AS c FROM xp_ledger WHERE player_id = ?",
                               (player_id,)).fetchone()
            stats = _player_stats(conn, player_id)
            conn.close()
            info = _xp_info(xp, 0)
            stats.update({"ok": True, "player_id": player_id, "name": name, "xp": xp,
                          "rank": info["rank"], "rank_min": _rank_for(xp)[0],
                          "next_rank": info["next_rank"],
                          "next_rank_min": info["next_rank_min"],
                          "xp_to_next": info["xp_to_next"],
                          "games_with_xp": int(cnt["c"]) if cnt else 0})
            self.send_json(stats)
            return

        # ---------- P0：遊戲 session ----------
        if len(parts) == 2 and parts[0] == "api" and parts[1] == "games":
            # POST /api/games：開局。伺服器出題、保存正確答案，只回作答需要的欄位。
            ip = self.client_address[0]
            if not check_rate_limit(ip, "create", 10, 60):
                self.send_error_json(429, "開局太頻繁了，請等一分鐘再試。")
                return
            data = _post_json(self)
            if data is None:
                return
            conn = get_db()
            player_id, token = data.get("player_id", ""), data.get("session_token", "")
            if not _verify_session(conn, player_id, token, ip,
                                   self.headers.get("User-Agent", "")):
                conn.close()
                self.send_error_json(403, "身分驗證失敗，請重新建立玩家身分。")
                return
            name = data.get("name", "")
            if not isinstance(name, str) or not name.strip() or len(name.strip()) > 20:
                conn.close()
                self.send_error_json(400, "名字不能是空的，最多 20 個字。")
                return
            name = name.strip()
            mode = data.get("mode", "")
            if mode not in GAME_MODES:
                conn.close()
                self.send_error_json(400, "遊戲模式不正確。")
                return
            difficulty = data.get("difficulty", "normal")
            answer_mode = data.get("answer_mode", "choice")
            if difficulty not in DIFFICULTIES or answer_mode not in ANSWER_MODES:
                conn.close()
                self.send_error_json(400, "難度或作答方式不正確。")
                return
            room = (data.get("room") or "").strip().upper()
            if room and not ROOM_RE.match(room):
                conn.close()
                self.send_error_json(400, "房號必須是 4 碼大寫英文字母或數字。")
                return
            sprint = 1 if data.get("sprint") else 0
            campaign_level = data.get("campaign_level", 1)
            try:
                campaign_level = int(campaign_level)
            except Exception:
                campaign_level = 1
            campaign_level = max(1, min(10, campaign_level))
            cats = [c for c in (data.get("categories") or ["all"]) if isinstance(c, str)]
            arts = [a for a in (data.get("artists") or []) if a in ARTISTS]
            if data.get("artists") and not arts:
                conn.close()
                self.send_error_json(400, "沒有這個歌手。")
                return
            yr_raw = data.get("year_ranges") or []
            year_ranges = []
            for part in yr_raw:
                try:
                    if isinstance(part, (list, tuple)) and len(part) == 2:
                        year_ranges.append((int(part[0]), int(part[1])))
                    elif isinstance(part, str) and "-" in part:
                        lo, hi = part.split("-", 1)
                        year_ranges.append((int(lo), int(hi)))
                except Exception:
                    pass
            era = data.get("era", "") or ""
            if era and era not in ERA_IDS:
                conn.close()
                self.send_error_json(400, "沒有這個年代。")
                return
            review_items = []
            if mode == "review":
                raw_items = data.get("questions") or []
                if not isinstance(raw_items, list) or not (1 <= len(raw_items) <= 10):
                    conn.close()
                    self.send_error_json(400, "複習題目數量不正確。")
                    return
                for w in raw_items:
                    if not isinstance(w, dict) or not w.get("title") or not w.get("previewUrl"):
                        conn.close()
                        self.send_error_json(400, "複習題目格式不正確。")
                        return
                    review_items.append({"title": str(w["title"])[:100], "artist": str(w.get("artist", ""))[:50],
                                         "year": w.get("year"), "previewUrl": str(w["previewUrl"])[:500],
                                         "artworkUrl": str(w.get("artworkUrl", ""))[:500]})
            # 每日挑戰：伺服器端強制鎖定固定競賽設定，前端傳什麼都以伺服器值為準。
            # 鎖定：題數 5、難度普通、選擇題、全部歌手、全部年代、無隨機事件、種子用台北日期。
            # 不改現有每日玩法：道具（刪去／延長／換一首）本來就能用，但道具不直接加分；
            # 聽長一點折扣（×0.6／×0.35）與最後一首 ×2 在現有每日就有，照舊保留。
            seed = None
            if mode == "daily":
                difficulty, answer_mode = "normal", "choice"
                cats, arts, year_ranges, era = ["all"], [], [], ""
                seed = datetime.now(TAIPEI).strftime("%Y-%m-%d")
            count = {"classic": 10, "daily": 5, "survival": 20,
                     "campaign": 5, "prelude": 10}.get(mode, len(review_items) if review_items else 10)
            try:
                questions = _build_game_questions(mode, cats, arts, year_ranges, count, seed, review_items)
            except ValueError as e:
                conn.close()
                self.send_error_json(502, str(e))
                return
            except Exception:
                conn.close()
                self.send_error_json(502, "iTunes 暫時連不上，請稍後再試。")
                return
            game_id = uuid.uuid4().hex
            now = _utcnow_str()
            exp = (datetime.now(timezone.utc) + timedelta(seconds=GAME_TTL_SECONDS)).strftime("%Y-%m-%d %H:%M:%S")
            ua = self.headers.get("User-Agent", "")
            # 玩家資料更新（暱稱可改，戰績跟著 player_id，不影響歷史成績）
            prow = conn.execute("SELECT id FROM players WHERE player_id = ?", (player_id,)).fetchone()
            if prow:
                conn.execute("UPDATE players SET name = ?, ip_hash = ?, ua_hash = ?, updated_at = ? "
                             "WHERE player_id = ?", (name, _sha256(ip), _sha256(ua), now, player_id))
            else:
                conn.execute("INSERT INTO players (player_id, name, ip_hash, ua_hash, created_at, updated_at) "
                             "VALUES (?, ?, ?, ?, ?, ?)",
                             (player_id, name, _sha256(ip), _sha256(ua), now, now))
            conn.execute(
                "INSERT INTO game_sessions (game_id, player_id, name, mode, difficulty, answer_mode, "
                "room, artist, era, campaign_level, categories, artists, year_ranges, count, seed, "
                "sprint, questions_json, items_json, created_at, expires_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (game_id, player_id, name, mode, difficulty, answer_mode, room,
                 arts[0] if len(arts) == 1 else "", era, campaign_level,
                 ",".join(cats), ",".join(arts),
                 ",".join(f"{lo}-{hi}" for lo, hi in year_ranges), len(questions), seed or "",
                 sprint, json.dumps(questions, ensure_ascii=False),
                 json.dumps({"half": 1, "extend": 1, "change": 1}), now, exp))
            conn.commit()
            game = _load_game(conn, game_id)
            conn.close()
            self.send_json(_public_game(game), status=201)
            return

        if len(parts) == 4 and parts[0] == "api" and parts[1] == "games" and parts[3] in (
                "answer", "start", "hint", "eliminate", "extend", "change", "finish", "abandon", "resume", "replace"):
            game_id, action = parts[2], parts[3]
            ip = self.client_address[0]
            _scope = "answer" if action == "answer" else "game"
            _max = 120 if action == "answer" else 20
            if not check_rate_limit(ip, _scope, _max, 60):
                self.send_error_json(429, "送出太頻繁了，請等一分鐘再試。")
                return
            data = _post_json(self)
            if data is None:
                return
            conn = get_db()
            player_id, token = data.get("player_id", ""), data.get("session_token", "")
            if not _verify_session(conn, player_id, token, ip,
                                   self.headers.get("User-Agent", "")):
                conn.close()
                self.send_error_json(403, "身分驗證失敗，請重新建立玩家身分。")
                return
            game = _load_game(conn, game_id)
            if not game:
                conn.close()
                self.send_error_json(404, "找不到這場遊戲。")
                return
            if game["player_id"] != player_id:
                # 同一個 game session 只能屬於建立它的玩家，別人拿 game_id 也答不了題。
                conn.close()
                self.send_error_json(403, "這場遊戲不是你的。")
                return
            if action == "resume":
                # 重新整理續玩：token 走 POST JSON body，不再放網址 query（舊版 GET 已停用 410）。
                # 題目順序、已答狀態都在伺服器端，重新整理不會多一次計分機會；
                # 已答過的題目才回傳封面，未答的仍不回傳。
                conn.close()
                if game["status"] != "active" or (game["expires_at"] or "") < _utcnow_str():
                    self.send_json({"ok": True, "game_id": game_id, "status": game["status"],
                                    "expired": True})
                    return
                self.send_json(_public_game(game))
                return
            if action == "abandon":
                if game["status"] == "active":
                    conn.execute("UPDATE game_sessions SET status = 'abandoned' WHERE game_id = ?", (game_id,))
                    conn.commit()
                conn.close()
                self.send_json({"ok": True, "status": "abandoned"})
                return
            if action == "finish" and game["status"] == "finished" and game.get("finished_result_json"):
                # 冪等回放：已經結算過的，再呼叫直接回第一次的結果，不再寫入。
                result = json.loads(game["finished_result_json"])
                conn.close()
                self.send_json(result)
                return
            if game["status"] != "active" or (game["expires_at"] or "") < _utcnow_str():
                if game["status"] == "active":
                    conn.execute("UPDATE game_sessions SET status = 'expired' WHERE game_id = ?", (game_id,))
                    conn.commit()
                conn.close()
                self.send_error_json(410, "這場遊戲已經結束或逾時作廢（開局後 2 小時內有效）。")
                return
            questions = _game_questions(game)
            answers = _game_answers(game)
            next_index = len(answers)
            if action == "start":
                qid = data.get("question_id", "")
                starts = json.loads(game.get("starts_json") or "{}")
                if qid and qid not in starts:
                    starts[qid] = _utcnow_str()
                    conn.execute("UPDATE game_sessions SET starts_json = ? WHERE game_id = ?",
                                 (json.dumps(starts, ensure_ascii=False), game_id))
                    conn.commit()
                conn.close()
                self.send_json({"ok": True})
                return
            if action == "eliminate":
                # 「刪去一半」道具：伺服器隨機刪掉 2 個錯誤選項（每題限一次），
                # 且每局只能用 1 次——次數由伺服器端 items_json 控管（樂觀鎖搶扣），
                # 前端不知道正確答案，沒辦法自己決定刪誰，一定要問伺服器。
                # 同一題重複呼叫回傳同一組刪項（冪等，不重複扣次數）。
                if next_index >= len(questions):
                    conn.close()
                    self.send_error_json(400, "已經沒有題目了。")
                    return
                q = questions[next_index]
                if data.get("question_id", "") != q["question_id"]:
                    conn.close()
                    self.send_error_json(400, "請按順序作答。")
                    return
                hints = json.loads(game.get("hints_json") or "{}")
                key = "elim:" + q["question_id"]
                if key in hints:
                    conn.close()
                    self.send_json({"ok": True, "eliminate": hints[key], "items": _game_items(game)})
                    return
                new_items, ok = _claim_item(conn, game, "half")
                if not ok:
                    conn.close()
                    self.send_error_json(400, "刪去一半已經用過了（每局只能用 1 次）。")
                    return
                wrong = [o for o in q["options"] if o["title"] != q["title"]]
                rng = random.Random()
                rng.shuffle(wrong)
                # 至少留 1 個錯誤選項＋正確答案，不會刪到只剩正確答案。
                hints[key] = [o["option_id"] for o in wrong[:max(0, min(2, len(wrong) - 1))]]
                conn.execute("UPDATE game_sessions SET hints_json = ? WHERE game_id = ?",
                             (json.dumps(hints, ensure_ascii=False), game_id))
                conn.commit()
                conn.close()
                self.send_json({"ok": True, "eliminate": hints[key], "items": new_items})
                return
            if action == "hint":
                # 打字模式的「刪去一半」提示：只給正確歌名的第一個字，每題限一次，
                # 且與選擇題的刪去一半共用同一個道具次數（每局 1 次，伺服器端扣）。
                # 同一題重複呼叫回傳同一提示（冪等，不重複扣次數）。
                if game["answer_mode"] != "typing":
                    conn.close()
                    self.send_error_json(400, "選擇題不需要提示。")
                    return
                if next_index >= len(questions):
                    conn.close()
                    self.send_error_json(400, "已經沒有題目了。")
                    return
                q = questions[next_index]
                if data.get("question_id", "") != q["question_id"]:
                    conn.close()
                    self.send_error_json(400, "請按順序作答。")
                    return
                hints = json.loads(game.get("hints_json") or "{}")
                if q["question_id"] in hints:
                    conn.close()
                    self.send_json({"ok": True, "hint": (q["title"] or "")[:1], "items": _game_items(game)})
                    return
                new_items, ok = _claim_item(conn, game, "half")
                if not ok:
                    conn.close()
                    self.send_error_json(400, "提示已經用過了（每局只能用 1 次）。")
                    return
                hints[q["question_id"]] = True
                conn.execute("UPDATE game_sessions SET hints_json = ? WHERE game_id = ?",
                             (json.dumps(hints, ensure_ascii=False), game_id))
                conn.commit()
                conn.close()
                self.send_json({"ok": True, "hint": (q["title"] or "")[:1], "items": new_items})
                return
            if action == "extend":
                # 「免費延長」道具：每局只能用 1 次（伺服器端扣次數），用後本題可多聽 8 秒、不打折。
                # 注意：這是道具「免費延長」，跟每題都能按的「聽長一點」按鈕（打折扣、每題最多 2 次）
                # 是兩回事；聽長一點的折扣由 answer 裡的 listen_level 控制，伺服器驗證範圍。
                if next_index >= len(questions):
                    conn.close()
                    self.send_error_json(400, "已經沒有題目了。")
                    return
                q = questions[next_index]
                if data.get("question_id", "") != q["question_id"]:
                    conn.close()
                    self.send_error_json(400, "請按順序作答。")
                    return
                new_items, ok = _claim_item(conn, game, "extend")
                if not ok:
                    conn.close()
                    self.send_error_json(400, "免費延長已經用過了（每局只能用 1 次）。")
                    return
                conn.commit()
                conn.close()
                self.send_json({"ok": True, "extra_seconds": 8, "items": new_items})
                return
            if action == "change":
                # 「換一首」道具：跟本局後面另一題交換位置，每局只能用 1 次（伺服器端扣次數）。
                # 舊版是前端自己換，會跟伺服器的作答順序對不上、下一題作答直接被 400 擋掉；
                # 現在由伺服器換並回傳換進來的新題目，前端照新題目繼續玩。
                if next_index >= len(questions) - 1:
                    conn.close()
                    self.send_error_json(400, "沒有可以換的題目。")
                    return
                q = questions[next_index]
                if data.get("question_id", "") != q["question_id"]:
                    conn.close()
                    self.send_error_json(400, "請按順序作答。")
                    return
                new_items, ok = _claim_item(conn, game, "change")
                if not ok:
                    conn.close()
                    self.send_error_json(400, "換一首已經用過了（每局只能用 1 次）。")
                    return
                alt = random.randrange(next_index + 1, len(questions))
                new_qs = list(questions)
                new_qs[next_index], new_qs[alt] = new_qs[alt], new_qs[next_index]
                cur = conn.execute(
                    "UPDATE game_sessions SET questions_json = ? WHERE game_id = ? AND questions_json = ? AND status = 'active'",
                    (json.dumps(new_qs, ensure_ascii=False), game_id, game.get("questions_json") or "[]"))
                if cur.rowcount != 1:
                    conn.close()
                    self.send_error_json(400, "換一首失敗，請再試一次。")
                    return
                conn.commit()
                conn.close()
                self.send_json({"ok": True, "question": _public_question(new_qs[next_index]), "items": new_items})
                return
            if action == "replace":
                # P4：挑戰局不能自動換題——換題會讓挑戰者玩到原局沒有的歌，
                # 「同一組題目」就破了。播不出來時前端會提示重新整理續玩（題目不變）。
                if game.get("challenge_id"):
                    conn.close()
                    self.send_error_json(400, "挑戰局不能換題（要跟原局同一組題目），請重新整理續玩。")
                    return
                # P1：播放失敗自動換題。只能換「目前還沒答的這一題」，由伺服器抓一首
                # 本局沒出過的新歌、寫回 questions_json（題目順序跟著更新），
                # 不能靠重新整理刷題；一局最多換 3 次，超過就回 400（前端顯示
                # iTunes 連不上、請稍後再試）。不扣分、不計答錯、不影響連擊，
                # 因為答案還沒送出，score/correct/combo 完全不動。
                if game["mode"] == "review":
                    conn.close()
                    self.send_error_json(400, "複習模式不能換題。")
                    return
                if next_index >= len(questions):
                    conn.close()
                    self.send_error_json(400, "已經沒有題目了。")
                    return
                q = questions[next_index]
                if data.get("question_id", "") != q["question_id"]:
                    conn.close()
                    self.send_error_json(400, "請按順序作答。")
                    return
                repl_count = int(game.get("replacements") or 0)
                if repl_count >= 3:
                    conn.close()
                    self.send_error_json(400, "一局最多只能換 3 次題目，iTunes 好像連不上，請稍後再試。")
                    return
                new_q = _fetch_replacement_question(game)
                if not new_q:
                    conn.close()
                    self.send_error_json(502, "iTunes 暫時連不上，換題失敗，請稍後再試。")
                    return
                new_qs = list(questions)
                new_qs[next_index] = new_q
                starts = json.loads(game.get("starts_json") or "{}")
                starts.pop(q["question_id"], None)
                cur = conn.execute(
                    "UPDATE game_sessions SET questions_json = ?, starts_json = ?, replacements = ? "
                    "WHERE game_id = ? AND questions_json = ? AND status = 'active'",
                    (json.dumps(new_qs, ensure_ascii=False), json.dumps(starts, ensure_ascii=False),
                     repl_count + 1, game_id, game.get("questions_json") or "[]"))
                if cur.rowcount != 1:
                    conn.close()
                    self.send_error_json(400, "換題失敗，請再試一次。")
                    return
                conn.commit()
                conn.close()
                self.send_json({"ok": True, "replaced": True,
                                "question": _public_question(new_q),
                                "replacements_left": 3 - (repl_count + 1)})
                return
            if action == "finish":
                # 結算只能執行一次：先用 status='active' 原子搶佔，搶不到就回第一次的結果；
                # 再靠 scores.game_id 唯一約束擋併發，保證一場遊戲最多一筆正式成績。
                total_answered = next_index
                lives = _lives_for(game["mode"], game["correct"], total_answered)
                complete = total_answered >= len(questions) or (lives is not None and lives <= 0)
                if not complete:
                    conn.close()
                    self.send_error_json(400, f"還沒答完（已答 {total_answered}/{len(questions)} 題），不能結算。")
                    return
                result = None
                for _attempt in range(5):
                    try:
                        if isinstance(conn, _PgConn):
                            cur = conn.execute(
                                "UPDATE game_sessions SET status = 'finishing' WHERE game_id = ? AND status = 'active'",
                                (game_id,))
                            claimed = cur.rowcount == 1
                        else:
                            conn.isolation_level = None
                            conn.execute("BEGIN IMMEDIATE")
                            g2 = _load_game(conn, game_id)
                            if not g2 or g2["status"] != "active":
                                conn.execute("ROLLBACK")
                                claimed = False
                            else:
                                conn.execute("UPDATE game_sessions SET status = 'finishing' WHERE game_id = ?",
                                             (game_id,))
                                claimed = True
                        if not claimed:
                            if not isinstance(conn, _PgConn):
                                pass  # 已 ROLLBACK 或未開始交易
                            fresh = _load_game(conn, game_id)
                            if fresh and fresh["status"] == "finished" and fresh.get("finished_result_json"):
                                result = json.loads(fresh["finished_result_json"])
                                break
                            conn.close()
                            self.send_error_json(400, "這場遊戲已經結算過了。")
                            return
                        # 闖關：通關關卡＝該關達標就是本關，否則是上一關
                        camp_level = 0
                        if game["mode"] == "campaign":
                            target = CAMPAIGN_TARGETS[game["campaign_level"] - 1]
                            camp_level = game["campaign_level"] if game["score"] >= target else game["campaign_level"] - 1
                        score_id = None
                        score_row = None
                        # P4：好友挑戰——同一挑戰同一玩家只算第一次完成的那局。
                        # 重複挑戰（challenge_attempts 已有該玩家紀錄）不寫榜、不給經驗值、
                        # 不更新挑戰紀錄，但仍可玩完、看自己的成績；第一次才寫榜／給經驗值／記一筆。
                        chal_id = (game.get("challenge_id") or "")
                        chal_row = None
                        repeat_challenge = False
                        if chal_id:
                            _cr = conn.execute("SELECT * FROM challenges WHERE challenge_id = ?",
                                               (chal_id,)).fetchone()
                            chal_row = dict(_cr) if _cr else None
                            _att = conn.execute(
                                "SELECT id FROM challenge_attempts WHERE challenge_id = ? AND player_id = ?",
                                (chal_id, player_id)).fetchone()
                            repeat_challenge = bool(_att)
                        # P0 收尾：闖關暫不進正式榜——關卡由前端選擇，伺服器無法驗證玩家是否真的
                        # 通過上一關才選下一關（見 MIGRATION-P0.md 第 15 節）。遊玩、達標、解鎖下一關
                        # 的功能照常（解鎖進度只存在前端本機），只是不寫入正式排行榜；
                        # 複習模式本來就不寫榜，闖關現在比照辦理。等伺服器端保存每關通過紀錄後再開放。
                        if game["mode"] != "review" and game["mode"] != "campaign" and not repeat_challenge:
                            try:
                                scope_key = _scope_key_from_game(game)
                                cur = conn.execute(
                                    "INSERT INTO scores (name, score, correct, total, mode, room, artist, era, "
                                    "categories, player_id, verified, difficulty, answer_mode, question_count, campaign_level, game_id, scope_key) "
                                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?)",
                                    (game["name"], game["score"], game["correct"], total_answered,
                                     game["mode"], game["room"], game["artist"], game["era"],
                                     game["categories"], player_id, game["difficulty"], game["answer_mode"],
                                     total_answered, camp_level, game_id, scope_key))
                                score_id = cur.lastrowid
                            except Exception:
                                # 唯一約束觸發：併發的另一邊已經寫入了，改拿現有的那筆。
                                conn.execute("ROLLBACK") if not isinstance(conn, _PgConn) else conn._conn.rollback()
                                fresh = _load_game(conn, game_id)
                                if fresh and fresh["status"] == "finished" and fresh.get("finished_result_json"):
                                    result = json.loads(fresh["finished_result_json"])
                                    break
                                row = conn.execute("SELECT * FROM scores WHERE game_id = ?", (game_id,)).fetchone()
                                if row:
                                    score_id = row["id"]
                                    score_row = dict(row)
                                else:
                                    raise
                        if score_row is None and score_id is not None:
                            row = conn.execute("SELECT * FROM scores WHERE id = ?", (score_id,)).fetchone()
                            score_row = dict(row) if row else None
                        # P3：經驗值跟 finish 結算綁在同一筆交易裡發放（上面已搶佔
                        # status='finishing'，重複／併發 finish 走冪等回放，不會再發一次；
                        # xp_ledger.game_id 唯一約束是最後防線）。複習不發經驗值，
                        # 但仍回傳目前累積經驗值，讓前端顯示段位不變。
                        # P4：重複挑戰也不發經驗值（否則靠同一組已知題目一直重玩就能刷經驗值）。
                        if game["mode"] != "review" and not repeat_challenge:
                            xp_info = _award_xp(conn, player_id, game["name"], game_id,
                                                game["mode"], game["difficulty"],
                                                game["correct"], total_answered)
                        else:
                            xp_info = _xp_info(_get_player_xp(conn, player_id), 0)
                        result = {"ok": True, "finished": True, "game_id": game_id,
                                  "mode": game["mode"], "score": game["score"],
                                  "scope_key": _scope_key_from_game(game),
                                  "correct": game["correct"], "total": total_answered,
                                  "max_combo": game["max_combo"], "campaign_level": camp_level,
                                  "campaign_passed": bool(camp_level >= game["campaign_level"]) if game["mode"] == "campaign" else False,
                                  "score_id": score_id, "score_row": score_row,
                                  "xp": xp_info}
                        now = _utcnow_str()
                        # P4：挑戰對比＋第一次挑戰紀錄（跟寫榜／經驗值同一筆交易）。
                        # 第一次才記一筆 challenge_attempts；重複挑戰不記、不更新。
                        if chal_row:
                            oc, ot = int(chal_row["origin_correct"]), int(chal_row["origin_total"])
                            me_key = _challenge_cmp(game["correct"], total_answered, game["score"])
                            og_key = _challenge_cmp(oc, ot, int(chal_row["origin_score"]))
                            winner = ("challenger" if me_key > og_key else
                                      "origin" if me_key < og_key else "tie")
                            result["challenge"] = {
                                "challenge_id": chal_id,
                                "origin_name": chal_row["origin_name"],
                                "origin_score": int(chal_row["origin_score"]),
                                "origin_correct": oc, "origin_total": ot,
                                "is_first_attempt": not repeat_challenge,
                                "winner": winner}
                            if not repeat_challenge:
                                conn.execute(
                                    "INSERT INTO challenge_attempts (challenge_id, player_id, name, game_id, "
                                    "score, correct, total, xp) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                                    (chal_id, player_id, game["name"], game_id, game["score"],
                                     game["correct"], total_answered,
                                     xp_info["xp_gained"] if xp_info else 0))
                        conn.execute("UPDATE game_sessions SET status = 'finished', finished_at = ?, "
                                     "score_id = ?, finished_result_json = ? WHERE game_id = ?",
                                     (now, score_id, json.dumps(result, ensure_ascii=False), game_id))
                        # SQLite 這裡是手動 BEGIN IMMEDIATE，必須用 COMMIT 陳述式提交；
                        # conn.commit() 在 isolation_level=None 時是 no-op，關連線會 rollback。
                        if isinstance(conn, _PgConn):
                            conn.commit()
                        else:
                            conn.execute("COMMIT")
                        break
                    except Exception as e:
                        is_locked = "locked" in str(e).lower() or "database is locked" in str(e).lower()
                        try:
                            if isinstance(conn, _PgConn):
                                conn._conn.rollback()
                            else:
                                conn.execute("ROLLBACK")
                        except Exception:
                            pass
                        if is_locked and _attempt < 4:
                            time.sleep(0.15)
                            continue
                        conn.close()
                        raise
                conn.close()
                if result is None:
                    self.send_error_json(400, "這場遊戲已經結算過了。")
                    return
                self.send_json(result)
                return
            # ---- action == "answer" ----
            if next_index >= len(questions):
                conn.close()
                self.send_error_json(400, "已經沒有題目了，請結算。")
                return
            q = questions[next_index]
            if data.get("question_id", "") != q["question_id"]:
                conn.close()
                self.send_error_json(400, "請按順序作答，不能跳題。")
                return
            clip = _clip_seconds(game["mode"], game["difficulty"], q.get("event", "none"), game["correct"])
            try:
                elapsed = float(data.get("elapsed", clip))
            except Exception:
                elapsed = float(clip)
            if not (0 <= elapsed <= 60):
                conn.close()
                self.send_error_json(400, "作答秒數不正確。")
                return
            try:
                listen_level = int(data.get("listen_level", 0))
            except Exception:
                listen_level = 0
            listen_level = max(0, min(2, listen_level))
            try:
                extra_seconds = int(data.get("extra_seconds", 0))
            except Exception:
                extra_seconds = 0
            if extra_seconds not in (0, 8, 16):
                conn.close()
                self.send_error_json(400, "延長秒數不正確。")
                return
            elapsed = min(elapsed, min(30, clip + extra_seconds))
            # 伺服器端計時驗證：有記錄到題目開始播放的時間時，作答時間必須對得上；
            # 宣稱只聽了 1 秒、實際 10 秒後才送出，就擋掉（但思考／打字期不算在片段秒數內）。
            starts = json.loads(game.get("starts_json") or "{}")
            started_at = starts.get(q["question_id"])
            if started_at:
                try:
                    t0 = datetime.strptime(started_at, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
                    server_elapsed = (datetime.now(timezone.utc) - t0).total_seconds()
                    think = 20 if game["answer_mode"] == "typing" else 5
                    if elapsed < clip and server_elapsed > elapsed + 5:
                        conn.close()
                        self.send_error_json(400, "作答時間不符，請重新作答。")
                        return
                    if server_elapsed > clip + think + 60:
                        conn.close()
                        self.send_error_json(400, "作答逾時，請重新作答。")
                        return
                except ValueError:
                    pass
            is_last = next_index == len(questions) - 1
            picked, is_right, close = "", False, False
            if data.get("giveup"):
                # 「不知道」或思考逾時：算答錯，不扣分以外的懲罰（地獄模式照舊 −200）。
                picked, is_right = "", False
            elif game["answer_mode"] == "choice":
                opt_id = data.get("option_id", "")
                opt = next((o for o in q["options"] if o["option_id"] == opt_id), None)
                if opt is None:
                    conn.close()
                    self.send_error_json(400, "選項不正確。")
                    return
                picked = opt["title"]
                is_right = picked == q["title"]
            else:
                text = data.get("answer_text", "")
                if not isinstance(text, str) or not text.strip() or len(text.strip()) > 50:
                    conn.close()
                    self.send_error_json(400, "打字答案不能是空的，最多 50 個字。")
                    return
                picked = text.strip()
                a, b = _norm_text(picked), _norm_text(q["title"])
                allow = 2 if len(q["title"]) >= 5 else 1
                dist = _lev(a, b)
                is_right = (a == b) or dist <= allow
                if not is_right and dist <= allow + 2:
                    # 差一點點：跟舊版一樣讓玩家再試一次，這次不計分、不算答過。
                    conn.close()
                    self.send_json({"ok": True, "correct": False, "close": True, "answered": False,
                                    "gained": 0, "score": game["score"], "correct_count": game["correct"],
                                    "combo": game["combo"], "total_answered": next_index})
                    return
            gained, new_combo = (0, 0)
            if is_right:
                gained, new_combo = _score_gain(
                    game["mode"], game["difficulty"], game["answer_mode"],
                    q.get("event", "none"), elapsed, listen_level, is_last,
                    game["combo"], game["correct"])
            else:
                new_combo = 0
                if game["difficulty"] == "hell":
                    gained = -200  # 地獄答錯 −200（最後統一不低於 0）
            new_score = max(0, game["score"] + gained)
            new_correct = game["correct"] + (1 if is_right else 0)
            new_max_combo = max(game["max_combo"], new_combo)
            # 寶箱題：答對才由伺服器發一個道具（隨機一種），直接寫進 items_json；
            # 舊版是前端自己隨機加，前端改數字就能無限刷道具，現在改由伺服器決定。
            items = _game_items(game)
            chest_item = None
            if is_right and q.get("event") == "chest":
                chest_item = random.choice(["half", "extend", "change"])
                items[chest_item] += 1
            new_answers = dict(answers)
            new_answers[q["question_id"]] = {
                "picked": picked, "right": is_right, "gained": gained if is_right else (gained if gained < 0 else 0),
                "secs": round(elapsed, 1), "title": q["title"], "artist": q["artist"]}
            old_answers_json = game.get("answers_json") or "{}"
            old_items_json = game.get("items_json") or "{}"
            cur = conn.execute(
                "UPDATE game_sessions SET answers_json = ?, items_json = ?, score = ?, correct = ?, combo = ?, max_combo = ? "
                "WHERE game_id = ? AND answers_json = ? AND items_json = ? AND status = 'active'",
                (json.dumps(new_answers, ensure_ascii=False), json.dumps(items),
                 new_score, new_correct,
                 new_combo, new_max_combo, game_id, old_answers_json, old_items_json))
            if cur.rowcount != 1:
                # 樂觀鎖沒搶到：同一題已經被另一邊先寫入了，不重複計分。
                conn.close()
                self.send_error_json(400, "這題已經答過了，不能重複計分。")
                return
            conn.commit()
            conn.close()
            total_answered = next_index + 1
            lives = _lives_for(game["mode"], new_correct, total_answered)
            finished_now = total_answered >= len(questions) or (lives is not None and lives <= 0)
            self.send_json({"ok": True, "correct": is_right, "close": False, "answered": True,
                            "gained": gained if is_right else 0, "score": new_score,
                            "correct_count": new_correct, "combo": new_combo,
                            "max_combo": new_max_combo, "total_answered": total_answered,
                            "lives": lives, "finished_now": finished_now,
                            "correct_title": q["title"], "correct_artist": q["artist"],
                            # 答完該題才回傳真實封面（作答前不給）；道具餘數也由伺服器回傳，前端照著顯示。
                            "artworkUrl": q.get("artworkUrl", ""),
                            "items": items, "chest_item": chest_item,
                            "event": q.get("event", "none"),
                            "next_question_id": questions[total_answered]["question_id"] if total_answered < len(questions) else None})
            return

        # ---- P4：好友挑戰（/api/challenges）----
        # 挑戰碼由伺服器產生（8 碼隨機、唯一），題目快照與設定存在 challenges 表；
        # 挑戰者開局玩的是同一組題目、同一順序、同一難度與作答方式，不是隨機新題。
        # 查詢挑戰內容不回傳題目與答案（只回原玩家成績與各挑戰者的最佳成績）。
        # 挑戰沒有有效期限；原玩家不能挑戰自己的局（答案早就知道）。
        if len(parts) >= 2 and parts[0] == "api" and parts[1] == "challenges":
            ip = self.client_address[0]
            if not check_rate_limit(ip, "challenge", 30, 60):
                self.send_error_json(429, "操作太頻繁了，請等一分鐘再試。")
                return
            data = _post_json(self)
            if data is None:
                return
            conn = get_db()
            player_id, token = data.get("player_id", ""), data.get("session_token", "")
            if not _verify_session(conn, player_id, token, ip,
                                   self.headers.get("User-Agent", "")):
                conn.close()
                self.send_error_json(403, "身分驗證失敗，請重新建立玩家身分。")
                return
            # POST /api/challenges：用一局已結算的單人局生成挑戰連結。
            if len(parts) == 2:
                game_id = data.get("game_id", "")
                game = _load_game(conn, game_id)
                if not game:
                    conn.close()
                    self.send_error_json(404, "找不到這場遊戲。")
                    return
                if game["player_id"] != player_id:
                    conn.close()
                    self.send_error_json(403, "這場遊戲不是你的。")
                    return
                if game.get("challenge_id"):
                    conn.close()
                    self.send_error_json(400, "挑戰局不能再生成挑戰連結。")
                    return
                if game["status"] != "finished":
                    conn.close()
                    self.send_error_json(400, "這場遊戲還沒結算，不能生成挑戰連結。")
                    return
                if game["mode"] == "review":
                    conn.close()
                    self.send_error_json(400, "複習局不能生成挑戰連結。")
                    return
                existing = conn.execute(
                    "SELECT challenge_id FROM challenges WHERE origin_game_id = ?",
                    (game_id,)).fetchone()
                if existing:
                    conn.close()
                    self.send_json({"ok": True, "challenge_id": existing["challenge_id"],
                                    "already_exists": True})
                    return
                code = _gen_challenge_code(conn)
                if not code:
                    conn.close()
                    self.send_error_json(502, "挑戰碼產生失敗，請再試一次。")
                    return
                total = len(_game_answers(game))
                conn.execute(
                    "INSERT INTO challenges (challenge_id, origin_game_id, origin_player_id, "
                    "origin_name, origin_score, origin_correct, origin_total, mode, difficulty, "
                    "answer_mode, campaign_level, categories, artists, artist, year_ranges, era, "
                    "questions_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (code, game_id, player_id, game["name"], game["score"], game["correct"],
                     total, game["mode"], game["difficulty"], game["answer_mode"],
                     game["campaign_level"], game["categories"], game["artists"], game["artist"],
                     game["year_ranges"], game["era"], game.get("questions_json") or "[]",
                     _utcnow_str()))
                conn.commit()
                conn.close()
                self.send_json({"ok": True, "challenge_id": code, "already_exists": False}, status=201)
                return
            # 以下是 /api/challenges/<code>[/start]
            code = (parts[2] or "").strip().upper()
            if not CHALLENGE_CODE_RE.match(code):
                conn.close()
                self.send_error_json(400, "挑戰碼格式不正確（8 碼大寫英文字母或數字，不含 I、O、0、1）。")
                return
            chal = _load_challenge(conn, code)
            if not chal:
                conn.close()
                self.send_error_json(404, "找不到這個挑戰，挑戰碼可能打錯了。")
                return
            if len(parts) == 3:
                # 查挑戰內容：原玩家成績＋各挑戰者的最佳成績（每人只留第一次完成的那局）。
                # 不回傳題目、正確答案、player_id；挑戰碼本身不算祕密（知道碼就能玩）。
                rows = conn.execute(
                    "SELECT player_id, name, score, correct, total, xp, created_at "
                    "FROM challenge_attempts WHERE challenge_id = ?",
                    (code,)).fetchall()
                conn.close()
                atts = [dict(r) for r in rows]
                atts.sort(key=lambda a: (-_challenge_cmp(int(a["correct"]), int(a["total"]),
                                                           int(a["score"]))[0],
                                             -int(a["score"]), a["created_at"]))
                my = next((a for a in atts if a["player_id"] == player_id), None)
                pub = [{"name": a["name"], "score": int(a["score"]), "correct": int(a["correct"]),
                        "total": int(a["total"]), "xp": int(a["xp"]),
                        "created_at": a["created_at"]} for a in atts]
                my_pub = None
                if my:
                    my_pub = {"name": my["name"], "score": int(my["score"]),
                              "correct": int(my["correct"]), "total": int(my["total"]),
                              "xp": int(my["xp"]), "created_at": my["created_at"]}
                self.send_json({"ok": True, "challenge_id": code,
                                "origin": {"name": chal["origin_name"],
                                           "score": int(chal["origin_score"]),
                                           "correct": int(chal["origin_correct"]),
                                           "total": int(chal["origin_total"])},
                                "mode": chal["mode"], "difficulty": chal["difficulty"],
                                "answer_mode": chal["answer_mode"],
                                "created_at": chal["created_at"],
                                "attempts": pub, "my_attempt": my_pub,
                                "attempt_count": len(pub),
                                "leader": _challenge_leader(chal, atts)})
                return
            if len(parts) == 4 and parts[3] == "start":
                # 開一局挑戰：題目快照原封不動（同一組題目、同一順序、同一設定），
                # 房間不帶入（挑戰成績進全站榜，跟原局同模式／難度／範圍的榜比）。
                if chal["origin_player_id"] == player_id:
                    conn.close()
                    self.send_error_json(400, "不能挑戰自己的局，答案你早就知道了。")
                    return
                name = data.get("name", "")
                if not isinstance(name, str) or not name.strip() or len(name.strip()) > 20:
                    conn.close()
                    self.send_error_json(400, "名字不能是空的，最多 20 個字。")
                    return
                name = name.strip()
                questions = json.loads(chal.get("questions_json") or "[]")
                if not questions:
                    conn.close()
                    self.send_error_json(410, "這個挑戰的題目已經找不到了。")
                    return
                game_id = uuid.uuid4().hex
                now = _utcnow_str()
                exp = (datetime.now(timezone.utc) + timedelta(seconds=GAME_TTL_SECONDS)).strftime("%Y-%m-%d %H:%M:%S")
                ua = self.headers.get("User-Agent", "")
                prow = conn.execute("SELECT id FROM players WHERE player_id = ?", (player_id,)).fetchone()
                if prow:
                    conn.execute("UPDATE players SET name = ?, ip_hash = ?, ua_hash = ?, updated_at = ? "
                                 "WHERE player_id = ?", (name, _sha256(ip), _sha256(ua), now, player_id))
                else:
                    conn.execute("INSERT INTO players (player_id, name, ip_hash, ua_hash, created_at, updated_at) "
                                 "VALUES (?, ?, ?, ?, ?, ?)",
                                 (player_id, name, _sha256(ip), _sha256(ua), now, now))
                conn.execute(
                    "INSERT INTO game_sessions (game_id, player_id, name, mode, difficulty, answer_mode, "
                    "room, artist, era, campaign_level, categories, artists, year_ranges, count, seed, "
                    "sprint, questions_json, items_json, challenge_id, created_at, expires_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (game_id, player_id, name, chal["mode"], chal["difficulty"], chal["answer_mode"],
                     "", chal["artist"], chal["era"], chal["campaign_level"], chal["categories"],
                     chal["artists"], chal["year_ranges"], len(questions), "", 0,
                     json.dumps(questions, ensure_ascii=False),
                     json.dumps({"half": 1, "extend": 1, "change": 1}), code, now, exp))
                conn.commit()
                game = _load_game(conn, game_id)
                conn.close()
                out = _public_game(game)
                out["challenge_id"] = code
                self.send_json(out, status=201)
                return
            conn.close()
            self.send_error_json(404, "找不到這個網址。")
            return

        # ---- P2：同步對戰（/api/sync/*）----
        if len(parts) >= 2 and parts[0] == "api" and parts[1] == "sync":
            _sync_dispatch(self, parts)
            return

        if parsed.path == "/api/scores":
            # P0：舊版直接提交任意分數的 API 已停用（410 Gone）。
            # 分數只能由伺服器在 finish 時寫入，不再接受前端算好的 score/correct/total。
            self.send_error_json(410, "直接送分已停用，請用新版遊戲流程上榜（開局、作答、結算）。")
            return
        self.send_error_json(404, "找不到這個網址。")
        return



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
