# AI Passport 語音小芽 · 3D 韌體原始碼

這是 FoloToy 小智 **2.5.0 開發版**的顯示擴充，針對 240 × 320、8 MB Flash、無 PSRAM 的 ESP32-C3。現有 2.1.0.51 裝置不必變更。這裡沒有可直接安裝的二進位檔，也沒有連上私人 VPS。

## 內容與來源

- [上游版本](https://github.com/FoloToy/folo-ai-passport-xiaozhi/tree/e9e6d5bfc2b7312144dd8b302e2e93e014837ebf) 的六份板級檔案原樣保留在 [board](board/)，連同 [MIT 授權](LICENSE)。顯示器、ES8311 收播音、電量計、實體按鍵和連線設定沿用該版本。完整語音核心和 ESP-IDF 依賴須在建置時另外備妥。
- [prepare.py](prepare.py) 只從本機 Git 的固定提交建立新目錄，核對板級來源與授權後加上兩份標頭，將 LCD 類別換成 [SproutDisplay](sprout_display.h)。不改原始工作樹、通訊協議、分區、OTA 或帳號。上游的更新機制仍然保留。
- [sprout3d.h](sprout3d.h) 生成 96 × 96 RGB565 角色。LVGL 每 125 毫秒要求一幀，實際更新速度待量測。在一般活動狀態首次配置 18,432 bytes 畫面緩衝區。若當時可用內部記憶體不足以留出 48 KiB 或配置失敗，本次開機沿用原表情。餘量是防護設定，尚未量到實機的記憶體峰值。

## 語音互動

沿用公開版 OK 鍵切換對話，上下鍵調音量。待機時顯示小芽，進入收音時切到聆聽，收到辨識文字後在等待回覆期間顯示思考。播音狀態依節奏開合嘴巴，無音素同步或音訊分析。若伺服器沒有先傳辨識文字，畫面可直接從聆聽進入說話。字幕維持原本顯示區，配網、啟用、預覽、警告和省電提示由上游處理。只支援原板型預設字幕樣式。

上游板型預設關閉 ESP 喚醒詞。實際語音打斷、喚醒、雲端辨識、模型、音色、綁定、舊主題及與現有服務的相容性仍須獨立驗證。此顯示擴充沒有指定語音供應商，沒有替換 ASR、TTS 或在裝置儲存模型金鑰。

## 本機檢查與建置

在此目錄使用 Python 3.9 以上、Git 和 C++11 編譯器執行離線測試。測試用模擬顯示、計時器與暫存 Git 版本來核對狀態、記憶體不足時的行為、資源釋放和建置目錄隔離。

```sh
python3 -B tests/test_overlay.py -v
```

準備好已含固定提交的上游 Git 工作目錄，並依上游說明啟用 ESP-IDF 6.1。以下命令使用新的輸出目錄。上游建置工具首次執行可能需要下載依賴。

```sh
python3 -B prepare.py /path/to/folo-ai-passport-xiaozhi /tmp/passport3d-build
cd /tmp/passport3d-build
python -m unittest discover -s scripts/tests -v
python scripts/build.py folotoy/ai-passport --name ai-passport
```

本輪僅做主機端驗證，未編譯 ESP-IDF 映像。建置產生的 `build/merged-binary.bin` 是合併映像，請勿直接寫入現機。裝置測試須先取得同意並核對可回復備份、分區、開機方式及更新策略。須另驗證冷啟動綁定提示、按鍵、Wi-Fi、字幕遮擋、聆聽及打斷、音量、功耗、剩餘記憶體與畫面更新對音訊造成的影響。
