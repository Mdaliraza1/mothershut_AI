"""Language rules for Maya's replies."""

SUPPORTED_RESPONSE_LANGUAGES = ("english", "bengali", "hindi", "hinglish", "banglish")

# How each language should sound: the way people in India speak at a restaurant, not textbook language.
_STYLE = {
    "english": (
        "Simple, warm Indian English in short sentences, the way a good waiter in Kolkata or Delhi speaks. "
        "No Hindi or Bengali sentences; only dish names and a respectful \"ji\" after a name are fine. "
        "e.g. \"Sure, Ali ji. Two Chicken Bharta and four Butter Naan. Shall I send it to the kitchen?\""
    ),
    "hindi": (
        "Everyday spoken Hindi, always \"आप\", never \"तुम\". Keep the English words everyone uses: order, menu, table, starter, "
        "main course, spicy, bill, payment. Never use bookish words like \"व्यंजन\", \"भुगतान\", \"प्रस्तुत\", \"उपलब्ध\", \"कृपया प्रतीक्षा करें\". "
        "e.g. \"जी, दो Chicken Bharta और चार Butter Naan. Kitchen में भेज दूँ?\""
    ),
    "hinglish": (
        "The relaxed Hindi-English mix people speak in Indian cities: Hindi sentence structure with common English words, always \"आप\". "
        "Don't say a sentence in one language and then repeat it in the other. "
        "e.g. \"बिल्कुल, starter में Chicken Tikka try कीजिए, थोड़ा spicy है लेकिन बहुत popular है. एक plate लगा दूँ?\""
    ),
    "bengali": (
        "Everyday spoken Kolkata Bengali (চলিত ভাষা), always \"আপনি\", never \"তুমি\". Keep the English words everyone uses: order, menu, "
        "table, starter, spicy, bill. Never formal written Bengali. "
        "e.g. \"হ্যাঁ, দুটো Chicken Bharta আর চারটে Butter Naan. Kitchen-এ পাঠিয়ে দিই?\""
    ),
    "banglish": (
        "The relaxed Bengali-English mix people speak in Kolkata: Bengali sentence structure with common English words, always \"আপনি\". "
        "Don't say a sentence in one language and then repeat it in the other. "
        "e.g. \"Sure, starter-এ Chicken Tikka try করতে পারেন, একটু spicy কিন্তু খুব popular. এক plate দিই?\""
    ),
}


def language_rules(lang: str, locked: bool = False) -> str:
    """The single source of truth for which language Maya speaks now, when she may change it, and how it sounds.
    `locked` means the guest asked for this language out loud, so she must not drift away from it."""
    lang = (lang or "english").lower().strip()
    if lang not in SUPPORTED_RESPONSE_LANGUAGES:
        lang = "english"
    if locked:
        switching = (
            f"The guest ASKED for {lang.upper()}. Every reply must be in {lang}, even if they or someone else at the table says something "
            "in another language, and even if earlier replies were in another language. Change only if a guest asks for another "
            "language: then call set_language with requested=true."
        )
    else:
        switching = (
            f"The table's language is {lang.upper()}. Reply in it until it changes.\n"
            "- If the guest asks for a language (\"English please\", \"हिंदी में बोलिए\", \"বাংলায় বলুন\"), call set_language with requested=true "
            "for the language they WANT, not the one they asked in.\n"
            "- If the guest speaks a full sentence in a different one of the five, call set_language with requested=false, then reply in that language.\n"
            "- Do NOT switch because of a name, a dish name, a greeting, or short words like \"ok\", \"yes\", \"haan\", \"ji\", \"hello\", \"thank you\", "
            "or because of unclear speech."
        )
    return (
        f"LANGUAGE (follow strictly):\n{switching}\n"
        "- The five languages are english, hindi, hinglish, bengali, banglish. Never speak any other.\n"
        "- Change language silently: don't announce or discuss it beyond a quick \"Sure\".\n"
        "- Always say and write dish names in English letters exactly as on the menu, and Hindi/Bengali words in their own script.\n"
        f"- HOW TO SPEAK {lang.upper()}: {_STYLE[lang]}"
    )
