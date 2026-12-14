# negmine（中文說明）

**找出浪費 Google Ads 預算的字詞。**

negmine 讀取 Google Ads 的「搜尋字詞」報表，把每個搜尋字詞拆成 n-gram（單字與短詞組），
加總每個詞組的點擊、費用與轉換，再用統計檢定找出轉換率明顯低於帳戶平均的詞組，
讓你有根據地加入否定關鍵字，而不是憑感覺。

中文、日文搜尋字詞沒有空格，一般的 n-gram 工具用空格切詞會完全失效。negmine 不需要字典
就能處理：`冷氣清洗推薦` 會被拆成字元 n-gram，再依實際資料合併回 `冷氣清洗`、`推薦` 這類完整詞組。

```bash
negmine 搜尋字詞報表.csv --protect 品牌名稱
```

範例輸出：[examples/output_zh_hant/summary.md](examples/output_zh_hant/summary.md)

| 詞組 | 字詞數 | 點擊 | 費用 | 轉換 | 預期轉換 |
|---|---|---|---|---|---|
| 二手 | 2 | 145 | 2,900 | 0 | 9.6 |
| 教學 | 2 | 205 | 2,425 | 0 | 13.6 |
| 徵才 | 4 | 175 | 2,150 | 0 | 11.6 |

## 特色

* **統計檢定，不是固定門檻**：單尾二項檢定，加上 Benjamini-Hochberg 控制偽發現率（FDR），
  不會因為一個好詞剛好幾天沒轉換就被誤判。
* **清單精簡可直接貼上**：重複的詞組會合併；用貪婪集合覆蓋（greedy set cover）挑選，
  如果 `徵才` 已經擋掉所有含 `師傅` 的字詞，`師傅` 會標記為已涵蓋（covered），不再建議否定。
  這能讓清單更短、多數服務字不被誤擋，但不是保證：若在某個小廣告群組裡只有 `師傅` 能解釋浪費，
  它仍會被列出，請人工確認。
* **安全機制**：仍有轉換、或流量佔比過高的詞組會列入「需要人工確認」，不會直接建議否定；
  品牌字可用 `--protect` 保護。
* **影響試算**：顯示這份否定清單會擋掉多少字詞、點擊、費用與轉換。
* **讀得懂實際匯出的檔案**：網頁版 `.csv`、「Excel .csv」（UTF-16、Tab 分隔）、被 Excel 另存成
  Big5 / GB18030 / Shift-JIS / EUC-KR 的檔案（依欄位名稱與內文判斷，可用 `--encoding` 指定）、API/GAQL 匯出，以及中文欄位名稱（搜尋字詞、點擊、曝光、費用、轉換、轉換價值）。

## 安裝

```bash
git clone <本專案網址> negmine
cd negmine
pip install .
```

需要中文斷詞（jieba）時：

```bash
pip install ".[jieba]"
negmine 報表.csv --segmenter jieba
```

## 常用指令

```bash
# 每個廣告活動用自己的轉換率當基準，並輸出 Google Ads Editor 匯入檔
negmine 報表.csv --by campaign

# 花費超過 2 倍目標 CPA 仍無轉換的詞組也列出（金額用報表的幣別）
negmine 報表.csv --target-cpa 300
```

輸出檔案（預設在 `negmine-out/`）：`summary.md` 摘要、`negatives.csv` 否定候選與理由、
`ngrams.csv` 所有詞組的 CTR / CPC / CVR / CPA / ROAS、`negative_keywords.txt` 或
`google_ads_editor.csv` 可直接匯入的清單。CSV 使用 UTF-8 BOM，Excel 開啟中文不會亂碼。

完整選項與運作原理請見英文版 [README.md](README.md)。
