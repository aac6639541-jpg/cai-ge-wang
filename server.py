# 猜歌王・共用排行榜伺服器
# 只用 Python 標準函式庫（http.server + sqlite3 + json），不用安裝任何套件。
# 執行方式：python server.py，然後用瀏覽器打開 http://localhost:8000
#
# 這個檔案在做三件事：
#   1. 把 public/ 資料夾裡的網頁（index.html）送給瀏覽器。
#   2. 收到瀏覽器 POST 來的分數，檢查沒問題後存進 scores.db（SQLite 資料庫）。
#   3. 收到瀏覽器 GET 排行榜的要求，從資料庫讀出前 50 名回傳。

import json
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

try:
    from zoneinfo import ZoneInfo
    TAIPEI = ZoneInfo("Asia/Taipei")
except Exception:  # 萬一系統沒有時區資料，就用 UTC+8 當作台北時間
    TAIPEI = timezone(timedelta(hours=8))

# 資料庫檔案放在 server.py 旁邊，第一次執行時自動建立。
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "scores.db")
PUBLIC_DIR = os.path.join(BASE_DIR, "public")

# 每個 IP 每分鐘最多送出 30 次分數，超過就回 429（太多要求，請稍後再試）。
RATE_LIMIT_MAX = 30
RATE_LIMIT_WINDOW = 60  # 秒
_submits = {}  # {ip: [時間戳記, ...]}，只存在記憶體裡，重開伺服器就清空


def get_db():
    """連到資料庫，如果 scores 資料表還不存在就建立它。"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # 讓查詢結果可以用欄位名稱取值，例如 row["name"]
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
    """回傳 True 表示這個 IP 還可以送分數，False 表示超過上限。"""
    now = time.time()
    stamps = [t for t in _submits.get(ip, []) if now - t < RATE_LIMIT_WINDOW]
    if len(stamps) >= RATE_LIMIT_MAX:
        _submits[ip] = stamps
        return False
    stamps.append(now)
    _submits[ip] = stamps
    return True


def taipei_today_start_utc():
    """台北時間今天 00:00，換算成 UTC 時間字串（資料庫存的是 UTC 時間）。"""
    now_taipei = datetime.now(TAIPEI)
    start_taipei = now_taipei.replace(hour=0, minute=0, second=0, microsecond=0)
    start_utc = start_taipei.astimezone(timezone.utc)
    return start_utc.strftime("%Y-%m-%d %H:%M:%S")


class Handler(SimpleHTTPRequestHandler):
    # 靜態檔案（index.html 等）都放在 public/ 資料夾。
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=PUBLIC_DIR, **kwargs)

    # ---- 小工具：回傳 JSON ----
    def send_json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_error_json(self, status, message):
        """回傳錯誤訊息，message 用繁體中文寫給使用者看。"""
        self.send_json({"ok": False, "error": message}, status=status)

    # 瀏覽器在跨來源送 POST 之前會先送 OPTIONS 來問可不可以，這裡直接回答可以。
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
            # 健康檢查：伺服器活著就回 {"ok": true}，部署後用來確認。
            self.send_json({"ok": True})
            return

        if path == "/api/leaderboard":
            query = parse_qs(parsed.query)
            period = query.get("period", ["all"])[0]  # all / today / week
            mode = query.get("mode", [""])[0].strip()

            if period not in ("all", "today", "week"):
                self.send_error_json(400, "period 只能是 all、today 或 week。")
                return

            # 依 period 決定要從哪一天開始算。
            where = []
            params = []
            if period == "today":
                where.append("created_at >= ?")
                params.append(taipei_today_start_utc())
            elif period == "week":
                week_ago = (datetime.now(timezone.utc) - timedelta(days=7))
                where.append("created_at >= ?")
                params.append(week_ago.strftime("%Y-%m-%d %H:%M:%S"))
            if mode:
                where.append("mode = ?")
                params.append(mode)

            sql = "SELECT id, name, score, correct, total, mode, created_at FROM scores"
            if where:
                sql += " WHERE " + " AND ".join(where)
            # 分數高排前面，同分先送出的排前面，只取前 50 名。
            sql += " ORDER BY score DESC, created_at ASC LIMIT 50"

            conn = get_db()
            rows = conn.execute(sql, params).fetchall()
            conn.close()

            result = []
            for i, row in enumerate(rows, start=1):
                item = dict(row)
                item["rank"] = i  # 第幾名
                result.append(item)
            self.send_json({"ok": True, "leaderboard": result})
            return

        # 其他 GET 要求：當作靜態檔案處理（例如 / 就是 public/index.html）。
        super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        if parsed.path != "/api/scores":
            self.send_error_json(404, "找不到這個網址。")
            return

        # ---- 速率限制：同一個 IP 一分鐘內送太多分數就擋下來 ----
        ip = self.client_address[0]
        if not check_rate_limit(ip):
            self.send_error_json(429, "送出太頻繁了，請等一分鐘再試。")
            return

        # ---- 讀取並解析瀏覽器送來的 JSON ----
        try:
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            self.send_error_json(400, "送來的資料不是正確的 JSON 格式。")
            return

        if not isinstance(data, dict):
            self.send_error_json(400, "送來的資料格式不正確。")
            return

        # ---- 檢查每一欄，錯了就回 400 並說明原因 ----
        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            self.send_error_json(400, "名字不能是空的。")
            return
        name = name.strip()
        if len(name) > 20:
            self.send_error_json(400, "名字最多 20 個字。")
            return

        score = data.get("score")
        if not isinstance(score, int) or isinstance(score, bool):
            self.send_error_json(400, "分數必須是整數。")
            return
        if score < 0 or score > 100000:
            self.send_error_json(400, "分數必須在 0 到 100000 之間。")
            return

        correct = data.get("correct", 0)
        total = data.get("total", 0)
        if not isinstance(correct, int) or not isinstance(total, int):
            self.send_error_json(400, "答對題數和總題數必須是整數。")
            return
        if isinstance(correct, bool) or isinstance(total, bool):
            self.send_error_json(400, "答對題數和總題數必須是整數。")
            return
        if correct < 0 or total < 0 or correct > total:
            self.send_error_json(400, "答對題數不能比總題數多，也不能是負數。")
            return

        mode = data.get("mode", "normal")
        if not isinstance(mode, str) or not mode.strip():
            mode = "normal"
        mode = mode.strip()[:20]

        # ---- 檢查通過，存進資料庫 ----
        conn = get_db()
        cur = conn.execute(
            "INSERT INTO scores (name, score, correct, total, mode) VALUES (?, ?, ?, ?, ?)",
            (name, score, correct, total, mode),
        )
        conn.commit()
        row_id = cur.lastrowid
        row = conn.execute(
            "SELECT id, name, score, correct, total, mode, created_at FROM scores WHERE id = ?",
            (row_id,),
        ).fetchone()
        conn.close()

        self.send_json({"ok": True, "score": dict(row)}, status=201)


if __name__ == "__main__":
    # 先建好資料表，才啟動伺服器。
    get_db().close()
    port = int(os.environ.get("PORT", "8000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"猜歌王排行榜伺服器啟動了：http://localhost:{port}")
    print("按 Ctrl+C 可以停止。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n伺服器已停止。")
