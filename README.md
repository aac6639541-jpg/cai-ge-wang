# 猜歌王・共用排行榜（完整版）

朋友們打開同一個連結、玩同一場遊戲、分數全部進同一份排行榜。
這是 Muse 裡精美版猜歌王的獨立部署版：首頁舞台橫幅、桌面雙欄、遊戲舞台化、結果成績卡都搬過來了，
不用安裝任何套件，Python 內建的功能就夠了。

線上版本：https://cai-ge-wang.onrender.com

## 這個版本有什麼

| 功能 | 說明 |
|---|---|
| 4 種玩法 | 經典模式 10 首、每日挑戰 5 首（每天同組題目）、生存模式 3 條命撐 20 首、闖關模式 10 關（目標 2000–4250 分），另有錯題複習 |
| 出題範圍 | 14 類可複選（華語、台語、粵語、西洋、日韓、影視、動漫、搖滾、饒舌、情歌、勵志、合唱、偶像）、66 位歌手可複選＋搜尋＋橫向滑動、年代、選擇題／打字、輕鬆／普通／地獄 |
| 計分 | 答對基礎分 max(500, 1000 − 秒數×25)；延長打折 ×0.6／×0.35；打字 ×1.6；雙倍 ×2、極速 ×1.5、最後一首 ×2；連擊每首 +100（上限 300）；地獄答錯 −200 |
| 道具與隨機事件 | 每局各 1 個：刪去一半、免費延長、換一首；隨機事件雙倍／極速／寶箱 |
| 遊戲舞台 | 黑膠圓盤填滿專輯封面、外圈金色播放進度環、16 條音波、連擊紅色脈動徽章、選項附歌手＋年代小字 |
| 結果 | 成績卡可一鍵產生 PNG 下載或分享，也可複製文字成績；另有逐題明細 |
| 排行榜 | 共用排行榜，全部／今天／最近 7 天 × 模式篩選；前三名金銀銅頒獎台，空榜有獎盃插圖 |
| 我的戰績 | 6 級段位（新手聽眾 → 猜歌王，依累計總分）、12 個成就、答對率與最佳成績 |
| 錯題本 | 答錯自動存入，可重聽 30 秒試聽、可移除、可開複習挑戰（最多 10 首） |

個人進度（暱稱、段位、成就、錯題本、闖關解鎖）存在瀏覽器 localStorage，因為這個版本沒有登入；
共用排行榜存在伺服器 `scores.db`，大家看到的是同一份。

## 資料夾裡有什麼

| 檔案 | 用途 |
|---|---|
| `server.py` | 伺服器程式：送網頁、出題（即時向 iTunes 抓 30 秒試聽與封面）、收分數、存進資料庫、算排行榜 |
| `public/index.html` | 完整版遊戲網頁：全部畫面與玩法都在這一個檔案裡 |
| `requirements.txt` | 寫明不需要安裝任何套件 |
| `.gitignore` | 叫 GitHub 忽略資料庫檔案和快取 |
| `scores.db` | 分數資料庫，第一次執行 `server.py` 時自動產生，不用上傳 |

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

> **已經部署過、要更新到新版時**：不用重新建儲存庫或重新建服務。
> 直接到 GitHub 的 `cai-ge-wang` 儲存庫，把新的 `server.py` 和 `public/index.html` 上傳覆蓋
> （點檔案進去按 `Edit`／或用 `uploading an existing file` 再傳一次），按 `Commit changes`，
> Render 偵測到 GitHub 有新提交就會自動重新部署，幾分鐘後新版就上線了。
> 舊的排行榜分數在免費方案重部署時可能被清空（見下方限制）。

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
5. 按 `Create Web Service`（或 `Deploy web service`），等幾分鐘部署完成。
6. 部署好之後，頁面上方會出現一個網址，像是 `https://cai-ge-wang.onrender.com`，
   把它複製起來，傳給朋友，就是共用排行榜的連結了。

## 伺服器提供的 API

- `GET /api/health`：回 `{"ok": true}`，用來確認伺服器還活著。
- `GET /api/catalog`：回 66 位歌手與 14 類分類。
- `GET /api/questions?categories=mandarin&artists=&yearMin=0&yearMax=0&count=10&mode=classic`：
  出題。`mode=daily` 時用台北日期當種子，全台同組題目。
- `POST /api/scores`：送分數，`{"name","score","correct","total","mode"}`，通過檢查才存進資料庫。
- `GET /api/leaderboard?period=all|today|week&mode=`：前 50 名，排序為分數 → 送出時間。

## 免費方案要注意的事（老實說）

1. **免費服務會睡覺。** Render 免費方案在一段時間沒人使用後會休眠，
   第一個人打開時要等 30 秒到 1 分鐘才會醒來，之後就正常了。
   朋友如果說「打不開」，請他等一下、重新整理一次就好。
2. **分數可能會在重新部署時不見。** 分數存在 `scores.db` 這個檔案裡，
   Render 免費方案重開或重新部署時，檔案可能被清空。
   跟朋友玩玩是完全夠用的；如果以後想讓分數永久保存，
   就要改用 Render 的 Persistent Disk（付費）或接一個正式的資料庫（例如 PostgreSQL），
   到時再升級就好，不用現在煩惱。
3. **沒有登入，誰都能送分。** 只要知道網址就能送分數，名字也可以隨便填。
   目前只有每分鐘每個 IP 最多 30 次的速率限制，認真要洗分還是有辦法，
   玩熟人小圈子沒問題，公開大賽不適合。
4. **歌曲試聽靠 iTunes。** 試聽與封面是即時向 iTunes 要的，
   iTunes 連不上或該首歌沒有試聽時，那題會抓不到，換個範圍或稍後再試；
   排行榜本身不受影響，還是可以正常送分、看榜。

## 和 Muse 版的差別

- Muse 版題庫是固定 189 首自訂歌單；獨立版改用伺服器即時向 iTunes 抓歌，
  歌手 66 位、分類 14 類相同，但實際出到的歌不完全一樣，也可能混進 iTunes 搜尋到的同名／冷門曲。
- Muse 版的個人進度（段位、成就、錯題本）存在 Muse 的資料庫；獨立版存在各人瀏覽器 localStorage，
  換裝置或清掉瀏覽器資料，個人進度會不見，但共用排行榜的分數還在伺服器。
- Muse 版沒有即時多人對戰房間，獨立版也一樣，以排行榜、每日同題與成績卡分享代替。
- 獨立版沒有使用 Google Fonts 外連字體，字體全部用系統字，不會因為字體載不到而破版。

## 程式怎麼運作（給正在學 Python 的你）

`server.py` 只有一個檔案，從上到下是這樣：

- **開頭的 import**：`http.server` 是 Python 內建的網頁伺服器，`sqlite3` 是內建資料庫，
  `json` 用來讀寫 JSON，`os` 用來讀環境變數（例如 `PORT`），`urllib` 用來向 iTunes 抓歌。
- **`ARTISTS` / `CATEGORIES` / `CATEGORY_ARTISTS`**：66 位歌手、14 類分類，以及每類對應的歌手池。
- **`get_db()`**：連到 `scores.db`，如果 `scores` 資料表還不存在就建立它。
  資料表有 7 欄：`id`（編號，自動增加）、`name`（名字）、`score`（分數）、
  `correct`（答對題數）、`total`（總題數）、`mode`（模式）、`created_at`（送出時間）。
- **`check_rate_limit()`**：記住每個 IP 最近一分鐘送了幾次分數，
  超過 30 次就擋下來，避免有人一直洗分數。這份記錄只存在記憶體，重開伺服器就清空。
- **`taipei_today_start_utc()`**：算出台北時間今天凌晨 0 點，
  用來篩選「今天」的排行榜（資料庫存的是 UTC 時間，所以要換算）。
- **`_itunes_search()` / `build_questions()`**：用 `ThreadPoolExecutor` 同時向 iTunes 問幾位歌手的歌，
  去重、依年代篩選、洗牌、每題配 3 個干擾選項，再依機率加上雙倍／極速／寶箱事件。
  `mode=daily` 時用台北日期當亂數種子，所以同一天大家拿到同組題目。
- **`Handler` 類別**：真正處理每一次瀏覽器要求的地方。
  - `GET /api/health`：回 `{"ok": true}`，用來確認伺服器還活著。
  - `GET /api/catalog`：回歌手與分類清單。
  - `GET /api/questions`：出題，見上方 API 說明。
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
- **iTunes 抓不到歌**：歌曲是即時向 iTunes 要的，
  檢查網路、稍後再試；排行榜本身不受影響，還是可以正常送分、看榜。
- **換了裝置，段位／成就／錯題本不見了**：個人進度存在瀏覽器 localStorage，只認這台裝置的瀏覽器，
  換裝置要重玩；共用排行榜的分數存在伺服器，不會不見（免費方案重部署除外）。
