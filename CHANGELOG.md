# Changelog

## 0.1.0 (2026-12-14)

First release.

* Read Google Ads search terms reports: UI CSV and Excel CSV (UTF-16) downloads,
  Excel re-saves (Big5, GB18030, Shift-JIS, EUC-KR, chosen from headers and
  text), API/GAQL exports, localized headers in English, Chinese, Japanese and
  Korean, `--column` overrides.
* N-gram aggregation with CJK-aware tokenization (`char`, `jieba`, `run`);
  combining marks (Devanagari, Thai ...) stay inside words.
* Phrase consolidation: the longest phrase supported by the same search terms.
* Negative keyword detection: one-sided binomial test against the group's
  baseline conversion rate with Benjamini-Hochberg FDR control, optional
  target-CPA rule, review list for converting or high-traffic phrases,
  protected terms, greedy set-cover selection (ties broken with report-wide
  evidence) and impact estimate.
* Grouping by account, campaign or ad group.
* Outputs: `summary.md`, `negatives.csv`, `ngrams.csv`, `negative_keywords.txt`,
  `google_ads_editor.csv`.
