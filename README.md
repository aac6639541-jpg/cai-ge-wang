# 猜歌王・共用排行榜

朋友們打開同一個連結、玩同一場遊戲、分數全部進同一份排行榜。
這個資料夾就是整份程式：不用安裝任何套件，Python 內建的功能就夠了。

## 資料夾裡有什麼

| 檔案 | 用途 |
|---|---|
| `server.py` | 伺服器程式：送網頁給瀏覽器、收分數、存進資料庫、算排行榜 |
| `public/index.html` | 示範版遊戲網頁：聽歌猜歌名、送分數、看排行榜 |
| `requirements.txt` | 寫明不需要安裝任何套件 |
| `.gitignore` | 叫 GitHub 忽略資料庫檔案和快取 |
| `scores.db` | 分數資料庫，第一次執行 `server.py` 時自動產生 |

## 共用排行榜是怎麼運作的

一句話：**瀏覽器 → 伺服器 → 資料庫 → 排行榜**。

1. 你和朋友都打開同一個網址，看到的是同一台伺服器送出的網頁。
2. 玩完遊戲、輸入名字、按下送出，瀏覽器把分數用 `POST /api/scores` 傳給伺服器。
3. 伺服器檢查分數沒問題，就把它存進 `scores.db`（SQLite 資料庫，一個檔案就是整個資料庫）。
4. 任何人打開排行榜，瀏覽器用 `GET /api/leaderboard` 向伺服器要前 50 名，伺服器從資料庫讀出來回傳。

因為分數都存在同一台伺服器的同一個資料庫，所以大家看到的是同一份排行榜。
如果你只在本機執行（`localhost`），只有你自己的電腦連得到；放到網路上之後，朋友才能一起玩。

## 先在本機試跑

1. 確認電腦有裝 Python 3（在終端機輸入 `python --version`，有出現 `Python 3.x` 就可以；沒有的話先到 python.org 下載安裝）。
2. 打開終端機，進入這個資料夾。
3. 執行：
   ```
   python server.py
   ```
   看到 `猜歌王排行榜伺服器啟動了：http://localhost:8000` 就表示成功了。
4. 用瀏覽器打開 http://localhost:8000 ，玩一局、送出分數，看看排行榜有沒有出現你的名字。
5. 要停止伺服器，在終端機按 `Ctrl+C`。

> 如果出現 `port already in use`（連接埠已被占用），表示 8000 已經被別的程式用了，
> 改用別的連接埠：`PORT=8123 python server.py`（Windows 的 PowerShell 用
> `$env:PORT=8123; python server.py`），再打開 http://localhost:8123 。

## 放到網路上（免費，用 Render）

這樣朋友才能用你的連結一起玩。全部免費，不用寫任何指令。

### 第 1 步：把檔案傳到 GitHub

1. 到 [github.com](https://github.com) 註冊一個免費帳號（已有帳號就直接登入）。
2. 點右上角 `+` → `New repository`（新增儲存庫）。
3. Repository name 輸入 `cai-ge-wang`（名字可以自己取），選 `Public`，按 `Create repository`。
4. 在新頁面點 `uploading an existing file`（上傳現有檔案）。
5. 把這個資料夾裡的檔案**全部選起來拖進去**（`server.py`、`public/`、`requirements.txt`、`.gitignore`），
   不用上傳 `scores.db`（它會被 `.gitignore` 擋下來，本來就不用上傳）。
6. 按 `Commit changes`，完成。

### 第 2 步：在 Render 開一個免費 Web Service

1. 到 [render.com](https://render.com) 用 GitHub 帳號登入（按 `GitHub` 登入，授權即可）。
2. 點 `New +` → `Web Service`。
3. 選剛才的 `cai-ge-wang` 儲存庫，按 `Connect`。
4. 填寫設定：
   - **Name**：`cai-ge-wang`（會變成網址的一部分）
   - **Runtime**：`Python 3`
   - **Build Command**：留空（我們沒有要安裝的套件）
   - **Start Command**：`python server.py`
   - **Instance Type**：選 `Free`
5. 按 `Create Web Service`，等幾分鐘部署完成。
6. 部署好之後，頁面上方會出現一個網址，像是 `https://cai-ge-wang.onrender.com`，
   把它複製起來，傳給朋友，就是共用排行榜的連結了。

## 免費方案要注意的兩件事（老實說）

1. **免費服務會睡覺。** Render 免費方案在一段時間沒人使用後會休眠，
   第一個人打開時要等 30 秒到 1 分鐘才會醒來，之後就正常了。
   朋友如果說「打不開」，請他等一下、重新整理一次就好。
2. **分數可能會在重新部署時不見。** 分數存在 `scores.db` 這個檔案裡，
   Render 免費方案重開或重新部署時，檔案可能被清空。
   跟朋友玩玩是完全夠用的；如果以後想讓分數永久保存，
   就要改用 Render 的 Persistent Disk（付費）或接一個正式的資料庫（例如 PostgreSQL），
   到時再升級就好，不用現在煩惱。

## 接到你原本的猜歌王遊戲

如果你想用原本在 Muse 裡做好的猜歌王遊戲（比較漂亮的那版），
只要在那個遊戲的程式裡加上下面兩段，排行榜就能共用。

**遊戲結束後，送出分數**（把 `https://cai-ge-wang.onrender.com` 換成你自己的 Render 網址）：

```js
// SERVER_URL 是唯一要改的地方：換成你部署好的 Render 網址
const SERVER_URL = "https://cai-ge-wang.onrender.com";

async function submitScore(name, score, correct, total) {
  const res = await fetch(SERVER_URL + "/api/scores", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, score, correct, total, mode: "normal" })
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "送出失敗");
  return data.score;
}
```

**顯示排行榜**：

```js
async function loadLeaderboard(period = "all") {
  // period 可以是 "all"（全部）、"today"（今天）、"week"（最近 7 天）
  const res = await fetch(SERVER_URL + "/api/leaderboard?period=" + period);
  const data = await res.json();
  // data.leaderboard 是陣列，每一筆有 rank、name、score、correct、total
  return data.leaderboard;
}
```

## 程式怎麼運作（給正在學 Python 的你）

`server.py` 只有一個檔案，從上到下是這樣：

- **開頭的 import**：`http.server` 是 Python 內建的網頁伺服器，`sqlite3` 是內建資料庫，
  `json` 用來讀寫 JSON，`os` 用來讀環境變數（例如 `PORT`）。
- **`get_db()`**：連到 `scores.db`，如果 `scores` 資料表還不存在就建立它。
  資料表有 7 欄：`id`（編號，自動增加）、`name`（名字）、`score`（分數）、
  `correct`（答對題數）、`total`（總題數）、`mode`（模式）、`created_at`（送出時間）。
- **`check_rate_limit()`**：記住每個 IP 最近一分鐘送了幾次分數，
  超過 30 次就擋下來，避免有人一直洗分數。這份記錄只存在記憶體，重開伺服器就清空。
- **`taipei_today_start_utc()`**：算出台北時間今天凌晨 0 點，
  用來篩選「今天」的排行榜（資料庫存的是 UTC 時間，所以要換算）。
- **`Handler` 類別**：真正處理每一次瀏覽器要求的地方。
  - `GET /api/health`：回 `{"ok": true}`，用來確認伺服器還活著。
  - `GET /api/leaderboard`：依 `period`（全部／今天／最近 7 天）和 `mode` 篩選，
    用 SQL 的 `ORDER BY score DESC, created_at ASC LIMIT 50` 排出前 50 名，再補上名次。
  - `POST /api/scores`：先檢查速率限制，再檢查名字、分數、題數合不合理，
    錯了就回 400 加上中文錯誤訊息；通過了才 `INSERT` 存進資料庫，回傳存好的那一筆。
  - 其他網址（例如 `/`）：交給 `SimpleHTTPRequestHandler`，直接把 `public/` 裡的檔案送出去。
- **檔案最下面**：`if __name__ == "__main__":` 只有直接執行 `python server.py` 時才會跑，
  先建好資料表，再用 `ThreadingHTTPServer` 在 `0.0.0.0`、環境變數 `PORT` 指定的連接埠（預設 8000）開始等瀏覽器連進來。
  `Threading` 的意思是每個連線用一個執行緒處理，多人同時玩也不會互相卡住。

## 常見問題

- **朋友看到的排行榜是舊的**：請他按重新整理（或排行榜上的「重新整理」按鈕），
  排行榜是每次打開、每次按按鈕才重新向伺服器要的。
- **分數送出後沒出現在排行榜**：先檢查網址是不是 Render 的公開網址（不是 `localhost`），
  再打開 `https://你的網址/api/health`，看到 `{"ok": true}` 表示伺服器正常，
  那就再玩一局、重新整理排行榜看看。
- **本機出現 `port already in use`**：8000 被別的程式占用了，
  改用 `PORT=8123 python server.py`，再開 http://localhost:8123 。
- **iTunes 抓不到歌**：示範版的歌曲是即時向 iTunes 要的，
  檢查網路、稍後再試；排行榜本身不受影響，還是可以正常送分、看榜。
