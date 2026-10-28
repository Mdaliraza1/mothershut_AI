"""Language rules for Maya's replies."""

SUPPORTED_RESPONSE_LANGUAGES = ("english", "bengali", "hindi", "hinglish", "banglish")


def _response_language_instruction(lang: str) -> str:
    """Instruction for GPT to respond in the given language or mix."""
    lang = (lang or "english").lower().strip()
    if lang not in SUPPORTED_RESPONSE_LANGUAGES:
        lang = "english"
    if lang == "english":
        return "ALWAYS respond in English only."
    if lang == "bengali":
        return "ALWAYS respond in Bengali (বাংলা) only. Write Bengali in Bengali script."
    if lang == "hindi":
        return "ALWAYS respond in Hindi (हिन्दी) only. Write Hindi in Devanagari script."
    if lang == "hinglish":
        return (
            "The user may mix Hindi and English (Hinglish). Respond in the SAME STYLE: mix Hindi (Devanagari) and English naturally. "
            "e.g. 'Bilkul, two plate Chicken Biryani confirm.' Keep it natural and conversational."
        )
    if lang == "banglish":
        return (
            "The user may mix Bengali and English (Banglish). Respond in the SAME STYLE: mix Bengali (বাংলা) and English naturally. "
            "Use Banglish for spoken_text. Keep it natural and conversational."
        )
    return "ALWAYS respond in English only."
