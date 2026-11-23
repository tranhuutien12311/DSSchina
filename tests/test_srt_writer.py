from app.services.srt_writer import Segment, format_timestamp, parse_srt, to_srt, write_srt


def test_parse_roundtrip_and_messy_input():
    segs = [Segment(0, 1.5, "你好"), Segment(3.25, 4, "dòng 2")]
    assert parse_srt(to_srt(segs)) == segs
    messy = "﻿7\r\n00:00:01.000 --> 00:00:02,500\r\nhai\r\ndòng\r\n\r\n\r\nrác\r\n\r\n9\n00:00:03,000 --> 00:00:04,000\n\n"
    assert parse_srt(messy) == [Segment(1, 2.5, "hai dòng")]


def test_format_timestamp():
    assert format_timestamp(0) == "00:00:00,000"
    assert format_timestamp(3723.456) == "01:02:03,456"
    assert format_timestamp(-1) == "00:00:00,000"


def test_to_srt_skips_empty_and_renumbers():
    srt = to_srt([Segment(0, 1.5, " 你好 "), Segment(2, 3, "  "), Segment(3, 4.25, "世界")])
    assert srt == (
        "1\n00:00:00,000 --> 00:00:01,500\n你好\n\n"
        "2\n00:00:03,000 --> 00:00:04,250\n世界\n"
    )


def test_write_srt_utf8_bom(tmp_path):
    path = write_srt([Segment(0, 1, "Xin chào")], tmp_path / "a.vi.srt")
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert "Xin chào" in path.read_text(encoding="utf-8-sig")
