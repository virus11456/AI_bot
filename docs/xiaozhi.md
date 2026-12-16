# 保留小智語音，讓 VPS 回答

[回到最新交接](../README.md)

## 強制路由

**最終只替換文字問答。** 小智原語音辨識（ASR）將語音轉成文字，VPS 上的 Codex CLI 呼叫 GPT 產生回答，再由小智原語音合成（TTS）用「灣灣小何」播音。原廠小芽介面、字幕、按鍵、喚醒、打斷、綁定、記憶和中英文互動都要保留。

### 接入前要確認的事

1. 優先確認官方智能體能否指定自家文字模型端點、每輪一般問答都經 VPS，並在故障時禁止其他模型代答。尚未確認有這個入口。MCP 的 `ask_codex` 由小智選擇是否呼叫，無法保證逐輪派送。
2. 若官方不支援，才評估社群版。補丁只能套用到指定的社群版後端，無法安裝到官方控制台。原 ASR 與原 TTS 的獨立授權及接入方式均未確認。同名音色不能證明服務相同。嚴格測試配置使用 `nomem`，也無法證明可沿用原記憶。
3. 未能確認原服務與功能可保留，就停在隔離測試。不要替換辨識或播音模型，也不要更動現機連線。正式部署與實機切換須另取得同意。

### 已驗證的範圍（2026-12-16）

| 項目 | 結果與限制 |
| --- | --- |
| 開發版 `39c5028` | [CI 49632327318](https://github.com/virus11456/AI_bot/actions/runs/49632327318) 的主機測試、按鍵版與喚醒版韌體建置均成功。未據此刷機。 |
| VPS 隔離測試 | 在低權限臨時環境以模擬 CLI 驗證 12 次指定 Terra 的呼叫，啟動時 14 項與執行中 29 項拒絕測試均通過。環境已清理，未正式部署。沒有驗證真實 GPT 或官方語音。 |
| 現機還原 | 僅寫回原廠小智 2.1.0.51 應用程式，校驗、重置成功。官方最後紀錄仍為 2.5.0，未標示在線。還原後的對話功能待驗。 |

### Codex App Server 文字串流

**先前的 VPS 實測**使用 Codex CLI 0.177.4 的本機標準輸入輸出介面，核對 ChatGPT 登入類型、OpenAI 提供者及 `gpt-6.1-terra`。四輪共用同一個臨時對話，均在訊息開始時收到 `final_answer` 標記。表中時間從送出提問開始，未計建立對話、辨識、語音合成或裝置播放。

| 情境 | 首段文字（毫秒） | 該輪結束（毫秒） | 觀察 |
| --- | ---: | ---: | --- |
| 中文問答 | 2118 | 2173 | 文字符合預期 |
| 英文追問 | 1575 | 1627 | 正確使用上一輪代號 |
| 長回答中斷 | 1111 | 1119 | 收到首段即要求停止，該輪仍收到共四段 |
| 中斷後再問 | 3311 | 3311 | 文字符合預期 |

**本次整合只在離線環境驗證。** [嚴格模式](../server/sprout_gpt/vps_only.py) 預設仍等 `codex exec` 完成。僅在明設 `SPROUT_CODEX_STREAM=1` 時改用 [App Server](../server/sprout_gpt/app_server.py)，設為 `0` 或未設定時關閉，其他值拒絕。開啟後每輪建立獨立的臨時對話，帶入同一連線最近最多四組成功問答。每輪啟動程序的成本尚未實測，上表無法預測新版的實機速度。

串流需要非 root 專用帳號、無自訂 Codex 設定的環境及已授權的 ChatGPT 登入。模組核對模型、提供者、臨時對話及唯讀沙箱。確認屬於當輪正式回答後才允許分句，開頭缺標記時須等訊息結尾確認為正式回答及整輪成功。中斷時取消本輪並終止獨立子程序群組。若串流在首句送出後失敗，已播出的內容無法收回，該輪不寫入短期記憶，也不改用其他模型。

在專案根目錄使用 Python 3.12 和下節的 `XIAOZHI_SOURCE` 執行[離線整合測試](../tools/verify-app-stream.py)。工具使用臨時目錄中的模擬執行檔和語音，不需要登入或另外設定串流變數。

```sh
python3.12 -IBS server/test_app_server.py -v
python3.12 -IBS tools/verify-app-stream.py "$XIAOZHI_SOURCE"
```

第一個指令測試 App Server 介面。第二個指令先跑原有 12 次模擬 CLI 呼叫，再讓八次模擬 App Server 呼叫經過新版程式。前四次涵蓋首句先播、斷流、主動打斷，以及混入三段舊文字後的英文恢復。後四次測試首句合成逾時、第二句合成逾時、等待音訊送完時打斷及英文恢復。

**語音故障字幕**適用於嚴格版補丁。偵測到當輪合成失敗時，後端在 `stop` 前用 `sentence_start` 傳送一次「語音播放中斷，請再試一次。」字幕。提示本身不呼叫合成服務。逾時的請求不重送，剩下的句子不再合成，失敗的問答不寫入短期記憶。離線測試核對重複的結束事件不重發提示，主動打斷也不誤報。這些結果只涵蓋伺服器事件，尚未確認實機能看見字幕多久，也尚未取得原語音服務獨立接入的證明。

### 中英文分句

[分句程式](../server/sprout_gpt/phrases.py)保留原文供組回完整回答。送往字幕及語音合成時會整理句末標點，例如 `5!。` 保留為 `5!`，`https://example.org/p?a=1&b=2。` 保留完整查詢參數。數字後的半形雙引號若沒有對應的開引號，就按英寸符號處理，讓 `長 6"。` 能直接送出。

這些規則有歧義。數字後緊接的半形驚嘆號會優先視為階乘，網址最後的句點視為句末。英文大寫縮寫後接特定轉折詞時會分句，例如 `U.S. Now what?` 分成兩段，而 `U.S. City` 和 `J. Smith` 會保留在同一段。無法保證辨別所有人名或句界。

在 `server` 目錄執行 `python3.12 -BS -m unittest test_phrases` 可離線驗證不同切段、原文重組、首句送出時機與斷流處理。測試只核對文字，未驗證實機顯示與音色對符號的讀法。

### 在隔離副本核對補丁

使用 Python 3.12，從本專案根目錄執行。將 `XIAOZHI_SOURCE` 指向[社群版 90242ce](https://github.com/xinnan-tech/xiaozhi-esp32-server/tree/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server) 乾淨副本中的 `main/xiaozhi-server`。下列指令先跑離線測試，再產生嚴格版補丁並檢查能否套用，不寫入上游原始碼。

```sh
(
  set -e
  python3.12 -IBS tools/verify-xiaozhi.py --vps-only "$XIAOZHI_SOURCE"
  patch_file=$(mktemp)
  trap 'rm -f "$patch_file"' EXIT
  python3.12 -IBS tools/verify-xiaozhi.py --vps-only --show-patch "$XIAOZHI_SOURCE" > "$patch_file"
  git -C "$XIAOZHI_SOURCE/../.." apply --check --directory=main/xiaozhi-server "$patch_file"
)
```

整合時只使用這份嚴格補丁，搭配同一提交的完整 [server/sprout_gpt](../server/sprout_gpt) 目錄，放在社群版 `main/xiaozhi-server/core/providers/llm/` 下。下表用於核對隔離測試環境，無須為測試修改現機或主機設定。

| 檢查項目 | 嚴格版要求 |
| --- | --- |
| 環境變數 | 明設 `SPROUT_CODEX_MODEL=gpt-6.1-terra` 與 `SPROUT_XIAOZHI_BACKEND=codex` |
| 單機設定 | `read_config_from_api: false`、`delete_audio: true` |
| `selected_module` 與各模組的 `type` | `LLM: SproutGPT` 對應 `sprout_gpt`，`Intent: nointent` 對應 `nointent`，`Memory: nomem` 對應 `nomem`，`TTS: DoubaoTTS` 對應 `doubao` |
| 模擬合成 | 生效音色為 `zh_female_wanwanxiaohe_moon_bigtts`，有值的 `private_voice` 優先於 `voice`。此條件只用於核對測試配置，未確認與現機相同。 |

### 驗收條件

一般提問經 `sprout_gpt` 交給同機 Codex CLI，明確指定 `gpt-6.1-terra`。一次處理一題。初始化檢查失敗時拒絕載入。執行中發現設定或提供者不符時，顯示固定字幕並停止。CLI 故障或逾時時，交給合成服務的提示為「目前無法取得回答，請稍後再試。」各種失敗都不得交給上游聊天、意圖模型、MCP 或另一個 API。啟用、額度、喚醒、結束口令和打斷等事件須分開核對。

日誌中的 `VPS-only dispatch codex gpt-6.1-terra` 只能證明嘗試派送。要確認模型確實完成該輪，還須核對 CLI 結果及供應商紀錄。

以合成的中英文問題測試追問、打斷及故障後恢復。每輪核對 CLI 呼叫次數、指定模型及結果，並確認上游回答次數為零。只記錄必要的統計與狀態，不保存問題、回答、錄音、識別碼或憑證。爭議話題測試要檢查提示與回答是否允許自由討論政治與歷史、不預設政治立場、區分事實、各方主張及不確定性。模擬測試無法判斷真實回答品質，模型與語音供應商的限制仍適用。

即使離線驗證通過，仍需核實原語音授權、正式服務的路由能力與日誌處理。取得同意後才可做實機對照，先確認原廠版可正常連線與對話，再用相同的中英文情境比對切換前後的小芽畫面、字幕、辨識、音色、按鍵、喚醒、打斷、追問、角色、長期記憶及裝置控制。另測 VPS 斷線、逾時與恢復，確認失敗時只有提示，恢復後下一題仍走 VPS。以上實機驗收尚未完成。

## 先前方案與測試紀錄

以下保留既有選項供比對。單獨安裝模組、舊版 `--show-patch` 補丁與 Responses API 設定均不保證強制路由。以下切換或連線步驟不適用於本次離線驗收。

首選是保留目前的 AI Passport 綁定、橘色小芽、按鍵和「灣灣小何」。先確認目前的智能體可用哪些模型，暫不修改設定。以下三條路徑的測試結果不能互相替代。

| 路徑 | 保留原音色的條件 | GPT 如何參與 |
| --- | --- | --- |
| 小智官方控制台 | 帳號提供可選的 GPT，且該模型仍支援原音色 | 在智能體指定語言模型。供應商、費用及實際路由待核對 |
| 現有小智 MCP 橋接 | 保持現有智能體及音色設定 | 由小智選擇是否叫用 `ask_codex`，工具回傳後小智仍可能改寫 |
| 社群版 Python 後端 | 裝置能連到相容後端，且另有可用的語音辨識與音色服務 | 本專案的文字模組直接處理送入它的問題。喚醒詞、裝置指令等可能在模型之前被處理 |

## 先查現用智能體

1. 登入[小智控制台](https://xiaozhi.me/console/)，確認小芽所屬的智能體。在「配置 → 模型與記憶」查看可用語言模型、灰色選項的限制及費用提示。核對音色仍是「灣灣小何」。此階段不要儲存變更或解除綁定。
2. 若有 OpenAI 或 GPT，記錄完整模型名稱與實際供應商；若只有「自訂」或「相容 OpenAI」，先看它要求的是哪種服務和憑證。「相容 OpenAI」只描述介面，無法據此確認底層模型。不要將 Codex 登入檔、裝置配對密鑰或私人金鑰貼進控制台。
3. 若需協助辨認，只分享裁切後的模型下拉選單，遮住帳號、裝置識別碼、服務網址和密鑰。勿把帳號截圖提交到公開儲存庫。
4. 確認費用、原音色可用性並取得切換同意後，先私下記錄原設定，再只改語言模型。儲存後關閉並重新開啟設定核對，開新對話試聽。若音色、功能或費用不符預期，恢復原設定並再次核對。

[官方控制台指南](https://docs.xiaozhi.me/zh/console/#role-and-voice)說明模型清單依帳號而定。[GitHub 認證說明](https://docs.xiaozhi.me/zh/console/github-verification.html)也沒有保證認證後可選 GPT。現階段無須為此變更帳號綁定。

### 如何判斷是否真的經過 GPT

每組從新對話開始，第二題接著第一題問。分開記錄音色、字幕、追問是否連貫、送完問題到第一聲的時間及可取得的提供者紀錄。

| 語言 | 第一題 | 同一段對話的追問 |
| --- | --- | --- |
| 中文 | 為什麼海水是鹹的？ | 那雨水為什麼不太鹹？ |
| 英文 | Why is the sky blue? | Why does it turn red at sunset? |

核對模型選擇及每一輪的請求時間、模型名稱或供應商使用紀錄。若無法取得逐輪證據，記為「設定已確認，路由待查」。模型自稱 GPT 或答對問題都不足以證明使用了 GPT。

若沿用 MCP，另做一次對照，明確說「請用 ask_codex 回答，為什麼海水是鹹的？」。比對這輪和一般提問的工具呼叫紀錄。只有明確要求時才有紀錄，代表一般問答尚未證實走 GPT。參考[官方 MCP 驗證步驟](https://docs.xiaozhi.me/zh/mcp/quickstart.html)。

## 社群版後端的文字模組

這是備用方案，無須啟動 Sprout Direct 的 Whisper、Kokoro 或語音閘道。模組不開網路監聽埠。它實作的是 [xinnan-tech/xiaozhi-esp32-server 的 Python 模型介面](https://github.com/xinnan-tech/xiaozhi-esp32-server/blob/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server/core/utils/llm.py)，不能直接上傳到小智官方控制台。

### 原音色的核對結果

[火山引擎音色表](https://www.volcengine.com/docs/6561/1257544)將「灣灣小何」列在豆包語音合成 1.0，代碼 `zh_female_wanwanxiaohe_moon_bigtts`，語種為「中文-台湾口音」。這和社群版 [DoubaoTTS 及 HuoshanDoubleStreamTTS 範例](https://github.com/xinnan-tech/xiaozhi-esp32-server/blob/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server/config.yaml#L793-L824)相符。「小何 2.0」另有代碼 `zh_female_xiaohe_uranus_bigtts`，暫不替換。仍需確認現機供應商、另行開通的權限與價格，以及兩種語言的實際聽感。僅憑名稱無法確認兩邊聲音相同。

### 先辨認現機有沒有自訂連線選項

以下是 FoloToy [公開的小智 2.5 版](https://github.com/FoloToy/folo-ai-passport-xiaozhi/tree/e9e6d5bfc2b7312144dd8b302e2e93e014837ebf) 的程式碼核對結果。現機有自訂小芽主題，尚未確認與此版相同。

1. 優先查看已有的版本紀錄或配網畫面。公開版的 [OK 鍵在啟動中可進入配網](https://github.com/FoloToy/folo-ai-passport-xiaozhi/blob/e9e6d5bfc2b7312144dd8b302e2e93e014837ebf/main/boards/folotoy/ai-passport/README.md#controls)，會中斷一般連線。現階段無須重啟、清除 Wi-Fi 或解除綁定。
2. [公開版開啟了 OTA 欄位](https://github.com/FoloToy/folo-ai-passport-xiaozhi/blob/e9e6d5bfc2b7312144dd8b302e2e93e014837ebf/main/boards/common/wifi_board.cc#L52-L70)。它[鎖定的配網元件 3.3.1](https://components.espressif.com/components/78/esp-wifi-connect/versions/3.3.1) 在裝置本地配網頁稱為[「進階選項 → 自定義 OTA 位址」](https://github.com/78/esp-wifi-connect/blob/cc103899ea8199b0fbf18c9b6e65152d9a92091e/assets/wifi_configuration.html#L1309-L1329)，簡中為「高级选项 → 自定义 OTA 地址」。只記錄版本及欄位有無，勿填寫、儲存或分享現有網址。
3. [欄位留空時使用編譯預設值](https://github.com/FoloToy/folo-ai-passport-xiaozhi/blob/e9e6d5bfc2b7312144dd8b302e2e93e014837ebf/main/ota.cc#L46-L53)。OTA 服務會收到裝置識別與網路資訊，還能[寫入連線設定及通知更新](https://github.com/FoloToy/folo-ai-passport-xiaozhi/blob/e9e6d5bfc2b7312144dd8b302e2e93e014837ebf/main/ota.cc#L149-L247)。請勿在此填入 OpenAI API、WebSocket 或 Sprout Direct 的網址。即使恢復原網址，已寫入的設定也可能保留。

公開版的 [8 MB 分區表](https://github.com/FoloToy/folo-ai-passport-xiaozhi/blob/e9e6d5bfc2b7312144dd8b302e2e93e014837ebf/partitions/v2/8m.csv) 有兩個 OTA 應用分區，和本專案的 [factory、recovery 配置](../device/Sprout/partitions.csv) 不同。不可據此推定現機分區或套用公開版映像。實機測試前需取得同意並另行核對備份、版本、分區和回復方式。

### 離線驗證連線設定

[社群版單機模式](https://github.com/xinnan-tech/xiaozhi-esp32-server/blob/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server/core/api/ota_handler.py#L300-L354) 會查找 `data/bin` 的新版檔案。[ConnectionOnlyOTA](../server/sprout_ota.py) 是供隔離測試使用的處理類別，繼承該版本的 `OTAHandler`。只有測試程式明確載入時才生效。它不開啟監聽埠，也不會隨 GPT 模組自動啟用。

在另裝 `aiohttp` 的 Python 3.12 環境中，將 `XIAOZHI_SOURCE` 指向 [90242ce 的 main/xiaozhi-server](https://github.com/xinnan-tech/xiaozhi-esp32-server/tree/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server)，從本專案根目錄執行。

```sh
python3.12 -I tools/verify-xiaozhi-ota.py "$XIAOZHI_SOURCE"
```

2026-12-15 使用 aiohttp 3.14.5 通過。程式核對三個上游檔案的 SHA-256，使用臨時目錄、虛構識別碼及空檔案，直接呼叫上游處理程式。日誌、主機位址及下載基底網址由測試替代。

- 原處理程式為測試版本 2.5.0 回傳了 99.0.0 下載網址。過濾後只保留時間、固定 WSS 網址、驗證過的權杖與協定版本 1。另測強制更新與主題欄位均未傳出，下載處理程式回傳 404。
- 測試配置要求單機模式、啟用驗證、無免驗清單、無 MQTT。網址改變、權杖無效、時間資料缺失或協定版本不符時拒絕回覆連線資料。
- 測試未驗證實體裝置身分、TLS、語音或官方帳號。上游可能記錄裝置資訊，權杖核對也無法取代裝置存取控管。原始路由、[裝置端另有的升級與素材工具](https://github.com/FoloToy/folo-ai-passport-xiaozhi/blob/e9e6d5bfc2b7312144dd8b302e2e93e014837ebf/main/mcp_server.cc#L140-L155)不受此類別控制。請勿對外開放或指向現機。

### 可重跑的離線驗證

在專案根目錄執行。前五項只需 Python 3.12 及本機 shell。第六項另需社群版原始碼，將 `XIAOZHI_SOURCE` 設為該儲存庫中 `main/xiaozhi-server` 目錄的路徑。

```sh
python3.12 -S server/test_xiaozhi.py -v
python3.12 -S server/test_gpt_backend.py -v
python3.12 -S server/test_speech_turns.py -v
python3.12 -S server/test_phrases.py -v
python3.12 -S server/test_synthesis.py -v
python3.12 -I -S tools/verify-xiaozhi.py "$XIAOZHI_SOURCE"
```

第六項使用 [90242ce](https://github.com/xinnan-tech/xiaozhi-esp32-server/tree/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server) 的載入程式、對話類別與模型基底類別。只複製這三個檔案至臨時目錄並核對 SHA-256，模擬日誌、聲紋常數和 Codex CLI。測試不讀取現用主機的配置，不啟動社群版服務，也不發出 GPT 請求。

2026-12-15 本機實測通過九項小智模組測試、十項 GPT 連線與檢查工具測試、十四項串流與記憶測試、六項分句測試、四項合成傳輸測試和上述載入驗證。中文兩輪、英文兩輪、一次故障與另開新對話共呼叫模擬 CLI 六次。已確認上下文截取、故障不切換其他模型、新對話隔離及輸出不含表情標籤。尚未接入實際辨識、語音合成、真實 GPT 或實機。

### 串流、打斷與短期記憶

這三項功能供社群版 Python 後端的獨立測試環境使用，需搭配下方的六檔補丁。單獨安裝文字模組仍沿用原本的問答流程。現用裝置、小智官方帳號與 Sprout Direct 未套用這份補丁。

| 功能 | 實際行為 |
| --- | --- |
| 串流回答 | 明確選用 Responses API 後，[串流讀取器](../server/sprout_gpt/stream.py)逐段讀取文字，移除表情前綴後，由[分句程式](../server/sprout_gpt/phrases.py)把可朗讀的段落送入小智合成佇列。缺少可辨識的表情前綴時會等完整回答。預設 Codex CLI 由檔案取得完整文字，未啟用逐字串流 |
| 打斷 | 收到小智的 `abort` 事件時，取消該輪 CLI 程序或中斷 API 連線，並取消正在等待的語音合成工作，讓舊輪次的文字和音訊失效。小智原有程式清空佇列、重設音訊流量控制並送出停止訊息。播放佇列中的字幕與音訊在送出前再次核對輪次，換題後略過舊內容 |
| 記憶 | [每條連線](../server/sprout_gpt/speech.py)在記憶體保留最近四組完整問答。每段都須有至少一個音訊封包交給傳送流程，且後端成功送出該輪停止訊息，沒有已知的合成失敗。打斷和失敗都略過，先前成功的問答仍可用 |
| 清除 | 可說「清除對話記憶」或「Clear chat history」，匹配後在本機清空，不呼叫 GPT。距上次成功結束已滿 180 秒時，在下一題開始前清空。連線關閉時也會清空。這些操作只清除本模組的上下文，無法刪除供應商或上游日誌 |

上限四組及 180 秒為本次選用的預設值。記憶按連線區隔，同一條連線上換人說話時請先清除。串流開始後，模型若中途失敗，已經播出的內容無法收回。已送出的請求可能仍計費。停止等待後，供應商仍可能處理較早收到的合成請求。伺服器已送出音訊和停止訊息，也無法保證喇叭已播完。

**分句規則**　第一段遇到逗號可先送出，後續以句末標點為主。引號與括號內的標點會等到外層再分句。數字後的逗號或全形冒號會等下一字，以保留 `1,280`、`15：30`。英文句點後有空格且接大寫字母、數字或漢字時，會檢查常見稱謂、姓名縮寫與連續縮寫。遇到未涵蓋的縮寫仍可能誤判。串流正常結束才送出未斷句的尾段，失敗時丟棄尾段。

**產生及核對補丁**　指定乾淨的社群版 90242ce 測試副本，將 `XIAOZHI_SOURCE` 指向其中的 `main/xiaozhi-server`。從本專案根目錄執行以下指令，只在臨時位置產生補丁並檢查可否套用。

```sh
patch_file=$(mktemp)
python3.12 -I -S tools/verify-xiaozhi.py --show-patch "$XIAOZHI_SOURCE" > "$patch_file" &&
git -C "$XIAOZHI_SOURCE/../.." apply --check --directory=main/xiaozhi-server "$patch_file"
```

日後僅在隔離副本中整合時，審閱補丁後才對該副本執行相同的 `git apply` 指令並移除 `--check`。再依下方設定安裝同一提交的完整 `sprout_gpt` 目錄。新版補丁和模組需配套使用。整合條件為 `SproutGPT`、`Intent: nointent`、`Memory: nomem`、`TTS: DoubaoTTS`、`delete_audio: true` 及一般問答模式。工具呼叫、持久記憶和通話模式不在本次範圍內。補丁只修改後端的輸入、打斷、關閉連線、音訊傳送、TTS 分句及豆包合成請求流程，不包含韌體或帳號資料。

### 小智問答與播音佇列

沿用上方的 `XIAOZHI_SOURCE`，執行以下指令。測試使用 Python 3.12 標準函式庫，跨執行緒事件通知使用本機 socket pair，不需下載模型或提供憑證。

```sh
python3.12 -I -S tools/verify-xiaozhi.py --speech "$XIAOZHI_SOURCE"
```

2026-12-15 已核對 18 個上游檔案的 SHA-256，並在臨時目錄加入上述補丁。從 [startToChat](https://github.com/xinnan-tech/xiaozhi-esp32-server/blob/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server/core/handle/receiveAudioHandle.py#L43-L106) 輸入合成的辨識文字，經過社群版的意圖判斷、對話、GPT 模組、分句、[豆包請求組裝](https://github.com/xinnan-tech/xiaozhi-esp32-server/blob/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server/core/providers/tts/doubao.py#L23-L89)和字幕流程。測試先用模擬 CLI，再用模擬 Responses API，各跑七輪。兩次都模擬語音合成 HTTP 回覆、音訊編碼與裝置連線，另測串流期間打斷及立即追問。未測收音、真實合成、實體 OK 鍵、喇叭緩衝或端到端延遲。

| 測試情境 | 本機確認結果 |
| --- | --- |
| 中文和英文各兩輪 | 每題呼叫選定的模擬服務一次，帶入最多四組已完成問答。問題與回答均無測試聲紋姓名或表情代碼 |
| 播音與字幕 | 每段請求使用指定的「灣灣小何」代碼，字幕與送合成的分句相符。分句時略去部分首尾標點，對話記憶保留分句前的文字、空格與標點 |
| 中英混合與正負號 | 逐字回傳 `Dr. Smith paid 1,280.50. 氣溫呢？-3.5°C。+2°C。`，串流讀取器產生 37 個文字片段。合併後只送入 4 筆文字訊息，逐段核對字幕與合成請求。未計開始與結束訊息，這項數據只衡量佇列操作次數 |
| CLI 故障或 API 回傳 401 及下一輪 | 故障時送出預設提示，沒有重播舊答。失敗的一輪不進入記憶，下一輪仍可使用先前的成功問答 |
| 傳送提問字幕或開始播音訊號時打斷 | 不再把已取消的提問交給 GPT，也不會把播音狀態設回進行中 |
| 暫停回傳尾句後打斷 | 首句已送往模擬合成服務。下一題開始後，再次執行舊輪次已排程的字幕和音訊傳送，兩者都被攔下，舊回答沒有寫入記憶 |
| 英文分句與合成故障 | 保留小數 3.5，在英文句點切分。第二句合成失敗時，即使已送出首句，整輪仍不寫入記憶 |
| 編碼未產生音訊 | 第一句產生兩個音訊封包，第二句合成傳回成功但編碼沒有產生封包，整輪未進入追問記憶 |
| 明確說「再見」 | 命中本次測試指定的結束指令，不呼叫 GPT 或送出合成請求 |

[上游設定](https://github.com/xinnan-tech/xiaozhi-esp32-server/blob/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server/config.yaml#L793-L811) 的 `DoubaoTTS.voice` 預設為 `BV001_streaming`。「灣灣小何」出現在說明註解。本次只在測試配置明確選用 `zh_female_wanwanxiaohe_moon_bigtts`。若日後在隔離環境試聽，需核對生效的 TTS 類型及 `private_voice`，此欄位有值時優先於 `voice`。保留現用智能體的音色設定。

### 慢速語音合成與連續打斷

[豆包合成傳輸](../server/sprout_gpt/synthesis.py)沿用上游組好的音色、文字、網址及驗證標頭。補丁中的一般問答透過小智連線的事件迴圈送出非同步 HTTP 請求。收到打斷時，播音工作可直接停止等待。已送出的請求仍可能計費。

- 每段只送一次。上游原有流程最多會嘗試五次。此整合在合成失敗後略過同輪剩餘語音，保留之前成功的問答，等下一題恢復。
- 沿用 `tts_timeout` 秒數作為每段的等待上限，未設定時上游預設 15 秒。HTTP 回覆上限為 8 MiB，拒絕重新導向、非 200 狀態及無效的音訊編碼。此路徑由 aiohttp 直接連線，不自動採用環境的 HTTP 代理。
- 使用 Python 3.12 及已安裝 aiohttp 的環境。本機以 aiohttp 3.14.5 驗證。以下指令會在 `127.0.0.1` 的隨機埠啟動[暫時測試服務](../tools/slow_tts.py)，使用虛構憑證、模擬模型回答和測試音訊，不讀取現用帳號。

```sh
python3.12 -I tools/verify-xiaozhi.py --speech --slow-tts "$XIAOZHI_SOURCE"
```

2026-12-15 本機連跑三組，每組分別在收到 HTTP 標頭前、收到標頭後及收到部分回覆後打斷。測試服務扣住前三個請求，第四題均先完成模擬播音。從觸發打斷到語音處理執行緒可接下一題，各組最慢的一次為 1.3、2.4 及 11.6 毫秒。此數據只反映本機取消等待的耗時，不包含真實 GPT、豆包服務、熱點或裝置播放延遲。

另用不完整的 HTTP 回覆及 0.3 秒的測試逾時模擬故障。兩題均未重送、未播放殘缺音訊或寫入記憶，後續提問能恢復。正式使用前仍需測試實機中止訊號、喇叭緩衝、原音色服務與網路環境。

### 單獨驗證真實 GPT

在儲存庫根目錄執行 [check_gpt.py](../server/check_gpt.py)。工具使用和社群版小智相同的文字模組，無須安裝語音模型或連接裝置。預設檢查 CLI 版本指令、必要參數及本機登入狀態，不送出問題。

```sh
python3.12 -S server/check_gpt.py
```

確認可使用測試帳號的 Codex 額度後，以下指令擇一執行。第一項只測一題中文。第二項測中文、英文各一題及一次追問，總共最多四次請求。每種語言都從空白對話開始。工具要求用數字與單位回答蘋果數量，核對答案與格式，印出每題耗時，遇到第一個錯誤即停止。這只能檢查簡單的問答和上下文，無法衡量一般對話或發音品質。

```sh
python3.12 -S server/check_gpt.py --live codex
python3.12 -S server/check_gpt.py --live codex --bilingual
```

**2026-12-15 實測**　雲端開發環境的 CLI 顯示已登入，首次實測超過 37 秒。帶入環境既有的代理與 CA 設定後收到 HTTP 401，CLI 回報無法更新登入。用新工具重測，本機檢查通過，實際第一題仍收到 `GPTLoginError`。未更動登入設定，沒有驗證本環境的真實 GPT 回答。此結果獨立於先前的 Mac 測試及尚未重測的 VPS。

[文字模組](../server/sprout_gpt/brain.py) 只讓 CLI 繼承執行所需的路徑、語系、HTTP 代理與 CA 設定。已知的 401 訊息對應 `GPTLoginError`，CLI 超過 37 秒對應 `GPTTimeoutError`。檢查工具不輸出命令原始診斷、登入資訊或回答。勿分享登入檔或原始日誌。

### 選用 OpenAI Responses API

只影響社群版小智的 [GPT 模組](../server/sprout_gpt/backend.py) 及上方檢查工具。Sprout Direct 仍使用 Codex CLI。**API 獨立計費**，詳見[官方價格](https://openai.com/api/pricing/)。未設定時使用 Codex，登入失敗也不會切換到 API。只有明確決定使用 API 的隔離測試主機才需要以下環境變數。

| 變數 | 設定 |
| --- | --- |
| `SPROUT_XIAOZHI_BACKEND` | 預設 `codex`。選用 API 時明確設為 `openai` |
| `SPROUT_OPENAI_MODEL` | 指定該 API 專案可用、支援 Responses 和純文字輸出的 GPT 模型完整 ID |
| `SPROUT_OPENAI_API_KEY` | 透過主機的秘密管理機制提供專用 API 金鑰。勿填進裝置、小智控制台、公開 YAML 或命令列 |

模組啟動時讀取設定。API 模式下缺少模型或金鑰會停止初始化。請先用 `python3.12 -S server/check_gpt.py` 確認 `backend=openai`。此時只確認本機設定格式，無法確認金鑰權限。確認費用後，`python3.12 -S server/check_gpt.py --live openai` 送出一題，另加 `--bilingual` 會擴大到最多四題。`--live` 指定的方式必須和實際設定一致。

[Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create) 接收提示詞、提問文字及短期問答上下文。模組直接以 HTTPS 連線至 `api.openai.com/v1/responses`，不套用 CLI 的代理設定。設定 `store=false`、無工具、輸出上限 512 tokens，連線與讀取的 socket 逾時為 37 秒。不跟隨重新導向、不自動重試。套用語音補丁後，確認訊息屬於助理時可逐段播音，收到完整回答後再核對已送出的文字。供應商的[資料保存政策](https://platform.openai.com/docs/guides/your-data)仍適用。

先前以官方文件的回覆範例核對解析器，並用模擬服務驗證雙語追問、逾時、401、重新導向、未完成回覆與工具呼叫。未使用真實 API 金鑰或發出付費請求。

### 隔離環境的設定範例

只供日後測試用。將本專案的 [server/sprout_gpt](../server/sprout_gpt) 整個資料夾放進社群版的 `main/xiaozhi-server/core/providers/llm/`。只在獨立的本機設定中合併以下欄位，保留原有 ASR、TTS、VAD 及其他設定。使用智控台下發設定的環境需另核對實際生效的來源。

```yaml
selected_module:
  LLM: SproutGPT
  Intent: nointent
  Memory: nomem
LLM:
  SproutGPT:
    type: sprout_gpt
system_error_response: "目前無法取得回答，請稍後再試。"
```

- 這份範例停用工具意圖與持久記憶，僅測一般問答。需要裝置操作、MCP 或自訂角色時，需另外評估。語音後端提供的系統提示和長期記憶不會自動移植。
- 單獨安裝文字模組時，每次取當前提問及最多兩組相鄰的完整問答，略過系統訊息、工具結果與可辨識的說話人欄位，使用 [brain.py](../server/sprout_gpt/brain.py) 的小芽提示詞。對話保存與清除由呼叫端管理，模組本身不跨請求儲存文字。第三方後端的日誌和存取權限仍須另查。
- 預設使用同主機已登入且相容的 Codex CLI，部署前以專用低權限帳號確認模型可用性及用量。模組一次處理一題。預設 CLI 收到完整答覆後才回傳純文字。遇到忙線或 GPT 故障交由後端處理，沒有改用其他模型的邏輯。不要將 CLI 對外公開。
