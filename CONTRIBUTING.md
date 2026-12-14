# Contributing

Thanks for helping. negmine has no runtime dependencies and aims to stay that
way; the optional `jieba` extra is the only exception.

## Development setup

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
pytest
ruff check .
```

## Reporting a problem with a report file

Most bugs come from export formats we have not seen yet (a new UI language, a
different column set, a spreadsheet app's re-save). Please open an issue with:

* the command you ran and the full error;
* the first ~5 lines of the file **with real search terms and numbers replaced**
  (keep the header row and the title/date rows exactly as they are);
* the encoding if you know it.

Never attach a real search terms report: it can contain customer names, phone
numbers and other personal data.

## Pull requests

* Add or update a test in `tests/` for every behavior change.
* Keep `examples/` synthetic. Regenerate the example outputs with:

  ```bash
  negmine examples/search_terms_en.csv -o examples/output_en --protect acme
  negmine examples/search_terms_zh_hant.csv -o examples/output_zh_hant --protect 範例冷氣
  ```
* Update `CHANGELOG.md`.
