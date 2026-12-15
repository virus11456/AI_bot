# 小芽 Sprout Direct

讓 FoloToy AI Passport 透過手機熱點連到自架主機，按 OK 用中文或英文提問，聽 GPT 回答並看繁中或英文字幕。目標是出門只帶裝置和手機，Mac 關機也能用。

## 接手進度

**2026-12-15 · 0.1 測試版**　Mac 已跑通中英文語音問答，ESP32-C3 程式已編譯。**新版尚未部署到 VPS，也沒有刷入實機。** 已完成 Linux 本機的環境與模型校驗、[重複回覆加速](https://github.com/virus11456/AI_bot/commit/8e46d7fe7e24c4408fa6b34b78c79fa3a497a6a4)及獨立 gateway.py 程序驗收。後續請以最新的 `main` 為準。

> **下一步仍是 VPS 唯讀檢查。** 尚待私人管道確認指定主機與既有低權限連線方式。保留現用小智韌體、橘色小芽、音色與原有服務。使用者要求先完成測試，暫不替換。未另行確認前，請勿刷機、切換正式服務、開放外網入口、改 SSH 或重啟主機。

### 先分清楚三個部分

| 部分 | 已知狀態 | 接手時注意 |
| --- | --- | --- |
| 現用 AI Passport | 已完成小智配網、綁定和對話，使用自訂小芽主題。原音色為「灣灣小何」。 | 現用韌體未找到直接指定自架語音後端的選項。裝置能回答，不能據此判定 GPT 已接管所有問題。 |
| 既有 VPS 橋接 | 前次工作已設定 Codex CLI 登入及小智 MCP 的 `ask_codex` 橋接。 | 由小智決定是否叫用工具。接手時重新確認登入與服務狀態，勿覆蓋。這個橋接獨立於本儲存庫。 |
| 本儲存庫的 Sprout Direct | 另寫裝置程式與 Python 語音服務，讓每輪文字問題直接交給 GPT。 | 新介面重做了橘色小芽，使用 Kokoro 合成語音。原音色與完整舊介面能否沿用仍未確認，切換前需先試聽並確認取捨。 |

### 已完成與驗證範圍

- [x] **語音問答**　Mac 用兩段合成問題實際呼叫 GPT，中文和英文均收到回答、字幕與合成音訊。另補英文複數發音，重播測試確認能辨識出「molecules」。公開測試素材為重新合成的提問，已通過離線測試。
- [x] **連線與錯誤處理**　本機模擬 USB 配對與 TLS 連線，測過錯誤密鑰、忙線、靜音、過大封包、每分鐘限制及 GPT 故障。故障時不轉回小智。測試未涵蓋真實 USB、手機網路或公開服務。
- [x] **[模擬裝置](docs/technical.md#模擬裝置連線)**　客戶端可指定 TCP 位址與連接埠，依配對資料驗證 TLS 主機名。Linux 本機通過 7 項協定測試及中英文離線整合測試。另以獨立程序連到只監聽本機的重播服務，兩種語言均收到完整 WAV 與字幕。中文回覆重新辨識時有同音字差異，待人工試聽。本輪未呼叫 GPT，尚未連到 VPS。
- [x] **模型檢查**　可離線核對已安裝的 Whisper 和 Kokoro。下載中斷後重跑，會保留通過檢查的模型，只下載缺少的模型。安裝與損壞檢查通過 6 項離線測試。
- [x] **語音效能**　每輪照常請求 GPT。若回覆文字與音色和最近兩輪之一相同，會重用記憶體中的合成音訊。預設兩個執行緒的離線重播中，中文首次 14.14 秒、重複 0.67 秒，英文首次 8.77 秒、重複 0.60 秒。這些數值不含 GPT 耗時。詳見[效能紀錄](docs/technical.md#語音效能測試)。
- [x] **[本機完整驗收](docs/technical.md#完整離線驗收)**　用隔離的模擬 CLI 測試實際的 `gateway.py` 啟動流程。五輪測試涵蓋中英文連續請求、最近兩輪歷史、CLI 故障與恢復。測試期間只連本機，未使用真實 Codex 登入或外部 GPT。
- [x] **裝置程式**　程式包含 23 組像素動畫、按鍵收音及播音、音量、待機調暗和兩組 2.4 GHz Wi-Fi 輪替重連邏輯。已通過編譯及映像校驗，15 個分區與原廠檔案一致。編譯器對 `recovery` 名稱有警告，詳見[編譯紀錄](docs/technical.md#測試與重建)。硬體行為仍待實測。

### 待辦與驗收順序

1. [ ] **核對 VPS 現況。** 透過私人管道確認指定的 Hostinger 主機。先記錄既有網站和服務的健康狀態、CPU、記憶體、磁碟餘量、備份與是否待重啟。以既有低權限帳號確認 `codex --version` 和 `codex login status`，核對 [voice.py](server/voice.py) 選用的模型與 CLI 參數。不要輸出登入檔或密鑰。
2. [ ] **先在 VPS 本機跑測試。** 使用獨立目錄與 Python 虛擬環境，依下方步驟先離線、再用 `--live` 測兩種語言。先用 `SPROUT_THREADS=1` 和預設的 2 比較負載。記錄辨識文字、字幕、發音、延遲與尖峰資源用量，前後比對既有網站和服務。確認沒有影響後，再測 [systemd 範例](server/sprout-direct.service.example) 的權限與重啟行為。
3. [ ] **驗證手機網路的連線方案。** [測試程式](server/test_voice.py) 自建臨時服務，另已在 Linux 測過使用模擬 CLI 的 [gateway.py](server/gateway.py)，仍待在 VPS 驗證常駐服務和實際 GPT。預設只監聽 `127.0.0.1:9443`，手機熱點無法直接連入。使用[模擬裝置客戶端](server/device_client.py)先從 VPS 本機連線，記錄實際 GPT 回覆及延遲。確認外網方案後，再驗證 DNS、時間同步、TLS 憑證、裝置驗證、防火牆與限流。通訊使用自訂 TCP/TLS 協定，勿直接公開 CLI。
4. [ ] **確認聲音與回復方案。** 先試聽中英文，評估原音色可用性。取得實機測試同意後，重新備份含最新主題與配網狀態的整機，核對備份雜湊、分區與回復步驟。保留原廠開機程式和資料分區，勿把應用程式檔當作整機映像。
5. [ ] **實機驗收。** 在獲准的測試裝置上驗證開機、USB 配對、收音與停頓偵測、按鍵中止、揚聲器、繁中與英文字幕、小芽動畫、螢幕閃爍及續航。測試家用 Wi-Fi 和手機熱點切換、斷線重連、裝置重開機及主機無法回應時的提示。
6. [ ] **完成出門情境。** Mac 關機、拔掉 USB、只開手機熱點，中英文各完成一輪問答並追問。從自架服務確認請求確實交給 GPT，斷線重連後再測一次。記錄結果與未解問題，由使用者決定是否正式切換。

### 後續同步

本專案的改動經測試後直接同步到 [GitHub main](https://github.com/virus11456/AI_bot/tree/main)。每次交接更新上方日期、已驗證項目、待辦與下一步，並核對遠端提交。這是公開儲存庫，請勿提交主機識別資料、憑證、配對碼、私人錄音、裝置備份或含個人路徑的建置檔。同步程式碼與正式部署分開進行。

## 試聽

下載 [離線試聽頁](docs/preview.html) 後用瀏覽器打開，選擇中文或英文。頁面內含動畫和兩段合成語音，不需要登入或開啟麥克風。示範把等待縮短到約 0.6 秒。最初兩次 Mac 測試，從送完提問到收到完整回覆約需 10 秒及 18 秒。

## 語音流程

1. AI Passport 把按鍵錄下的語音經 TLS 傳到自架主機。
2. Whisper Base 辨識語音，主機透過已登入的 Codex CLI 把文字交給 GPT。
3. 主機用 OpenCC 處理繁體字幕，Kokoro 合成中文或英文語音，連同表情代碼傳回裝置。

語音流程不經小智 Lite。GPT 無法回覆時會回報失敗。中文採用 Kokoro 音色，未移植「灣灣小何」。這套程式採按鍵分輪對話，和 ChatGPT App 的即時語音及聊天記錄分開。模型可用性和用量取決於登入帳號。

## 本機測試

使用 Python 3.12 和支援繁體中文的字型。下例在 Linux 使用 Noto Sans CJK，其他環境請調整字型路徑及索引。首次安裝套件與下載模型需要網路，下載程式會核對模型的 SHA-256。

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r server/requirements.txt
python server/check_runtime.py
export MODEL_DIR="$PWD/models"
export FONT_PATH=/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc
export FONT_INDEX=3
# 首次安裝或下載中斷後執行。兩個模型都已安裝時可改用下一行的離線檢查
python server/models.py "$MODEL_DIR"
# 只檢查本機檔案時用 python server/models.py --check "$MODEL_DIR"
python server/test_voice.py tests/tw.aiff tests/en.aiff
```

測試以兩段合成提問做語音辨識，在本機臨時 TLS 連線中重播先前的 GPT 回答，再合成語音與字幕。預設不呼叫 GPT。加上 `--live` 會透過已登入的 Codex CLI 發出兩個新請求並計入用量。測試會寫出 WAV 和字幕 PNG。

### 完整離線驗收

設定好上述虛擬環境、模型及字型後，以一般使用者在專案根目錄執行以下指令。測試不連 VPS，不使用真實 GPT，也不覆寫先前的 WAV 或字幕。

```sh
python tools/verify-local.py
```

### 測試獨立的客戶端與服務

執行 `python -m unittest discover -s server -v` 可在沒有模型的情況下跑 20 項測試，包括安裝與檔案檢查、TLS、限流、對話到期和音色切換。模型與字型就緒後，執行 `python server/replay_gateway.py`，在另一個終端機用它印出的指令送出合成提問。詳見[操作步驟與測試紀錄](docs/technical.md#模擬裝置連線)。

## 專案目錄

| 目錄 | 內容 |
| --- | --- |
| [device/Sprout](device/Sprout) | ESP32-C3 程式、分區配置和 23 組像素動畫 |
| [server](server) | 語音處理、GPT、加密傳輸及配對工具 |
| [tests](tests) | 中英文合成提問 |
| [tools](tools) | 從根目錄執行 `node tools/generate-sprites.cjs` 重建動畫。跑完預設離線測試後，可用 `node tools/preview.cjs` 重建試聽頁，需安裝 FFmpeg 與 ffprobe |
| [docs](docs/technical.md) | 編譯方式、測試範圍、資料處理及配對注意事項 |
| [licenses](licenses) | 第三方裝置函式庫的授權與聲明 |

## 實機測試前

儲存庫只提供原始碼和測試素材。請先閱讀[裝置與主機說明](docs/technical.md)，保留現有整機備份。不要直接使用 Arduino Upload 或整機刷機工具覆蓋現有韌體。主機服務範例預設只接受本機連線，請勿公開 Codex CLI、配對密鑰或裝置備份。
