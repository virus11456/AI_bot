# FoloToy 語音服務｜隔離候選版

配合 ESP32-C3 AI Passport 的 `--factory-profile --wake-word --vps-wss` 韌體。對話由裝置透過 WSS v1 送至 VPS，使用 SenseVoiceSmall、Codex App Server 的 gpt-6.1-terra、PrimeTTS 欣然女聲。此入口獨立運作，無須啟動舊版 bridge、PCM 試講頁、BytePlus 或火山引擎服務。只使用現有已授權的 ChatGPT 工作階段，未開放 API 金鑰模式。若服務出錯僅送出錯誤字幕，不切回小智回答。

## 先做離線測試

Linux x86-64 CPU、Python 3.12、WebSockets 15.0.1、系統 libopus。找不到 libopus 時可將 OPEN78_LIBOPUS 設為可信任的動態函式庫絕對路徑。Python 3.13 已移除本版利用的 audioop 和 aifc，請固定版本。從專案根目錄執行下列測試，末尾給本地 wheel 路徑。

```sh
python3.12 -IBS server/open78/test_passport_prime.py /path/to/websockets-15.0.1-py3-none-any.whl -v
```

測試在隨機本機埠以假模型、實際 Opus 與資料夾內的中英文錄音驗證傳輸。另可在已有[辨識與合成試講環境](../../README.md)的低權限專用帳號執行下列預檢。請先進入原有 0700 私有試講資料目錄，其中須有 model/ 和[欣然模型與符號表](PRIME.md)，並啟用相同的 Python 虛擬環境。程式路徑請改成實際位置。

```sh
python -IB /path/to/AI_bot/server/open78/passport_prime.py preflight
```

預檢在本機模擬手動錄音，使用隨機裝置憑證和臨時埠。實際辨識兩題、合成固定答案並解碼，應印出 tw、en 的 decoded_samples 和 DONE preflight。預檢沒有 GPT、名額登記或硬體相依。

## 試講前置條件

1. 僅在重新確認試講名額、專用帳號和 VPS 對外入口授權後啟用。需事先安排具有效 TLS 憑證的獨立小寫 DNS 網域。反向代理須只在 443 的 `/xiaozhi/v1/` 接受 WSS，保留路徑、Upgrade、Authorization 和 Protocol-Version 標頭並以 WebSocket 轉送到 `127.0.0.1:18088`。禁用含憑證或音訊的記錄，限制連線速率，避免自動重送。不要對外開放 18088。
2. 在私密設定管道將裝置限定的 URL、token 分別提供給韌體 NVS `sprout_vps/url` 與 `sprout_vps/token`。URL 格式為 `wss://voice.example.invalid/xiaozhi/v1/`，不可用 IP、顯式埠或查詢字串。token 為 32 隨機位元組轉成 64 個小寫十六進位字元。勿在聊天、Git、指令列或日誌記錄。韌體唯讀設定，未配置時不會建立語音連線。本文件未提供刷機或 NVS 寫入指令。
3. 專用服務管理器以私密管道注入相同的 SPROUT_OPEN78_TOKEN，明確設定 PASSPORT_TRIAL_ENABLE=1，工作目錄沿用原試講資料目錄。PATH 必須可存取 Node 和 Codex CLI，HOME 是專用帳號目錄。禁止帶入自訂 Codex 設定及其他帳號。經授權後才可執行 `python -IB /path/to/AI_bot/server/open78/passport_prime.py serve`。伺服器僅綁定回環位址，限制一個連線，試講時長約 20 分鐘。通過驗證的連線會預先準備一個空白 GPT 對話。沿用 .prime-usage/ 的四個人工名額，與電腦試講共用。不得清空或更換目錄重置名額。已受理的回答失敗或打斷仍可能扣次。

## 協定與限制

- 單聲道 Opus、60 ms 音框，裝置上行 16 kHz。聆聽手動 stop 或自動偵測語音後 600 ms 靜音，最長 12 秒音訊。能量門檻以 16 位元 PCM 的 RMS 160 設定，尚需現場量測調校。未啟用聲紋或將喚醒文字當成提問。
- 回傳 stt、tts/start、llm 表情、tts/sentence_start 字幕。欣然 16 kHz PCM 轉為 24 kHz，以 60 ms 節奏發送 Opus 和結尾 tts/stop。接受 abort 訊息，無設備端免按鍵插話保證。只在同一個連線保留四組完成的問答，閒置 180 秒後下一題清空。MCP 未轉送。
- 此服務沒有 OTA、DNS、憑證申請、設定寫入或自動部署功能。必須另驗證實機 TLS、播放音量、長句、按鍵中斷、喚醒、字幕與動畫。不要直接把未配對的候選映像刷入裝置。
