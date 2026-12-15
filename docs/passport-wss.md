# 小芽 WSS 語音協定迴路測試

這是兩個模擬端之間的協定測試。實際執行 TLS、HTTP Upgrade、WebSocket 幀傳輸及社群版打斷處理函式。其餘行為由測試模擬。沒有連線到實機、VPS、小智官方、Codex 或其他語音服務。

## 執行

準備 Python 3.12、openssl 命令及已釘選的 [社群版來源 90242ce](https://github.com/xinnan-tech/xiaozhi-esp32-server/tree/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server)。在 AI_bot 根目錄執行，將最後的來源路徑指向該版本的 main/xiaozhi-server。

```sh
python3.12 -IBS tools/verify-passport-wss.py xz/main/xiaozhi-server
```

預設只使用 127.0.0.1 隨機 TCP 埠。若環境禁止監聽，可額外指定 `--socketpair` 以本機通訊對測試 TLS 以上各層。此模式沒有驗證 TCP。兩種模式皆不開放對外服務。憑證與金鑰在私有暫存目錄產生，用戶端只信任本次憑證並核對 IP。測試權杖為一次性亂數，請勿填入正式設定或裝置資料。

## 驗證範圍

- 依 [FoloToy e9e6d5b 的 WebSocket 協定](https://github.com/FoloToy/folo-ai-passport-xiaozhi/blob/e9e6d5bfc2b7312144dd8b302e2e93e014837ebf/main/protocols/websocket_protocol.cc#L79-L247) 模擬授權、裝置及版本標頭，接著交換 WebSocket v1 hello。無效權杖在測試端以 HTTP 401 拒絕，這是測試設計，未驗證實際後端的驗證流程或狀態碼。
- 依 [裝置收音指令](https://github.com/FoloToy/folo-ai-passport-xiaozhi/blob/e9e6d5bfc2b7312144dd8b302e2e93e014837ebf/main/protocols/protocol.cc#L66-L99) 及 [社群版播音流程](https://github.com/xinnan-tech/xiaozhi-esp32-server/blob/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server/core/handle/sendAudioHandle.py#L282-L345) 檢查手動收音開始與結束、固定辨識文字、播音開始、字幕、音訊及停止。上行協商 16 kHz、下行 24 kHz，單聲道。兩向使用相同的 60 ms Opus 靜音封包，僅驗證資料與順序，未執行編解碼。
- 僅載入 SHA-256 符合的 [abortHandle.py](https://github.com/xinnan-tech/xiaozhi-esp32-server/blob/90242ce4876eb2eceecff0345defd0060ca5a1f9/main/xiaozhi-server/core/handle/abortHandle.py)。首輪打斷，檢查取消旗標、停止訊息與模擬佇列清除。第二輪重用同一連線，檢查完整回覆。另一次故意在第二輪字幕前插入舊音訊，測試必須在指定位置攔下才通過。

模擬端沒有執行完整韌體、MQTT 或社群版服務。沒有驗證正式裝置認證、真實 ASR、GPT、TTS、音色、動畫、按鍵、硬體播放緩衝或延遲。不能據此推論實機通過或變更 OTA。
