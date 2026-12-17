"""第八轮结果一致性回归用例：覆盖面扩展后必须守住的误报边界。

来自公开 PLOS/BMC 论文与撤稿论文（PLOS ONE/Medicine 等）的实际写法：
系数表 “β = 1.39” 对 “Adjusted Coefficient (SE)” 的 “1.39(0.18)”；
描述性表 “177 (75.6%) were male” 对 “Frequency (%)” 的 “177 (75.6)”；
以及 “57.2% of the total effect”“ranging from 9.08% in Mozambique to 61.49% in Comoros”
这类不能按表格行名硬套的句子。
"""

from __future__ import annotations

from paper_audit.models import Status

from .conftest import run, text_doc


def _mismatches(doc):
    return [f for f in run(doc, "result_consistency") if f.reason_code == "text_table_mismatch"]


def test_coefficient_beta_matches_adjusted_coefficient_cell():
    table = [
        ["Variable", "Adjusted Coefficient (SE)", "p"],
        ["Verbal bullying", "1.39(0.18)", "0.02"],
        ["Cyberbullying", "1.15(0.46)", "0.01"],
    ]
    ok = text_doc(
        "Verbal bullying (β = 1.39, SE = 0.18) and cyberbullying (β = 1.15, SE = 0.46) were associated.",
        tables=[table],
    )
    bad = text_doc("Verbal bullying (β = 2.39, SE = 0.18) was associated.", tables=[table])
    assert _mismatches(ok) == []
    found = _mismatches(bad)
    assert len(found) == 1 and found[0].status == Status.SUSPECTED and "1.39" in found[0].title


def test_frequency_percent_cells_and_male_female_plural_methods():
    table = [
        ["Characteristics", "Frequency (%)"],
        ["Male", "177 (75.6)"],
        ["Female", "57 (24.4)"],
    ]
    ok = text_doc(
        "Among included patients, 177 (75.6%) were male and 57 (24.4%) female.",
        tables=[table],
    )
    bad = text_doc(
        "Among included patients, 177 (75.6%) were male and 57 (34.4%) female.",
        tables=[table],
    )
    assert _mismatches(ok) == []
    found = _mismatches(bad)
    assert len(found) == 1 and "24.4" in found[0].title


def test_total_effect_denominator_is_not_a_method_row():
    table = [
        ["Effect type", "Pathway", "Proportion of total effect (%)", "Proportion of total indirect effect (%)"],
        ["Total Indirect Effect", "SRF → PM/HPB → QoL", "57.2%", "100.0%"],
        ["Total effect", "SRF → QoL", "100.0%", "—"],
    ]
    doc = text_doc(
        "Overall, the total mediating effect accounted for 57.2% of the total effect, as shown in the Table 1.",
        kind="abstract", tables=[table],
    )
    assert _mismatches(doc) == []


def test_range_statement_is_not_implicitly_matched_to_demographic_share_table():
    table = [
        ["Variables", "Weighted Frequency (N = 129,376)", "Percentage (%)"],
        ["Country", "", ""],
        ["Comoros", "2880", "2.23"],
        ["Mozambique", "11477", "8.87"],
    ]
    # 摘要/结果里“各国发生率从…到…”的百分数来自正文/图，不是表 2 的国家样本占比
    doc = text_doc(
        "Overall, prevalence ranged from 9.08% in Mozambique to 61.49% in Comoros.",
        kind="abstract", tables=[table],
    )
    assert _mismatches(doc) == []


def test_sentence_mentioning_figure_is_skipped_even_if_previous_sentence_cites_table():
    table = [
        ["Variables", "Weighted Frequency (N = 129,376)", "Percentage (%)"],
        ["Comoros", "2880", "2.23"],
        ["Mozambique", "11477", "8.87"],
    ]
    doc = text_doc(
        "The characteristics of respondents are shown in Table 1.",
        "The highest modern contraceptive utilization was in Comoros (61.49%) and the lowest in Mozambique (9.08%) (Fig 1).",
        tables=[table],
    )
    assert _mismatches(doc) == []


def test_threshold_sentence_and_boolean_row_label_no_are_not_claims():
    table = [
        ["Characteristics", "Frequency (%)"],
        ["No", "74.78"],
        ["Yes", "25.22"],
    ]
    doc = text_doc(
        "Multi-collinearity was checked and was less than 10% among independent variables.",
        tables=[table],
    )
    assert _mismatches(doc) == []


def test_footnote_after_period_is_not_attached_to_previous_value():
    table = [
        ["HbA1c", "Frequency (%)"],
        ["Controlled", "37 (15.8)"],
        ["Uncontrolled", "148 (63.2)"],
    ]
    doc = text_doc(
        "Most antibiotics were administered intravenously (n = 179, 76.5%), while 31 patients (13.2%) received oral antibiotics. "
        "#Controlled HbA1c is defined as an HbA1c level of less than 7%.",
        tables=[table],
    )
    assert _mismatches(doc) == []


def test_generic_level_rows_and_approximate_range_are_skipped():
    table = [
        ["Number of isolates", "Frequency (%)"],
        ["One", "31.6"],
        ["Two", "68.4"],
    ]
    doc = text_doc(
        "Nearly one-third (33.3%) of patients had one bacterial isolate, approximately 68.4% had two.",
        tables=[table],
    )
    assert _mismatches(doc) == []


def test_doi_and_significance_level_numbers_are_not_claims():
    table = [
        ["Group", "Percentage (%)"],
        ["Adolescents", "31.6"],
        ["Adults", "45.2"],
    ]
    doc = text_doc(
        "In the interaction analysis, approximately 99.9% of adolescents differed. "
        "A 0.01 level of significance was used (doi:10.1371/journal.pone.0000001).",
        tables=[table],
    )
    assert _mismatches(doc) == []