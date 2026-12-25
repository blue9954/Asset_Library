"""
tests/test_tagger.py — core/tagger 단위 테스트
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime
from pathlib import Path

import pytest

from core.scanner import SBSFileInfo
from core.tagger import (
    collect_tag_counts,
    ensure_tags,
    extract_tags,
    files_for_tag,
    load_tags,
    save_tags,
    split_pascal_case,
    tags_path_for,
)


# ── 픽스처 ────────────────────────────────────────────────────────────────────
def _make_info(tmp_path: Path, stem: str) -> SBSFileInfo:
    sbs = tmp_path / f"{stem}.sbs"
    sbs.write_text("<graph/>", encoding="utf-8")
    return SBSFileInfo(
        sbs_path       = sbs,
        sbsar_path     = None,
        thumbnail_path = None,
        hash_path      = sbs.parent / f"{stem}.sha256",
        file_size      = sbs.stat().st_size,
        modified_at    = datetime.fromtimestamp(sbs.stat().st_mtime),
    )


# ── split_pascal_case ─────────────────────────────────────────────────────────
class TestSplitPascalCase:
    def test_three_words(self):
        assert split_pascal_case("DeteCliffJungle") == ["Dete", "Cliff", "Jungle"]

    def test_two_words(self):
        assert split_pascal_case("DeteLava") == ["Dete", "Lava"]

    def test_underscore_separated(self):
        # Forest_Floor → 대문자 기준이므로 Forest, Floor 모두 추출
        assert split_pascal_case("Forest_Floor") == ["Forest", "Floor"]

    def test_single_word(self):
        assert split_pascal_case("Rock") == ["Rock"]

    def test_empty(self):
        assert split_pascal_case("") == []

    def test_no_uppercase(self):
        # 소문자 단일 단어 → 첫 글자 대문자로 정규화하여 반환
        assert split_pascal_case("lowercase") == ["Lowercase"]

    def test_four_words(self):
        assert split_pascal_case("DeteRockGranite") == ["Dete", "Rock", "Granite"]

    def test_digits_in_word(self):
        # "Rock2" → Rock2 (소문자+숫자 패턴에 포함)
        assert split_pascal_case("Rock2Floor") == ["Rock2", "Floor"]


# ── extract_tags ──────────────────────────────────────────────────────────────
class TestExtractTags:
    def test_basic(self):
        assert extract_tags("DeteCliffJungle") == ["#Dete", "#Cliff", "#Jungle"]

    def test_single(self):
        assert extract_tags("Rock") == ["#Rock"]

    def test_hashtag_prefix(self):
        for tag in extract_tags("DeteLava"):
            assert tag.startswith("#")


# ── save_tags / load_tags ─────────────────────────────────────────────────────
class TestSaveLoadTags:
    def test_round_trip(self, tmp_path):
        path = tmp_path / "test.tags"
        tags = ["#Cliff", "#Jungle", "#Dete"]
        save_tags(path, tags)
        assert load_tags(path) == tags

    def test_load_missing(self, tmp_path):
        assert load_tags(tmp_path / "nonexistent.tags") == []

    def test_empty_tags(self, tmp_path):
        path = tmp_path / "empty.tags"
        save_tags(path, [])
        assert load_tags(path) == []

    def test_strips_whitespace(self, tmp_path):
        path = tmp_path / "ws.tags"
        path.write_text("  #Rock  \n  #Cliff  \n", encoding="utf-8")
        assert load_tags(path) == ["#Rock", "#Cliff"]

    def test_ignores_blank_lines(self, tmp_path):
        path = tmp_path / "blank.tags"
        path.write_text("#Cliff\n\n#Jungle\n\n", encoding="utf-8")
        assert load_tags(path) == ["#Cliff", "#Jungle"]


# ── tags_path_for ─────────────────────────────────────────────────────────────
def test_tags_path_for(tmp_path):
    info = _make_info(tmp_path, "DeteCliffJungle")
    expected = tmp_path / "thumbnail" / "DeteCliffJungle.sbs.tags"
    assert tags_path_for(info) == expected


# ── ensure_tags ───────────────────────────────────────────────────────────────
class TestEnsureTags:
    def test_creates_file_when_missing(self, tmp_path):
        info = _make_info(tmp_path, "DeteCliffJungle")
        tags = ensure_tags(info)
        assert tags == ["#Dete", "#Cliff", "#Jungle"]
        assert tags_path_for(info).exists()

    def test_reads_existing_file(self, tmp_path):
        info = _make_info(tmp_path, "DeteCliffJungle")
        # 수동으로 다른 태그를 미리 저장
        save_tags(tags_path_for(info), ["#Custom", "#Tag"])
        tags = ensure_tags(info)
        assert tags == ["#Custom", "#Tag"]

    def test_idempotent(self, tmp_path):
        info = _make_info(tmp_path, "DeteLava")
        t1 = ensure_tags(info)
        t2 = ensure_tags(info)
        assert t1 == t2


# ── collect_tag_counts ────────────────────────────────────────────────────────
class TestCollectTagCounts:
    def test_counts_correctly(self, tmp_path):
        cliff = _make_info(tmp_path, "DeteCliff")
        jungle = _make_info(tmp_path, "DeteJungle")
        counts = collect_tag_counts([cliff, jungle])
        assert counts["#Dete"] == 2
        assert counts["#Cliff"] == 1
        assert counts["#Jungle"] == 1

    def test_empty_list(self):
        counts = collect_tag_counts([])
        assert isinstance(counts, Counter)
        assert len(counts) == 0


# ── files_for_tag ─────────────────────────────────────────────────────────────
class TestFilesForTag:
    def test_returns_matching_files(self, tmp_path):
        (tmp_path / "a").mkdir()
        (tmp_path / "b").mkdir()
        cliff  = _make_info(tmp_path / "a", "DeteCliff")
        jungle = _make_info(tmp_path / "b", "DeteJungle")

        result = files_for_tag("#Dete", [cliff, jungle])
        assert len(result) == 2

        result = files_for_tag("#Cliff", [cliff, jungle])
        assert result == [cliff]

    def test_no_match(self, tmp_path):
        info = _make_info(tmp_path, "DeteCliff")
        result = files_for_tag("#Nonexistent", [info])
        assert result == []
