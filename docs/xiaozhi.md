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

**音色線索。** 該版本的 [DoubaoTTS 和 HuoshanDoubleStreamTTS 範例](https://github.com/xinnan-tech/xiaozhi-esp32-server/blob/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server/config.yaml#L793-L824)列出「灣灣小何」代碼 `zh_female_wanwanxiaohe_moon_bigtts`。需向服務商確認目前可開通的版本、權限、價格及中英文表現。沒有驗證此聲音和原機聽感相同，也沒有移轉官方帳號的權益。

**韌體條件。** 原機能否在不重刷的情況下指定另一台伺服器仍待確認。先核對實際韌體版本與[連線配置來源](https://docs.xiaozhi.me/zh/reference/ota.html)。只有確認相容、完成備份且獲准後才做裝置連線測試。

### 可重跑的離線驗證

在專案根目錄執行。第一項只需 Python 3.12 及本機 shell。第二項另需社群版原始碼，將 `XIAOZHI_SOURCE` 設為該儲存庫中 `main/xiaozhi-server` 目錄的路徑。

```sh
python3.12 -S server/test_xiaozhi.py -v
python3.12 -I -S tools/verify-xiaozhi.py "$XIAOZHI_SOURCE"
```

第二項使用 [90242ce](https://github.com/xinnan-tech/xiaozhi-esp32-server/tree/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server) 的載入程式、對話類別與模型基底類別。只複製這三個檔案至臨時目錄並核對 SHA-256，模擬日誌、聲紋常數和 Codex CLI。測試不讀取現用主機的配置，不啟動社群版服務，也不發出 GPT 請求。

2026-12-15 本機實測通過六項單元測試和上述載入驗證。中文兩輪、英文兩輪、一次故障與另開新對話共呼叫模擬 CLI 六次。已確認上下文截取、故障不切換其他模型、新對話隔離及輸出不含表情標籤。尚未接入實際辨識、語音合成、真實 GPT 或實機。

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
```

- 這份範例停用工具意圖與持久記憶，僅測一般問答。需要裝置操作、MCP 或自訂角色時，需另外評估。語音後端提供的系統提示和長期記憶不會自動移植。
- 每次取當前提問及最多兩組相鄰的完整問答，略過系統訊息、工具結果與可辨識的說話人欄位，使用 [brain.py](../server/sprout_gpt/brain.py) 的小芽提示詞。對話保存與清除由呼叫端管理，模組本身不跨請求儲存文字。第三方後端的日誌和存取權限仍須另查。
- 使用同主機已登入且相容的 Codex CLI，部署前以專用低權限帳號確認模型可用性及用量。模組一次處理一題，收到完整答覆後才回傳純文字。遇到忙線或 GPT 故障交由後端處理，沒有改用其他模型的邏輯。不要將 CLI 對外公開。
