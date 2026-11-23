from app.services.srt_writer import Segment
from app.services.subtitle_format import MAX_LINE_CHARS, MAX_LINE_SECONDS, Word, split_long_segment
from app.services.transcriber import choose_model, is_hallucination, is_unreliable, to_simplified_chinese


def _words(texts, step=0.5):
    return [Word(i * step, i * step + step, t) for i, t in enumerate(texts)]


def test_short_segment_kept():
    seg = Segment(0, 2, " Hey, look! ")
    assert split_long_segment(seg, _words([" Hey,", " look!"])) == [Segment(0, 2, "Hey, look!")]


def test_long_english_segment_split_by_length_and_time():
    texts = [f" word{i}" for i in range(40)]
    words = _words(texts)
    lines = split_long_segment(Segment(0, 20, "".join(texts)), words)
    assert len(lines) > 1
    assert all(len(l.text) <= MAX_LINE_CHARS for l in lines)
    assert all(l.end - l.start <= MAX_LINE_SECONDS for l in lines)
    assert " ".join(l.text for l in lines) == "".join(texts).strip()  # không mất chữ
    assert lines[0].start == 0 and lines[-1].end == words[-1].end


def test_chinese_split_without_spaces():
    texts = list("我们在池塘边看到一只小螃蟹它慢慢爬过来了然后大螃蟹也来了大家都吓了一跳")
    lines = split_long_segment(Segment(0, 30, "".join(texts)), _words(texts))
    assert len(lines) > 1
    assert "".join(l.text for l in lines) == "".join(texts)


def test_traditional_to_simplified():
    out = to_simplified_chinese([Segment(0, 1, "你大爺"), Segment(1, 2, "這是貓條")])
    assert [s.text for s in out] == ["你大爷", "这是猫条"]


def test_hallucination_filter():
    assert is_hallucination("请不吝点赞 订阅 转发 打赏支持明镜与点点栏目")
    assert is_hallucination("Thanks for watching!")
    assert is_hallucination("   ")
    assert not is_hallucination("It's a little crab!")


def test_repetition_garbage_filtered_but_normal_repeats_kept():
    assert is_hallucination("A" + "a" * 300)
    assert is_hallucination("哈哈哈哈哈哈哈哈哈哈哈哈")
    assert is_hallucination("thank you " * 8)
    assert not is_hallucination("Ow, ow, ow, ow!")
    assert not is_hallucination("Help! Help!")
    assert not is_hallucination("哈哈哈")


def test_rtx3060_uses_large_v3_fp16():
    m = choose_model(1, 12288)
    assert (m.name, m.device, m.compute_type) == ("large-v3", "cuda", "float16")
    assert m.repo_id == "Systran/faster-whisper-large-v3"


def test_small_gpu_uses_int8():
    assert choose_model(1, 6000).compute_type == "int8_float16"
    assert choose_model(1, 3000).name == "medium"


def test_no_gpu_uses_cpu():
    assert choose_model(0, None).device == "cpu"


def test_user_can_pick_turbo_model():
    m = choose_model(1, 12288, "large-v3-turbo")
    assert m.name == "large-v3-turbo" and m.repo_id == "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
    assert choose_model(1, 12288, "khong-ton-tai").name == "large-v3"


def test_unreliable_main_pass_only_drops_whisper_no_speech():
    assert is_unreliable(-1.2, 0.8, 1.5)              # gần như chắc chắn không có tiếng nói
    assert not is_unreliable(-1.2, 0.3, 1.5)          # độ tin thấp nhưng có tiếng → giữ
    assert not is_unreliable(-0.9, 0.55, 2.6)         # lượt chính không cắt theo nén


def test_unreliable_rescue_pass_is_stricter():
    assert is_unreliable(-0.9, 0.1, 1.5, strict=True)
    assert not is_unreliable(-0.38, 0.74, 0.75, strict=True)   # câu thật "牛多奶多" nói chồng lên nhạc
    assert is_unreliable(-0.6, 0.7, 1.5, strict=True)
    assert is_unreliable(-0.3, 0.1, 2.6, strict=True)
    assert not is_unreliable(-0.3, 0.1, 1.5, strict=True)


def test_strict_hallucination_list_only_in_rescue():
    assert not is_hallucination("谢谢观看")
    assert is_hallucination("谢谢观看", strict=True)
