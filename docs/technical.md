# 裝置與主機說明

[回到專案首頁](../README.md)

## 按鍵與連線

目標操作是按一下 OK，等 Listening 出現再說話。可再按 OK 送出，也會嘗試偵測停頓。每次錄音最長約 19 秒。播放時 OK 停止。思考時 OK 中斷本機等待，已送出的請求可能繼續計入用量。上下鍵調音量。預設 75 秒後調低亮度，第一個按鍵喚醒。支援兩組 2.4 GHz Wi-Fi 輪流重連，每次約等 18 秒。手機熱點需開啟相容的網路並允許連線。實機麥克風音量、停頓門檻、音訊連續性、熱點重連、續航與記憶體餘量仍待驗證。

## 資料流

AI Passport → 加密語音 → 自有主機 Whisper Base 語音轉文字 → 以 ChatGPT 帳號登入的 Codex CLI 呼叫 GPT → 主機產生繁中或英文字幕與 Kokoro 語音 → 裝置播音。原本「灣灣小何」沒有移植，中文使用另一個華語音色。介面狀態字為英文。非 ChatGPT App 的即時語音，不同步 App 聊天記錄。此程式不走小智 Lite，GPT 失敗時停止，沒有其他模型備援。模型可用性及用量取決於登入帳號。

主機接收原始語音。程式將轉錄文字及最近兩輪傳給 GPT，約 180 秒無對話就清除記憶體內的歷史。服務本身不建立錄音檔，測試程式會儲存試聽 WAV 與字幕。CLI 暫存及服務商的資料處理另計。配對後裝置會把網路和裝置密鑰存入 NVS，未另加密。遺失裝置應撤銷裝置密鑰及更新熱點密碼。請勿把配對資料放進分享檔。

## 測試與重建

在獨立 Python 3.12 虛擬環境安裝 server/requirements.txt，使用 server/models.py NEW_MODEL_DIR 下載兩個模型。下載工具依測試檔的 SHA-256 驗證。設定 MODEL_DIR、FONT_PATH 及 FONT_INDEX（Linux 可使用 NotoSansCJK-Regular.ttc 的繁中索引 3）。在此目錄執行

    python server/test_voice.py tests/tw.aiff tests/en.aiff

預設只在本機隨機埠建立短暫 TLS 連線，使用兩句實測回答重播。加入 --live 會向 GPT 送出兩個新請求，需要已登入且相容的 Codex CLI。測試通過項目包括模擬 USB 配對、無效網路欄位、錯誤密鑰、忙線、靜音、過大封包、GPT 故障不轉送、兩種語言、字幕與每分鐘限制。測試使用合成提問。

裝置端使用 Arduino CLI 1.6、Arduino ESP32 3.3.12、FoloToyAIPassport 0.1.0、Adafruit ST7735 and ST7789 1.12.0、GFX 2.0.1 與 BusIO 1.17.4。sprites.h 已內含橘色小芽的 23 組動畫。僅編譯的命令如下，先安裝對應函式庫。

    arduino-cli compile --fqbn esp32:esp32:esp32c3:CDCOnBoot=cdc,FlashSize=8M,CPUFreq=160 --build-property upload.maximum_size=2940928 device/Sprout

本機參考建置產生的應用程式檔為 1,228,240 bytes，factory 分區大小 2,940,928 bytes。靜態 RAM 62,736 bytes。esptool image-info 校驗碼及映像雜湊有效。編譯器警告 recovery 的名稱與標準 subtype 不同，保留原廠 0x20。編譯產生的 3,072 bytes 分區表與本機原廠韌體逐位元組相同。實機測試前仍需重新備份包含最新小芽和配網狀態的整機、核對開機設定及可回復性。沒有附自動刷機腳本。

## 主機端與配對工具

server/sprout-direct.service.example 只供審閱，預設僅監聽 127.0.0.1，不可直接從手機熱點連入。尚未安裝。實際上線前需要核對隔離帳號和 CLI 路徑、VPS 負載、DNS、網路入口與防火牆。不得直接公開 Codex CLI 或把 ChatGPT 登入憑證放在裝置上。程式限定一次一個請求、四個連線、每分鐘六次語音請求，使用 TLS 和每次隨機挑戰的 HMAC-SHA256。語音通道使用自訂二進位協定。

server/setup_keys.py NEW_PRIVATE_FOLDER DNS_HOSTNAME 只在新資料夾建立專用根憑證、伺服器憑證與私鑰、裝置密鑰。私有 CA 簽發後不保留根私鑰，伺服器憑證有效 1095 天，過期前需輪替和重新配對。伺服器用 systemd LoadCredential 或 SPROUT_CONFIG 提供 server.pem、server.key、device.hex。裝置配對工具只需要 host、ca.pem、device.hex，請由可信管道傳遞。勿傳送 server.key。

只有裝置已運行 Sprout 且出現 USB pairing 時，才可在可信賴電腦上使用 server/pair.py PRIVATE_FOLDER USB_SERIAL_PATH。啟動按住上鍵可重新配對。工具需要 pyserial，互動輸入 Wi-Fi 密碼及確認。請勿對現用小智執行。程式不附任何使用者密碼或登入資料。

## 專案來源

- [FoloToy 裝置函式庫](https://github.com/FoloToy/ai-passport-arduino)
- [Arduino ESP32](https://github.com/espressif/arduino-esp32/tree/3.3.12)
- [Whisper 模型](https://k2-fsa.github.io/sherpa/onnx/pretrained_models/whisper/index.html)
- [Kokoro 中英文合成語音](https://k2-fsa.github.io/sherpa/onnx/tts/all/Chinese-English/kokoro-multi-lang-v1_1.html)
