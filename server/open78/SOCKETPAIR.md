# 不開埠執行 Passport 原有 13 項測試

把 check_passport_socketpair.py 與原 test_passport_prime.py 放在同一個 server/open78/ 目錄，保留專案內的 tests/tw.aiff、tests/en.aiff。使用支援 Unix socketpair 的 Mac 或 Linux、Python 3.12、WebSockets 15.0.1 與本機 libopus。找不到 libopus 時，設定 OPEN78_LIBOPUS 為已核對的動態函式庫絕對路徑。

在專案根目錄使用已備妥的純 Python 套件檔執行。

```sh
python3.12 -IBS server/open78/check_passport_socketpair.py /path/to/websockets-15.0.1-py3-none-any.whl -v
```

轉接器只在測試程序中替換 asyncio 的 TCP 監聽與連線建立。每個連線用一組匿名 Unix socketpair 串接原版 WebSocket 伺服器、客戶端和裝置協定，網址中的 49152 只用於握手標頭。測試程序拒絕建立網路 socket、DNS 查詢、綁定位址、發起外部連線或啟動外部程序。

原有測試與斷言未改。覆蓋 HTTP Upgrade、權杖及協定版本驗證、訊息框、Opus、手動與自動錄音、打斷、歷史、錯誤與額度處理。使用假辨識、假模型及假合成與暫存計數目錄。沒有驗證 TCP、TLS、網路延遲、VPS、真實模型或實機。
