"""Language and voice registry for VaniRead.

Includes all 22 Scheduled Languages of India, bonus regional Indian languages,
and major international languages with honest capability metadata.
"""

from __future__ import annotations

from typing import Any

# mode:
#   "native_neural"   -> Native edge-tts neural voice with exact WordBoundary timestamps
#   "native_gtts"     -> Native Google Translate TTS MP3 with proportional word timestamps
#   "script_neural"   -> Closely-matched edge-tts neural voice sharing the same script
#   "roman_neural"    -> Phonetic romanization spoken by Indian English neural voice, mapped to native script words
#   "audio_only"      -> Auto-translation unavailable via free API; supports reading uploaded text in matching script

LANGUAGES: list[dict[str, Any]] = [
    # --- 22 Scheduled Languages of India (alphabetical, popular ones pinned nicely in UI too) ---
    {
        "code": "kn",
        "name": "Kannada",
        "native": "ಕನ್ನಡ",
        "group": "indian",
        "scheduled": True,
        "popular": True,
        "rtl": False,
        "tx_code": "kn",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Studio-quality Kannada neural voices with exact word highlighting.",
        "font_class": "script-kn",
        "voices": [
            {"id": "kn-IN-SapnaNeural", "label": "Sapna", "gender": "Female"},
            {"id": "kn-IN-GaganNeural", "label": "Gagan", "gender": "Male"},
        ],
    },
    {
        "code": "hi",
        "name": "Hindi",
        "native": "हिन्दी",
        "group": "indian",
        "scheduled": True,
        "popular": True,
        "rtl": False,
        "tx_code": "hi",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Studio-quality Hindi neural voices with exact word highlighting.",
        "font_class": "script-deva",
        "voices": [
            {"id": "hi-IN-SwaraNeural", "label": "Swara", "gender": "Female"},
            {"id": "hi-IN-MadhurNeural", "label": "Madhur", "gender": "Male"},
        ],
    },
    {
        "code": "ta",
        "name": "Tamil",
        "native": "தமிழ்",
        "group": "indian",
        "scheduled": True,
        "popular": True,
        "rtl": False,
        "tx_code": "ta",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Studio-quality Tamil neural voices with exact word highlighting.",
        "font_class": "script-ta",
        "voices": [
            {"id": "ta-IN-PallaviNeural", "label": "Pallavi", "gender": "Female"},
            {"id": "ta-IN-ValluvarNeural", "label": "Valluvar", "gender": "Male"},
        ],
    },
    {
        "code": "te",
        "name": "Telugu",
        "native": "తెలుగు",
        "group": "indian",
        "scheduled": True,
        "popular": True,
        "rtl": False,
        "tx_code": "te",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Studio-quality Telugu neural voices with exact word highlighting.",
        "font_class": "script-te",
        "voices": [
            {"id": "te-IN-ShrutiNeural", "label": "Shruti", "gender": "Female"},
            {"id": "te-IN-MohanNeural", "label": "Mohan", "gender": "Male"},
        ],
    },
    {
        "code": "ml",
        "name": "Malayalam",
        "native": "മലയാളം",
        "group": "indian",
        "scheduled": True,
        "popular": True,
        "rtl": False,
        "tx_code": "ml",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Studio-quality Malayalam neural voices with exact word highlighting.",
        "font_class": "script-ml",
        "voices": [
            {"id": "ml-IN-SobhanaNeural", "label": "Sobhana", "gender": "Female"},
            {"id": "ml-IN-MidhunNeural", "label": "Midhun", "gender": "Male"},
        ],
    },
    {
        "code": "mr",
        "name": "Marathi",
        "native": "मराठी",
        "group": "indian",
        "scheduled": True,
        "popular": True,
        "rtl": False,
        "tx_code": "mr",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Studio-quality Marathi neural voices with exact word highlighting.",
        "font_class": "script-deva",
        "voices": [
            {"id": "mr-IN-AarohiNeural", "label": "Aarohi", "gender": "Female"},
            {"id": "mr-IN-ManoharNeural", "label": "Manohar", "gender": "Male"},
        ],
    },
    {
        "code": "bn",
        "name": "Bengali",
        "native": "বাংলা",
        "group": "indian",
        "scheduled": True,
        "popular": True,
        "rtl": False,
        "tx_code": "bn",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Studio-quality Bengali neural voices with exact word highlighting.",
        "font_class": "script-bn",
        "voices": [
            {"id": "bn-IN-TanishaaNeural", "label": "Tanishaa", "gender": "Female"},
            {"id": "bn-IN-BashkarNeural", "label": "Bashkar", "gender": "Male"},
        ],
    },
    {
        "code": "gu",
        "name": "Gujarati",
        "native": "ગુજરાતી",
        "group": "indian",
        "scheduled": True,
        "popular": True,
        "rtl": False,
        "tx_code": "gu",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Studio-quality Gujarati neural voices with exact word highlighting.",
        "font_class": "script-gu",
        "voices": [
            {"id": "gu-IN-DhwaniNeural", "label": "Dhwani", "gender": "Female"},
            {"id": "gu-IN-NiranjanNeural", "label": "Niranjan", "gender": "Male"},
        ],
    },
    {
        "code": "ur",
        "name": "Urdu",
        "native": "اردو",
        "group": "indian",
        "scheduled": True,
        "popular": False,
        "rtl": True,
        "tx_code": "ur",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Studio-quality Urdu neural voices with RTL layout and exact word highlighting.",
        "font_class": "script-ur",
        "voices": [
            {"id": "ur-IN-GulNeural", "label": "Gul", "gender": "Female"},
            {"id": "ur-IN-SalmanNeural", "label": "Salman", "gender": "Male"},
        ],
    },
    {
        "code": "ne",
        "name": "Nepali",
        "native": "नेपाली",
        "group": "indian",
        "scheduled": True,
        "popular": False,
        "rtl": False,
        "tx_code": "ne",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Studio-quality Nepali neural voices with exact word highlighting.",
        "font_class": "script-deva",
        "voices": [
            {"id": "ne-NP-HemkalaNeural", "label": "Hemkala", "gender": "Female"},
            {"id": "ne-NP-SagarNeural", "label": "Sagar", "gender": "Male"},
        ],
    },
    {
        "code": "pa",
        "name": "Punjabi",
        "native": "ਪੰਜਾਬੀ",
        "group": "indian",
        "scheduled": True,
        "popular": True,
        "rtl": False,
        "tx_code": "pa",
        "mode": "native_gtts",
        "badge": "Native Audio",
        "note": "Native Punjabi speech synthesis with word-synced highlighting.",
        "font_class": "script-pa",
        "voices": [
            {"id": "gtts-pa", "label": "Punjabi Standard", "gender": "Neutral"},
        ],
    },
    {
        "code": "as",
        "name": "Assamese",
        "native": "অসমীয়া",
        "group": "indian",
        "scheduled": True,
        "popular": False,
        "rtl": False,
        "tx_code": "as",
        "mode": "script_neural",
        "badge": "Eastern Nagari Voice",
        "note": "Native Assamese translation read by closely-matched Bengali neural voice.",
        "font_class": "script-bn",
        "voices": [
            {"id": "bn-IN-TanishaaNeural", "label": "Tanishaa (Matched)", "gender": "Female"},
            {"id": "bn-IN-BashkarNeural", "label": "Bashkar (Matched)", "gender": "Male"},
        ],
    },
    {
        "code": "or",
        "name": "Odia",
        "native": "ଓଡ଼ିଆ",
        "group": "indian",
        "scheduled": True,
        "popular": False,
        "rtl": False,
        "tx_code": "or",
        "mode": "roman_neural",
        "badge": "Phonetic Voice",
        "note": "Native Odia script displayed; spoken phonetically by Indian English neural voice.",
        "font_class": "script-or",
        "voices": [
            {"id": "en-IN-NeerjaNeural", "label": "Neerja (Phonetic)", "gender": "Female"},
            {"id": "en-IN-PrabhatNeural", "label": "Prabhat (Phonetic)", "gender": "Male"},
        ],
    },
    {
        "code": "sa",
        "name": "Sanskrit",
        "native": "संस्कृतम्",
        "group": "indian",
        "scheduled": True,
        "popular": False,
        "rtl": False,
        "tx_code": "sa",
        "mode": "script_neural",
        "badge": "Devanagari Voice",
        "note": "Native Sanskrit translation read by Devanagari neural voice with word sync.",
        "font_class": "script-deva",
        "voices": [
            {"id": "hi-IN-SwaraNeural", "label": "Swara (Devanagari)", "gender": "Female"},
            {"id": "hi-IN-MadhurNeural", "label": "Madhur (Devanagari)", "gender": "Male"},
        ],
    },
    {
        "code": "gom",
        "name": "Konkani",
        "native": "कोंकणी",
        "group": "indian",
        "scheduled": True,
        "popular": False,
        "rtl": False,
        "tx_code": "gom",
        "mode": "script_neural",
        "badge": "Devanagari Voice",
        "note": "Native Konkani translation read by closely-matched Marathi Devanagari neural voice.",
        "font_class": "script-deva",
        "voices": [
            {"id": "mr-IN-AarohiNeural", "label": "Aarohi (Matched)", "gender": "Female"},
            {"id": "mr-IN-ManoharNeural", "label": "Manohar (Matched)", "gender": "Male"},
        ],
    },
    {
        "code": "mai",
        "name": "Maithili",
        "native": "मैथिली",
        "group": "indian",
        "scheduled": True,
        "popular": False,
        "rtl": False,
        "tx_code": "mai",
        "mode": "script_neural",
        "badge": "Devanagari Voice",
        "note": "Native Maithili translation read by Devanagari neural voice.",
        "font_class": "script-deva",
        "voices": [
            {"id": "hi-IN-SwaraNeural", "label": "Swara (Devanagari)", "gender": "Female"},
            {"id": "hi-IN-MadhurNeural", "label": "Madhur (Devanagari)", "gender": "Male"},
        ],
    },
    {
        "code": "doi",
        "name": "Dogri",
        "native": "डोगरी",
        "group": "indian",
        "scheduled": True,
        "popular": False,
        "rtl": False,
        "tx_code": "doi",
        "mode": "script_neural",
        "badge": "Devanagari Voice",
        "note": "Native Dogri translation read by Devanagari neural voice.",
        "font_class": "script-deva",
        "voices": [
            {"id": "hi-IN-SwaraNeural", "label": "Swara (Devanagari)", "gender": "Female"},
            {"id": "hi-IN-MadhurNeural", "label": "Madhur (Devanagari)", "gender": "Male"},
        ],
    },
    {
        "code": "sd",
        "name": "Sindhi",
        "native": "سنڌي",
        "group": "indian",
        "scheduled": True,
        "popular": False,
        "rtl": True,
        "tx_code": "sd",
        "mode": "script_neural",
        "badge": "Matched Script Voice",
        "note": "Native Sindhi translation (RTL) read by matched Urdu neural voice.",
        "font_class": "script-ur",
        "voices": [
            {"id": "ur-IN-GulNeural", "label": "Gul (Matched)", "gender": "Female"},
            {"id": "ur-IN-SalmanNeural", "label": "Salman (Matched)", "gender": "Male"},
        ],
    },
    {
        "code": "mni-Mtei",
        "name": "Manipuri (Meitei)",
        "native": "ꯃꯤꯇꯩ ꯂꯣꯟ",
        "group": "indian",
        "scheduled": True,
        "popular": False,
        "rtl": False,
        "tx_code": "mni-Mtei",
        "mode": "roman_neural",
        "badge": "Phonetic Voice",
        "note": "Native Meitei script displayed; spoken phonetically by Indian English neural voice.",
        "font_class": "script-mtei",
        "voices": [
            {"id": "en-IN-NeerjaNeural", "label": "Neerja (Phonetic)", "gender": "Female"},
            {"id": "en-IN-PrabhatNeural", "label": "Prabhat (Phonetic)", "gender": "Male"},
        ],
    },
    {
        "code": "sat",
        "name": "Santali",
        "native": "ᱥᱟᱱᱛᱟᱲᱤ",
        "group": "indian",
        "scheduled": True,
        "popular": False,
        "rtl": False,
        "tx_code": "sat-Olck",
        "roman_tx_code": "sat-Latn",
        "mode": "roman_neural",
        "badge": "Phonetic Voice",
        "note": "Native Ol Chiki script displayed; spoken phonetically via Santali Latin transliteration.",
        "font_class": "script-sat",
        "voices": [
            {"id": "en-IN-NeerjaNeural", "label": "Neerja (Phonetic)", "gender": "Female"},
            {"id": "en-IN-PrabhatNeural", "label": "Prabhat (Phonetic)", "gender": "Male"},
        ],
    },
    {
        "code": "ks",
        "name": "Kashmiri",
        "native": "कॉशुर / کٲشُر",
        "group": "indian",
        "scheduled": True,
        "popular": False,
        "rtl": False,
        "tx_code": "ks",
        "tx_provider": "mymemory",
        "mode": "script_neural",
        "badge": "Beta Voice",
        "note": "Community translation via MyMemory; read by matched Devanagari/Urdu neural voice.",
        "font_class": "script-deva",
        "voices": [
            {"id": "hi-IN-SwaraNeural", "label": "Swara (Devanagari)", "gender": "Female"},
            {"id": "ur-IN-GulNeural", "label": "Gul (Perso-Arabic)", "gender": "Female"},
        ],
    },
    {
        "code": "brx",
        "name": "Bodo",
        "native": "बड़ो",
        "group": "indian",
        "scheduled": True,
        "popular": False,
        "rtl": False,
        "tx_code": None,
        "mode": "audio_only",
        "badge": "Read Original Only",
        "note": "Upload a Bodo (Devanagari) PDF to read aloud. Auto-translation from other languages is not yet available via free API.",
        "font_class": "script-deva",
        "voices": [
            {"id": "hi-IN-SwaraNeural", "label": "Swara (Devanagari)", "gender": "Female"},
            {"id": "hi-IN-MadhurNeural", "label": "Madhur (Devanagari)", "gender": "Male"},
        ],
    },

    # --- Bonus Regional Indian Languages ---
    {
        "code": "bho",
        "name": "Bhojpuri",
        "native": "भोजपुरी",
        "group": "regional",
        "scheduled": False,
        "popular": False,
        "rtl": False,
        "tx_code": "bho",
        "mode": "script_neural",
        "badge": "Devanagari Voice",
        "note": "Native Bhojpuri translation read by Devanagari neural voice.",
        "font_class": "script-deva",
        "voices": [
            {"id": "hi-IN-SwaraNeural", "label": "Swara (Devanagari)", "gender": "Female"},
            {"id": "hi-IN-MadhurNeural", "label": "Madhur (Devanagari)", "gender": "Male"},
        ],
    },
    {
        "code": "awa",
        "name": "Awadhi",
        "native": "अवधी",
        "group": "regional",
        "scheduled": False,
        "popular": False,
        "rtl": False,
        "tx_code": "awa",
        "mode": "script_neural",
        "badge": "Devanagari Voice",
        "note": "Native Awadhi translation read by Devanagari neural voice.",
        "font_class": "script-deva",
        "voices": [
            {"id": "hi-IN-SwaraNeural", "label": "Swara (Devanagari)", "gender": "Female"},
            {"id": "hi-IN-MadhurNeural", "label": "Madhur (Devanagari)", "gender": "Male"},
        ],
    },
    {
        "code": "lus",
        "name": "Mizo",
        "native": "Mizo ṭawng",
        "group": "regional",
        "scheduled": False,
        "popular": False,
        "rtl": False,
        "tx_code": "lus",
        "mode": "script_neural",
        "badge": "Neural Voice",
        "note": "Native Mizo translation read by Indian English neural voice.",
        "font_class": "script-latin",
        "voices": [
            {"id": "en-IN-NeerjaNeural", "label": "Neerja", "gender": "Female"},
            {"id": "en-IN-PrabhatNeural", "label": "Prabhat", "gender": "Male"},
        ],
    },

    # --- English & Major World Languages ---
    {
        "code": "en-IN",
        "name": "English (India)",
        "native": "English",
        "group": "global",
        "scheduled": False,
        "popular": True,
        "rtl": False,
        "tx_code": "en",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Natural Indian English neural voices with exact word highlighting.",
        "font_class": "script-latin",
        "voices": [
            {"id": "en-IN-NeerjaExpressiveNeural", "label": "Neerja (Expressive)", "gender": "Female"},
            {"id": "en-IN-NeerjaNeural", "label": "Neerja", "gender": "Female"},
            {"id": "en-IN-PrabhatNeural", "label": "Prabhat", "gender": "Male"},
        ],
    },
    {
        "code": "en-US",
        "name": "English (US)",
        "native": "English (US)",
        "group": "global",
        "scheduled": False,
        "popular": False,
        "rtl": False,
        "tx_code": "en",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Natural US English neural voices.",
        "font_class": "script-latin",
        "voices": [
            {"id": "en-US-AriaNeural", "label": "Aria", "gender": "Female"},
            {"id": "en-US-GuyNeural", "label": "Guy", "gender": "Male"},
        ],
    },
    {
        "code": "en-GB",
        "name": "English (UK)",
        "native": "English (UK)",
        "group": "global",
        "scheduled": False,
        "popular": False,
        "rtl": False,
        "tx_code": "en",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Natural British English neural voices.",
        "font_class": "script-latin",
        "voices": [
            {"id": "en-GB-SoniaNeural", "label": "Sonia", "gender": "Female"},
            {"id": "en-GB-RyanNeural", "label": "Ryan", "gender": "Male"},
        ],
    },
    {
        "code": "es",
        "name": "Spanish",
        "native": "Español",
        "group": "global",
        "scheduled": False,
        "popular": False,
        "rtl": False,
        "tx_code": "es",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Native Spanish neural voices.",
        "font_class": "script-latin",
        "voices": [
            {"id": "es-ES-ElviraNeural", "label": "Elvira", "gender": "Female"},
            {"id": "es-ES-AlvaroNeural", "label": "Alvaro", "gender": "Male"},
        ],
    },
    {
        "code": "fr",
        "name": "French",
        "native": "Français",
        "group": "global",
        "scheduled": False,
        "popular": False,
        "rtl": False,
        "tx_code": "fr",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Native French neural voices.",
        "font_class": "script-latin",
        "voices": [
            {"id": "fr-FR-DeniseNeural", "label": "Denise", "gender": "Female"},
            {"id": "fr-FR-HenriNeural", "label": "Henri", "gender": "Male"},
        ],
    },
    {
        "code": "de",
        "name": "German",
        "native": "Deutsch",
        "group": "global",
        "scheduled": False,
        "popular": False,
        "rtl": False,
        "tx_code": "de",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Native German neural voices.",
        "font_class": "script-latin",
        "voices": [
            {"id": "de-DE-KatjaNeural", "label": "Katja", "gender": "Female"},
            {"id": "de-DE-ConradNeural", "label": "Conrad", "gender": "Male"},
        ],
    },
    {
        "code": "pt",
        "name": "Portuguese",
        "native": "Português",
        "group": "global",
        "scheduled": False,
        "popular": False,
        "rtl": False,
        "tx_code": "pt",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Native Portuguese neural voices.",
        "font_class": "script-latin",
        "voices": [
            {"id": "pt-BR-FranciscaNeural", "label": "Francisca", "gender": "Female"},
            {"id": "pt-BR-AntonioNeural", "label": "Antonio", "gender": "Male"},
        ],
    },
    {
        "code": "ru",
        "name": "Russian",
        "native": "Русский",
        "group": "global",
        "scheduled": False,
        "popular": False,
        "rtl": False,
        "tx_code": "ru",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Native Russian neural voices.",
        "font_class": "script-latin",
        "voices": [
            {"id": "ru-RU-SvetlanaNeural", "label": "Svetlana", "gender": "Female"},
            {"id": "ru-RU-DmitryNeural", "label": "Dmitry", "gender": "Male"},
        ],
    },
    {
        "code": "ar",
        "name": "Arabic",
        "native": "العربية",
        "group": "global",
        "scheduled": False,
        "popular": False,
        "rtl": True,
        "tx_code": "ar",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Native Arabic neural voices with RTL layout.",
        "font_class": "script-ur",
        "voices": [
            {"id": "ar-SA-ZariyahNeural", "label": "Zariyah", "gender": "Female"},
            {"id": "ar-SA-HamedNeural", "label": "Hamed", "gender": "Male"},
        ],
    },
    {
        "code": "zh-CN",
        "name": "Chinese (Mandarin)",
        "native": "中文",
        "group": "global",
        "scheduled": False,
        "popular": False,
        "rtl": False,
        "tx_code": "zh-CN",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Native Mandarin Chinese neural voices.",
        "font_class": "script-latin",
        "voices": [
            {"id": "zh-CN-XiaoxiaoNeural", "label": "Xiaoxiao", "gender": "Female"},
            {"id": "zh-CN-YunxiNeural", "label": "Yunxi", "gender": "Male"},
        ],
    },
    {
        "code": "ja",
        "name": "Japanese",
        "native": "日本語",
        "group": "global",
        "scheduled": False,
        "popular": False,
        "rtl": False,
        "tx_code": "ja",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Native Japanese neural voices.",
        "font_class": "script-latin",
        "voices": [
            {"id": "ja-JP-NanamiNeural", "label": "Nanami", "gender": "Female"},
            {"id": "ja-JP-KeitaNeural", "label": "Keita", "gender": "Male"},
        ],
    },
    {
        "code": "ko",
        "name": "Korean",
        "native": "한국어",
        "group": "global",
        "scheduled": False,
        "popular": False,
        "rtl": False,
        "tx_code": "ko",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Native Korean neural voices.",
        "font_class": "script-latin",
        "voices": [
            {"id": "ko-KR-SunHiNeural", "label": "SunHi", "gender": "Female"},
            {"id": "ko-KR-InJoonNeural", "label": "InJoon", "gender": "Male"},
        ],
    },
    {
        "code": "it",
        "name": "Italian",
        "native": "Italiano",
        "group": "global",
        "scheduled": False,
        "popular": False,
        "rtl": False,
        "tx_code": "it",
        "mode": "native_neural",
        "badge": "Neural Voice",
        "note": "Native Italian neural voices.",
        "font_class": "script-latin",
        "voices": [
            {"id": "it-IT-ElsaNeural", "label": "Elsa", "gender": "Female"},
            {"id": "it-IT-DiegoNeural", "label": "Diego", "gender": "Male"},
        ],
    },
]

LANGUAGE_MAP: dict[str, dict[str, Any]] = {lang["code"]: lang for lang in LANGUAGES}


def get_language(code: str) -> dict[str, Any]:
    if code in LANGUAGE_MAP:
        return LANGUAGE_MAP[code]
    # Try matching base code like 'en' -> 'en-IN'
    if code == "en":
        return LANGUAGE_MAP["en-IN"]
    for lang in LANGUAGES:
        if lang["tx_code"] == code:
            return lang
    raise ValueError(f"Unsupported language code: {code}")


def detect_script_language(text: str) -> tuple[str, str]:
    """Fast heuristic script detection returning (code, friendly_name)."""
    counts: dict[str, int] = {}
    for ch in text[:4000]:
        cp = ord(ch)
        if 0x0C80 <= cp <= 0x0CFF:
            counts["kn"] = counts.get("kn", 0) + 1
        elif 0x0900 <= cp <= 0x097F:
            counts["hi"] = counts.get("hi", 0) + 1
        elif 0x0B80 <= cp <= 0x0BFF:
            counts["ta"] = counts.get("ta", 0) + 1
        elif 0x0C00 <= cp <= 0x0C7F:
            counts["te"] = counts.get("te", 0) + 1
        elif 0x0D00 <= cp <= 0x0D7F:
            counts["ml"] = counts.get("ml", 0) + 1
        elif 0x0980 <= cp <= 0x09FF:
            counts["bn"] = counts.get("bn", 0) + 1
        elif 0x0A80 <= cp <= 0x0AFF:
            counts["gu"] = counts.get("gu", 0) + 1
        elif 0x0A00 <= cp <= 0x0A7F:
            counts["pa"] = counts.get("pa", 0) + 1
        elif 0x0B00 <= cp <= 0x0B7F:
            counts["or"] = counts.get("or", 0) + 1
        elif 0x0600 <= cp <= 0x06FF:
            counts["ur"] = counts.get("ur", 0) + 1
        elif 0x1C50 <= cp <= 0x1C7F:
            counts["sat"] = counts.get("sat", 0) + 1
        elif 0xABC0 <= cp <= 0xABFF:
            counts["mni-Mtei"] = counts.get("mni-Mtei", 0) + 1
        elif 0x4E00 <= cp <= 0x9FFF:
            counts["zh-CN"] = counts.get("zh-CN", 0) + 1
        elif 0x3040 <= cp <= 0x30FF:
            counts["ja"] = counts.get("ja", 0) + 1
        elif 0xAC00 <= cp <= 0xD7AF:
            counts["ko"] = counts.get("ko", 0) + 1
        elif 0x0400 <= cp <= 0x04FF:
            counts["ru"] = counts.get("ru", 0) + 1
        elif ("a" <= ch <= "z") or ("A" <= ch <= "Z"):
            counts["en"] = counts.get("en", 0) + 1

    if not counts:
        return "en", "English"
    top_code = max(counts, key=counts.get)
    names = {
        "kn": "Kannada",
        "hi": "Hindi / Devanagari",
        "ta": "Tamil",
        "te": "Telugu",
        "ml": "Malayalam",
        "bn": "Bengali / Assamese",
        "gu": "Gujarati",
        "pa": "Punjabi",
        "or": "Odia",
        "ur": "Urdu / Arabic",
        "sat": "Santali",
        "mni-Mtei": "Manipuri (Meitei)",
        "zh-CN": "Chinese",
        "ja": "Japanese",
        "ko": "Korean",
        "ru": "Russian",
        "en": "English / Latin",
    }
    return top_code, names.get(top_code, top_code)
