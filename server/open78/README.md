# 用小智原作者的語音程式接 VPS

這個實驗直接修改 [78/xiaozhi](https://github.com/78/xiaozhi/tree/8b965a8d3ee81131bcbd8586b85582b485ab2fb4) 的語音程式，和原有的 [社群版補丁](../../docs/xiaozhi.md) 分開使用。上游已停止維護，保留其 [MIT 授權](LICENSE.upstream)。模型權重、服務及依賴另有使用條件。

## 每輪對話

1. 實驗入口只接受同機 WebSocket v1，將 16 kHz 單聲道 Opus 傳給原專案的辨識前端。前端解碼為 PCM，交由原專案的 [SenseVoiceSmall](https://github.com/78/xiaozhi/blob/8b965a8d3ee81131bcbd8586b85582b485ab2fb4/asr-worker/app.py#L52-L57) 辨識。補丁從固定中文改為自動判斷語言，預設 CPU，保留 CUDA 選項，移除儲存錄音、產生聲紋與回傳錄音網址的流程。
2. [bridge.py](bridge.py) 取得辨識文字，加入同一連線最多四組完成的問答，交給同機 [Codex App Server](../sprout_gpt/app_server.py)。使用既有 ChatGPT 登入及指定的 `gpt-6.1-terra`，每輪建立臨時對話。閒置 180 秒後再問會清空短期記憶。回答失敗不轉給其他模型。
3. 文字分句後交給原專案的合成前端，指定[灣灣小何](https://github.com/78/xiaozhi/blob/8b965a8d3ee81131bcbd8586b85582b485ab2fb4/tts-server/tts-list.js#L79-L83)。前端向火山引擎請求合成，送回字幕與 24 kHz Opus。合成失敗不自動重送。已送出的文字仍可能計費。

## VPS 隔離實測（2026-12-16）

`b1a34f4` 的橋接程式以兩輪合成測試文字呼叫真實 GPT，兩輪字幕答案與模擬音框順序均符合預期，沒有重試。英文追問正確使用了上一輪的資訊。

| 情境 | 首個模擬音框（毫秒） | 模擬播音結束事件（毫秒） |
| --- | ---: | ---: |
| 中文提問 | 7273 | 7277 |
| 英文追問 | 2810 | 2829 |

兩欄都從提交該輪測試輸入起算，包含每輪獨立啟動 CLI 和模擬語音程序的時間。[先前四輪測試](../../docs/xiaozhi.md#codex-app-server-文字串流)共用一個臨時對話，量測首段文字及該輪結束時間，兩組數字不可直接比較。這次未使用真實辨識、合成或裝置，無法推算實機延遲或判定兩輪時間差的原因。

## 離線重現

在本專案根目錄執行，使用 Python 3.12、Git 及 Node.js 24。先準備上方指定提交的乾淨原始碼，將 `XIAOZHI78` 設為該目錄的絕對路徑。測試使用合成資料，不需下載模型、登入或啟用付費服務。

```sh
python3.12 -IBS server/open78/test_patch.py "$XIAOZHI78"
python3.12 -IBS server/open78/test_bridge.py
python3.12 -IBS server/open78/test_chain.py "$XIAOZHI78"
```

如需查看實際修改結果，執行 `python3.12 -IBS server/open78/apply.py "$XIAOZHI78" ./open78-lab`。目標必須尚不存在，且位於來源樹之外。工具核對 13 個檔案的 SHA-256 後才對新副本套用 [upstream.patch](upstream.patch)。請勿把生成的環境、登入檔或金鑰提交到版本庫。

## 隔離測試的條件

只有在取得各服務權限、確認費用並核對依賴後才啟動。四個服務都限同一台隔離主機的 127.0.0.1，內部語音埠沒有獨立使用者驗證，不適合多人共用或對外公開。裝置無法直接連到 VPS 的回環位址。

| 元件 | 用途與前提 |
| --- | --- |
| 匯出副本的 asr-server/app.js | Node.js 依賴與 Opus 原生模組。8081 供辨識工作程序連入，8082 供橋接程式送音訊 |
| 匯出副本的 asr-worker/app.py | 另建 Python 環境，需 VAD、SenseVoiceSmall 與相容的 PyTorch。可用 `OPEN78_DEVICE` 選 cpu 或 cuda |
| 匯出副本的 tts-server/app.js | 8083。需供應商授權、`BYTEDANCE_TTS_APP_ID`、`BYTEDANCE_TTS_APP_KEY` 及明確設定 `OPEN78_ENABLE_TTS=1`。只讓合成程序取得所需憑證 |
| 本目錄 bridge.py | 8084 的 `/xiaozhi/v1/`。依賴 [requirements.txt](requirements.txt)，需非 root 專用帳號、無自訂 Codex 設定、`SPROUT_OPEN78_ENABLE=1` 與隨機 32 位元組的小寫十六進位 `SPROUT_OPEN78_TOKEN`。測試端使用 Bearer 驗證及 Protocol-Version 1 |

**驗收界線**　模擬前端及文字流程不能驗證實際辨識率、音色、延遲或實機。官方雲端目前的辨識模型和帳號授權未經核實。此入口沒有移植官方長期記憶、角色、聲紋、MCP 裝置控制或 OTA。請勿據此變更實機連線。
