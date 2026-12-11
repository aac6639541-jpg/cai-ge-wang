# 猜歌王・共用排行榜（完整版）

朋友們打開同一個連結、玩同一場遊戲、分數全部進同一份排行榜。
這是 Muse 裡精美版猜歌王的獨立部署版：首頁舞台橫幅、桌面雙欄、遊戲舞台化、結果成績卡都搬過來了，
不用安裝任何套件，Python 內建的功能就夠了。

線上版本：https://cai-ge-wang.onrender.com

> **分數永久保存（2026-12-11 新增）：** 分數改存 Neon 免費 PostgreSQL，不再只靠 Render 上的
> `scores.db` 檔案，休眠／重開／重新部署都不會再清空排行榜。設定方法見下方
> 「讓分數永久保存（Neon 免費 Postgres）」一節，只要做 3 步：去 Neon 開免費資料庫、
> 複製連線字串、貼到 Render 的環境變數 `DATABASE_URL`，重新部署就好了。
> 沒設定 `DATABASE_URL` 時，程式會退回本機 SQLite `scores.db`（本機測試用），
> 線上那份還是會在重開時不見——所以上傳後一定要照教學把 `DATABASE_URL` 設定好。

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
共用排行榜存在伺服器資料庫：有設定 `DATABASE_URL` 時存在 Neon 免費 PostgreSQL（永久保存），
沒有設定時存在伺服器本機的 `scores.db`（SQLite），大家看到的是同一份。

## 資料夾裡有什麼

| 檔案 | 用途 |
|---|---|
| `server.py` | 伺服器程式：送網頁、出題（即時向 iTunes 抓 30 秒試聽與封面）、收分數、存進資料庫、算排行榜 |
| `public/index.html` | 完整版遊戲網頁：全部畫面與玩法都在這一個檔案裡 |
| `requirements.txt` | 要安裝的套件：`psycopg[binary]`（PostgreSQL 驅動） |
| `.gitignore` | 叫 GitHub 忽略資料庫檔案和快取 |
| `scores.db` | 本機測試用的 SQLite 分數資料庫，第一次執行 `server.py` 時自動產生，不用上傳；線上正式環境改用 Neon Postgres，不用這個檔案 |

## 共用排行榜是怎麼運作的

一句話：**瀏覽器 → 伺服器 → 資料庫 → 排行榜**。

1. 你和朋友都打開同一個網址，看到的是同一台伺服器送出的網頁。
2. 玩完遊戲，瀏覽器呼叫 `POST /api/games/<id>/finish` 請伺服器結算——分數是伺服器在遊戲過程中
   一題一題判分算出來的，不是瀏覽器送上來的（舊版 `POST /api/scores` 已停用，任何人偽造的分數都進不來）。
3. 伺服器檢查分數沒問題，就把它存進資料庫（有 `DATABASE_URL` 時存 Neon PostgreSQL，
   沒有時存本機 `scores.db` SQLite 資料庫，一個檔案就是整個資料庫）。
4. 任何人打開排行榜，瀏覽器用 `GET /api/leaderboard` 向伺服器要排行榜，伺服器從資料庫讀出來回傳（無上限，先比答對率、再比總分，一個名字只留最高分）。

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
> 設定好 `DATABASE_URL` 之後，重新部署不會再清空排行榜；
> 還沒設定 `DATABASE_URL` 之前，免費方案重部署時分數可能被清空（見下方限制）。

### 第 2 步：在 Render 開一個免費 Web Service

1. 到 [render.com](https://render.com) 用 GitHub 帳號登入（按 `GitHub` 登入，授權即可）。
2. 點 `New +` → `Web Service`。
3. 選剛才的 `cai-ge-wang` 儲存庫，按 `Connect`。
4. 填寫設定：
   - **Name**：`cai-ge-wang`（會變成網址的一部分）
   - **Runtime**：`Python 3`
   - **Build Command**：`pip install -r requirements.txt`（要裝 PostgreSQL 驅動 `psycopg`，不能留空）
   - **Start Command**：`python server.py`
   - **Instance Type**：選 `Free`
5. 按 `Create Web Service`（或 `Deploy web service`），等幾分鐘部署完成。
6. 部署好之後，頁面上方會出現一個網址，像是 `https://cai-ge-wang.onrender.com`，
   把它複製起來，傳給朋友，就是共用排行榜的連結了。
7. **接著一定要做下一節「讓分數永久保存」**，把 `DATABASE_URL` 設定好，
   否則分數還是存在 Render 的 `scores.db`，重開／重新部署時可能不見。

## 讓分數永久保存（Neon 免費 Postgres，3 步）

為什麼要做這一步：分數本來存在 Render 免費方案的 `scores.db` 檔案裡，
Render 休眠／重開／重新部署時，這個檔案可能被清空——2026-12-11 線上排行榜
就這樣被清空過一次。改存 Neon 的 PostgreSQL 之後，分數存在 Neon 的資料庫裡，
跟 Render 的伺服器分開，Render 怎麼重開、重新部署，分數都不會不見。

Neon 免費方案不用信用卡，一個帳號可以開 1 個免費專案、512 MB 空間，
對這個小遊戲來說非常夠用（幾萬筆分數也才幾 MB）。

### 第 1 步：去 Neon 開一個免費資料庫

1. 到 [neon.tech](https://neon.tech) 按 `Sign Up`，用 GitHub 帳號登入（跟 Render 一樣用 GitHub 最方便）。
2. 按 `Create Project`（建立專案）。
3. 填寫：
   - **Project name**：`cai-ge-wang`（名字可以自己取）
   - **Region**：選 `Singapore`（新加坡，離台灣最近，連線最快）
   - **Postgres version**：預設的就可以，不用改
4. 按 `Create Project`，等一下就建好了。
5. 建好後頁面會顯示連線資訊，點 `Connection string`（或 `.env`），
   複製那一整串，長這樣（密碼是你自己的，不要貼給別人）：
   ```
   postgresql://你的帳號:你的密碼@ep-xxxxxx.ap-southeast-1.aws.neon.tech/neondb?sslmode=require
   ```
   > 如果只看到分開的 Host／User／Password，Neon 頁面上有個 `Connection string`
   > 的切換，點它就會顯示整串；整串裡一定要有 `?sslmode=require`，沒有的話自己在尾巴加上。

### 第 2 步：把連線字串貼到 Render 的環境變數

1. 到 [render.com](https://render.com) 打開你的 `cai-ge-wang` 服務。
2. 左邊選單點 `Environment`（環境變數）。
3. 按 `Add Environment Variable`（新增環境變數）：
   - **Key**：`DATABASE_URL`
   - **Value**：貼上第 1 步複製的那整串連線字串
4. 按 `Save Changes`，Render 會自動重新部署（幾分鐘）。

### 第 3 步：確認分數真的進了 Postgres

1. 等部署完成，打開 `https://cai-ge-wang.onrender.com/api/health`，
   應該看到 `{"ok": true, "db": "postgres"}`。
   如果看到 `"db": "sqlite"`，表示 `DATABASE_URL` 沒設定好（打錯字或沒存到），
   回第 2 步再檢查一次；也可以到 Render 服務的 `Logs` 看有沒有
   `[警告] 連不上 Postgres` 那行。
2. 玩一局、送出分數，確認排行榜有你的名字。
3. **真正驗證一次**：到 Render 服務頁面按 `Manual Deploy` → `Redeploy`
   （或 `Restart`），等服務重新啟動後，再打開排行榜——分數還在，
   就表示永久保存成功了，以後再也不怕重開清空。
   > 第一次設定好之後，排行榜會是空的（舊的 `scores.db` 分數不會自動搬過去，
   > 而且線上那份在 2026-12-11 已經被清空了，本來就沒東西可搬）。
   > 從設定好那一刻起的新分數，都會永久保存。

### Neon 免費方案的限制（老實說）

1. **閒置會睡覺，但分數不會不見。** Neon 免費方案閒置約 5 分鐘後會縮到 0，
   下一個人連線時要等幾秒喚醒（第一次查詢慢一點，之後就正常），
   資料本身一直都在，不會像 Render 的 `scores.db` 那樣被清空。
2. **連線數有限。** 免費方案同時連線數大約 100 個。這個遊戲的寫法是
   每次請求開一個新連線、用完馬上關掉，不會佔著連線不放，幾十個人同時玩也沒問題；
   但如果很多人同時在同一秒送分，極少數請求可能要多等一下才連上。
3. **不要把連線字串貼給別人。** 那串字裡有資料庫密碼，知道的人就能直接讀／改資料庫。
   只貼在 Render 的環境變數裡就好，不要貼到 GitHub、不要貼到群組。
4. **如果 `DATABASE_URL` 打錯或 Neon 掛掉**，程式會印出警告並暫時退回本機 SQLite，
   網站不會掛掉、還能玩，但那段時間的分數是存在 Render 的 `scores.db`、不是 Postgres，
   下次重開可能會不見。看到排行榜怪怪的，先到 Render `Logs` 看有沒有
   `[警告] 連不上 Postgres`，有的話就檢查 `DATABASE_URL` 是否正確。

## 伺服器提供的 API（2026-12-11 P0 防作弊改版後）

- `GET /api/health`：回 `{"ok": true, "db": "postgres"}`（或 `"sqlite"`），用來確認伺服器還活著、以及現在用哪種資料庫。
- `GET /api/catalog`：回 66 位歌手與 14 類分類。
- `POST /api/session`：簽發玩家身分，回 `player_id`＋`session_token`（90 天滑動續期）。
  伺服器端只存 token 的 SHA-256 雜湊，不存明文；前端存在 localStorage。
- `POST /api/games`：開局。伺服器出題、保存正確答案，只回 `game_id` 與每題
  `question_id`、`previewUrl`、`options`（選項用隨機 `option_id` 識別），
  **絕不回傳正確答案，也不在作答前回傳 `artworkUrl`**（答完該題才在 answer 回應裡給封面）。
  `mode=daily` 時伺服器強制鎖定設定（5 首、普通、選擇題、全部歌手、
  無隨機事件、台北日期種子），前端傳什麼參數都以伺服器為準。
- `POST /api/games/<id>/answer`：作答，由伺服器判斷對錯、計時、計分；每題只能提交一次；
  答完回傳該題的真實封面與道具餘數（寶箱獎勵由伺服器發）。
- `POST /api/games/<id>/finish`：結算，由伺服器直接寫入排行榜，只能結算一次（重複／併發只寫一筆）。
  **闖關模式暫不寫入正式榜**（伺服器無法驗證關卡是否真的解鎖，遊玩與解鎖功能照常）。
- `POST /api/games/<id>/start|hint|eliminate|extend|change|abandon`、`POST /api/games/<id>/resume`：
  記錄題目開始時間、打字提示、刪錯誤選項、免費延長、換一首、中途作廢、重新整理後續玩。
  道具每局每種各 1 個，由伺服器扣次數；`GET /api/games/<id>` 已停用（410），續玩改走 POST。
- `POST /api/scores`：**已停用，410 Gone**（「請用新版遊戲流程上榜」），不再接受前端算好的分數。
- `GET /api/questions`：**已停用，410 Gone**（會洩漏正確答案，改走 `POST /api/games`）。
- `GET /api/leaderboard?period=all|today|week&mode=&difficulty=&answer_mode=&categories=&room=&artist=&era=&minutes=&verified=1|0|all`：
  排行榜無上限；預設 `verified=1` 正式榜（伺服器驗證的成績），可切 `0` 看舊版紀錄；
  排序：經典／每日／前奏先比答對率再比總分，生存先比答對題數再比總分，
  闖關先比最高通關關卡再比總分，同分取最早那局；一個玩家（`player_id`）只留最高分，
  舊資料沿用同暱稱只留最高分；沒帶 `room` 時只看沒加入房間的分數（房間分數只在房間裡比）。
- 詳細的部署、遷移與還原說明見 `MIGRATION-P0.md`。

## 免費方案要注意的事（老實說）

1. **免費服務會睡覺。** Render 免費方案在一段時間沒人使用後會休眠，
   第一個人打開時要等 30 秒到 1 分鐘才會醒來，之後就正常了。
   朋友如果說「打不開」，請他等一下、重新整理一次就好。
2. **分數不會再因為重新部署不見——但前提是 `DATABASE_URL` 要設定好。**
   設定好 Neon 之後，分數存在 Neon 的 PostgreSQL，Render 免費方案重開或重新部署，
   分數都不會不見。還沒設定 `DATABASE_URL` 之前，分數存在 `scores.db` 檔案裡，
   重開或重新部署時可能被清空（2026-12-11 就發生過一次）。
3. **沒有真正登入，只有玩家 ID＋session token。** P0 之後分數只能經伺服器驗證的遊戲流程上榜，
   不能直接送任意分數；每個玩家有伺服器簽發的 session token（存在瀏覽器 localStorage），
   但 token 被偷仍可冒用——這是無密碼架構的固有限制，不是真正的登入驗證。
   玩熟人小圈子沒問題，公開大賽不適合。詳見 `MIGRATION-P0.md` 第 7 節。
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
- **`get_db()`**：連資料庫。有設定環境變數 `DATABASE_URL` 時用 psycopg 連 Neon PostgreSQL
  （每次請求開新連線、用完就關，不用長連線池；連不上時印警告並暫時退回 SQLite）；
  沒有設定時連本機 `scores.db`（SQLite）。兩邊的資料表結構一樣：
  `id`（編號，自動增加）、`name`（名字）、`score`（分數）、
  `correct`（答對題數）、`total`（總題數）、`mode`（模式）、`room`（房號，空字串＝全站）、
  `artist`（歌手）、`era`（年代）、`likes`（讚數）、`created_at`（送出時間，UTC 字串）。
  另外還有一張 `comments` 表存留言。Postgres 的 SQL 佔位符是 `%s`、SQLite 是 `?`，
  程式裡用一個小轉接器自動轉換，所以排行榜、送分、按讚、留言的程式兩邊共用同一套。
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
  - `GET /api/leaderboard`：依 `period`（全部／今天／最近 7 天）、`mode`、`room`、`artist`、`era`、
    `minutes`（最近 N 分鐘）篩選，先比答對率、再比總分排序，一個名字只留最高分那一局，
    排行榜無上限，全部列出再重新編號。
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
  再打開 `https://你的網址/api/health`，看到 `{"ok": true, "db": "postgres"}` 表示伺服器正常、
  而且分數是進 Postgres；如果看到 `"db": "sqlite"`，表示 `DATABASE_URL` 沒設定好，
  分數是進 Render 的 `scores.db`，重開可能會不見，照「讓分數永久保存」一節檢查一次。
- **本機出現 `port already in use`**：8000 被別的程式占用了，
  改用 `PORT=8123 python server.py`，再開 http://localhost:8123 。
- **iTunes 抓不到歌**：歌曲是即時向 iTunes 要的，
  檢查網路、稍後再試；排行榜本身不受影響，還是可以正常送分、看榜。
- **換了裝置，段位／成就／錯題本不見了**：個人進度存在瀏覽器 localStorage，只認這台裝置的瀏覽器，
  換裝置要重玩；共用排行榜的分數存在 Neon PostgreSQL（設定好 `DATABASE_URL` 之後），不會不見。
- **設定好 `DATABASE_URL` 後，分數還會不見嗎**：不會。分數存在 Neon 的資料庫，跟 Render 的伺服器分開，
  Render 休眠／重開／重新部署都不會影響它。唯一要注意的是：Neon 免費方案閒置約 5 分鐘會睡覺，
  下一個人連線時要等幾秒喚醒，資料本身一直都在。
