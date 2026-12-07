"""Các ngôn ngữ đích có trong mục "Dịch sang".

Danh sách bám theo các ngôn ngữ ElevenLabs lồng tiếng được (tài liệu "Which languages are
supported in dubbing", 2026-11) để file dịch nào cũng mang đi lồng tiếng được. Mã ngôn ngữ
(dùng trong tên file .vi.srt, .zh-TW.srt…) theo chuẩn BCP-47 mà ElevenLabs dùng.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str          # mã dùng trong tên file: tieu-de.vi.srt
    label: str         # tên tiếng Việt hiện trên giao diện
    native: str        # tên bản địa, giúp nhận ra nhanh
    english_name: str  # dùng trong câu lệnh gửi AI
    google_code: str   # mã của Google Dịch
    cjk: bool = False  # chữ Trung/Nhật/Hàn: tính độ dài dòng theo số chữ, đọc chậm hơn
    popular: bool = False  # ghim lên đầu danh sách chọn

    @property
    def display(self) -> str:
        return self.label if self.native == self.label else f"{self.label} — {self.native}"


TARGET_LANGUAGES: tuple[Language, ...] = (
    # ---- hay dùng (ghim đầu danh sách) ----
    Language("vi", "Tiếng Việt", "Tiếng Việt", "Vietnamese", "vi", popular=True),
    Language("en", "Tiếng Anh", "English", "English", "en", popular=True),
    Language("zh", "Tiếng Trung (giản thể)", "简体中文", "Simplified Chinese", "zh-CN", cjk=True, popular=True),
    Language("zh-TW", "Tiếng Trung (phồn thể)", "繁體中文", "Traditional Chinese (Taiwan)", "zh-TW",
             cjk=True, popular=True),
    Language("ja", "Tiếng Nhật", "日本語", "Japanese", "ja", cjk=True, popular=True),
    Language("ko", "Tiếng Hàn", "한국어", "Korean", "ko", cjk=True, popular=True),
    Language("th", "Tiếng Thái", "ไทย", "Thai", "th", popular=True),
    Language("id", "Tiếng Indonesia", "Bahasa Indonesia", "Indonesian", "id", popular=True),
    # ---- Đông Nam Á / châu Á ----
    Language("ms", "Tiếng Mã Lai", "Bahasa Melayu", "Malay", "ms"),
    Language("fil", "Tiếng Philippines", "Filipino", "Filipino", "tl"),
    Language("hi", "Tiếng Hindi", "हिन्दी", "Hindi", "hi"),
    Language("ta", "Tiếng Tamil", "தமிழ்", "Tamil", "ta"),
    Language("ar", "Tiếng Ả Rập", "العربية", "Arabic", "ar"),
    Language("tr", "Tiếng Thổ Nhĩ Kỳ", "Türkçe", "Turkish", "tr"),
    # ---- châu Âu / châu Mỹ ----
    Language("es", "Tiếng Tây Ban Nha", "Español", "Spanish", "es"),
    Language("pt", "Tiếng Bồ Đào Nha", "Português", "Portuguese", "pt"),
    Language("fr", "Tiếng Pháp", "Français", "French", "fr"),
    Language("de", "Tiếng Đức", "Deutsch", "German", "de"),
    Language("it", "Tiếng Ý", "Italiano", "Italian", "it"),
    Language("ru", "Tiếng Nga", "Русский", "Russian", "ru"),
    Language("uk", "Tiếng Ukraina", "Українська", "Ukrainian", "uk"),
    Language("pl", "Tiếng Ba Lan", "Polski", "Polish", "pl"),
    Language("nl", "Tiếng Hà Lan", "Nederlands", "Dutch", "nl"),
    Language("sv", "Tiếng Thụy Điển", "Svenska", "Swedish", "sv"),
    Language("da", "Tiếng Đan Mạch", "Dansk", "Danish", "da"),
    Language("no", "Tiếng Na Uy", "Norsk", "Norwegian", "no"),
    Language("fi", "Tiếng Phần Lan", "Suomi", "Finnish", "fi"),
    Language("cs", "Tiếng Séc", "Čeština", "Czech", "cs"),
    Language("sk", "Tiếng Slovakia", "Slovenčina", "Slovak", "sk"),
    Language("el", "Tiếng Hy Lạp", "Ελληνικά", "Greek", "el"),
    Language("ro", "Tiếng Rumani", "Română", "Romanian", "ro"),
    Language("hu", "Tiếng Hungary", "Magyar", "Hungarian", "hu"),
    Language("bg", "Tiếng Bulgaria", "Български", "Bulgarian", "bg"),
    Language("hr", "Tiếng Croatia", "Hrvatski", "Croatian", "hr"),
)
_BY_CODE = {lang.code: lang for lang in TARGET_LANGUAGES}

# Tên một số ngôn ngữ nguồn hay gặp (mã của Whisper) để ghi vào câu lệnh cho AI
_SOURCE_NAMES = {
    "zh": "Chinese", "en": "English", "ja": "Japanese", "ko": "Korean", "vi": "Vietnamese",
    "th": "Thai", "id": "Indonesian", "yue": "Cantonese", "fr": "French", "es": "Spanish",
    "de": "German", "ru": "Russian", "pt": "Portuguese",
}
DEFAULT_TARGETS = ("vi",)


def get(code: str) -> Language | None:
    return _BY_CODE.get(code)


def is_target(code: str) -> bool:
    return code in _BY_CODE


def label(code: str) -> str:
    lang = _BY_CODE.get(code)
    return lang.label if lang else code


def ordered(codes) -> list[str]:
    """Sắp các mã theo thứ tự trong danh sách (để giao diện/tên file luôn ổn định)."""
    wanted = set(codes)
    return [lang.code for lang in TARGET_LANGUAGES if lang.code in wanted]


def source_name(code: str) -> str:
    """Tên tiếng Anh của ngôn ngữ nguồn; "auto"/không rõ → để AI tự nhận."""
    return _SOURCE_NAMES.get(code, "the original language (detect it yourself)")


def google_source_code(code: str) -> str:
    if code == "zh":
        return "zh-CN"
    return code if code in _SOURCE_NAMES else "auto"


def same_language(source: str, target: str) -> bool:
    # Whisper trả "zh" (đã đổi sang giản thể) → chỉ trùng với đích giản thể, vẫn dịch sang phồn thể
    return source == target or (source in ("zh", "yue") and target == "zh")
