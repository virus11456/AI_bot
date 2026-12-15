# 離線驗證 Terra 與小智語音流程

[驗證工具](../tools/verify-xiaozhi.py)用模擬的 Codex CLI 核對文字模組實際傳給子程序的模型參數。原本測試會清空外部環境，直接在命令前設定 `SPROUT_CODEX_MODEL` 仍會測到預設的 Sol。現在用 `--codex-model gpt-6.1-terra` 明確指定測試模型。省略選項時，測試保留空白的模型設定，逐次核對預設值 `gpt-6.2-sol`。

## 重跑

使用 Python 3.12 和 POSIX shell。先在本機準備好 [xiaozhi-esp32-server 的固定版本](https://github.com/xinnan-tech/xiaozhi-esp32-server/tree/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server)。在 AI_bot 根目錄執行下列指令，第一行請換成該版本的實際目錄。

```sh
XIAOZHI_SOURCE=/path/to/xiaozhi-esp32-server/main/xiaozhi-server
python3.12 -IBS tools/verify-xiaozhi.py --speech --codex-model gpt-6.1-terra "$XIAOZHI_SOURCE"
python3.12 -IBS tools/verify-xiaozhi.py --speech "$XIAOZHI_SOURCE"
```

這兩條指令會核對 18 份上游程式的 SHA-256，只在臨時目錄套用整合程式碼。它們使用獨立的 HOME、PATH 和模擬憑證，不使用真實登入、不開啟服務埠、不呼叫付費 API。測試用本機 socket pair 喚醒事件迴圈，不需外部網路。若只要核對文字介面，可省略 `--speech`，此時驗證三份上游程式與六次模擬 CLI 呼叫。

## 如何判讀結果

每次語音測試應在結尾印出 `PASS 9 simulated CLI calls with --model` 和對應的模型 ID。測試會核對每次呼叫都只有一個 `--model`，包括故障與中途打斷的兩題。

| 情境 | 確認的行為 |
| --- | --- |
| 前七題 | 中英文問答和追問、中英混合分句、故障提示及下一輪復原。核對字幕、合成請求裡的灣灣小何音色代碼、模擬音訊和短期記憶。結束口令不增加 CLI 呼叫。 |
| 第八題 | 等待模擬 CLI 讀完問題並進入延遲狀態後，送入小智的打斷事件。檢查子工作結束、舊佇列清空、送出停止訊號，未合成舊答或寫入記憶。 |
| 第九題 | 沿用同一條模擬連線，只帶入之前成功的問答。驗證新回答的字幕、音訊封包、停止訊號與記憶。 |
| 另行模擬的 Responses API | 獨立使用假 HTTP 回覆和 `gpt-test`，核對串流、取消及舊輪字幕和音訊被攔截的行為。這部分不計入九次 CLI 呼叫。 |

以上從合成的辨識結果文字開始。CLI 仍須等待完整回答才交給語音合成。是否能使用真實 Terra、首句延遲、收音辨識、原音色服務授權、實機播音與按鍵打斷，均須另外驗證。這些指令不會替換控制台模型、變更裝置或部署服務。實際主機的模型設定見[模型設定說明](codex-model.md)。
