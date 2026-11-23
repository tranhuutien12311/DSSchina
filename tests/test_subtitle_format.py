from app.services.srt_writer import Segment
from app.services.subtitle_format import (
    MAX_LINE_CJK, MIN_GAP_SECONDS, Word, check_quality, finalize, fix_timing, merge_adjacent_duplicates,
    split_long_segment, zh_subtitle_style,
)


def _chars(text, step=0.25, start=0.0):
    return [Word(start + i * step, start + i * step + step, ch) for i, ch in enumerate(text)]


# ---------- chia dòng ----------
def test_chinese_lines_respect_length_limit_and_keep_all_text():
    text = "我们在池塘边看到一只小螃蟹它慢慢爬过来了然后大螃蟹也来了大家都吓了一跳"
    lines = split_long_segment(Segment(0, 20, text), _chars(text))
    assert all(len(l.text) <= MAX_LINE_CJK for l in lines)
    assert "".join(l.text for l in lines) == text


def test_break_prefers_punctuation_over_hard_cut():
    text = "今天天气真的很好，我们一起去公园散步吧然后再回家"
    lines = split_long_segment(Segment(0, 10, text), _chars(text, step=0.2))
    assert lines[0].text == "今天天气真的很好，"


def test_pause_starts_new_line_even_for_short_segment():
    words = _chars("快跑", step=0.2) + _chars("等等我", step=0.2, start=2.0)
    lines = split_long_segment(Segment(0, 2.6, "快跑等等我"), words)
    assert [l.text for l in lines] == ["快跑", "等等我"]
    assert lines[1].start == 2.0


def test_short_segment_without_pause_unchanged():
    words = [Word(0, 0.5, " Hey,"), Word(0.5, 1.0, " look!")]
    assert split_long_segment(Segment(0, 2, " Hey, look! "), words) == [Segment(0, 2, "Hey, look!")]


# ---------- dấu câu ----------
def test_zh_style_removes_soft_punctuation_keeps_question_marks():
    assert zh_subtitle_style("你好，我是小明。") == "你好 我是小明"
    assert zh_subtitle_style("真的吗？太好了！") == "真的吗？太好了！"
    assert zh_subtitle_style("一、二、三") == "一 二 三"


def test_finalize_applies_zh_style_only_to_chinese():
    out = finalize([Segment(0, 2, "Hello, world."), Segment(3, 5, "你好，世界。")], "en")
    assert out[0].text == "Hello, world." and out[1].text == "你好，世界。"
    out = finalize([Segment(0, 2, "你好，世界。")], "zh")
    assert out[0].text == "你好 世界"


# ---------- thời lượng ----------
def test_short_lines_extended_without_overlap():
    segs = [Segment(0, 0.3, "Hey!"), Segment(0.6, 0.8, "Run!"), Segment(5, 7, "It's snowing!"),
            Segment(9, 9.2, "Ow!")]
    out = fix_timing(segs)
    assert out[0].end == 0.6 - MIN_GAP_SECONDS   # nhường dòng sau, chừa khoảng nghỉ
    assert out[1].end == 1.6                     # đủ 1 giây
    assert out[2].end == 7                       # đã đủ dài
    assert out[3].end == 10.0
    assert [s.text for s in out] == [s.text for s in segs]


def test_long_chinese_line_gets_reading_time():
    out = fix_timing([Segment(0, 0.5, "这是一句有十八个字的很长很长的中文句子")])
    assert out[0].end >= 2.0  # 18 chữ / 9 chữ mỗi giây


def test_overlapping_input_is_fixed():
    out = fix_timing([Segment(0, 3, "第一句"), Segment(2, 4, "第二句")])
    assert out[0].end <= out[1].start - MIN_GAP_SECONDS + 1e-9
    assert check_quality(out) == []


def test_duplicates_merged():
    out = merge_adjacent_duplicates([Segment(0, 1, "好"), Segment(1.2, 2, "好"), Segment(5, 6, "好")])
    assert out == [Segment(0, 2, "好"), Segment(5, 6, "好")]


# ---------- tự kiểm tra ----------
def test_check_quality_flags_problems():
    segs = [Segment(0, 2, "好"), Segment(1, 1.2, "这是一句非常非常快的中文字幕内容"), Segment(3, 3, "x")]
    warnings = check_quality(segs)
    assert any("Dòng 1: chồng" in w for w in warnings)
    assert any("Dòng 2: hiện quá nhanh" in w for w in warnings)
    assert any(w.startswith("Dòng 3") for w in warnings)


def test_flash_line_merged_into_next():
    from app.services.subtitle_format import merge_too_short
    out = finalize([Segment(169.92, 170.12, "耶"), Segment(170.1, 171.96, "你大爷")], "zh")
    assert [s.text for s in out] == ["耶 你大爷"]
    assert check_quality(out) == []
    # không gộp khi dòng sau đến đủ muộn
    assert len(merge_too_short([Segment(0, 1, "耶"), Segment(1.2, 2, "你大爷")])) == 2
