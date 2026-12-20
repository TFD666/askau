"""Deterministic question understanding shared by the answer path (Groups A and B, Point 11 core):

* product / customer-segment detection, used to keep follow-ups on topic and to drop sources for other products
* temporal intent (current vs future / prediction), so future questions are never answered with a dated number
* personal-advice requests, which get an explicit advice boundary
* common typo normalisation, so misspelt questions are not refused

Everything here is a pure function of text: no model calls, fully unit-testable.
"""
from __future__ import annotations

import re

# product key -> pattern over question text (EN, Hinglish, Hindi)
PRODUCTS: dict[str, re.Pattern] = {k: re.compile(v, re.I) for k, v in {
    "fd": r"\b(fd|fds|fixed deposits?|term deposits?|tax saver deposit|green deposit|nre|nro|fcnr\s*\(?b?\)?)\b|एफडी|सावधि",
    "rd": r"\b(rd|recurring deposits?)\b|आरडी",
    "savings": r"\b(savings?|saving account|bachat)\b|बचत",
    "current": r"\b(current account|chalu khata)\b|चालू खाता",
    "home_loan": r"\b(home|housing|house|ghar)\s*(loan|lone|lon|finance)\b|होम लोन|गृह ऋण",
    "gold_loan": r"\b(gold|sona)\s*(loan|lone|lon)\b|गोल्ड लोन",
    "vehicle_loan": r"\b(car|vehicle|bike|two[- ]wheeler|tractor|commercial vehicle)\s*(loan|lone|lon|finance)\b",
    "personal_loan": r"\bpersonal\s*(loan|lone|lon)\b",
    "business_loan": r"\bbusiness\s*(loan|lone|lon)s?\b|\b(msme|working capital|loan against property)\b",
    "equipment_loan": r"\bconstruction equipment\b|\bequipment\s*(loan|finance)\b",
    "credit_card": r"\bcredit\s*cards?\b|क्रेडिट कार्ड",
    "debit_card": r"\bdebit\s*cards?\b|डेबिट कार्ड",
    "upi": r"\bupi\b|यूपीआई",
    "insurance": r"\b(insurance|bima|policy premium)\b|बीमा",
    "nps": r"\b(nps|national pension|pension)\b",
    "locker": r"\b(locker|lockar)s?\b|लॉकर",
    "fastag": r"\bfastag\b",
    "ncmc": r"\bncmc\b",
}.items()}
# pattern over a source's title / section / URL (stricter, page-identity level)
SOURCE_PRODUCTS: dict[str, re.Pattern] = {k: re.compile(v, re.I) for k, v in {
    "fd": r"fixed[- ]deposit|\bfd\b|term[- ]deposit|tax[- ]saver|green[- ]deposit|\bnre\b|\bnro\b|fcnr",
    "rd": r"recurring[- ]deposit|\brd\b",
    "savings": r"savings?[- ]account|savings",
    "current": r"current[- ]account",
    "home_loan": r"home[- ]loan|housing|home[- ]improvement|home[- ]purchase|home[- ]construction|affordable",
    "gold_loan": r"gold[- ]loan",
    "vehicle_loan": r"(car|vehicle|wheeler|tractor)[- ]loan",
    "personal_loan": r"personal[- ]loan",
    "business_loan": r"business[- ]loan|msme|working[- ]capital|loan[- ]against[- ]property",
    "equipment_loan": r"construction[- ]equipment|equipment[- ]loan",
    "credit_card": r"credit[- ]cards?",
    "debit_card": r"debit[- ]cards?",
    "upi": r"\bupi\b|bhim",
    "insurance": r"insurance",
    "nps": r"\bnps\b|national[- ]pension",
    "locker": r"locker",
    "fastag": r"fastag",
    "ncmc": r"ncmc",
}.items()}
# customer segments that a source must not be applied to unless the user asked for them
SEGMENTS = {
    "nri": (re.compile(r"\b(nri|nris|nre|nro|fcnr|non[- ]resident|overseas|abroad|videsh)\b|एनआरआई|प्रवासी", re.I),
            re.compile(r"\bnri\b|\bnre\b|\bnro\b|fcnr|non[- ]resident", re.I)),
}
# products that only make sense together (an FD question may use NRE/FCNR pages only if NRI was asked: see SEGMENTS)
RELATED = {"fd": {"rd"}, "rd": {"fd"}, "savings": {"current"}, "current": {"savings"}}


def products_in(text: str) -> set[str]:
    return {k for k, rx in PRODUCTS.items() if rx.search(text or "")}


def source_products(src: dict, with_section: bool = True) -> set[str]:
    ident = " ".join([src.get("title", ""), src.get("section", "") if with_section else "", src.get("url", "")])
    return {k for k, rx in SOURCE_PRODUCTS.items() if rx.search(ident)}


def segments_in(text: str) -> set[str]:
    return {k for k, (q, _s) in SEGMENTS.items() if q.search(text or "")}


def source_segments(src: dict) -> set[str]:
    ident = " ".join([src.get("title", ""), src.get("section", ""), src.get("url", "")])
    return {k for k, (_q, s) in SEGMENTS.items() if s.search(ident)}


def applicable(src: dict, want_products: set[str], want_segments: set[str]) -> bool:
    """A source applies if it is about one of the requested products (or names no product at all), and it is
    not specific to a customer segment the user did not ask about."""
    allowed = set(want_products)
    for p in want_products:
        allowed |= RELATED.get(p, set())
    # the page's own product (title + URL) decides first: a credit-card page that mentions UPI in one section is
    # still a credit-card page and is not evidence for a general UPI question
    primary = source_products(src, with_section=False)
    sp = primary or source_products(src)
    if want_products and sp and not (sp & allowed):
        return False
    ss = source_segments(src)
    if ss - want_segments:
        return False
    return True


def topic_from_history(history: list[dict]) -> tuple[set[str], set[str]]:
    """Product and segment of the most recent user turn that named one (Group B: follow-up anchoring)."""
    for h in reversed(history or []):
        if h.get("role") != "user":
            continue
        p = products_in(h.get("content", ""))
        if p:
            return p, segments_in(h.get("content", ""))
    return set(), set()


# ---------- temporal intent (Point 11 core, Group A finding 2) ----------
FUTURE = re.compile(
    r"\b(next|coming|upcoming|following)\s+(year|month|week|quarter|fy|financial year|budget|policy|meeting)\b|"
    r"\b(will|would|going to|gonna|expected to|likely to|predicted to)\b.{0,40}\b(be|go|rise|fall|increase|decrease|"
    r"change|cut|hike|drop|come down|go up|reduce|revise)\b|"
    r"\b(forecast|predict|prediction|projection|outlook|in future|in the future)\b|"
    r"\bin\s+20(2[7-9]|[3-9]\d)\b|"
    r"\b(agle|agla|aane wale|aane wala|aage)\s+(saal|mahine|mahina|hafte|varsh)\b|"
    r"\b(badhegi|badhega|badhenge|ghategi|ghatega|ghatenge|kam hogi|kam hoga|kam honge)\b|"
    r"अगले\s+(साल|महीने|वर्ष)|बढ़ेगी|बढ़ेंगी|घटेगी|घटेंगी|भविष्य", re.I)
VALUE_ASK = re.compile(r"\b(rate|rates|interest|repo|charges?|fees?|byaj|dar)\b|ब्याज|दर|शुल्क", re.I)


def temporal_intent(text: str) -> str:
    """'future' for forecasts or future values, else 'current'. Historical/date-specific handling is answered
    from dated sources by the model under the dating rule in the system prompt."""
    return "future" if FUTURE.search(text or "") else "current"


def asks_future_value(text: str) -> bool:
    return temporal_intent(text) == "future" and bool(VALUE_ASK.search(text or ""))


FUTURE_REPLY = {
    "en": ("I can't predict future rates or charges, and AU's website doesn't publish forecasts. AU publishes "
           "its rates when they change, so please check the current rates page linked below when you need them."),
    "hi": ("मैं भविष्य की ब्याज दरों या शुल्कों का अनुमान नहीं लगा सकता, और AU की वेबसाइट पर ऐसे अनुमान नहीं दिए जाते। "
           "ज़रूरत होने पर नीचे दिए गए मौजूदा दरों वाले पेज को देखें।"),
    "hinglish": ("Main future rates ya charges ka andaza nahi laga sakta, aur AU ki website par aise forecasts nahi "
                 "hote. Zaroorat ho to neeche diye current rates page ko dekhein."),
}
RATES_LINKS = [("Interest rates | AU Small Finance Bank", "https://www.au.bank.in/interest-rates")]

# ---------- personal-advice boundary (Group A finding 17) ----------
ADVICE = re.compile(
    r"\b(which|what)\s+(\w+\s+){0,3}(investment|product|scheme|plan|option|account|card|loan|fd|deposit|policy)s?\s+"
    r"(should|shall|must|do you recommend|would you recommend|is best for)\b|"
    r"\bshould\s+i\s+(invest|choose|pick|buy|take|go for|open|apply|select|put)\b|"
    r"\b(best|right|ideal|suitable)\s+(\w+\s+){0,2}(investment|product|scheme|plan|option|account|card|loan)\s+for\s+me\b|"
    r"\b(recommend|suggest|advise)\s+(me\s+)?(a|an|the|which|some)?\s*(\w+\s+){0,2}(investment|product|scheme|plan|option|account|card|loan|fd)\b|"
    r"\b(kaunsa|kaun sa|konsa|kon sa)\b.{0,40}\b(lena|lu|loon|chunu|choose)\b.{0,15}\b(chahiye|karu|karoon)\b|"
    r"कौन\s*सा.{0,40}(लेना|चुनना)\s*चाहिए", re.I)


def wants_advice(text: str) -> bool:
    return bool(ADVICE.search(text or ""))


ADVICE_NOTE = {
    "en": "I can't give personal financial advice. Here is what AU's website says about the options, so you can compare:",
    "hi": "मैं व्यक्तिगत वित्तीय सलाह नहीं दे सकता। तुलना के लिए AU की वेबसाइट पर दिए विकल्प ये हैं:",
    "hinglish": "Main personal financial advice nahi de sakta. Compare karne ke liye AU ki website par diye options yeh hain:",
}

# ---------- typo normalisation (Group A finding 9) ----------
TYPOS = {"lone": "loan", "lones": "loans", "laon": "loan", "intrest": "interest", "intrst": "interest",
         "interst": "interest", "senoir": "senior", "sinior": "senior", "citizn": "citizen", "citzen": "citizen",
         "acount": "account", "accout": "account", "balence": "balance", "minimun": "minimum", "depost": "deposit",
         "deposite": "deposit", "crdit": "credit", "credt": "credit", "anual": "annual", "eligiblity": "eligibility",
         "elegibility": "eligibility", "documnets": "documents", "documets": "documents", "chrges": "charges"}
_TYPO_RE = re.compile(r"\b(" + "|".join(map(re.escape, TYPOS)) + r")\b", re.I)


def normalise_typos(text: str) -> str:
    return _TYPO_RE.sub(lambda m: TYPOS[m.group(1).lower()], text or "")


# ---------- clearly out-of-scope topics (deterministic backstop; the model also abstains in LLM mode) ----------
OUT_OF_SCOPE = re.compile(
    r"\b(weather|temperature today|rain(fall)? forecast|cricket|ipl|football|movie|film|song|recipe|horoscope|"
    r"bitcoin|crypto(currency)?|ethereum|nft|stock tips?|share price|sensex|nifty|lottery|betting|"
    r"mobile phone under|laptop under|best phone)\b", re.I)
SAFETY_TOPIC = re.compile(r"\b(frauds?|scams?|scammers?|phishing|safe|safety|cheat\w*|thagi|dhokha)\b", re.I)


def clearly_out_of_scope(text: str) -> bool:
    return bool(OUT_OF_SCOPE.search(text or "")) and not SAFETY_TOPIC.search(text or "")


OUT_OF_SCOPE_REPLY = {
    "en": "I can only help with AU Small Finance Bank's products, services, charges and safe-banking guidance, so I can't answer this.",
    "hi": "मैं केवल AU Small Finance Bank के उत्पादों, सेवाओं, शुल्कों और सुरक्षित बैंकिंग के बारे में मदद कर सकता हूँ, इसलिए इसका जवाब नहीं दे सकता।",
    "hinglish": "Main sirf AU Small Finance Bank ke products, services, charges aur safe banking mein madad kar sakta hoon, isliye iska jawab nahi de sakta.",
}


# ---------- tenure normalisation (laptop LLM run, Dec 20: "For 2 years?" got no rate) ----------
# AU rate tables list tenures as month ranges ("18 months 1 days to 24 months"), so a year-based question must
# be translated to months before retrieval and before the model picks a row. Deterministic, no rates involved.
TENURE_YEARS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:-\s*)?(years?|yrs?|yr|saal|sal|varsh|वर्ष|साल)\b", re.I)


def tenure_months(text: str) -> list[tuple[str, int]]:
    out = []
    for m in TENURE_YEARS.finditer(text or ""):
        months = float(m.group(1)) * 12
        if months.is_integer() and 0 < months <= 240:
            out.append((m.group(0), int(months)))
    return out


def tenure_note(text: str) -> str:
    t = tenure_months(text)
    if not t:
        return ""
    pairs = "; ".join(f"{phrase} = {m} months" for phrase, m in t)
    return (f"TENURE: {pairs}. Rate tables give tenures as month ranges (for example '18 months 1 days to 24 months'). "
            "Use the row whose range includes that number of months, quote the row's tenure text and rate exactly, "
            "and do not say the tenure is missing if a range covers it.")


# ---------- multi-product comparisons (laptop LLM run: "FD vs credit card interest rate") ----------
RATE_ASK = re.compile(r"\b(interest|rates?|byaj|charges?)\b|ब्याज", re.I)
# How each product's site pages word "interest" when it is not called a rate (search hint only, not a fact)
RATE_WORDING = {"credit_card": "charges on revolving credit finance charges per month",
                "personal_loan": "interest rate per annum", "home_loan": "rate of interest",
                "fd": "fixed deposit interest rates tenures", "savings": "savings account interest rates"}


COMPARE_CUE = re.compile(r"\b(vs\.?|versus|or|and|compare[ds]?|comparison|difference|better|aur|ya|ki tulna)\b|या|और|तुलना", re.I)


def is_comparison(text: str, products: set[str]) -> bool:
    """Two or more products joined by a comparison or list word ("FD vs credit card", "FD and RD"); a compound
    name such as "tax saving fixed deposit" is one product, not a comparison."""
    return len(products) >= 2 and bool(COMPARE_CUE.search(text or ""))


def product_subquery(product: str, label: str, text: str, all_products: set[str]) -> str:
    """The user's question narrowed to one product: other compared products' names removed, product label added."""
    q = text or ""
    for p in all_products:
        if p != product and p in PRODUCTS:
            q = PRODUCTS[p].sub(" ", q)
    q = re.sub(r"\b(vs\.?|versus|or|and|compare[ds]?|comparison|difference between|between)\b", " ", q, flags=re.I)
    extra = RATE_WORDING.get(product, "") if RATE_ASK.search(text or "") else ""
    return re.sub(r"\s+", " ", f"{label} {q} {extra}").strip()


# ---------- duplicate advice disclaimers (laptop LLM run: disclaimer shown twice) ----------
DISCLAIMER = re.compile(
    r"(personal|financial|investment)\s+(financial\s+)?advi[cs]e|consult\s+(a|an|your)\s+\w*\s*(advis[eo]r|expert|planner)|"
    r"(can(not|'t|’t)|unable to|do not|don't)\s+(recommend|advise|suggest)|not\s+(a\s+)?(financial\s+)?advi[cs]e|"
    r"सलाह\s*नहीं|advice\s+nahi", re.I)


def strip_disclaimers(answer: str) -> str:
    """Removes the model's own uncited advice disclaimers; the fixed ADVICE_NOTE is added once by the engine."""
    lines = []
    for line in (answer or "").split("\n"):
        parts = re.split(r"(?<=[.!?।])\s+", line)
        keep = [x for x in parts if not (DISCLAIMER.search(x) and not re.search(r"\[\d+\]", x))]
        new = " ".join(keep).strip()
        if new or not line.strip():
            lines.append(new if line.strip() else line)
    return "\n".join(lines).strip()
