# 小芽 Sprout Direct

讓 FoloToy AI Passport 用繁體中文和英文回答問題。按 OK 說話，橘色的像素小芽會跟著聆聽、思考和播音切換表情。

**0.1 測試版**　ESP32-C3 編譯及本機語音測試已通過。尚未在 AI Passport 上開機，也尚未部署到 VPS。手機熱點、按鍵、收音和揚聲器仍待實機驗證。

## 試聽

下載 [離線試聽頁](docs/preview.html) 後用瀏覽器打開，選擇中文或英文。頁面內含動畫和兩段合成語音，不需要登入或開啟麥克風。示範把等待縮短到約 0.6 秒。最初兩次 Mac 測試，從送完提問到收到完整回覆約需 10 秒及 18 秒。

## 語音流程

1. AI Passport 把按鍵錄下的語音經 TLS 傳到自架主機。
2. Whisper Base 辨識語音，主機透過已登入的 Codex CLI 把文字交給 GPT。
3. 主機用 OpenCC 處理繁體字幕，Kokoro 合成中文或英文語音，連同表情代碼傳回裝置。

語音流程不經小智 Lite。GPT 無法回覆時會回報失敗。中文採用 Kokoro 音色，未移植「灣灣小何」。這套程式採按鍵分輪對話，和 ChatGPT App 的即時語音及聊天記錄分開。模型可用性和用量取決於登入帳號。

## 本機測試

使用 Python 3.12 和支援繁體中文的字型。下例在 Linux 使用 Noto Sans CJK，其他環境請調整字型路徑及索引。首次安裝套件與下載模型需要網路，下載程式會核對模型的 SHA-256。

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r server/requirements.txt
export MODEL_DIR="$PWD/models"
export FONT_PATH=/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc
export FONT_INDEX=3
python server/models.py "$MODEL_DIR"
python server/test_voice.py tests/tw.aiff tests/en.aiff
```

測試以兩段合成提問做語音辨識，在本機臨時 TLS 連線中重播先前的 GPT 回答，再合成語音與字幕。預設不呼叫 GPT。加上 `--live` 會透過已登入的 Codex CLI 發出兩個新請求並計入用量。測試會寫出 WAV 和字幕 PNG。

| 目錄 | 內容 |
| --- | --- |
| [device/Sprout](device/Sprout) | ESP32-C3 程式、分區配置和 23 組像素動畫 |
| [server](server) | 語音處理、GPT、加密傳輸及配對工具 |
| [tests](tests) | 中英文合成提問 |
| [tools](tools) | 從根目錄執行 `node tools/generate-sprites.cjs` 重建動畫。跑完預設離線測試後，可用 `node tools/preview.cjs` 重建試聽頁，需安裝 FFmpeg 與 ffprobe |
| [docs](docs/technical.md) | 編譯方式、測試範圍、資料處理及配對注意事項 |
| [licenses](licenses) | 第三方裝置函式庫的授權與聲明 |

## 實機測試前

儲存庫只提供原始碼和測試素材。請先閱讀[裝置與主機說明](docs/technical.md)，保留現有整機備份。不要直接使用 Arduino Upload 或整機刷機工具覆蓋現有韌體。主機服務範例預設只接受本機連線，請勿公開 Codex CLI、配對密鑰或裝置備份。
