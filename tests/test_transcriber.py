from app.services.transcriber import choose_model


def test_rtx3060_uses_large_v3_fp16():
    m = choose_model(1, 12288)
    assert (m.name, m.device, m.compute_type) == ("large-v3", "cuda", "float16")
    assert m.repo_id == "Systran/faster-whisper-large-v3"


def test_small_gpu_uses_int8():
    assert choose_model(1, 6000).compute_type == "int8_float16"
    assert choose_model(1, 3000).name == "medium"


def test_no_gpu_uses_cpu():
    assert choose_model(0, None).device == "cpu"
