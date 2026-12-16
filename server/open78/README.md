# 用小智原作者的語音程式接 VPS

這個實驗直接修改 [78/xiaozhi](https://github.com/78/xiaozhi/tree/8b965a8d3ee81131bcbd8586b85582b485ab2fb4) 的語音程式，和原有的 [社群版補丁](../../docs/xiaozhi.md) 分開使用。上游已停止維護，保留其 [MIT 授權](LICENSE.upstream)。模型權重、服務及依賴另有使用條件。

## 每輪對話

1. 實驗入口只接受同機 WebSocket v1，將 16 kHz 單聲道 Opus 傳給原專案的辨識前端。前端解碼為 PCM，交由原專案的 [SenseVoiceSmall](https://github.com/78/xiaozhi/blob/8b965a8d3ee81131bcbd8586b85582b485ab2fb4/asr-worker/app.py#L52-L57) 辨識。補丁從固定中文改為自動判斷語言，預設 CPU，保留 CUDA 選項，移除儲存錄音、產生聲紋與回傳錄音網址的流程。
2. [bridge.py](bridge.py) 取得辨識文字，加入同一連線最多四組完成的問答，交給同機 [Codex App Server](../sprout_gpt/app_server.py)。使用既有 ChatGPT 登入及指定的 `gpt-6.1-terra`，每輪建立臨時對話。閒置 180 秒後再問會清空短期記憶。回答失敗不轉給其他模型。
3. 文字分句後交給原專案的合成前端，指定[灣灣小何](https://github.com/78/xiaozhi/blob/8b965a8d3ee81131bcbd8586b85582b485ab2fb4/tts-server/tts-list.js#L79-L83)。前端向火山引擎請求合成，送回字幕與 24 kHz Opus。合成失敗不自動重送。已送出的文字仍可能計費。

## 連續播音與打斷

第一個 Opus 音框立即送出。每次開始送音框時，以單調時鐘設定 60 毫秒後的期限。傳送結束後等待剩餘時間，讓控制訊息有機會打斷這一輪，再處理下一個音框、字幕或結束事件。如果傳送本身已超時，交還一次事件迴圈控制權，再從下一幀重新計時。這會讓正常結束事件等到末幀的播放時段過去，也可能因排程延遲拉長整輪時間。

[離線測試](test_pacing.py)先排好 32 個模擬音框、兩句字幕及停止事件。第一幀送出時發出打斷，基準版 `84e5da0` 送出全部 32 幀，新版只送出 1 幀且沒有送出第二句字幕。在末幀送出時打斷也不會寫入該輪記憶。兩種情境都會關閉舊連線，下一輪能正常回答。另以模擬時鐘讓第二幀傳送阻塞 240 毫秒，四幀開始傳送的時點分別為 0、60、300、360 毫秒。

當本機語音 WebSocket 的接收佇列超過高水位，讀取會暫停。若此時取消這一輪，原本的關閉握手可能等不到對端回覆，拖到 1 秒逾時。現在取消時直接中止該輪的本機語音連線並等候釋放，保留裝置連線。正常播完仍使用關閉握手。

電腦本機 WebSocket 實驗以範例錄音編成 32 個 Opus 音框，由模擬合成端一次送出。下表從模擬裝置送出 `abort` 量到收到 `tts stop`，每種情境各一次。兩組都通過後續的模型改道拒絕及下一題恢復檢查。

| 發出打斷的時間 | 修正前 `a580fdd`（毫秒） | 修正後（毫秒） | 該輪收到的音框 |
| --- | ---: | ---: | ---: |
| 收到第一幀立即打斷 | 1001.61 | 0.46 | 1 |
| 收到第一幀後約 100 毫秒 | 1002.24 | 0.80 | 2 |

[回歸測試](test_wire.py)另以 32 個靜音封包驗證第一幀打斷，要求 500 毫秒內收到停止事件以攔截上述逾時，並確認正常結束的三輪關閉碼皆為 1000。這只驗證後端收到打斷訊息時的行為。已經在網路、裝置緩衝區或喇叭中的音訊無法由後端撤回，仍需驗收實機收音、插話偵測及停止延遲。

## BytePlus 國際版的臺灣小何

[BytePlus TTS 1.0 音色表](https://docs.byteplus.com/en/docs/byteplusvoice/voicelist)的「台湾小何」與小智開源版「灣灣小何」使用相同的 `zh_female_wanwanxiaohe_moon_bigtts`。仍須確認帳號可用性、費用與聽感。沒有開啟國際版時維持原先 8083 路徑。

選用 [byteplus_tts.py](byteplus_tts.py) 後，橋接程式改連同機 `127.0.0.1:8085`，使用獨立 Bearer 與 WebSocket 子協議。它每句依序將回答文字傳至 BytePlus 亞太區的 [HTTP 串流服務](https://docs.byteplus.com/en/docs/byteplusvoice/unidirectional_tts_http)，要求 `seed-tts-1.0`、24 kHz 單聲道 PCM，將結果編成 60 毫秒 Opus 音框。HTTP 的 `X-Api-App-Key` 是文件指定的公開固定值。服務不重試、不重新導向、不改用火山引擎或其他音色。

橋接程式在背景繼續讀取 GPT 文字，保留原有 CLI 逾時。文字暫存佇列最多收 31 句及一個結束標記。上一句音框在橋接端送完後才提交下一句，因此句間可能有等待時間。超出 31 句時會中止本輪，不提交第 32 句。中斷時會關閉本輪連線，已傳出的文字仍可能計費。每輪限制 360 個字元及最多 31 次分句，單句逾時 20 秒，整輪合成通道逾時 65 秒。串流途中若失敗，已播出的部分無法收回。實驗端點只適合專用低權限帳號和隔離主機，尚無全域費用上限。

### 驗證與啟用條件

先使用 Python 3.12、WebSockets 15.0.1 純 Python wheel 和已安裝的 libopus 執行離線測試。必要時以 `OPEN78_LIBOPUS` 指定可信任的動態函式庫。從專案根目錄執行

```sh
python3.12 -IBS server/open78/test_byteplus.py /path/to/websockets-15.0.1-py3-none-any.whl
```

這項測試以模擬 HTTPS、語音辨識及 GPT 驗證實際橋接、本機 WebSocket 和 libopus 編碼。它檢查了拒絕錯誤授權、格式與靜音，以及第一個音框後打斷並恢復。尚未使用真實供應商或裝置。

**只有在確認權限及費用並取得同意後才能發起真實請求。** 使用隔離環境注入憑證，勿放入命令列、聊天、版本庫或日誌。合成程序專用的 `BYTEPLUS_TTS_API_KEY` 不得交給橋接或裝置。請移除火山引擎的授權與開關，勿同時啟動兩套合成端。

- 單句檢查需合成程序設定 `OPEN78_BYTEPLUS_ENABLE=1`、`OPEN78_CONFIRM_ONE_TTS=1` 及上述 API Key。執行 `python3.12 -IBS server/open78/byteplus_tts.py --check` 只送「你好，我是小芽。」一次，僅回報首個編碼音框時間及幀數，不保存音訊。
- 常駐實驗需另外核准，先在 Python 環境安裝 [requirements.txt](requirements.txt)。移除單句確認旗標。在橋接及合成兩個程序分別設定 `OPEN78_BYTEPLUS_ENABLE=1` 和同一組 `OPEN78_TTS_TOKEN`（另產生的安全隨機 32 bytes，使用 64 位小寫十六進位表示，與裝置權杖不同）。合成程序使用上述 API Key，執行 `python3.12 -IB server/open78/byteplus_tts.py --serve`。橋接程序仍需下方裝置授權。請勿對外公開 8085。

## 灣灣小何的合成設定

先對照火山引擎的[音色表](https://docs.volcengine.com/docs/doubao-voice/tone-list-3?lang=zh)及[雙向串流文件](https://docs.volcengine.com/docs/doubao-voice/websocket-bidirectional-streaming-v3?lang=zh)，確認帳號可使用語音合成 1.0 的 `zh_female_wanwanxiaohe_moon_bigtts`，並核對費用。回答文字會送往火山引擎。小智控制台能選此音色，無法證明自架帳號也有使用權或聲音完全一致。

只有在同意使用服務後才為合成程序設定 `OPEN78_ENABLE_TTS=1`，並從下列兩種方式擇一。另一組環境變數須完全移除，即使留空也會拒絕啟動。請透過私密環境注入憑證，勿寫入版本庫、日誌或命令列。

| 控制台 | 合成程序需要的環境變數 | 資源代碼 |
| --- | --- | --- |
| 新版 | `VOLCENGINE_TTS_API_KEY` | `seed-tts-1.0` |
| 舊版 | `BYTEDANCE_TTS_APP_ID` 和 `BYTEDANCE_TTS_APP_KEY`（Access Token） | `seed-tts-1.0` |

雙向串流新版採 `X-Api-Key`，舊版依現行文件改用 `X-Api-App-Id` 和 `X-Api-Access-Key`。兩者都以 `X-Api-Connect-Id` 標記連線。離線測試使用假憑證和模擬供應商，分別驗證請求標頭、音色、取消與失敗後不重送，並核對 15 組未啟用或無效設定均在監聽前遭拒。

**單次真實合成可能計費。** 確認授權及費用且取得明確同意後，使用非 root 帳號與 Node.js 24，為下方匯出的 `open78-lab/tts-server` 準備好 `ws`、`uuid`。只對本次程序額外設定 `OPEN78_CONFIRM_ONE_TTS=1`，在專案根目錄執行 `node server/open78/check_tts.cjs ./open78-lab`。它只送出「你好，我是小芽。」一次，20 秒逾時，檢查要求的 24 kHz 單聲道 PCM 有足夠的非靜音訊號，不儲存音檔。通過仍無法確認實際聽感、英文效果或裝置播音。

## 原廠表情事件

橋接程式在第一句送去合成前，先將同一輪 GPT 回答開頭的表情標記轉成一次 `llm` 事件，帶上連線的 `session_id` 及 `emotion`。朗讀、字幕及短期記憶只使用回答正文。缺少標記、未知表情及裝置保留的 `sleepy` 圖示都使用 `neutral`。打斷後仍在工作的舊執行緒無法直接寫入裝置。已送出的事件無法撤回。

離線測試涵蓋分段標記、第二輪切換表情、異常標記及打斷後遲到的結果。測試核對封包順序，實機動畫仍待驗證。

## VPS 隔離實測（2026-12-16）

新版 `8aec65f` 在原 VPS 的低權限隔離環境核對 26 個檔案後，以兩段合成測試文字透過 Codex App Server 呼叫 `gpt-6.1-terra`。兩輪均通過，沒有重試。英文追問正確回憶中文提問指定的代號，每輪首句字幕前都只收到一次白名單內的表情事件。

| 情境 | 首個模擬音框（毫秒） | 模擬播音結束事件（毫秒） |
| --- | ---: | ---: |
| 中文提問 | 5783 | 5789 |
| 英文追問 | 2797 | 2801 |

兩版都模擬了語音辨識、合成與裝置。每種情境各測一次，無法據此判定新版是否提速，也未驗證實機螢幕與播音。

`b1a34f4` 的橋接程式以兩輪合成測試文字呼叫真實 GPT，兩輪字幕答案與模擬音框順序均符合預期，沒有重試。英文追問正確使用了上一輪的資訊。

| 情境 | 首個模擬音框（毫秒） | 模擬播音結束事件（毫秒） |
| --- | ---: | ---: |
| 中文提問 | 7273 | 7277 |
| 英文追問 | 2810 | 2829 |

兩欄都從提交該輪測試輸入起算，包含每輪獨立啟動 CLI 和模擬語音程序的時間。[先前四輪測試](../../docs/xiaozhi.md#codex-app-server-文字串流)共用一個臨時對話，量測首段文字及該輪結束時間，兩組數字不可直接比較。這次未使用真實辨識、合成或裝置，無法推算實機延遲或判定兩輪時間差的原因。

## 離線語音辨識

2026-12-16 在 VPS 以 CPU 執行[辨識驗收程式](check_asr.py)。每次重新啟動 Python，載入模型後依序辨識同一組 [中文](../../tests/tw.aiff)及[英文](../../tests/en.aiff)範例。六筆轉錄均非空，正規化後的完整問句皆符合預期。中文容許指定的簡繁字形，英文忽略大小寫，兩者均整理標點和空白。

| 執行順序 | 匯入與載入模型（毫秒） | 中文（毫秒） | 英文（毫秒） |
| --- | ---: | ---: | ---: |
| 1 | 37632 | 781 | 352 |
| 2 | 9903 | 398 | 345 |
| 3 | 12762 | 456 | 349 |

辨識計時從啟動 `manual` 模式前開始，將已轉成小端 PCM 的整段音訊分批送入辨識程序，手動結束後核對文字。沒有等待即時錄音，也沒有測自動靜音判斷、裝置麥克風、Opus、GPT 或合成服務。重複兩段音檔不足以估算一般辨識率或實機回應時間。

### 重現辨識測試

使用小端序環境、非 root 帳號及獨立 Python 3.12 環境。依據套用補丁後的 `staged/asr-worker/requirements.txt` 準備套件。實測使用 FunASR 1.2.6、PyTorch 與 torchaudio 2.6.0+cpu、NumPy 1.26.4、ModelScope 1.40.3。先取得並核對以下版本的模型資料，只需權重與設定，不執行模型庫的程式。

| 暫存子目錄 | 模型版本 | 必要檔案 |
| --- | --- | --- |
| `model/` | [FunAudioLLM/SenseVoiceSmall](https://huggingface.co/FunAudioLLM/SenseVoiceSmall/tree/5c832606f520694f6dc5aa0135cc1be9d62db9b3) | `model.pt`、`am.mvn`、`config.yaml`、`configuration.json`、`chn_jpn_yue_eng_ko_spectok.bpe.model` |
| `vad/` | [funasr/fsmn-vad](https://huggingface.co/funasr/fsmn-vad/tree/df20e6b30c653645fa4ff125cacfcabd1020a669) | `model.pt`、`am.mvn`、`config.yaml`、`configuration.json` |

尚未確認這份 VAD 權重與上游指定的 ModelScope `v2.0.4` 完全相同。以下指令從本專案根目錄開始，`XIAOZHI78` 為上方指定的原作者原始碼目錄。將 `ASR_LAB` 設為兩個專案之外的新暫存目錄，內含表中的 `model/` 與 `vad/`。啟用已準備好的獨立環境後執行。

```sh
(
  set -eu
  project="$PWD"
  cd "${ASR_LAB:?}"
  python3.12 -IBS "$project/server/open78/apply.py" "${XIAOZHI78:?}" staged
  mkdir tests
  cp "$project/tests/tw.aiff" "$project/tests/en.aiff" tests/
  export TORCH_FORCE_WEIGHTS_ONLY_LOAD=1
  export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
  for run in 1 2 3; do
    python3.12 -IB "$project/server/open78/check_asr.py"
  done
)
```

每次需看到 `ASR78 tw 1 1` 與 `ASR78 en 1 1`，最後一欄為毫秒，退出碼應為 0。測試不印轉錄原文。結束後清除本次使用的暫存副本和模型資料。

## 離線重現

在本專案根目錄執行，使用 Python 3.12、Git 及 Node.js 24。先準備上方指定提交的乾淨原始碼，將 `XIAOZHI78` 設為該目錄的絕對路徑。測試使用合成資料，不需下載模型、登入或啟用付費服務。

```sh
python3.12 -IBS server/open78/test_patch.py "$XIAOZHI78"
python3.12 -IBS server/open78/test_bridge.py
python3.12 -IBS server/open78/test_pacing.py
python3.12 -IBS server/open78/test_emotion.py
python3.12 -IBS server/open78/test_chain.py "$XIAOZHI78"
```

音訊測試另需 libopus。若系統找不到函式庫，將 `OPEN78_LIBOPUS` 設為可信任的動態函式庫路徑，再執行 `python3.12 -IBS server/open78/test_tts_audio.py "$XIAOZHI78"`。模擬供應商回傳中英文範例，由 Node 替身核對 PCM 並回傳 libopus 預編碼的封包，再以 libopus 解碼。中文與英文分別為 32 和 21 個音框，尚未驗證正式 Node 原生模組或真實合成。

另可在隔離電腦以非 root 帳號測試真實 WebSocket 傳輸。將最後一個參數換成已核對的本機 websockets 15.0.1 純 Python 套件檔路徑。測試僅於 127.0.0.1 開啟臨時連線，無需安裝套件。

```sh
python3.12 -IBS server/open78/test_wire.py . /path/to/websockets-15.0.1-py3-none-any.whl
```

此測試確認未授權連線收到 401，並用五次模擬 CLI 呼叫驗證中英文追問、打斷、拒絕模型改道及恢復。其中四輪各核對表情、字幕和 Opus 靜音封包，改道的一輪只顯示錯誤提示。辨識與合成均由測試程式模擬，未連接真實模型或驗證實機播音。

如需查看實際修改結果，執行 `python3.12 -IBS server/open78/apply.py "$XIAOZHI78" ./open78-lab`。目標必須尚不存在，且位於來源樹之外。工具核對 13 個檔案的 SHA-256 後才對新副本套用 [upstream.patch](upstream.patch)。請勿把生成的環境、登入檔或金鑰提交到版本庫。

## 隔離測試的條件

只有在取得各服務權限、確認費用並核對依賴後才啟動。四個服務都限同一台隔離主機的 127.0.0.1，內部語音埠沒有獨立使用者驗證，不適合多人共用或對外公開。裝置無法直接連到 VPS 的回環位址。

| 元件 | 用途與前提 |
| --- | --- |
| 匯出副本的 asr-server/app.js | Node.js 依賴與 Opus 原生模組。8081 供辨識工作程序連入，8082 供橋接程式送音訊 |
| 匯出副本的 asr-worker/app.py | 另建 Python 環境，需 VAD、SenseVoiceSmall 與相容的 PyTorch。可用 `OPEN78_DEVICE` 選 cpu 或 cuda |
| 匯出副本的 tts-server/app.js | 8083。依照[合成設定](#灣灣小何的合成設定)選用一組憑證，僅供合成程序使用 |
| 本目錄 bridge.py | 8084 的 `/xiaozhi/v1/`。依賴 [requirements.txt](requirements.txt)，需非 root 專用帳號、無自訂 Codex 設定、`SPROUT_OPEN78_ENABLE=1` 與隨機 32 位元組的小寫十六進位 `SPROUT_OPEN78_TOKEN`。測試端使用 Bearer 驗證及 Protocol-Version 1 |

**驗收界線**　模擬前端及文字流程不能驗證實際辨識率、音色、延遲或實機。官方雲端目前的辨識模型和帳號授權未經核實。此入口沒有移植官方長期記憶、角色、聲紋、MCP 裝置控制或 OTA。請勿據此變更實機連線。
