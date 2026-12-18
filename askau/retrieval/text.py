"""Tokenisation, Hindi/Hinglish glossary and typo correction for lexical search."""
from __future__ import annotations

import re

TOKEN_RE = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?|[\u0900-\u097F]+", re.I)

STOP_EN = set("""a an the of to in on for and or is are was were be been am i me my we our you your it its
this that these those with by at from as do does did can could should would will shall may might
what which who whom whose how when where why please tell about want need know give get any some
have has had there here so if then than also just very much more most into out up down over""".split())
STOP_HI = set("""ka ki ke ko hai hain tha thi the kya kaise kab kahan kyu kyun mujhe mera meri mere hum
humko aap aapka apna apni se me mein par aur ya bhi to toh na nahi ek koi kuch kar karna karne karo
batao bataiye bata chahiye chahta chahti hoga hogi kitna kitni kitne wala wali wale ho raha rahi rahe
का की के को है हैं था थी थे क्या कैसे कब कहाँ कहां क्यों मुझे मेरा मेरी मेरे हम आप आपका अपना से में पर
और या भी तो नहीं एक कोई कुछ करना करने बताओ बताइए चाहिए कितना कितनी कितने वाला वाली वाले हो""".split())

# Romanised Hindi / Hinglish and Devanagari banking terms -> English search terms.
GLOSSARY = {
    # accounts
    "khata": "account", "khaata": "account", "khate": "account", "acount": "account", "accnt": "account",
    "bachat": "savings", "bachaat": "savings", "chalu": "current", "vetan": "salary", "tankhwah": "salary",
    "khatā": "account", "खाता": "account", "खाते": "account", "बचत": "savings", "चालू": "current",
    "वेतन": "salary", "सैलरी": "salary", "अकाउंट": "account", "सेविंग": "savings", "सेविंग्स": "savings",
    # interest / rates / deposits
    "byaj": "interest", "byaaj": "interest", "biyaj": "interest", "dar": "rate", "daren": "rates",
    "brokerage": "brokerage", "ब्याज": "interest", "दर": "rate", "दरें": "rates", "jama": "deposit",
    "जमा": "deposit", "sawadhi": "fixed", "सावधि": "fixed", "एफडी": "fd", "आरडी": "rd",
    "fd": "fixed deposit fd", "rd": "recurring deposit rd",
    # loans
    "karz": "loan", "karza": "loan", "karj": "loan", "rin": "loan", "lon": "loan", "ऋण": "loan",
    "लोन": "loan", "कर्ज": "loan", "कर्ज़": "loan", "ghar": "home", "makaan": "home", "घर": "home",
    "मकान": "home", "gaadi": "vehicle car", "gadi": "vehicle car", "गाड़ी": "vehicle car", "sona": "gold",
    "सोना": "gold", "गोल्ड": "gold", "emi": "emi", "किस्त": "emi", "kist": "emi", "kisht": "emi",
    # charges / documents / actions
    "shulk": "charges fee", "शुल्क": "charges fee", "charge": "charges", "fees": "fee", "chaarj": "charges",
    "चार्ज": "charges", "dastavez": "documents", "dastavej": "documents", "kagaz": "documents",
    "kagzat": "documents", "दस्तावेज": "documents", "दस्तावेज़": "documents", "कागज": "documents",
    "kholna": "open", "kholne": "open", "khole": "open", "kholu": "open", "khulwana": "open",
    "खोलना": "open", "खोलने": "open", "खोलें": "open", "band": "close", "बंद": "close",
    "nikalna": "withdraw", "nikasi": "withdrawal", "निकासी": "withdrawal", "transfer": "transfer",
    "patrata": "eligibility", "yogyata": "eligibility", "योग्यता": "eligibility", "पात्रता": "eligibility",
    "nyuntam": "minimum", "minimam": "minimum", "न्यूनतम": "minimum", "shesh": "balance", "शेष": "balance",
    "बैलेंस": "balance", "balence": "balance", "kaarḍ": "card", "कार्ड": "card", "क्रेडिट": "credit",
    "डेबिट": "debit", "lockar": "locker", "लॉकर": "locker", "bima": "insurance", "बीमा": "insurance",
    "shikayat": "complaint", "शिकायत": "complaint", "varishth": "senior citizen", "वरिष्ठ": "senior citizen",
    "buzurg": "senior citizen", "nagrik": "citizen", "naya": "new", "नया": "new", "mahila": "women",
    "महिला": "women", "bacche": "kids minor", "बच्चे": "kids minor", "naukri": "job salary",
    "bank": "bank", "बैंक": "bank", "byaj dar": "interest rate", "nri": "nri", "एनआरआई": "nri",
    "dhokha": "fraud scam", "धोखा": "fraud scam", "fraud": "fraud", "thagi": "fraud scam", "ठगी": "fraud scam",
    "shakha": "branch", "शाखा": "branch", "samay": "timings", "samaya": "timings",
}


def light_stem(t: str) -> str:
    if t.isascii() and len(t) > 4:
        for suf in ("ies", "es", "s"):
            if t.endswith(suf) and not t.endswith("ss"):
                return t[: -len(suf)] + ("y" if suf == "ies" else "")
    return t


def tokenize(text: str) -> list[str]:
    toks = [t.lower() for t in TOKEN_RE.findall(text)]
    return [light_stem(t) for t in toks if t not in STOP_EN and t not in STOP_HI]


def glossary_expand(query: str) -> str:
    """Appends English equivalents for Hindi/Hinglish terms; never removes the original words."""
    words = [w.lower() for w in TOKEN_RE.findall(query)]
    extra = []
    for i, w in enumerate(words):
        if w in GLOSSARY:
            extra.append(GLOSSARY[w])
        if i + 1 < len(words) and f"{w} {words[i+1]}" in GLOSSARY:
            extra.append(GLOSSARY[f"{w} {words[i+1]}"])
    return query if not extra else query + " " + " ".join(dict.fromkeys(extra))


# Hindi stopwords that are also common English words: not evidence of Hindi on their own
AMBIGUOUS = {"me", "to", "the", "ho", "na", "bhi", "par", "ya", "hum", "aur"}
STOP_HI_STRONG = STOP_HI - AMBIGUOUS

# glossary keys that are English words or English typos, not evidence of Hindi
NOT_HINDI = {"lon", "acount", "accnt", "fd", "rd", "emi", "charge", "fees", "bank", "nri", "fraud", "transfer",
             "brokerage", "balence", "lockar", "minimam", "band", "dar", "rin", "naya"}


def is_hinglish_or_hindi(query: str) -> str:
    if re.search(r"[\u0900-\u097F]", query):
        return "hi"
    words = [w.lower() for w in TOKEN_RE.findall(query)]
    stop_hits = sum(1 for w in words if w in STOP_HI_STRONG)
    gloss_hits = sum(1 for w in words if w in GLOSSARY and w not in NOT_HINDI and w.isascii())
    if not words:
        return "en"
    if stop_hits >= 1 and (stop_hits + gloss_hits) / len(words) >= 0.2:
        return "hinglish"
    return "hinglish" if gloss_hits >= 2 else "en"
