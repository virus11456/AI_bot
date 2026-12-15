# 保留小智語音，讓 GPT 回答

[回到交接進度](../README.md#接手進度)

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

在專案根目錄執行。第一項只需 Python 3.12 及本機 shell。第二項另需社群版原始碼，將 `XIAOZHI_SOURCE` 設為該儲存庫中 `main/xiaozhi-server` 目錄的路徑。

```sh
python3.12 -S server/test_xiaozhi.py -v
python3.12 -I -S tools/verify-xiaozhi.py "$XIAOZHI_SOURCE"
```

第二項使用 [90242ce](https://github.com/xinnan-tech/xiaozhi-esp32-server/tree/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server) 的載入程式、對話類別與模型基底類別。只複製這三個檔案至臨時目錄並核對 SHA-256，模擬日誌、聲紋常數和 Codex CLI。測試不讀取現用主機的配置，不啟動社群版服務，也不發出 GPT 請求。

2026-12-15 本機實測通過八項單元測試和上述載入驗證。中文兩輪、英文兩輪、一次故障與另開新對話共呼叫模擬 CLI 六次。已確認上下文截取、故障不切換其他模型、新對話隔離及輸出不含表情標籤。尚未接入實際辨識、語音合成、真實 GPT 或實機。

### 小智問答與播音佇列

沿用上方的 `XIAOZHI_SOURCE`，執行以下指令。測試使用 Python 3.12 標準函式庫，不需下載模型或提供憑證。

```sh
python3.12 -I -S tools/verify-xiaozhi.py --speech "$XIAOZHI_SOURCE"
```

2026-12-15 已核對 17 個上游檔案的 SHA-256，從 [startToChat](https://github.com/xinnan-tech/xiaozhi-esp32-server/blob/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server/core/handle/receiveAudioHandle.py#L43-L106) 輸入合成的辨識文字，經過社群版的意圖判斷、對話、GPT 模組、分句、[豆包請求組裝](https://github.com/xinnan-tech/xiaozhi-esp32-server/blob/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server/core/providers/tts/doubao.py#L23-L89)和字幕流程。測試逐輪執行，模擬 CLI、HTTP 回覆、音訊編碼與裝置連線，未測收音、真實合成、同時提問或中途打斷。

| 測試情境 | 本機確認結果 |
| --- | --- |
| 中文和英文各兩輪 | 每題呼叫模擬 CLI 一次，帶入最近兩組完整問答。問題與回答均無測試聲紋姓名或表情代碼 |
| 播音與字幕 | 每段請求使用指定的「灣灣小何」代碼，字幕與送合成的分句相符。上游會去掉分句首尾的部分標點 |
| CLI 故障及下一輪 | 故障時送出預設提示，沒有重播舊答。上一個問題沒有回答，下一輪從空白上下文恢復 |
| 明確說「再見」 | 命中本次測試指定的結束指令，不呼叫 GPT 或送出合成請求 |

[上游設定](https://github.com/xinnan-tech/xiaozhi-esp32-server/blob/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server/config.yaml#L793-L811) 的 `DoubaoTTS.voice` 預設為 `BV001_streaming`。「灣灣小何」出現在說明註解。本次只在測試配置明確選用 `zh_female_wanwanxiaohe_moon_bigtts`。若日後在隔離環境試聽，需核對生效的 TTS 類型及 `private_voice`，此欄位有值時優先於 `voice`。保留現用智能體的音色設定。

### 單獨驗證真實 GPT

下方指令會使用當前帳號的 Codex 額度，送出一個固定問題。僅在已登入且允許呼叫 GPT 的測試主機上從儲存庫根目錄執行。無須提供小智帳號、安裝模型或接上裝置。

```sh
python3.12 -S -c "from server.sprout_gpt.brain import ask; print(ask('為什麼海水是鹹的？'))"
```

2026-12-15 雲端開發環境的 `codex login status` 顯示已登入，首次實測超過 37 秒。帶入環境既有的代理與 CA 設定後收到 HTTP 401，CLI 回報無法更新登入。未更動登入設定，沒有驗證本環境的真實 GPT 回答。這項測試獨立於先前的 Mac 結果及尚未重測的 VPS。

[文字模組](../server/sprout_gpt/brain.py) 允許 CLI 繼承 HTTP、HTTPS、NO_PROXY 及 CA 相關設定，未傳入整份服務環境。CLI 失敗時，已知的 401 訊息對應 `GPTLoginError`，超過 37 秒對應 `GPTTimeoutError`。其他未辨識的 CLI 錯誤維持通用提示。程式不輸出 CLI 原始診斷。若要分享測試結果，只需記錄錯誤類別，請勿提交任何登入檔或原始日誌。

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
- 每次取當前提問及最多兩組相鄰的完整問答，略過系統訊息、工具結果與可辨識的說話人欄位，使用 [brain.py](../server/sprout_gpt/brain.py) 的小芽提示詞。對話保存與清除由呼叫端管理，模組本身不跨請求儲存文字。第三方後端的日誌和存取權限仍須另查。
- 使用同主機已登入且相容的 Codex CLI，部署前以專用低權限帳號確認模型可用性及用量。模組一次處理一題，收到完整答覆後才回傳純文字。遇到忙線或 GPT 故障交由後端處理，沒有改用其他模型的邏輯。不要將 CLI 對外公開。
