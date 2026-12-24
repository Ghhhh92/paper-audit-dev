"""批量评测的语料去重：同一篇论文的历史副本只算一篇。"""

from __future__ import annotations

import shutil

from paper_audit.evaluate import dedupe_by_content, evaluate_paths


def test_dedupe_keeps_first_and_skips_identical_copies(tmp_path):
    first = tmp_path / "a" / "paper.pdf"
    first.parent.mkdir(parents=True)
    shutil.copyfile("tests/fixtures/sample_paper.pdf", first)
    # 内容完全相同的历史副本：文件名不同、目录不同
    copy_in_round5 = tmp_path / "round5" / "paper.pdf"
    copy_in_round5.parent.mkdir(parents=True)
    shutil.copyfile("tests/fixtures/sample_paper.pdf", copy_in_round5)
    # 内容不同的另一篇，必须保留
    other = tmp_path / "other.pdf"
    shutil.copyfile("tests/fixtures/clean_paper.pdf", other)

    kept, skipped = dedupe_by_content([first, copy_in_round5, other])

    assert len(kept) == 2 and len(skipped) == 1
    assert skipped[0] == copy_in_round5
    assert first in kept and other in kept


def test_dedupe_keeps_files_with_different_content(tmp_path):
    a = tmp_path / "a.pdf"
    b = tmp_path / "b.pdf"
    shutil.copyfile("tests/fixtures/sample_paper.pdf", a)
    shutil.copyfile("tests/fixtures/clean_paper.pdf", b)
    kept, skipped = dedupe_by_content([a, b])
    assert len(kept) == 2 and skipped == []


def test_dedupe_keeps_unreadable_file_instead_of_dropping_it(tmp_path):
    broken = tmp_path / "broken.pdf"
    broken.write_bytes(b"not a pdf at all")
    kept, skipped = dedupe_by_content([broken])
    assert kept == [broken] and skipped == []


def test_evaluate_paths_on_duplicated_corpus_counts_one_paper(tmp_path):
    first = tmp_path / "pdfs" / "paper.pdf"
    first.parent.mkdir(parents=True)
    shutil.copyfile("tests/fixtures/sample_paper.pdf", first)
    dup = tmp_path / "pdfs" / "round5" / "paper.pdf"
    dup.parent.mkdir(parents=True)
    shutil.copyfile("tests/fixtures/sample_paper.pdf", dup)

    from paper_audit.evaluate import dedupe_by_content
    kept, skipped = dedupe_by_content([first, dup])
    rows = evaluate_paths(kept)
    assert len(rows) == 1
    assert rows[0]["error"] == ""
    assert len(skipped) == 1
