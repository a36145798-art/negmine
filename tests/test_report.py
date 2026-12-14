import codecs

import pytest

from negmine.report import ReportError, load_report, load_reports, parse_number


@pytest.mark.parametrize(
    "text, expected",
    [
        ("1,234.56", 1234.56),
        ("US$1,234", 1234.0),
        ("12.5%", 12.5),
        ("--", 0.0),
        (" --", 0.0),
        ("", 0.0),
        ("(15.00)", -15.0),
        ("１，２３４", 1234.0),
    ],
)
def test_parse_number(text, expected):
    assert parse_number(text) == pytest.approx(expected)


def test_parse_number_decimal_comma():
    assert parse_number("1.234,56", decimal_comma=True) == pytest.approx(1234.56)


def test_ui_csv_export(en_report):
    report = load_report(en_report)
    assert report.encoding == "utf-8"
    assert report.currency == "USD"
    assert report.skipped_total_rows == 1
    assert report.skipped_excluded == 1  # "plumber memes" is already excluded
    assert len(report.rows) == 40
    first = report.rows[0]
    assert first.term == "emergency plumber near me"
    assert first.impressions == 3100
    assert first.cost == pytest.approx(2730)
    assert first.conversions == 46
    assert first.conv_value == pytest.approx(13800)
    assert first.campaign == "Plumbing - Repairs"


def test_chinese_headers(zh_report):
    report = load_report(zh_report)
    assert report.currency == ""
    assert len(report.rows) == 30
    assert report.rows[0].term == "冷氣清洗"
    assert report.rows[0].clicks == 380
    assert report.columns["conversions"] == "轉換"


def test_excel_utf16_tab_export(tmp_path, en_report):
    text = en_report.read_text(encoding="utf-8")
    import csv
    import io

    rows = list(csv.reader(io.StringIO(text)))
    out = io.StringIO()
    csv.writer(out, delimiter="\t").writerows(rows)
    path = tmp_path / "excel.csv"
    path.write_bytes(codecs.BOM_UTF16_LE + out.getvalue().encode("utf-16-le"))
    report = load_report(path)
    assert report.delimiter == "\t"
    assert len(report.rows) == 40
    assert report.rows[0].cost == pytest.approx(2730)


def test_big5_resave(tmp_path, zh_report):
    path = tmp_path / "big5.csv"
    path.write_bytes(zh_report.read_text(encoding="utf-8").encode("cp950"))
    report = load_report(path)
    assert report.encoding == "cp950"
    assert report.rows[1].term == "冷氣清洗 價格"


def test_gaql_export_with_cost_micros(tmp_path):
    path = tmp_path / "api.csv"
    path.write_text(
        "search_term_view.search_term,campaign.name,metrics.clicks,metrics.impressions,"
        "metrics.cost_micros,metrics.conversions\n"
        "plumber near me,Repairs,10,100,25500000,1.5\n",
        encoding="utf-8",
    )
    row = load_report(path).rows[0]
    assert row.cost == pytest.approx(25.5)
    assert row.conversions == pytest.approx(1.5)
    assert row.campaign == "Repairs"


def test_column_override(tmp_path):
    path = tmp_path / "custom.csv"
    path.write_text("Suchbegriff;Klicks;Kosten\nklempner;5;10,50\n", encoding="utf-8")
    report = load_report(
        path, columns={"term": "Suchbegriff", "clicks": "Klicks", "cost": "Kosten"},
        decimal_comma=True,
    )
    assert report.rows[0].term == "klempner"
    assert report.rows[0].cost == pytest.approx(10.5)
    assert any("conversions" in w for w in report.warnings)


def test_missing_term_column(tmp_path):
    path = tmp_path / "bad.csv"
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(ReportError, match="search term"):
        load_report(path)


def test_include_excluded(en_report):
    assert len(load_report(en_report, include_excluded=True).rows) == 41


def test_load_reports_merges(tmp_path, en_report, zh_report):
    report = load_reports([en_report, zh_report])
    assert len(report.rows) == 70
    assert report.currency == "USD"
    euro = tmp_path / "euro.csv"
    euro.write_text(en_report.read_text(encoding="utf-8").replace(",USD,", ",EUR,"),
                    encoding="utf-8")
    mixed = load_reports([en_report, euro])
    assert any("currencies" in w for w in mixed.warnings)


EN_HEADER = "Search term,Clicks,Cost,Conversions\n"


@pytest.mark.parametrize(
    "text, encoding",
    [
        ("検索語句,クリック数,費用,コンバージョン\nメガネ 修理,10,100,1\n", "cp932"),
        (EN_HEADER + "エアコン 修理,10,100,1\nトイレ つまり 自分で,5,50,0\n", "cp932"),
        ("搜索字词,点击次数,费用,转化\n空调清洗 价格,10,100,1\n", "gb18030"),
        (EN_HEADER + "空调清洗 价格 多少钱,10,100,1\n空调 维修 上门,3,30,0\n", "gb18030"),
        (EN_HEADER + "冷氣清洗 價格,10,100,1\n冷氣 維修 到府,3,30,0\n", "cp950"),
        ("검색어,클릭수,비용,전환수\n에어컨 청소,10,100,1\n", "cp949"),
    ],
)
def test_legacy_encodings_are_detected(tmp_path, text, encoding):
    path = tmp_path / "legacy.csv"
    path.write_bytes(text.encode(encoding))
    report = load_report(path)
    assert report.encoding == encoding
    assert report.rows[0].term == text.splitlines()[1].split(",")[0]


def test_title_row_that_looks_like_a_header(tmp_path):
    path = tmp_path / "title.csv"
    path.write_text("Search terms\nSearch term,Clicks\nplumber,3\n", encoding="utf-8")
    assert load_report(path).rows[0].term == "plumber"
