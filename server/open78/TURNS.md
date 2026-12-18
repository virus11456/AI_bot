# 同一條連線的語音問答回歸

基準為 AI_bot 的 dcc0f529a90ee9ed839ff140f4beb18c109b936c。修正範圍只在 server/open78/passport_prime.py 的 Gateway.conversation。手動模式若常駐服務在第一輪準備時失敗，先前每次提問都會等待同一個已失敗的工作，造成連續失敗。修正後當輪仍回報錯誤並依原規則計數。在使用者下一次提問時，既有 Resident 會重新建立程序，不會重送失敗的問題。仍在進行的準備工作不因打斷而清除。

## 重跑方法

在乾淨的基準版本將 test_turns.py 放進 server/open78，使用 Python 3.12 與本機 libopus。系統找不到函式庫時，將 OPEN78_LIBOPUS 指向已驗證的絕對路徑。保留原始 tests/tw.aiff 和 tests/en.aiff。從專案根目錄執行下列指令，套用補丁前後各跑一次。

```sh
python3.12 -IBS server/open78/test_turns.py -v
git apply --check warmup.patch
git apply warmup.patch
python3.12 -IBS server/open78/test_turns.py -v
```

如已使用修正版，只需執行測試。基準 3 項通過，test_prepare_error_recovery 失敗，修正後 4 項通過。測試涵蓋中文、英文、追問的歷史傳遞，斷線後清空，四次上限及第五次拒絕，打斷和模型失敗不得加入歷史，手動暖機失敗後恢復，自動斷句及靜音關閉。

使用記憶體傳輸、暫存計數資料夾和真 Opus。常駐服務沿用 Resident 的 JSON RPC 邏輯，替身處理子程序、語音辨識、模型和語音合成。追問用測試文字驗證上下文。未驗證真實供應商、問題理解、實體裝置、網路、TLS 或聲音品質。

## 先前雙語自測中止

先前自測工具用獨立對話，沒有常駐暖機。另以假模型重現兩種可能情境，英文第二次辨識為空白，或只少了一個問號。兩者都會在預留英文前停止，只留下中文標記。現有紀錄無法分辨實際原因。此補丁沒有變更文字核對、真人額度或測試計數方式。
