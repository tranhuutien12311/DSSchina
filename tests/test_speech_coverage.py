import pytest

from app.services.speech_coverage import coverage, insert_rescued, uncovered
from app.services.srt_writer import Segment


def test_uncovered_finds_speech_without_subtitles():
    regions = [(0, 4), (10, 12)]
    segs = [Segment(0, 3, "a")]
    assert uncovered(regions, segs) == [(3, 4), (10, 12)]


def test_tiny_holes_ignored_and_close_holes_joined():
    regions = [(0, 10)]
    segs = [Segment(0.2, 4, "a"), Segment(4.3, 6, "b"), Segment(6.5, 10, "c")]
    assert uncovered(regions, segs) == []                     # mẩu < 0,6 giây bỏ qua
    assert uncovered([(0, 3), (3.5, 5)], []) == [(0, 5)]      # hai mẩu sát nhau → một đoạn


def test_coverage_ratio():
    assert coverage([(0, 10)], [Segment(0, 9, "a")]) == pytest.approx(0.9)
    assert coverage([], []) is None
    assert coverage([(0, 2)], [Segment(0, 5, "a")]) == pytest.approx(1.0)


def test_insert_rescued_keeps_order_and_skips_overlaps():
    existing = [Segment(0, 2, "a"), Segment(5, 7, "c")]
    rescued = [Segment(2.5, 4, "b"), Segment(5.2, 6.8, "trùng")]
    out = insert_rescued(existing, rescued)
    assert [s.text for s in out] == ["a", "b", "c"]


def test_normal_gaps_between_lines_are_not_holes():
    # Thấy trên video thật: khoảng nghỉ 0,08 giây giữa các dòng từng bị gộp thành "lỗ" 1,7 giây
    regions = [(8.0, 9.8)]
    segs = [Segment(7.0, 8.08, "a"), Segment(8.16, 8.78, "b"), Segment(8.86, 9.70, "c")]
    assert uncovered(regions, segs) == []
    assert coverage(regions, segs) == pytest.approx(1.0)
