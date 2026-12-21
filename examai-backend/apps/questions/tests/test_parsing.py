from apps.questions.parsing import is_hindi, parse_pages, script_ratio


def parse(text, conf=None):
    return parse_pages([(1, text, conf)])


def test_script_detection():
    assert is_hindi("राजस्थान की राजधानी क्या है?") and not is_hindi("Capital of Rajasthan")
    assert script_ratio("") == 0 and 0 < script_ratio("Jaipur जयपुर") < 1


def test_english_four_options_basic():
    r = parse("""1. What is the capital of Rajasthan?
(A) Jodhpur
(B) Jaipur
(C) Udaipur
(D) Ajmer
2. Who wrote Gitanjali?
A. Premchand
B. Tagore
C. Kalidas
D. Bankim
""")
    assert [q.number for q in r.questions] == [1, 2]
    q1, q2 = r.questions
    assert q1.text_en == "What is the capital of Rajasthan?"
    assert [(o.label, o.text_en) for o in q1.options] == [("A", "Jodhpur"), ("B", "Jaipur"), ("C", "Udaipur"), ("D", "Ajmer")]
    assert [o.text_en for o in q2.options] == ["Premchand", "Tagore", "Kalidas", "Bankim"]
    assert not q1.flags and not q1.is_incomplete


def test_inline_options_on_one_line_and_wrapped_option_text():
    r = parse("""1. Pick the odd one
(A) Apple (B) Mango (C) Carrot
(D) Banana split into
two lines
""")
    opts = r.questions[0].options
    assert [o.text_en for o in opts] == ["Apple", "Mango", "Carrot", "Banana split into two lines"]


def test_five_options_supported():
    r = parse("1. Select\n(A) a1\n(B) b1\n(C) c1\n(D) d1\n(E) None of these\n")
    q = r.questions[0]
    assert [o.label for o in q.options] == list("ABCDE") and q.options[4].text_en == "None of these"
    assert "only_" not in "".join(q.flags)


def test_hindi_labels_and_hindi_text_goes_to_hi():
    r = parse("""1. राजस्थान की राजधानी कौन सी है?
(क) जोधपुर
(ख) जयपुर
(ग) उदयपुर
(घ) अजमेर
""")
    q = r.questions[0]
    assert q.text_hi.startswith("राजस्थान") and q.text_en == ""
    assert [o.label for o in q.options] == list("ABCD") and q.options[1].text_hi == "जयपुर" and q.options[1].text_en == ""


def test_bilingual_interleaved_question_split_by_script():
    r = parse("""3. राजस्थान की राजधानी कौन सी है?
Which is the capital of Rajasthan?
(A) जयपुर / Jaipur
(B) जोधपुर / Jodhpur
(C) कोटा / Kota
(D) अजमेर / Ajmer
""")
    q = r.questions[0]
    assert q.text_hi == "राजस्थान की राजधानी कौन सी है?" and q.text_en == "Which is the capital of Rajasthan?"
    assert (q.options[0].text_en, q.options[0].text_hi) == ("Jaipur", "जयपुर")


def test_repeated_option_sets_one_per_language_are_merged():
    r = parse("""4. निम्न में से कौन सा सही है?
(A) एक
(B) दो
(C) तीन
(D) चार
Which of the following is correct?
(A) One
(B) Two
(C) Three
(D) Four
""")
    q = r.questions[0]
    assert len(q.options) == 4
    assert (q.options[2].text_hi, q.options[2].text_en) == ("तीन", "Three")


def test_missing_options_are_flagged_never_invented():
    r = parse("1. Complete question\n(A) One\n2. Another question with no options at all\n3. Third\n(A) x\n(B) y\n(C) z\n(D) w\n")
    q1, q2, q3 = r.questions
    assert q1.is_incomplete and "missing_options" in q1.flags and [o.label for o in q1.options] == ["A"]
    assert q2.is_incomplete and q2.options == [] and "missing_options" in q2.flags
    assert not q3.is_incomplete


def test_three_options_flagged_but_kept():
    q = parse("1. Q?\n(A) a\n(B) b\n(C) c\n").questions[0]
    assert len(q.options) == 3 and "only_3_options" in q.flags and not q.is_incomplete


def test_question_number_gap_is_reported():
    r = parse("1. First\n(A) a\n(B) b\n(C) c\n(D) d\n4. Fourth\n(A) a\n(B) b\n(C) c\n(D) d\n")
    assert [q.number for q in r.questions] == [1, 4]
    assert "number_gap_before" in r.questions[1].flags
    assert any("2-3" in w for w in r.warnings)


def test_option_text_that_looks_like_question_number_is_not_a_new_question():
    r = parse("1. How many states?\n(A) 1\n(B) 2\n(C) 3\n(D) 4\n2. Next question\n(A) a\n(B) b\n(C) c\n(D) d\n")
    assert [q.number for q in r.questions] == [1, 2]
    assert [o.text_en for o in r.questions[0].options] == ["1", "2", "3", "4"]


def test_initial_in_stem_is_not_mistaken_for_option():
    r = parse("1. Who was\nA. P. J. Abdul Kalam?\n(A) Scientist\n(B) Poet\n(C) Judge\n(D) Singer\n")
    q = r.questions[0]
    assert [o.text_en for o in q.options] == ["Scientist", "Poet", "Judge", "Singer"]
    assert "Kalam" in q.text_en


def test_numbered_instructions_before_paper_are_dropped():
    r = parse("""1. All questions are compulsory.
2. Each question carries one mark.
1. First real question
(A) a
(B) b
(C) c
(D) d
""")
    assert [q.number for q in r.questions] == [1] and r.questions[0].text_en == "First real question"
    assert any("instructions" in w.lower() for w in r.warnings)


def test_statement_numbers_stay_in_stem_when_letter_options_follow():
    q = parse("""1. Consider the statements:
(1) Jaipur is pink city
(2) Kota is education hub
Which is correct?
(A) Only 1
(B) Only 2
(C) Both
(D) Neither
""").questions[0]
    assert [o.text_en for o in q.options] == ["Only 1", "Only 2", "Both", "Neither"]
    assert "Jaipur is pink city" in q.text_en
    assert q.question_type == "statement_based"


def test_duplicates_detected_and_original_kept():
    body = "{n}. Which river is called the lifeline of Rajasthan?\n(A) Chambal\n(B) Luni\n(C) Banas\n(D) Mahi\n"
    r = parse(body.format(n=1) + "2. Different one entirely\n(A) a\n(B) b\n(C) c\n(D) d\n" + body.format(n=3))
    assert [q.is_duplicate for q in r.questions] == [False, False, True]
    assert r.questions[2].duplicate_of == 1 and "duplicate" in r.questions[2].flags


def test_figure_keyword_flags_question_and_low_ocr_confidence():
    r = parse("1. Refer to the figure below and find the area\n(A) 1\n(B) 2\n(C) 3\n(D) 4\n", conf=0.4)
    q = r.questions[0]
    assert q.has_figure and "contains_figure_or_table" in q.flags and "low_ocr_confidence" in q.flags


def test_page_numbers_and_headers_removed_and_questions_span_pages():
    pages = [(1, "RPSC 2023\n1. Question one?\n(A) a\n(B) b\n", None),
             (2, "(C) c\n(D) d\n2. Question two?\n(A) a\n(B) b\n(C) c\n(D) d\nPage 2", None)]
    r = parse_pages(pages)
    assert [q.number for q in r.questions] == [1, 2] and len(r.questions[0].options) == 4
    assert "Page 2" not in r.questions[1].raw_text


def test_garbage_and_empty_input_do_not_crash():
    assert parse("").questions == [] and "No questions" in parse("").warnings[-1]
    assert parse("lorem ipsum\nno numbers here").questions == []
    assert parse("\x00\x01 ??? ((((").questions == []


def test_raw_text_preserved_verbatim():
    r = parse("1. 2+3×4 = ?  (A) 14  (B) 20  (C) 10  (D) 24\n")
    assert "2+3×4" in r.questions[0].raw_text and [o.text_en for o in r.questions[0].options] == ["14", "20", "10", "24"]


def test_ocr_option_markers_repaired_by_position():
    from apps.questions.parsing import parse_pages
    text = "L. राजस्थान की राजधानी क्‍या है?\n(A) जयपुर\n(8) जोधपुर\n(0) उदयपुर\n(0) कोटा\n2. भारत का राष्ट्रीय पक्षी?\n(७) मोर\n(8) कौआ\n(0) तोता\n(D) कबूतर"
    r = parse_pages([(1, text, 0.9)])
    assert [q.number for q in r.questions] == [1, 2]
    assert [o.label for o in r.questions[0].options] == ["A", "B", "C", "D"]
    assert [o.label for o in r.questions[1].options] == ["A", "B", "C", "D"]
    assert "‍" not in r.questions[0].text_hi


def test_ocr_repair_not_applied_to_clean_text_layer():
    from apps.questions.parsing import parse_pages
    text = "1. Pick one\n(A) a\n(8) b\n(C) c\n(D) d"
    r = parse_pages([(1, text, None)])          # conf None = text layer: '(8)' must not be silently rewritten
    assert [o.label for o in r.questions[0].options] != ["A", "B", "C", "D"]


def test_repair_never_changes_clean_labels():
    from apps.questions.parsing import repair_ocr_markers
    lines = ["(A) x", "(B) y", "(C) z", "(D) w"]
    assert repair_ocr_markers(lines) == lines


def test_inline_answers_extracted_and_removed_from_options():
    from apps.questions.parsing import parse_pages
    text = "1. Capital of Rajasthan?\n(A) Jaipur\n(B) Jodhpur\n(C) Kota\n(D) Ajmer\nAns: (A)\n2. प्रश्न दो?\n(A) एक\n(B) दो\n(C) तीन\n(D) चार\nउत्तर: ख"
    r = parse_pages([(1, text, None)])
    assert [q.answer for q in r.questions] == ["A", "B"]
    assert r.questions[0].options[3].text_en == "Ajmer"


def test_trailing_answer_key_section_english_and_hindi():
    from apps.questions.parsing import parse_pages
    qs = "1. Q one?\n(A) a\n(B) b\n(C) c\n(D) d\n2. Q two?\n(A) a\n(B) b\n(C) c\n(D) d\n3. Q three?\n(A) a\n(B) b\n(C) c\n(D) d\n"
    for header in ("Answer Key", "उत्तर कुंजी"):
        r = parse_pages([(1, qs + header + "\n1-B 2-D 3. (C)", None)])
        assert [q.answer for q in r.questions] == ["B", "D", "C"], header
        assert r.questions[2].options[3].text_en == "d"          # key text never leaks into the last option


def test_key_conflicts_and_unknown_numbers_are_reported_not_guessed():
    from apps.questions.parsing import parse_pages
    qs = "1. Q?\n(A) a\n(B) b\nAns: A\n2. Q2?\n(A) a\n(B) b\nAnswer Key\n1-B 2-A 9-C"
    r = parse_pages([(1, qs, None)])
    assert r.questions[0].answer is None and "answer_key_conflict" in r.questions[0].flags
    assert r.questions[1].answer == "A"
    assert any("not found in the paper" in w for w in r.warnings)


def test_word_answer_in_question_text_is_not_a_key_header():
    from apps.questions.parsing import parse_pages
    text = "1. Which is correct?\n(A) one\n(B) two\n2. Next?\n(A) x\n(B) y"
    assert all(q.answer is None for q in parse_pages([(1, text, None)]).questions)
