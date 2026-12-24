# Orca Bot Dashboard

**在本機用一個頁面，看你所有的 [Orca](https://github.com/stablyai/orca) bot 正在做什麼。**

[English](README.md) · 繁體中文

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/overview-dark.png">
  <img src="docs/screenshots/overview.png" alt="總覽：等你決定的問題、等待最久的工作、各狀態的件數和近七日活動">
</picture>

它把這台電腦上每個 Orca bot 的工作項目（item）集中成一張清單，讓你看到哪些在等你、哪些停住了、完成了什麼。它只從 Orca 讀取，資料留在你的電腦上。

*非官方專案；不是 Orca 專案製作的，也沒有獲得其背書，彼此沒有關係。*

- 介面目前**只有繁體中文**。
- 日、週、月和所有時間都依**你電腦的時區**。
- **淺色和深色**：頁面跟著系統設定。右上角的圓形按鈕可以切換到另一種。
- 在 macOS 上用 **Orca 1.4.321** 測試過。其他系統沒有測試。

## 需求

- macOS，已安裝 Orca（含 `orca` 指令），而且至少有一個 bot
- Python 3.9 以上（測試在 3.9 和 3.14 通過）；不需要用 pip 安裝任何套件
- `make`
- 新版的瀏覽器

## 安裝

```sh
git clone https://github.com/g761007/orca-bot-dashboard.git
cd orca-bot-dashboard
make start
```

打開它印出的網址，通常是 <http://127.0.0.1:8770/>。第一次同步會讀每個項目，有幾百個項目時可能要半分鐘以上；之後只讀有變動的。

## 指令

| 指令 | 作用 |
|---|---|
| `make start` | 先同步一次，再啟動服務並印出網址 |
| `make serve` | 不先同步就啟動服務（打開頁面時仍會同步） |
| `make sync` | 只同步一次後結束；失敗時 exit code 是 1 |
| `make test` | 執行單元測試，只用虛構資料 |
| `make help` | 列出指令和變數 |

執行期間每 15 分鐘同步一次，打開頁面時也會同步。按 Ctrl+C 停止。

## 設定

寫在 `make` 後面，例如 `make start PORT=9000`。

| 變數 | 預設 | 說明 |
|---|---|---|
| `PORT` | 8770 | 連接埠。沒有指定而 8770 被占用時，會改用空閒的埠 |
| `DB` | `data/dashboard.sqlite3` | 資料庫檔案。不用 `make` 時改設 `DASHBOARD_DB` |
| `ORCA_BIN` | 自動尋找 | `orca` 指令的路徑。依序找 `PATH`、`/Applications` 和 `~/Applications` 裡的 Orca.app |
| `PYTHON` | `python3` | 要用的 Python |

不用 `make` 的話：`python3 -m dashboard start`（或 `serve`、`sync`），可以加 `--port` 和 `--db`。

呼叫 `orca` 指令時會拿掉所有 `ORCA_*` 環境變數，所以不管從哪裡啟動，結果都和一般終端機相同。

## 頁面

會看到的狀態有：已規劃、進行中、等待中、待你處理、已完成、已取消。「結案」是已完成和已取消的合稱。判斷不出專案的是「未分類」。

### 總覽，`/`

- **等你決定**顯示 bot 問你的問題，等最久的在最前面。**等待最久**顯示等待時間最長的三個項目，以及在等什麼。
- 每種狀態一個數字，是目前的件數。只有**結案**不同，算的是所選期間內結案的件數。數字旁邊的線是近七天每天有幾件進入那個狀態，或每天結案幾件。
- **近七日活動**是 bot 每天的狀態異動和留言數，有合計，也可以依 bot 看。
- 往下是最近一次同步時還沒送達的訊息、72 小時沒有任何活動的未結案項目、各專案和各 bot 的件數，以及新增和結案的趨勢。
- 未結案項目一律是最近一次成功同步的狀態。**期間**（日、週、月）只影響新增、完成、取消的件數和趨勢圖。
- 點數字可以篩選最下面的清單。點項目可以看說明、完成條件、連結、狀態歷史和留言。網址加上 `#item-<編號>` 會直接打開那個項目。
- 圖表不會推算：資料不完整的日子是空缺或「—」，不是 0。包括第一個項目之前、最近一次成功同步之後，以及 Orca 在同步之前就已經清掉內容的那段時間。
- 文字以 Markdown 的安全子集顯示。HTML 維持純文字，只有 `http://` 和 `https://` 網址會變成連結。連結文字看起來像別的網站時，旁邊會寫出真正的網站。
- 「未知」表示資料不足以判斷，不會推算。
- 沒有建立項目的工作不計入。

### 專案牆，`/wall`

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/wall-dark.png">
  <img src="docs/screenshots/wall.png" alt="專案牆：一個專案一列，一種狀態一欄">
</picture>

- 一個專案一列，一種狀態一欄。有項目在等你的專案排在前面。
- 等待中的項目會寫在等什麼，超過 24 小時會標紅色的 ⚠。
- 結案的項目顯示最近 7 天，可以改成 30 天或全部。
- 專案名稱下面的色條是未結案項目的狀態比例。
- 沒有未結案項目的專案在最下面。
- 點專案名稱打開它的看板，點項目看內容。

### 專案看板，`/project?name=<專案>`

只看一個專案，一種狀態一欄。待你處理的卡片顯示要你回答的問題，等待中的卡片顯示原因，其他未結案的卡片顯示最新留言的第一句，沒有留言時用說明的第一句。網址可以加書籤。看板只能看：不能移動卡片，也不會寫回 Orca。

專案牆和看板的卡片標題會省略開頭的專案名稱，以及結尾括號裡的一些工作用語，例如「Draft PR」、「不合併」。完整標題在項目視窗裡。這些用語寫在 `dashboard/text.py` 的 `_WORK`。

### Bot

任何 bot 名稱都可以。有十個名稱依固定順序排在最前面，其餘的依名稱排在後面。每個 bot 都有一張依名稱畫出來的臉，12 個以內顏色都不一樣。

要用自己的圖片，在 `projects.ini` 旁邊建一個 `avatars/` 資料夾，檔名和 bot 名稱完全一樣，再重新整理頁面：

```text
avatars/Builder.png
avatars/小幫手.webp
```

- 可以用 PNG、JPEG 和 WebP（`.png`、`.jpg`、`.jpeg`、`.webp`），每張最多 2 MB。圖片會顯示成圓形，用正方形的最好看。
- 沒有圖片，或圖片讀不出來時，就維持畫出來的臉。名稱裡有 `/` 的 bot 沒辦法用檔名對應。
- 不讀取連結和子資料夾，也只顯示 Orca 裡有的 bot 的圖片。
- `avatars/` 已排除在 Git 之外，你的圖片不會進 commit。

## 專案對照檔

Orca 的項目沒有專案欄位。不做任何設定時，項目依 PR 的 repo 歸類，沒有 PR 的歸「未分類」。

要用自己的名稱，複製範例再修改：

```sh
cp projects.example.ini projects.ini
```

```ini
[專案]
Acorn = acorn-ios, acorn_web
Birch = birch-app
Cedar =
```

- 第一行必須是 `[專案]`。`=` 左邊是顯示的名稱，右邊是同一個專案的其他名稱，用逗號隔開。
- 依序判斷，找到就停：標題第一個冒號前面的名稱、整個標題裡的名稱、PR 的 repo、「未分類」。
- 同一步找到兩個專案時，項目在兩邊都會出現，總數只算一次。
- 英文不分大小寫，而且要是完整的一個字：`Cedar` 不會對到 `Cedarwood`，`Birch` 不會對到 `birch-app`。中文只要標題裡出現就算。
- 存檔後重新整理頁面就生效，不用重啟也不用同步，以前的項目也會跟著變。
- 檔案有錯時，頁面會用紅字寫出是哪一行或哪個名稱。修好之前，專案牆和看板是空的，總覽把所有項目歸「未分類」。

`projects.ini` 已排除在 Git 之外，你的專案名稱不會進 commit。

## 隱私

- **存了什麼：** `data/dashboard.sqlite3` 存 bot 的名稱，以及每個項目的標題、說明、完成條件、連結、PR 編號、狀態歷史（含備註）和留言。bot 之間的訊息只存寄件者、收件者、類型和時間，不存主旨和內文。留言裡的圖片只記張數。另外記下每次同步的時間和結果。
- **刻意保留：** 這個檔案不會刪除任何資料，所以 Orca 清掉的項目和留言，在這裡還看得到。
- **存進去之前先遮蔽：** 路徑裡的個人資料夾名稱、UUID、Orca 的 session 和訊息 ID、commit hash 和 email，還有下面這些樣子的金鑰和密碼。新版本認得更多種類時，第一次啟動會把已經存的內容再遮蔽一次。
  - 私鑰區塊（PEM）、JWT、`Bearer …`，以及網址裡的密碼，例如 `postgres://user:…@host`
  - OpenAI、Anthropic、GitHub、GitLab、AWS、Google、Stripe、Slack、npm、PyPI、Hugging Face、Linear、Notion、SendGrid、Telegram 的金鑰，以及 Slack 和 Discord 的 webhook
  - 有名稱而且看起來像密碼的值，例如 `password=…`、`secret: …`、`api_key = …`、`--password …`
- **還是不要把金鑰或密碼貼進項目。** 遮蔽是依樣式判斷的，會有漏，例如沒有數字的密碼。如果貼過，請更換它：在 Orca 刪掉後，這裡還會留著。專案名稱、repo 名稱和其他文字都照原樣存。
- **你的圖片：** `avatars/` 裡的檔案只會讀取，不會修改、複製或傳到別處。
- **瀏覽器裡：** 頁面本身只存你選的淺色或深色，而且只在和系統設定不同時才存。瀏覽器的瀏覽記錄會留下頁面的網址和標題，專案看板的網址裡有專案名稱。如果瀏覽器有同步瀏覽記錄，也會傳到你的其他裝置。
- **留在這台電腦上：** 這個程式不會把任何資料傳到網路上。它只執行本機 `orca` 的讀取指令（`bot list`、`bot chats`、`bot item list`、`bot item show`、`orchestration inbox`），頁面也不會從其他網站載入東西。點 PR 連結時才會打開 GitHub。
- **誰能打開：** 只聽 `127.0.0.1`，其他電腦連不到。你打開的其他網站讀不到頁面、不能啟動同步，也不能把它嵌在自己的頁面裡。沒有登入功能：執行期間，這台電腦的每個帳號都能打開頁面。資料庫檔案只有你自己的帳號能讀（權限 0600），但沒有加密。
- **怎麼刪除：** 停止服務，刪除 `data/` 資料夾（或你用 `DB` 指定的檔案，連同旁邊的 `-wal` 和 `-shm`）。下次同步只會取回 Orca 還保留的內容。

`data/`、`projects.ini` 和 `avatars/` 都已排除在 Git 之外。

## 測試

```sh
make test
```

單元測試只用虛構資料，不會呼叫真正的 `orca` 指令。另外有五個測試頁要用瀏覽器開：`tests/bots.test.html`、`tests/charts.test.html`、`tests/markdown.test.html`、`tests/pages.test.html` 和 `tests/theme.test.html`，分頁標題會顯示 `PASS` 或 `FAIL`。頁面的點擊操作沒有自動化測試。

頁面的設計方式，以及顏色放在哪個檔案：[docs/DESIGN.md](docs/DESIGN.md)（英文）。

## 疑難排解

- **找不到 orca CLI：** 用 `make start ORCA_BIN=/path/to/orca` 啟動。
- **最近一次同步失敗：** 通常是 Orca 沒開。頁面會繼續顯示上一次成功的資料。打開 Orca 再重新整理頁面，或執行 `make sync` 看訊息。
- **專案對照檔 projects.ini 有問題：** 修好訊息裡寫的那一行，存檔後重新整理。
- **讀不到…的資料：** 服務沒在執行，或更新後還沒重啟。重啟後重新整理。
- **找不到專案：** 專案在 `projects.ini` 裡改名或拿掉了。從專案牆重新打開。
- **沒有顯示我的圖片：** 檔名必須和 bot 名稱完全一樣（大小寫也是），檔案要是真正的 PNG、JPEG 或 WebP，最多 2 MB。放好後重新整理頁面。
- **連接埠被占用：** 用 `make start PORT=<埠>` 換一個。
- **想重新開始：** 停止服務，刪除 `data/`，再執行 `make sync`。Orca 已經清掉的內容無法取回。

## 授權

[MIT](LICENSE)
