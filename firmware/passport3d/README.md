# AI Passport 橘色小芽 · 語音互動韌體原始碼

**開發用應用程式映像（app-only），請勿刷入現機。** 本版以 FoloToy 小智 **2.5.0** 為基礎，針對 240 × 320、8 MB Flash、無 PSRAM 的 ESP32-C3。現機應用程式為 `2.1.0-xiaozhi.51`，復原程式為 `2.1.0-installer.51`。新版未經實機測試，尚未實測能否還原原版和既有設定。

## 原廠 15 分區配置

`--factory-profile` 讓建置工具依原廠 15 個分區的配置檢查映像。下表列出前一版開發映像與板型的參考值。新版應用程式大小以該次 CI 建置紀錄為準。

| 項目 | 大小 | 用途 |
| --- | ---: | --- |
| `factory` 分區 | 2,940,928 bytes（`0x2ce000`） | 從 `0x10000` 起算，限制應用程式大小 |
| 前一版 2.5.0 開發映像（60e6507） | 2,399,072 bytes（`0x249b60`） | 供兩次開發建置比較 |
| `assets` 分區 | 942,080 bytes（`0xe6000`） | 保留原有內容 |
| 上游標準素材包 | 1,324,917 bytes | 超出分區容量 382,837 bytes |

本配置採用 `FLASH_NONE_ASSETS`，不讀寫外部素材分區。橘色小芽點陣圖編入應用程式，文字採用上游內建的 `basic_20_4` 字型。繁體中文字幕的缺字情況與伺服器字形推送仍待實機驗證。

本配置保留原 OTA 網址，停用自動升級，並阻止初始化失敗時自動清除非揮發性儲存區（NVS）。執行時，裝置識別與網路設定仍可能寫入 NVS。即使映像完全落在 `factory` 分區內，也不能保證原設定不變或能完整還原。

## 內容與來源

- [上游版本](https://github.com/FoloToy/folo-ai-passport-xiaozhi/tree/e9e6d5bfc2b7312144dd8b302e2e93e014837ebf) 的六份板級檔案原樣保留在 [board](board/)，連同 [MIT 授權](LICENSE)。顯示器、ES8311 收播音、電量計、實體按鍵和連線設定沿用該版本。完整語音核心和 ESP-IDF 依賴須在建置時另外備妥。
- [prepare.py](prepare.py) 從本機 Git 的固定提交建立新目錄，核對板級來源與授權後加入顯示器、繪圖及原始點陣三份標頭，將 LCD 類別換成 [SproutDisplay](sprout_display.h)。板型適配只套用在新建置目錄，保留上游工作樹和原始板級檔案。
- 橘色小芽取自本專案的 [sprites.h](../../device/Sprout/sprites.h)。準備程式先核對 SHA-256，再將原檔複製到建置目錄。保留既有檔名 [sprout3d.h](sprout3d.h)，內容改為逐點繪製原畫，每個 32 × 32 點陣像素擴為 3 × 3，輸出 96 × 96 RGB565。橘色為 `0xfd05`，背景為 `0x0841`。23 組原始點陣資料共 47,104 bytes，顯示時只使用其中四組。
- LVGL 每 125 毫秒要求一幀，每組 16 幀循環，實際更新速度待量測。在一般活動狀態首次配置 18,432 bytes 畫面緩衝區。若當時可用內部記憶體不足以留出 48 KiB 或配置失敗，本次開機沿用原表情。餘量是防護設定，尚未量到實機的記憶體峰值。

## 語音互動

沿用公開版 OK 鍵切換對話，上下鍵調音量。待機使用原圖第 0 組，收音時切到聆聽（21），收到辨識文字後在等待回覆期間顯示思考（11）。播音使用說話動畫（22），未做音素同步或音訊分析。若伺服器沒有先傳辨識文字，畫面可直接從聆聽進入說話。字幕維持原本顯示區，配網、啟用、預覽、警告和省電提示由上游處理。只支援原板型預設字幕樣式。

上游板型預設關閉 ESP 喚醒詞。本版沒有接入自架語音服務，未切換語音辨識、合成或模型供應商。實際語音打斷、喚醒、雲端辨識、模型、音色、綁定、舊主題及與現有服務的相容性仍須獨立驗證。

## 本機檢查與建置

在此目錄使用 Python 3.9 以上、Git 和 C++11 編譯器執行離線測試。測試用模擬顯示、計時器與暫存 Git 版本來核對狀態、記憶體不足時的行為、資源釋放和建置目錄隔離。

```sh
python3 -B tests/test_overlay.py -v
python3 -B tests/test_factory_profile.py -v
python3 -B tests/test_verify_factory.py -v
c++ -std=c++11 -O2 -Wall -Wextra -Werror tests/render_test.cpp -o /tmp/sprout-pixel-test
/tmp/sprout-pixel-test
```

繪圖測試逐像素核對四組共 64 幀，另查驗 125 毫秒切幀、循環、邊界與重複繪製。要輸出預覽，將新的輸出檔路徑傳給測試程式作為第一個參數。輸出為不含標頭的 96 × 96 RGB24，依待機、聆聽、思考、說話順序排列，每組 16 幀。

準備好已含固定提交的上游 Git 工作目錄，並依上游說明啟用 ESP-IDF 6.1。以下命令使用新的輸出目錄。上游建置工具首次執行可能需要下載依賴。最後一行在建置目錄執行，請將 `/path/to/AI_bot` 換成本專案的絕對路徑。

```sh
python3 -B prepare.py --factory-profile /path/to/folo-ai-passport-xiaozhi /tmp/passport3d-build
cd /tmp/passport3d-build
python -m unittest discover -s scripts/tests -v
python scripts/build.py folotoy/ai-passport --name ai-passport --language zh-TW
python -B /path/to/AI_bot/firmware/passport3d/verify_factory.py
```

## 如何判讀建置結果

前版 CI 的基準為 8 項板級測試和 47 項伺服器測試。本版請在[目標提交的 CI 紀錄](https://github.com/virus11456/AI_bot/actions/workflows/passport3d.yml)查看新增測試、上游測試前後差異、15 個分區的比對結果，以及應用程式的晶片型號、大小、分區範圍與 SHA-256。開發產物只收錄應用程式映像、校驗和、量測與警告。開機程式、分區表、外部素材和合併映像 `merged-binary.bin` 均不交付。

實機測試前需先核對備份可回復性、開機方式與更新策略，並取得同意。裝置備份、識別資料、私人設定、憑證與主機資訊不得提交到 Git。冷啟動綁定提示、按鍵、Wi-Fi、字幕遮擋、聆聽及打斷、音量、功耗、剩餘記憶體與畫面更新對音訊的影響均待實測。
