# negmine

**Find the words that waste your Google Ads budget.**

negmine reads a Google Ads search terms report, breaks every search term into
n-grams (single words and short phrases), adds up clicks, cost and conversions
for each one, and tells you which phrases convert significantly worse than the
rest of the account, so you can add them as negative keywords with evidence
instead of guesswork.

It also works for **Chinese and Japanese search terms**, which have no spaces
between words. Most n-gram scripts split on spaces and fall apart on
`冷氣清洗推薦`; negmine does not.

```text
$ negmine search_terms.csv --protect acme
negmine 0.1.0: 40 rows, 40 search terms, 1 group(s)
  Account: 8 negatives (would block 3,330.00 = 11.3% of spend, 0 conv.), 5 to review
Wrote negmine-out/summary.md, negmine-out/ngrams.csv, negmine-out/negatives.csv, negmine-out/negative_keywords.txt
```

| Phrase | Terms | Clicks | Cost | Conv. | Expected | Why |
|---|---|---|---|---|---|---|
| jobs | 5 | 245 | 945.00 | 0 | 20.1 | 0 conv. where 20.1 were expected (CVR 0.00% vs 8.19% baseline) |
| how to fix | 2 | 270 | 810.00 | 0 | 22.1 | 0 conv. where 22.1 were expected (CVR 0.00% vs 8.19% baseline) |
| diy | 2 | 85 | 255.00 | 0 | 7.0 | 0 conv. where 7.0 were expected (CVR 0.00% vs 8.19% baseline) |

Full example reports: [English](examples/output_en/summary.md) ·
[Traditional Chinese](examples/output_zh_hant/summary.md). 中文說明見
[README.zh-Hant.md](README.zh-Hant.md).

## Why another n-gram tool

* **Statistics, not thresholds.** A phrase is flagged when its conversion rate
  is significantly below the account's baseline (one-sided binomial test).
  Because hundreds of phrases are tested at once, the false discovery rate is
  controlled with Benjamini-Hochberg, so a lucky streak of zero conversions on
  a good phrase is not enough.
* **A short list you can paste.** Phrases are consolidated (no duplicate rows
  for `leaky`, `leaky faucet` and `faucet` when they always appear together),
  and the final list is chosen by greedy set cover over search terms: if `diy`
  and `how to fix` already block every search term that contains `toilet`,
  `toilet` is marked *covered* instead of being suggested. This keeps the list
  short and keeps most service words out of it, but it is not a guarantee: in
  a small ad group where `toilet` alone explains the waste, `toilet` is what
  the data points to. Exact ties inside a campaign or ad group are broken with
  the evidence from the whole report.
* **Safety rails.** Phrases that still convert, or that carry a large share of
  the traffic, go to a *review* list instead of the negative list. Brand and
  product names can be protected with `--protect`.
* **Shows the impact.** For the suggested list it reports how many search
  terms, clicks, cost and conversions would have been blocked.
* **CJK-aware.** Han characters and kana are segmented without a dictionary;
  phrase consolidation turns character fragments back into words (`氣清` and
  `冷氣清` become `冷氣清洗` when the evidence says so). Optional
  [jieba](https://github.com/fxsjy/jieba) segmentation for Chinese.
* **Reads real exports.** The UI `.csv` download (title and date rows,
  `Total:` rows), the "Excel .csv" download (UTF-16, tab separated), files
  re-saved by Excel in Big5, GB18030, Shift-JIS or EUC-KR (picked from the
  localized headers and the text; `--encoding` overrides), Google Ads API/GAQL
  exports (`metrics.cost_micros`), and localized headers in English, Chinese,
  Japanese and Korean.
* **No dependencies.** Pure Python standard library, Python 3.10+.

## Install

negmine is not on PyPI yet. Install from a clone of this repository:

```bash
git clone <this repository's URL> negmine
cd negmine
pip install .
```

Optional Chinese word segmentation:

```bash
pip install ".[jieba]"    # or: pip install jieba
```

## Get the report from Google Ads

1. In Google Ads, open **Campaigns > Insights and reports > Search terms**.
2. Pick a date range with enough data (90 days is a good start for small
   accounts).
3. Make sure the table shows **Clicks, Impr., Cost, Conversions** and, if you
   use them, **Conv. value, Campaign, Ad group**.
4. Click the download icon and choose **.csv** (or **Excel .csv**).

A report exported through the Google Ads API or a GAQL script works too, as
long as it has the search term, clicks, cost (or `cost_micros`) and
conversions.

## Usage

```bash
# Whole account
negmine search_terms.csv

# Each campaign judged against its own conversion rate; writes a
# Google Ads Editor import file
negmine search_terms.csv --by campaign

# Also flag phrases that spent 2x the target CPA without converting
negmine search_terms.csv --target-cpa 80

# Never suggest negatives that overlap your brand
negmine search_terms.csv --protect "acme,acme plumbing" --protect-file brands.txt

# Several files (months, accounts) at once
negmine jan.csv feb.csv mar.csv -o q1
```

### Output

Everything goes to `negmine-out/` (change it with `-o`). CSV files are UTF-8
with a byte order mark, so Excel and Numbers open Chinese, Japanese and Korean
text correctly.

| File | Contents |
|---|---|
| `summary.md` | Totals (CTR, CVR, CPA, ROAS), suggested negatives with the evidence and impact, the review list, top n-grams by cost |
| `negatives.csv` | Every flagged phrase with status `negative`, `review` or `covered`, p-value, q-value, expected conversions and reasons |
| `ngrams.csv` | Every phrase with impressions, clicks, cost, conversions, conversion value, CTR, CPC, CVR, CPA and ROAS |
| `negative_keywords.txt` | Account-level run: one keyword per line in match-type syntax (`"jobs"`), ready to paste into a negative keyword list |
| `google_ads_editor.csv` | `--by campaign` / `--by ad-group` run: import in Google Ads Editor (*Account > Import > From file*) |

### Options

| Option | Default | Meaning |
|---|---|---|
| `--by account\|campaign\|ad-group` | `account` | Judge each group against its own baseline conversion rate |
| `--sizes 1-3` | `1-3` | Raw n-gram lengths, in words (characters for Chinese/Japanese). Consolidated phrases can be longer |
| `--segmenter char\|jieba\|run` | `char` | How to split Chinese/Japanese text |
| `--min-clicks N` | `10` | Phrases with fewer clicks are not judged |
| `--min-terms N` | `1` | Only judge phrases found in at least N search terms (2 = n-grams only, no single queries) |
| `--fdr Q` | `0.10` | False discovery rate for the conversion-rate test |
| `--alpha P` | | Plain per-phrase p-value threshold instead of `--fdr` |
| `--target-cpa X` | | Also flag phrases that spent `--cpa-multiple` × X without converting |
| `--cpa-multiple M` | `2` | See above |
| `--max-share F` | `0.20` | Phrases with more than this share of the group's clicks go to review |
| `--protect TERM` | | Never suggest a negative overlapping TERM (repeatable, comma-separated) |
| `--protect-file FILE` | | One protected term per line |
| `--match phrase\|broad` | `phrase` | Match type of the suggested negatives. Exact match is not offered: an exact negative blocks a single query |
| `--raw` | | Keep raw n-grams instead of consolidated phrases |
| `--column FIELD=HEADER` | | Map a column header negmine does not recognize, e.g. `--column term="Suchbegriff"` |
| `--encoding ENC` | auto | File encoding, if detection fails |
| `--decimal-comma` | | Numbers are written `1.234,56` |
| `--include-excluded` | | Keep search terms that are already excluded |

Run `negmine --help` for the full list.

## How it works

1. **Read.** Rows are merged per search term (and per campaign or ad group
   with `--by`). Total rows and already-excluded terms are skipped.
2. **Tokenize.** Text is NFKC-normalized and lowercased. Space-delimited
   scripts are split into words. Han/kana runs are split into characters
   (`char`), words (`jieba`) or kept whole (`run`). Character n-grams never
   cross a space and are at least two characters long.
3. **Count.** Each search term credits its impressions, clicks, cost,
   conversions and conversion value to every distinct n-gram it contains.
4. **Consolidate.** Each n-gram is extended left and right as long as every
   search term that contains it also contains the extension (never ending on a
   word like *a* or *the*). The result is the longest phrase the evidence
   supports. Its numbers are exactly those of the original n-gram.
5. **Test.** For each phrase with enough clicks, negmine computes
   P(X ≤ observed conversions) for X ~ Binomial(clicks, baseline CVR), then
   Benjamini-Hochberg q-values across all tested phrases. A phrase is flagged
   when q ≤ `--fdr` and its conversion rate is below the baseline, or when the
   `--target-cpa` rule fires. Fractional conversions (data-driven
   attribution) are rounded half up.
6. **Triage.** Flagged phrases with conversions, or with more than
   `--max-share` of the clicks, go to *review*. The rest are candidates.
7. **Select.** Greedy set cover over search terms: repeatedly take the
   candidate that blocks the most not-yet-blocked cost. Candidates that would
   block nothing new are marked *covered*.

## Use it from Python

```python
from negmine import NegativeSettings, analyze, find_negatives, load_report

report = load_report("search_terms.csv")
for group in analyze(report.rows, by="campaign"):
    result = find_negatives(group, NegativeSettings(target_cpa=80, protect=["acme"]))
    for cand in result.negatives:
        print(group.label, cand.phrase.text, cand.phrase.metrics.cost, cand.q_value)
```

## Limitations

* Phrase-match semantics are approximated by "contains this token sequence".
  Google's own matching also uses close variants (plurals, misspellings), so
  real blocking can be slightly broader than the impact estimate. With
  `--match broad` the estimate is a lower bound.
* Thai, Lao, Khmer and Burmese are written without spaces but are not
  segmented: each space-separated chunk is one word.
* Picking a legacy encoding (Big5 vs GB18030 vs EUC-KR) from English headers
  and short search terms is a heuristic. If the text looks garbled, pass
  `--encoding`.
* Everything is judged against the conversion data in the report. If
  conversion tracking is broken, so are the suggestions.
* Review the list before uploading it. negmine shows the evidence; you know
  the business.

## Roadmap

* Google Ads Script version that runs inside an account and writes to a Sheet
* Microsoft Advertising search query report support
* Target ROAS rule for e-commerce accounts
* HTML report
* PyPI release

## Contributing

Bug reports with an anonymized sample file are very welcome. See
[CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE)
