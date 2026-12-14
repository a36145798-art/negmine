from negmine.tokenize import iter_spans, join_span, normalize, tokenize


def grams(text, sizes=(1, 2, 3), segmenter="char"):
    tokens = tokenize(text, segmenter)
    return {join_span(tokens, s, e) for s, e in iter_spans(tokens, sizes)}


def test_words_are_lowercased_and_split():
    assert [t.text for t in tokenize("Emergency PLUMBER near me")] == [
        "emergency", "plumber", "near", "me",
    ]


def test_full_width_text_is_normalized():
    assert normalize("ＡＢＣ　１２３") == "abc 123"


def test_word_joiners_stay_in_one_token():
    assert [t.text for t in tokenize("don't e-commerce 3.5mm")] == ["don't", "e-commerce", "3.5mm"]


def test_chinese_character_ngrams():
    result = grams("冷氣清洗")
    assert {"冷氣", "氣清", "清洗", "冷氣清", "氣清洗"} <= result
    # Single Han characters are never n-grams.
    assert "冷" not in result


def test_character_ngrams_do_not_cross_spaces():
    result = grams("冷氣 清洗")
    assert "氣清" not in result
    assert "冷氣" in result and "清洗" in result


def test_mixed_script_spans_keep_character_runs_whole():
    result = grams("iphone維修 推薦")
    assert "iphone維修" in result
    assert "iphone維" not in result


def test_run_segmenter_keeps_runs_whole():
    tokens = tokenize("冷氣清洗 推薦", "run")
    assert [t.text for t in tokens] == ["冷氣清洗", "推薦"]


def test_hangul_is_space_delimited():
    assert [t.text for t in tokenize("서울 배관공")] == ["서울", "배관공"]


def test_unknown_segmenter():
    import pytest

    with pytest.raises(ValueError):
        tokenize("x", "nope")


def test_combining_marks_stay_inside_words():
    assert [t.text for t in tokenize("प्लंबर नंबर")] == ["प्लंबर", "नंबर"]
    assert [t.text for t in tokenize("ช่างประปา ใกล้ฉัน")] == ["ช่างประปา", "ใกล้ฉัน"]


def test_underscore_and_punctuation_separate_words():
    assert [t.text for t in tokenize("snake_case -foo- (bar)")] == ["snake", "case", "foo", "bar"]
