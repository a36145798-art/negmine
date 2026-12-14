import csv

from negmine.cli import main, parse_sizes


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def test_parse_sizes():
    assert parse_sizes("1-3") == [1, 2, 3]
    assert parse_sizes("1,3") == [1, 3]


def test_account_run(tmp_path, en_report, capsys):
    out = tmp_path / "out"
    assert main([str(en_report), "-o", str(out), "--protect", "acme"]) == 0
    assert "negatives" in capsys.readouterr().out
    keywords = (out / "negative_keywords.txt").read_text(encoding="utf-8").splitlines()
    assert '"jobs"' in keywords
    summary = (out / "summary.md").read_text(encoding="utf-8")
    assert "Negative keyword candidates" in summary
    assert read_csv(out / "ngrams.csv")
    statuses = {r["status"] for r in read_csv(out / "negatives.csv")}
    assert statuses <= {"negative", "review", "covered"}


def test_campaign_run_writes_editor_file(tmp_path, zh_report):
    out = tmp_path / "out"
    assert main([str(zh_report), "-o", str(out), "--by", "campaign", "-q",
                 "--match", "broad"]) == 0
    rows = read_csv(out / "google_ads_editor.csv")
    assert rows
    assert {r["Criterion Type"] for r in rows} == {"Campaign Negative Broad"}
    assert all(r["Campaign"] for r in rows)
    keywords = {r["Keyword"] for r in rows}
    # "冷氣師傅 徵才" ties 徵才 and 師傅 inside the campaign; the whole report
    # shows 徵才 is the bad word.
    assert "徵才" in keywords and "師傅" not in keywords
    assert "at least" in (out / "summary.md").read_text(encoding="utf-8")


def test_bad_input_returns_2(tmp_path, capsys):
    bad = tmp_path / "bad.csv"
    bad.write_text("a,b\n1,2\n", encoding="utf-8")
    assert main([str(bad), "-o", str(tmp_path / "o")]) == 2
    assert "error" in capsys.readouterr().err


def test_legacy_console_encoding_does_not_crash(tmp_path, zh_report):
    import os
    import subprocess
    import sys

    env = dict(os.environ, PYTHONIOENCODING="cp1252")
    proc = subprocess.run(
        [sys.executable, "-m", "negmine", str(zh_report), "-o", str(tmp_path / "o"),
         "--by", "campaign"],
        capture_output=True, env=env,
    )
    assert proc.returncode == 0, proc.stderr.decode("cp1252", "replace")
