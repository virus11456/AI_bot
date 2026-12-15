# 小智社群版的 Codex 模型設定

適用於 [SproutGPT](../server/sprout_gpt/backend.py) 和 [文字檢查工具](../server/check_gpt.py)。只更動社群版文字請求使用的模型。小智官方控制台、裝置韌體、語音供應商與 Sprout Direct 均維持原設定。

## 選擇模型

在已獲准使用的獨立測試環境中，先核對執行服務的低權限帳號可用哪些模型及額度。啟動社群版服務前可在同一個 shell 設定下列變數。範例本身不會啟動服務。

```sh
export SPROUT_XIAOZHI_BACKEND=codex
export SPROUT_CODEX_MODEL=gpt-6.1-terra
```

- 每個實例初始化時讀取一次。未設定 `SPROUT_CODEX_MODEL` 時沿用 `gpt-6.2-sol`。移除變數後，下一個新實例恢復預設值。
- 模型 ID 需以 `gpt-` 和數字開頭，限小寫英數字，分段可用點、底線或連字號，總長最多 84 字元。空值或格式錯誤會中止初始化。格式正確不代表已取得模型使用權。
- 文字問答和語音回覆流程使用相同的 `codex exec --model` 參數。CLI 仍逐題啟動，推理強度為 `low`，等完整答案才交給語音合成。CLI 請求失敗時，模組不重送、不切換模型、不改用付費 API。
- 明確指定 `SPROUT_XIAOZHI_BACKEND=openai` 才會走[另行計費的 API](xiaozhi.md#選用-openai-responses-api)，由 `SPROUT_OPENAI_MODEL` 獨立設定。請勿將憑證放到裝置或版本庫。

## 離線驗證

在專案根目錄執行下列測試。測試攔截 CLI 程序並檢查實際傳入參數，無需登入、模型額度或網路。

```sh
python3.12 -S server/test_codex_model.py -v
```

要驗證實際速度，仍須取得額度使用同意後，以相同中英文問題和追問比較各模型。分別記錄說完到第一聲、播完時間、回答正確性及中途打斷結果。模擬測試只確認模型選擇和錯誤處理，無法證明任何一款模型在實機上的速度。
