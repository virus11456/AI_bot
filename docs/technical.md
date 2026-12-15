# 裝置與主機說明

[回到專案首頁](../README.md)

## 按鍵與連線

目標操作是按一下 OK，等 Listening 出現再說話。可再按 OK 送出，也會嘗試偵測停頓。每次錄音最長約 19 秒。播放時 OK 停止。思考時 OK 中斷本機等待，已送出的請求可能繼續計入用量。上下鍵調音量。預設 75 秒後調低亮度，第一個按鍵喚醒。支援兩組 2.4 GHz Wi-Fi 輪流重連，每次約等 18 秒。手機熱點需開啟相容的網路並允許連線。實機麥克風音量、停頓門檻、音訊連續性、熱點重連、續航與記憶體餘量仍待驗證。

## 資料流

AI Passport → 加密語音 → 自有主機 Whisper Base 語音轉文字 → 以 ChatGPT 帳號登入的 Codex CLI 呼叫 GPT → 主機產生繁中或英文字幕與 Kokoro 語音 → 裝置播音。原本「灣灣小何」沒有移植，中文使用另一個華語音色。介面狀態字為英文。非 ChatGPT App 的即時語音，不同步 App 聊天記錄。此程式不走小智 Lite，GPT 失敗時停止，沒有其他模型備援。模型可用性及用量取決於登入帳號。

主機接收原始語音。程式將轉錄文字及最近兩輪傳給 GPT，最近兩輪的問答文字、音色編號和合成音訊只暫存在服務記憶體，閒置約 180 秒會一起清除。音訊合計最多 2,240,000 bytes。送給 GPT 的歷史只有問答文字。服務本身不建立錄音檔，測試程式會儲存試聽 WAV 與字幕。CLI 暫存及服務商的資料處理另計。配對後裝置會把網路和裝置密鑰存入 NVS，未另加密。遺失裝置應撤銷裝置密鑰及更新熱點密碼。請勿把配對資料放進分享檔。

## 測試與重建

在獨立 Python 3.12 虛擬環境安裝 server/requirements.txt，使用 `python server/models.py "$MODEL_DIR"` 安裝兩個模型。下載工具依測試檔的 SHA-256 驗證。設定 MODEL_DIR、FONT_PATH 及 FONT_INDEX（Linux 可使用 NotoSansCJK-Regular.ttc 的繁中索引 3）。在專案根目錄執行

    python server/test_voice.py tests/tw.aiff tests/en.aiff

預設只在本機隨機埠建立短暫 TLS 連線，使用兩句實測回答重播。加入 --live 會向 GPT 送出兩個新請求，需要已登入且相容的 Codex CLI。測試通過項目包括模擬 USB 配對、無效網路欄位、錯誤密鑰、忙線、靜音、過大封包、GPT 故障不轉送、兩種語言、字幕與重複回覆。每分鐘六次的限制另由 `server/test_device_client.py` 驗證，避免慢速主機在整合測試中跨過限流時間。測試使用合成提問。

若虛擬環境曾被搬移或載入套件時發生錯誤，先用 `python server/check_runtime.py` 比對指定版本與已安裝套件的本機 SHA-256 紀錄。檢查涵蓋 requirements.txt 列出的套件與 sherpa-onnx-core，不需載入原生擴充模組。這能找出部分損壞，不驗證套件來源或所有間接依賴。若檢查失敗，建議用新虛擬環境重裝指定版本再測。

可用 `python server/models.py --check "$MODEL_DIR"` 離線檢查，這個指令不建立目錄也不下載檔案。安裝程式先核對官方壓縮檔的 SHA-256，解壓後再核對檔案清單與每個檔案的內容。檢查包含檔名，請勿在模型子目錄內加入其他檔案。檢查不符時會停止並保留現況。先排除額外檔案，若模型損壞，請改用新的空目錄重新安裝，驗證後再將測試環境的 `MODEL_DIR` 指向該目錄。若只是下載中斷，可用原目錄重跑安裝，已驗證的完整模型不會重下載。用 `python server/test_models.py -v` 可離線測試安裝流程。

裝置端使用 Arduino CLI 1.6、Arduino ESP32 3.3.12、FoloToyAIPassport 0.1.0、Adafruit ST7735 and ST7789 1.12.0、GFX 2.0.1 與 BusIO 1.17.4。sprites.h 已內含橘色小芽的 23 組動畫。僅編譯的命令如下，先安裝對應函式庫。

    arduino-cli compile --fqbn esp32:esp32:esp32c3:CDCOnBoot=cdc,FlashSize=8M,CPUFreq=160 --build-property upload.maximum_size=2940928 device/Sprout

本機參考建置產生的應用程式檔為 1,228,240 bytes，factory 分區大小 2,940,928 bytes。靜態 RAM 62,736 bytes。esptool image-info 校驗碼及映像雜湊有效。編譯器警告 recovery 的名稱與標準 subtype 不同，保留原廠 0x20。編譯產生的 3,072 bytes 分區表與本機原廠韌體逐位元組相同。實機測試前仍需重新備份包含最新小芽和配網狀態的整機、核對開機設定及可回復性。沒有附自動刷機腳本。

## 主機端與配對工具

server/sprout-direct.service.example 只供審閱，預設僅監聽 127.0.0.1，不可直接從手機熱點連入。尚未安裝。實際上線前需要核對隔離帳號和 CLI 路徑、VPS 負載、DNS、網路入口與防火牆。不得直接公開 Codex CLI 或把 ChatGPT 登入憑證放在裝置上。程式限定一次一個請求、四個連線、每分鐘六次語音請求，使用 TLS 和每次隨機挑戰的 HMAC-SHA256。語音通道使用自訂二進位協定。

server/setup_keys.py NEW_PRIVATE_FOLDER DNS_HOSTNAME 只在新資料夾建立專用根憑證、伺服器憑證與私鑰、裝置密鑰。私有 CA 簽發後不保留根私鑰，伺服器憑證有效 1095 天，過期前需輪替和重新配對。伺服器用 systemd LoadCredential 或 SPROUT_CONFIG 提供 server.pem、server.key、device.hex。裝置配對工具只需要 host、ca.pem、device.hex，請由可信管道傳遞。勿傳送 server.key。

只有裝置已運行 Sprout 且出現 USB pairing 時，才可在可信賴電腦上使用 server/pair.py PRIVATE_FOLDER USB_SERIAL_PATH。啟動按住上鍵可重新配對。工具需要 pyserial，互動輸入 Wi-Fi 密碼及確認。請勿對現用小智執行。程式不附任何使用者密碼或登入資料。

## 專案來源

- [FoloToy 裝置函式庫](https://github.com/FoloToy/ai-passport-arduino)
- [Arduino ESP32](https://github.com/espressif/arduino-esp32/tree/3.3.12)
- [Whisper 模型](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/whisper/index.html)
- [Kokoro 中英文合成語音](https://k2-fsa.github.io/sherpa/onnx/tts/all/Chinese-English/kokoro-multi-lang-v1_1.html)

## 模擬裝置連線

不需要 USB 或實機。先按首頁設定 Python 環境、模型與字型。在專案根目錄執行以下兩個指令，第一項只測協定，不需要模型。

```sh
python server/test_device_client.py -v
python server/replay_gateway.py
```

第二項在 127.0.0.1 隨機埠啟動獨立的 Gateway，使用臨時測試憑證和密鑰。它只重播測試問題的固定答案，仍會做語音辨識、排版和合成。另開終端機，進入同一專案並啟用虛擬環境，執行畫面印出的指令。再把末尾的 `tests/tw.aiff out-tw` 改成 `tests/en.aiff out-en` 測英文。每次指定一個新的輸出目錄。測完按 Ctrl+C 停止服務並清除臨時配對資料。

### 連到已核准的測試服務

客戶端只需要由可信管道取得的 `host`、`ca.pem` 和 `device.hex`。請將它們放在儲存庫外的私人目錄，不要複製伺服器私鑰。下例假設已將該目錄路徑設為 `DEVICE_DIR`，並且同一台主機的回送位址已有測試服務。**連到一般 gateway.py 會呼叫 GPT 並計入用量。**

```sh
python server/device_client.py --connect 127.0.0.1 --port 9443 "$DEVICE_DIR" tests/tw.aiff out-tw-live
```

`--connect` 和 `--port` 只指定 TCP 目的地，預設為 `127.0.0.1:9443`。TLS 一律使用配對檔 `host` 的名稱與 `ca.pem` 驗證伺服器。收到每次連線的隨機挑戰後，客戶端計算 HMAC，只有服務接受才傳送音訊。遇到忙線或限流時不自動重送。

輸入長度為 0.35 至 19 秒，轉成 16 kHz 單聲道 PCM，每包最多 640 個取樣，直接送完。輸出包含 `reply.wav` 和每頁 224 × 96 的 `captions-*.png`。畫面顯示表情編號、頁數、音訊秒數和送完提問至收完回覆的秒數。這項測試沒有模擬收音節奏、停頓偵測或喇叭播放。驗收轉錄與 GPT 使用情形仍需從測試主機確認。

### 2026-12-15 Linux 本機測試紀錄

使用 Python 3.12、指定版本套件和通過 SHA-256 驗證的模型。以下是單次測量，沒有 GPT 耗時、外網傳輸或 VPS 資源限制。`test_voice.py` 全程約 32.36 秒，程序尖峰常駐記憶體約 1,047 MiB。6 項通訊測試涵蓋雙頁字幕、錯誤主機名、錯誤密鑰、忙線、無效標頭與截斷音訊。

| 語音辨識結果 | 整合測試延遲 | 獨立客戶端延遲 | 獨立客戶端收到的音訊 |
| --- | ---: | ---: | ---: |
| 為什麼海水是鹹的? | 15.29 秒 | 13.50 秒 | 6.02 秒 |
| Why is the sky blue? | 9.28 秒 | 8.90 秒 | 4.63 秒 |

每輪各一頁字幕，兩次產生的對應 PNG 逐位元組一致，已目視檢查。兩次合成的 WAV 取樣有差異，中文相差 48 個取樣，英文相差 4 個取樣。英文兩次重新辨識均符合字幕，包含 molecules。中文重新辨識將「河流」寫成「和流」、「鹽分」寫成「延分」等，尚不能判斷是否有發音問題。需人工試聽。停止重播服務後已確認臨時密鑰目錄被清除。

## 語音效能測試

2026-12-15 在 Linux 雲端工作區以相同合成提問和固定回答測試。每組啟動新程序，模型載入後先測中文兩次，再測英文兩次。每格為一次測量，單位為秒。首次與重複兩欄都包含辨識和本機 TLS 傳輸，沒有實際 GPT 耗時。每組的重複回覆音訊均與首次逐位元組一致。

| 推論執行緒 | 中文首次 | 中文重複 | 英文首次 | 英文重複 | 程序尖峰常駐記憶體 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 14.19 | 0.96 | 10.54 | 0.97 | 1,045 MiB |
| 2（預設） | 14.14 | 0.67 | 8.77 | 0.60 | 1,047 MiB |
| 4 | 10.84 | 0.47 | 6.75 | 0.40 | 1,062 MiB |

預設設定下，中文首次語音合成花了 12.92 秒，英文 8.20 秒。服務每輪仍辨識提問並向 GPT 取得新回答，只有繁簡轉換後的文字及音色編號與最近兩輪之一相同時才略過合成。表情使用本輪結果。GPT 失敗時不會播放先前的音訊。

`SPROUT_THREADS` 同時設定 Whisper 和 Kokoro 的 CPU 推論執行緒數，可選 1 至 4。每次變更須重新啟動測試程序。範例 systemd 服務的 CPU 配額是 125%，暫時保留原本的 2 個執行緒。在共享主機上建議先比較 1 和 2 的延遲、負載和網站健康狀態。本機 4 個執行緒的結果無法推算 VPS 效能。

```sh
SPROUT_THREADS=1 python server/test_voice.py tests/tw.aiff tests/en.aiff
SPROUT_THREADS=2 python server/test_voice.py tests/tw.aiff tests/en.aiff
```

程式列出辨識、回答、合成與排版各階段的秒數。Linux 和 macOS 也列出 Python 程序尖峰常駐記憶體，不含 Codex 子程序。僅離線模式加測重複回覆。`--live` 仍只送出兩次 GPT 請求。

## 完整離線驗收

先依 README 設定 Python 3.12、`MODEL_DIR`、`FONT_PATH` 與 `FONT_INDEX`，使用非 root 帳號執行 `python tools/verify-local.py`。需要可用的回送網路與可執行測試程式的暫存目錄。任一階段失敗就會停止並回傳非零狀態。

1. 比對 Python 套件版本、本機雜湊紀錄與兩個模型目錄的 SHA-256。
2. 執行 43 項測試，涵蓋安裝、配對後的 TLS 通訊、錯誤回覆、限流、對話到期、音訊重用及[社群版小智文字模組](xiaozhi.md)。
3. 在臨時目錄執行 `server/test_voice.py` 的離線模式，驗證模擬 USB、中英文語音與字幕、重複回覆和錯誤處理。輸出只放在臨時目錄。需要保留試聽檔時可單獨執行首頁的語音測試。
4. 執行 `server/verify_gateway.py`，啟動獨立的 `gateway.py` 程序。它使用臨時 HOME、配對資料及只含測試用 CLI 的 PATH。服務僅在 127.0.0.1 的隨機埠接受測試連線。程序結束後刪除臨時資料。

2026-12-15 本機驗收使用兩段合成提問。先以中文和英文各問一次，第三次讓模擬 CLI 失敗，確認客戶端收到錯誤。再重送中英文提問，檢查前兩輪對話文字、字幕與語音，並確認表情會跟隨新回覆。這驗證了失敗請求不寫入歷史，也不會播放舊答案。測試沒有評估 GPT 對追問的理解能力、真實 CLI 版本相容性、systemd、VPS、手機熱點或實機。

## 分段傳輸與平行合成

2026-12-15 在同一台 Linux 測試主機用 4 個推論執行緒比較。每種設定各跑一次，重啟程序後用相同兩句合成提問與固定答案。時間從送完問題開始算，包含本機 TLS 傳輸，不含 GPT 耗時。這些數字只代表這次測量。

| 問題 | 原模式收完 | 雙合成器收到首段 | 首段可播放時長 | 雙合成器收完 |
| --- | ---: | ---: | ---: | ---: |
| 海水為什麼是鹹的 | 10.82 秒 | 6.80 秒 | 2.88 秒 | 8.13 秒 |
| Why is the sky blue? | 7.19 秒 | 6.55 秒 | 3.17 秒 | 6.60 秒 |

兩種設定的對應字幕 PNG 雜湊相同。雙合成器的尖峰常駐記憶體為 1,509 MiB，原模式為 1,056 MiB。這次兩種語言的尾段都在首段的可播放時間內送達。其他句子仍可能停頓，尤其是兩段長度差距大或 CPU 受限時。這輪只量測接收與寫檔，後續另測虛擬音訊輸出。首段到達也還未達 3 至 5 秒的體驗目標。

### 重跑比較

```sh
SPROUT_THREADS=4 python server/test_voice.py tests/tw.aiff tests/en.aiff
SPROUT_THREADS=4 SPROUT_PARALLEL_TTS=1 python server/test_voice.py tests/tw.aiff tests/en.aiff --parts
```

兩次執行會寫入同名 WAV 與字幕，若需保留請分開輸出目錄或先移走第一次結果。可獨立選用兩項設定。

- `SPROUT_PARALLEL_TTS=1` 在伺服器啟動時載入第二個 Kokoro 實例。需設定 2 至 4 個推論執行緒，每個實例使用總數的一半，向下取整。遇到適合斷句的回覆會同時合成前後兩段，未要求分段傳輸的客戶端仍收到一份完整回覆。預設維持單一合成器。請先量測主機餘裕，再考慮啟用。
- `--parts` 適用於 `server/test_voice.py` 或 `server/device_client.py`，須搭配支援此選項的新版伺服器。收到第一段時即可透過 `request(..., on_first=...)` 的回呼取得 PCM 與經過秒數。短句、沒有合適停頓或音訊可重用時，直接送完整回覆。只有一個合成器時會依序合成，第一段播放完畢時可能仍在等第二段。測試的 `estimated_gap` 為收完時間減去首段送達時間和首段音訊時長，負值取零。

### 通訊和故障處理

保留 SP01 原有握手，只有要求分段的客戶端才把 `SP01-parts` 與一個零位元組放在隨機挑戰之前計算 HMAC。舊版伺服器會拒絕這種驗證，不會自動重試。新版伺服器可先送一次 `P`、4 位元組大端序長度及第一段 PCM，再以原有 `A` 格式傳送表情、完整字幕和剩餘 PCM。兩段音訊合計上限為 1,120,000 bytes。遇到錯誤、截斷或不合法的長度時，模擬客戶端不會輸出半份 WAV。回呼已取走的第一段無法撤回。後段合成失敗時，該輪不寫入對話歷史。

### 中文數字與單位

中文回答送入 Kokoro 前會展開常見單位。例如 `-2.5°C` 會改成「攝氏零下2.5度」，`30%` 改成「百分之30」。數字本身仍由 Kokoro 的讀法規則處理。英文回答、字幕及交給 GPT 的文字紀錄保留原寫法。測試涵蓋常用單位、負溫度、小數及中英混排，實際口音仍需人工試聽。

## 自架語音播放與簡短回答

`server/device_client.py` 和 `server/test_voice.py` 預設仍只輸出檔案。需要本機試聽時，在用戶端虛擬環境安裝選用套件，再使用 `--play`。若沒有喇叭，改用 `--play-null` 讓虛擬音訊裝置定時取樣。這些設定只影響本專案的 Python 測試，與小智控制台無關。

```sh
python -m pip install -r server/requirements-playback.txt
SPROUT_BRIEF=1 python server/test_voice.py tests/tw.aiff tests/en.aiff --play
```

`SPROUT_BRIEF=1` 在語音服務端啟用簡短回答。離線模式改用 [固定短例句](../tests/replay.json)。使用 GPT 時會請求優先在約 16 個中文字或 9 個英文單字內回答，保留必要條件，使用者要求細節時可延長。未驗證真實 GPT 是否會遵循這個長度。預設維持原先的回答長度。

同時使用 `--parts --play` 可在收到第一段時開始播放。完整回覆抵達後從已播放的位置繼續，寫入 WAV 的仍是整段原始音訊。若後段失敗，用戶端會停止輸出，已播放的第一段無法撤回。單段或重用音訊的回答直接播放一次。按 Ctrl+C 可以停止本機測試，已送出的請求仍可能在主機上執行。

### 2026-12-15 虛擬播放器測量

本機回送 TLS，四個推論執行緒、雙合成器及分段傳輸，每組固定答案各測一次。從送完提問開始計時。第一批 PCM 交給音訊回呼的時間包含語音辨識、固定答案重播、合成及傳輸，不含真實 GPT、手機網路或實體喇叭延遲。

| 語言 | 回答 | 首批音訊交給播放器 | 收完回覆 | 等待尾段補入的靜音 |
| --- | --- | ---: | ---: | ---: |
| 中文 | 一般 | 6.45 秒 | 7.44 秒 | 0 秒 |
| 中文 | 簡短 | 3.90 秒 | 3.93 秒 | 0 秒 |
| 英文 | 一般 | 6.01 秒 | 6.05 秒 | 0 秒 |
| 英文 | 簡短 | 4.86 秒 | 4.85 秒 | 0 秒 |

`playback_start` 由音訊回呼計時，因此略晚於收到完整單段音訊也屬正常。`gap` 僅統計開始播放後、因尾段尚未抵達而補入的靜音，合成語音本身的停頓不計。另以延遲送入第二段的測試驗證計數器可偵測缺音。簡短版使用較短且內容不同的例句，資料不能直接用來推算一般對話或小智原音色的延遲。

### 重建試聽頁

先完成 README 的環境設定與選用播放套件安裝，在專案根目錄啟用虛擬環境。以下指令只使用公開合成測試素材。重建頁面前請確認輸入目錄沒有私人錄音或正式對話。

```sh
(
set -e
export SPROUT_THREADS=4 SPROUT_PARALLEL_TTS=1
for mode in 0 1; do
  mkdir -p "out/mode-$mode"
  (cd "out/mode-$mode" && SPROUT_BRIEF="$mode" python ../../server/test_voice.py ../../tests/tw.aiff ../../tests/en.aiff --parts --play-null)
done
node tools/preview.cjs out/mode-0 out/mode-1
)
```

原本的 `node tools/preview.cjs` 仍可用專案根目錄的一般版 WAV 產生雙語試聽。離線頁面中提問與回答間固定保留 0.6 秒，請勿用它估算連線延遲。
