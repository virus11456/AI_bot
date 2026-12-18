# 小芽的私人網路 WSS 入口

`private_wss.py` 是可選的私人網路入口。它直接呼叫既有的 `passport_prime.Gateway` 和 `bridge.authorized`，沿用裝置協定、模型與試講計數。原本的回環服務及預檢指令均不變。請勿同時啟動兩個真人試講服務。

## 只在 Mac 做離線驗證

將三個檔案放在相同版本的 `server/open78/`，保留 `firmware/passport3d/pair_usb.py`、`tests/tw.aiff`、`tests/en.aiff` 和既有服務模組。使用 Python 3.12、OpenSSL 或 LibreSSL、WebSockets 15.0.1 與 libopus。若系統無法找到 libopus，可將 `OPEN78_LIBOPUS` 設為已核對的動態函式庫絕對路徑。

```sh
python3.12 -IBS server/open78/test_private_wss.py /path/to/websockets-15.0.1-py3-none-any.whl -v
```

不需網域、DNS、實體裝置或正式憑證。測試以一次性私鑰與測試憑證驗證 TLS，透過 Unix socket pair 跑 HTTP 101、WebSocket v1、裝置問候、語音、字幕及表情。它以模擬來源 IP 替代真實 TCP，禁止綁埠、連網、查 DNS、呼叫模型與登記名額。測試中的辨識與語音合成使用固定答案及原有錄音，沒有評估模型品質。臨時憑證只在本次測試客戶端受信任，未更改系統信任庫。

## 實機前置條件

本次不啟用此入口。日後取得授權後，先讓裝置與主機位於同一受控私網或經受控閘道互通。裝置所在網路必須能用內部 DNS 把自有網域解析成指定私有 IPv4。手機熱點本身不保證提供此路由。禁用公網轉發、公開反向代理及隧道，主機防火牆只允許指定私網介面及裝置來源到 TCP 443。若多台裝置共用同一來源 NAT，無法單靠 IP 區分，請勿啟用。

使用實機 TLS 信任庫及伺服器系統信任庫都接受的完整憑證鏈。可用 DNS 驗證取得憑證，無須開放入站驗證埠。憑證 SAN 必須涵蓋配對網域。主機會先以系統信任庫在記憶體完成握手，無法確認裝置本身的時間和信任庫。正式驗收須另查裝置端是否拒絕不可信憑證及錯誤主機名。

入口只允許 TLS 1.2 以上，核對 SNI、Host、指定單一裝置來源、精確路徑 `/xiaozhi/v1/`、唯一 Bearer 及 `Protocol-Version: 1`。僅接受必要握手標頭與 User-Agent。額外 Origin、Cookie、Device-Id、轉發標頭或重複標頭均拒絕。若實機握手帶有額外標頭，需先核對韌體，勿關閉授權或憑證檢查。

## 供日後人工核准的服務設定

沿用 PASSPORT_PRIME.md 內受限試講環境、模型、既有 0700 私有工作目錄與計數檔。以下是主機端設定名稱，沒有預設值。透過既有私密管道提供裝置密鑰，不可放進終端指令、版本庫或日誌。

| 變數 | 要求 |
| --- | --- |
| SPROUT_WSS_HOST | 與 Mac 配對時相同的小寫 DNS 網域，不加協定或路徑 |
| SPROUT_WSS_BIND | 此主機在指定私網介面上的單一 RFC1918 IPv4 |
| SPROUT_WSS_PEER | 裝置的固定 RFC1918 IPv4，須不同於主機 |
| SPROUT_WSS_CHAIN | 主機憑證和中繼鏈 PEM 路徑 |
| SPROUT_WSS_KEY | 專用帳號擁有的普通 PEM 私鑰檔，權限 0400 或 0600，禁止符號連結 |
| SPROUT_OPEN78_TOKEN | 與配對相同的裝置專用隨機密鑰 |
| PASSPORT_TRIAL_ENABLE | 明確設為 1 才能啟動 |

若 Linux 將 443 列為特權埠，可由管理者核准以下獨立 systemd 單元片段。路徑與帳號均為佔位示例，需按已驗證的環境替換。僅該服務取得綁定低埠權限，禁止以 root 執行或對共用 Python 設定檔案能力。若此權限不可用，保持關閉。不要加入開機自啟或自動重試。

```ini
[Service]
Type=simple
User=sprout-trial
WorkingDirectory=/srv/sprout/private
EnvironmentFile=/run/sprout/private.env
ExecStart=/srv/sprout/venv/bin/python -IB /srv/sprout/AI_bot/server/open78/private_wss.py --serve-private
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=yes
UMask=0077
LimitCORE=0
StandardOutput=null
StandardError=null
Restart=no
```

此設定只供審閱，不會安裝或啟動。環境檔須由管理者以私密方式建立，勿留在可公開讀取的目錄。服務最長監聽 20 分鐘。驗證失敗不進入對話。開始真人提問後仍依原本的共用四次上限計算，若已登記才發生模型故障，該次可能已消耗，不會自動重送或重置額度。停止時關閉這個獨立服務，保留既有計數，不需修改原服務或重刷裝置。
