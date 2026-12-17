# 欣然離線試講

[prime_voice.py](prime_voice.py) 只處理對話後端送來的一句文字。選用 PrimeTTS v2.1 的 Xinran（sid 0），在 CPU 執行，回傳 16 kHz、單聲道、16 位元小端序 PCM，沒有 WAV 檔頭。這是電腦試講格式，裝置的 24 kHz Opus 路徑仍需另行驗證。沒有自動切換音色、雲端合成、下載模型或保存語音的功能。

在隔離的 Python 3.12 環境用 `python -m pip install -r server/open78/prime_requirements.txt` 安裝語音合成所需的直接依賴。這份清單不包含辨識與對話端。另從 [Luigi/PrimeTTS](https://huggingface.co/Luigi/PrimeTTS) 取得下列檔案，兩個檔案放在同一個傳入 `Voice(model_dir)` 的本機目錄。請勿把模型目錄放入 Git。開啟時會先核對 SHA-256。

| 檔案 | SHA-256 |
|---|---|
| [primetts_v21_3voice.onnx](https://huggingface.co/Luigi/PrimeTTS/blob/main/v21_mbistft_16k/primetts_v21_3voice.onnx) | `0cf64ad010a9b92201222533900ece31562a0181e7a8e435e5de83b3d72b4bdf` |
| [symbol_table.json](https://huggingface.co/Luigi/PrimeTTS/blob/806aa6119eb127ca2f69882ff30de4130db77aac/symbol_table.json) | `af0eb8f165f8478d2d171d763dda6facb6fad29705bade75c2c91a604ca153e6` |

## 發音和限制

參照[作者的音素規格](https://huggingface.co/Luigi/PrimeTTS/blame/0c0d3c80442ab07bfefb2edf1276e17cc37ffb23/scripts/frontend_bopomofo.py)，以 pypinyin 的注音和 CMUdict 的英文重音組合輸入，在音素之間及首尾補零。程式不載入外部 Python 腳本。這個前端與作者使用的 g2pW 和 g2p_en 有差異，台灣慣用讀音、多音字、輕聲及變調仍需試聽。英文字典外的字詞會逐字母拼讀。含漢字的句子用中文讀數字，年份、前導零與五位以上的整數逐字讀，純英文句的數字逐位讀。標點和特殊符號不一定讀出，請勿依賴朗讀判斷算式或精確數值。

每句 1 至 180 個字元且最多 256 個音素。輸出限 0.1 至 20 秒。模型或符號表不符、無法轉音、非有限值、嚴重削波或有效聲音不足，會中止合成並交回對話端處理。這些檢查不能判斷發音是否正確。

執行 `python -IB server/open78/test_prime_voice.py -v` 可用 NumPy 與假模型核對「你好，我是小芽」的固定注音、英中混讀、數字、檔案驗證及錯誤波形處理。測試通過不代表真實字典或聲學推理已通過。模型、字典及依賴的授權分開適用，發布前須保留相應聲明。
