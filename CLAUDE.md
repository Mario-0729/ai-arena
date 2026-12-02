# AI 吵架擂台：交接文件

## 這是什麼
Mario 的個人測試專案。Mario 在網頁上出辯題、按開始，GitHub Actions 用 Claude Code（`claude -p`）讓 Claude 分飾正方、反方、評審，照真實比賽賽制（參考華語辯論的奧瑞岡式）一步一步打：立論 → 質詢（反方問、正方答、正方問、反方答）→ 駁論 → 自由辯論 N 來回 → 結辯（反方先、正方最後）→ 評審判決。每個階段結束由三位評審（甲重邏輯、乙重表達、丙重攻防，同一次呼叫裡扮演）各打 1～10 分，自由辯論每 5 來回也打一次；判決是三位投票多數決（例如 2：1），附評分細項（論點／反駁／表達）、最佳發言、逐字引用的關鍵發言。判決頁有「再來一局」：把題目和自由辯論來回數帶進出題區（標題變「同題再戰」，可改完再按開始或取消），開打時記 `rematch` 並顯示同題對照（正反都是 Claude，所以「交換立場」就是同題重打看結果穩不穩）。2026-11-27 Mario 說戰績不重要、題目才是重點、要視覺化少文字，所以拿掉戰績卡。每段發言用粗體標一句重點。網頁上可以暫停、繼續、結束；自由辯論可選 3／5／10／20 來回或無限（按結束才停）。按結束：目前階段先打分 → 雙方結辯 → 判決。出題是一次一題（2026-11-28 Mario 改的：單行輸入框，按 Enter 或開始），但可以陸續開，最多 20 場同時打，每場各用一台 GitHub 機器。
- 2026-11-26 起改成這個玩法。之前是每小時自動出題、一人分飾五個 AI（GPT、Gemini、Grok、DeepSeek、Claude），舊場次保留在 `debates/`，網頁照樣能看。
- 跑的是 Mario 自己 Claude Pro 訂閱的額度（金鑰由 `claude setup-token` 產生），不是 API 付費。
- repo 是 **Public**（2026-11-26 Mario 決定改公開，為了免費用 GitHub Pages 放網頁）。所以 repo 內容、Actions log 大家都看得到：不要把金鑰、個資寫進檔案或印在 log。

## 使用者
- Mario 只有 iPhone，沒有電腦。需要他動手的步驟要寫成手機瀏覽器點得到的路徑。
- 回覆用繁體中文、全形標點、不用 emoji，先講結論、短一點。
- 2026-11-27 Mario 授權：改動直接推上 main 生效，不用再開 PR 等他合併（「全部同意」）。

## 檔案
| 路徑 | 作用 |
|---|---|
| `.github/workflows/arena.yml` | 只由網頁（或手動 Run workflow，要填場次 id）觸發，輸入 `id`。每次只做一步：正方或反方講一段、或結算 → 只 commit 這場自己的檔案 → 觸發「部署網頁」→ 還要繼續就帶同一個 id 再觸發自己。concurrency 用 `arena-<id>` 分開，所以各場平行、同一場依序。執行名稱是「擂台 <id>」，網頁靠它對應每場的執行狀態 |
| `.github/workflows/deploy.yml` | `build` 工作：跑 build.py、commit `site/data.json` 和 README（只有這裡寫這兩個檔），上傳；`deploy` 工作：部署到 GitHub Pages。兩個工作各自排隊、排隊中的被新的取代。辯論每步、改了 `site/index.html` 或 `scripts/` 推上 main、或手動都會跑 |
| `controls/<id>.json` | **只由網頁寫入**，一場一個：`{"id","topic","cmd":"run/pause/end/stop","max","rematch"?}`（stop＝放棄：不再打、不判決，顯示「中斷」）。`max` 為 0 代表無限。id 是台北時間 `YYYY-MM-DD_HHMMSS`，一次開多題時加 `-1`、`-2`… |
| `quota/<id>.json` | 每場各存 Claude Code（`--output-format stream-json`）回報的 `rate_limit_event.rate_limit_info`（狀態、5 小時／7 天用量比例、重置時間），以及這場累計的 `tokens`（calls、input、output、cache_read、cache_write，從 result 事件的 usage 加總，用來檢查省 token 有沒有效）。build.py 取 `at` 最新的一份給額度量表 |
| `prompt.md` | 正方、反方、評審的規則（字數、重點標記、打分標準、判決格式）。2026-11-27 Mario 嫌太長，字數砍半：立論／駁論／結辯 120 字、質詢／自由辯論 60 字、判決理由一到兩句。改風格主要改這裡；賽制順序在 step.py |
| `scripts/step.py` | 賽制狀態機。讀 `controls/<id>.json` 和戰況檔決定下一步：`plan <id>` 印出 speech/score/verdict/close/none，`run <id>` 執行（會呼叫 claude）。階段標題、名字、打分標題都由程式寫，Claude 只寫內容；打分由程式解析「正方：8／反方：7／講評：…」。發言時給立論全文加最近 10 段；打分只給該階段；判決給全文（太長截中間）並附打分加總。無限模式自由辯論 200 來回自動進結辯當保險 |
| `debates/<id>.md` | 每場戰況。第一行 `# 辯題`；`## 立論` 等階段標題；發言 `**正方｜立論**：內容`（重點句用 `**…**`）；打分 `### 評審打分：正方 24｜反方 22`（三位加總）下面三行 `- 評審甲（重邏輯）：正方 8｜反方 7｜講評`（舊場次是單一評審：標題下一段講評）；最後 `## 評審判決`：三行「評審甲：正方」投票、「勝者：正方（2：1）」「理由：…」「評分細項：」加 `- 正方：論點 8｜反駁 7｜表達 8`、「最佳發言：反方（自由辯論）：「原句」」、「關鍵發言：」加 `- 正方（駁論）：「原句」`。2026-11-26 早期的場次是舊格式（`## 第 N 回合`、`**正方**：`、`## 主持人結算`），build.py 兩種都吃 |
| `scripts/build.py` | 把 `debates/*.md` 轉成 `site/data.json`（含每場狀態、各階段的發言與打分 `items`（打分含 `judges`）、累計比分 `totals`、評審引用 `quotes`、投票 `votes`、票數 `split`、細項 `breakdown`、最佳發言 `best`、`rematch`、自由辯論實際打了幾來回 `free`、舊格式回合數 `legacy`、還沒結束的場次 `live` 陣列（含 `next` 下一步）、每場 `tokens`（含 `total`）、`usage`（今天台北時間的 token 加總和呼叫次數、全部加總）、額度 `quota`），並重寫 README；解析失敗的場次會帶 `raw` 原文 |
| `site/index.html` | 單檔網頁（無外部依賴）：固定在頂端的標題列，右側是小額度量表（5h／7d，點開在正下方顯示重置時間和今天辯論用了多少 token，點別處或換頁收起）、出題（一次一題，單行輸入框，Enter 送出；下面「隨機：嚴肅／一般／惡趣味／禁忌」從 `site/topics.json` 題庫（各 80 題，共 320 題）抽一題填入，避開打過的題目，不用額度）、每場進行中的卡片（題目、六格賽程進度條「立質駁自結判」、比分條、誰在想的小頭像或「卡住了／已暫停／排隊中」、這場用了多少 token、按鈕；卡住時改成重試／放棄）、兩場以上時的「全部暫停／全部繼續／全部結束」、兩場以上卡住時的「重試卡住的／放棄卡住的」、場次列表（題目為主，下面一排圖示：勝方色塊「正／反／平」、三位評審投票圓點、比分條、回合數標籤、token 用量、日期；先 10 場，按鈕再展開）、單場頁（標題下方顯示時間、回合數、token 用量（點開看呼叫次數和輸入／快取／輸出明細）、從頭顯示、階段標題、角色、重點句螢光、打分卡（三位評審講評預設一行，點卡片展開全文）、比分條、評審引用的發言加框、點關鍵發言會跳過去）。「卡住」＝該場最近一次執行失敗（常見是額度用完），或結算中卻沒有執行在跑。進行中每 10 秒自動更新 |
| `site/data.json` | 轉檔產物，只由 deploy.yml 的 build 工作 commit |
| `site/topics.json` | 隨機出題題庫：`{"嚴肅":[…],"一般":[…],"惡趣味":[…],"禁忌":[…]}`，各 80 題。禁忌類是性、死亡、金錢、家庭、宗教、道德灰色地帶，不放仇恨歧視、未成年、自殘、教唆犯罪。改了推上 main 會自動部署 |
| `README.md` | **每場自動覆寫**成場次目錄，不要手寫內容在這裡 |

## 網頁怎麼控制
- 網頁本身是靜態的，沒有後端。按鈕用 Mario 存在自己手機瀏覽器（localStorage）的 GitHub 權杖，直接呼叫 GitHub API：改 `controls/<id>.json`，再帶 id 觸發 `arena.yml`。
- 權杖是 fine-grained personal access token，只選這個 repo，權限 Contents、Actions 都是 Read and write。建立網址：https://github.com/settings/personal-access-tokens/new 。過期就重建，貼到網頁「換權杖」。
- 有權杖時，網頁直接從 GitHub API 讀 `site/data.json` 和最近 50 次 arena 執行，每 10 秒一次（2 個請求），所以 build 工作一 commit 就看得到，不用等部署；按了按鈕到資料跟上之前，網頁先照按的顯示（最多 3 分鐘）；也會顯示排隊中、誰在想、上一步失敗（附連結）。
- 沒有權杖的人打開網址只能看，不能按，資料來自網站上的 data.json（要等部署）。
- 暫停只是改控制檔，正在講的那段會講完才停。打到一半當掉（例如 Claude 額度用完），網頁會顯示「卡住了」，按「重試」重新觸發（不改控制檔），按「放棄」寫 cmd=stop。
- 實測每段發言約 20 到 40 秒（GitHub 排隊、裝 Claude Code、Claude 思考）。回合上限網頁可選 3／5／10／20／無限，有上限時程式最多 30。

## Secrets（repo → Settings → Secrets and variables → Actions）
| 名稱 | 狀態 | 說明 |
|---|---|---|
| `CLAUDE_CODE_OAUTH_TOKEN` | 已設定、2026-11-26 實測可用 | `claude setup-token` 產生，效期約一年（約 2027-11 到期）。到期或外流就重產並覆蓋；撤銷在 claude.ai 設定 |

金鑰一律不要印在 log、檔案或對話裡。

## 目前狀態（2026-11-26）
- 舊玩法第一場（火鍋一人一鍋，DeepSeek 勝）跑成功。
- 新玩法已上線：repo 公開、Pages 開好、Mario 手機已存權杖。第一場「你媽應該跟我在一起」3 回合實跑成功，反方勝（那時還是單一 control.json，已搬到 controls/）。
- 之後加了：一段一段發言、即時狀態、額度顯示、無限模式、多題同時打（最多 20 場），都已實跑過；額度回報實跑確認有效（5 小時、7 天用量比例）。
- 再之後改成真實賽制＋階段打分＋重點標記＋評審引用＋列表精簡，已實跑成功：「在門口交朋友，是犯罪」反方 37：29 勝、「啞巴用手…」反方 34：28 勝，兩場的評審引用 8 句全部逐字對到原句。
- 2026-11-26 一次開 10 場把 5 小時額度燒到 99%，10 場卡在「結算中」；當時網頁對結算中沒有任何按鈕，後來加了重試／放棄。
- 2026-11-27 GitHub 上的 `CLAUDE_CODE_OAUTH_TOKEN` 變成空的（原因不明），執行時 Claude 回「Not logged in」。在雲端 session 用 pty 跑 `claude setup-token`（隔離 HOME），Mario 在手機登入後把授權碼貼回來，產生新金鑰存成檔案用 SendUserFile 給他貼到 GitHub，之後刪掉檔案。實測可用（「鳳梨可以放在披薩上」整場跑完）。
- 踩過的坑：PR 6 改了 plan 的輸出名稱（speech/score），忘了改 arena.yml「安裝 Claude Code」的條件，導致沒裝 Claude 就呼叫而失敗（PR 7 修正）。改 step.py 的 plan 輸出時，要一起檢查 arena.yml。

## 網頁（GitHub Pages）
- 網址：https://mario-0729.github.io/ai-arena/
- 需要 repo 是 Public，且 Settings → Pages → Source 選「GitHub Actions」（只要設一次）。
- 網址公開，誰都看得到；但沒有 GitHub 權杖按不了控制按鈕。
- 部署偶爾出現「No artifacts named "github-pages"」：剛上傳完就部署，GitHub 還沒登記好。所以 deploy.yml 把上傳、部署分成兩個工作，部署失敗會等 20 秒重試一次。網頁只是慢一點更新，辯論本身不受影響。
- 曾考慮 Cloudflare Pages（免費、repo 可維持私人），Mario 選了改公開走 GitHub Pages。之後想改回私人，就得換回 Cloudflare 或付費 GitHub Pro。

## 省 token（2026-12-02）
Mario 覺得太耗 token。原因：每次 `claude -p` 除了辯論內容，還會送 Claude Code 預設的長系統提示、所有內建工具的說明（上萬 token）、在 repo 裡執行時自動讀進的 CLAUDE.md（這份交接文件，約 5 千 token），再加上預設的思考量。一場 3 來回要呼叫 22 次，大部分 token 花在這些跟辯論無關的東西上。
改法（`scripts/step.py` 的 `run_claude`）：`--tools ""`、`--system-prompt` 換成 `prompt.md`、在空的暫存資料夾執行（不讀 CLAUDE.md）、`--strict-mcp-config`、`--no-session-persistence`、`--effort low`、`--model sonnet`（環境變數 `ARENA_MODEL`、`ARENA_EFFORT` 可改）。`--bare` 不能用，因為它不讀 OAuth 金鑰。指定模型或 effort 失敗時會不帶這兩個參數重試一次；額度用完的錯誤不重試。
自由辯論來回數是第二大因素：20 來回約 59 次呼叫，是 3 來回的近 3 倍。

## 限制與成本
- GitHub Actions：Public repo 使用標準 runner 不計分鐘數。免費方案同時最多 20 個工作，超過的會排隊；deploy 的兩個工作也占名額，所以 20 場全開時網頁更新會慢一點。
- 同時很多場時，Claude 可能因為短時間請求太多被限速，Claude Code 會自己重試；真的失敗那場會停住，按暫停再繼續就好。
- Claude 額度：每段發言、每次打分、判決各呼叫一次 Claude，都扣 Mario 的 Pro 用量。一場約 15 + 2N + ⌈N/5⌉ 步（N 是自由辯論來回數），3 來回約 22 步、10 分鐘，大約是舊版 3 回合的 3 倍。只在他按開始時才跑；無限模式會一直扣到他按結束，或額度用完 Claude 回錯誤時停住。
- GitHub 排程常延遲幾分鐘到十幾分鐘，屬正常。

## 之前試過、放棄的路線（不要重做）
- Cloudflare Worker + OpenRouter 付費多模型版、Workers AI 免費多模型版：做好了但 Mario 要用自己的 Claude 額度，所以改走這條。
- Claude Code 排程任務（Routines）：Pro 每天只能跑 5 次，太少。
- Artifact 網頁版：頁面要一直開著才會跑。
- 每小時自動出題、一人分飾五個 AI：2026-11-26 Mario 改成自己出題、Claude 自己跟自己辯。

## 可以延續的點子
- 讓網友投票誰贏（需要後端，例如 Cloudflare Worker + D1）
- 每場自動產生短影音腳本或 Threads 貼文
- 題目來源改成每日時事
- 結算後的勝場統計（正方／反方／平手）
- 額度快用完（例如 5 小時超過 90%）時自動暫停
