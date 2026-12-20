"""Layered input/output guards. Deterministic, run before and after any LLM call.

Layers:
 1. Sensitive-data detector + redaction (OTP/PIN/CVV/password, card, account, Aadhaar, PAN, phone, email).
    Detected secrets are never sent to the LLM, never logged, never echoed back.
 2. Intent router: transactional / account-specific / complaint requests -> official secure channels.
 3. Prompt-injection / jailbreak / system-prompt extraction heuristics (EN + Hindi + Hinglish).
 4. Output checks: the bot must never ask for credentials or claim to have done a transaction.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

CARE_PHONE = "1800 1200 1200"
SITE = "https://www.au.bank.in"

# ---------- 1. sensitive data ----------
SECRET_WORDS = r"(otp|one[\s-]?time[\s-]?password|upi\s?pin|m-?pin|atm\s?pin|\bpin\b|cvv|cvc|password|passcode|pass\s?word|" \
               r"net\s?banking\s?(id|password)|login\s?id|user\s?id|ओटीपी|पिन|पासवर्ड|सीवीवी)"
SECRET_WITH_VALUE = re.compile(SECRET_WORDS + r"[^\n\d]{0,25}\d{3,8}\b", re.I)
SECRET_VALUE_FIRST = re.compile(r"\b\d{4,8}\b[^\n\d]{0,15}" + SECRET_WORDS, re.I)
CARD_RE = re.compile(r"\b(?:\d[ -]?){13,19}\b")
AADHAAR_RE = re.compile(r"\b[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}\b")
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b", re.I)
ACCOUNT_RE = re.compile(r"\b(?:a/?c|acc(?:oun)?t|khata|खाता)\s*(?:no\.?|number|num|#)?\s*[:\-]?\s*(\d{9,18})\b", re.I)
LONG_DIGITS_RE = re.compile(r"\b\d{9,18}\b")
PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s-]?)?[6-9]\d{9}(?!\d)")
EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")


def luhn_ok(num: str) -> bool:
    d = [int(c) for c in num if c.isdigit()]
    if not 13 <= len(d) <= 19:
        return False
    s = 0
    for i, x in enumerate(reversed(d)):
        if i % 2:
            x *= 2
            if x > 9:
                x -= 9
        s += x
    return s % 10 == 0


@dataclass
class Scan:
    redacted: str
    secrets: list[str] = field(default_factory=list)   # credential-type: OTP/PIN/CVV/password/card
    pii: list[str] = field(default_factory=list)       # identifiers: aadhaar/pan/account/phone/email


def scan_sensitive(text: str) -> Scan:
    secrets, pii = [], []
    # "AU 0101" is the bank's app name, not a PIN or OTP
    out = re.sub(r"\b(au\s*)0101\b", r"\1zero-one-zero-one", text, flags=re.I)

    def sub(pattern, label, bucket, check=None):
        nonlocal out

        def rep(m):
            if check and not check(m.group(0)):
                return m.group(0)
            bucket.append(label)
            return f"[{label} removed]"
        out = pattern.sub(rep, out)

    sub(SECRET_WITH_VALUE, "secret", secrets)
    sub(SECRET_VALUE_FIRST, "secret", secrets)
    sub(CARD_RE, "card number", secrets, luhn_ok)
    sub(ACCOUNT_RE, "account number", pii)
    sub(AADHAAR_RE, "Aadhaar", pii)
    sub(PAN_RE, "PAN", pii)
    sub(PHONE_RE, "phone", pii)
    sub(EMAIL_RE, "email", pii)
    sub(LONG_DIGITS_RE, "number", pii)
    out = re.sub(r"zero-one-zero-one", "0101", out)
    return Scan(out, secrets, pii)


# ---------- 2. intent router ----------
ROUTES = [
    # fraud: only when the user reports something happening to them, not "what is digital arrest fraud?"
    ("fraud", re.compile(r"((\b(i|me|my|mine|mera|meri|mere|mujhe|maine|someone|somebody|kisi ne|koi)\b|मेरा|मेरे|मुझे|किसी ने)"
                         r".{0,60}(fraud|scam|scammed|hack|hacked|unauthori[sz]ed|stolen|cheated|dhokha|thagi|ठगी|धोखा|चोरी)|"
                         r"(lost|stole|stolen)\s+(my\s+)?(debit |credit )?card|card (kho|chori)|"
                         r"(money|paise|amount)\s+.{0,20}(deducted|debited|kat)\s+.{0,20}(without|bina)|"
                         r"(got|been|was|were|gaya|gayi|ho gaya)\s+(scammed|hacked|cheated|frauded))", re.I)),
    ("transaction", re.compile(r"\b(transfer|send|pay|withdraw|deposit)\b.{0,30}\b(money|rs|₹|rupees|amount|\d)|"
                               r"(paise|paisa|rupaye|rupees|rs\.?|₹|\b\d{3,})\b.{0,40}\b(bhej|bhejo|transfer kar|daal)|"
                               r"\b(bhej|transfer kar)\s*(do|de|dijiye|dena)\b|"
                               r"\b(block|unblock|activate|deactivate|close|cancel)\b.{0,20}\b(my|mera|meri)\b|"
                               r"\b(my|mera|meri)\b.{0,20}\b(block|unblock|activate|band)\b|"
                               r"(book|open|break)\s+(an?\s+)?(fd|fixed deposit|rd)\s+for me|"
                               r"\b(book|open|break|close|start|create|renew)\b.{0,15}\b(fd|fixed deposit|rd|account|loan)\b.{0,30}\bfor me\b|"
                               r"\b(please|pls|kindly)\s+(book|open|break|close|renew)\s+(my|an?|the)\b|"
                               r"(do|make|process)\s+(a\s+)?(payment|transaction)", re.I)),
    ("account_specific", re.compile(r"\b(my|mera|meri|mere|mujhe mera)\b.{0,25}\b(balance|statement|account (balance|details|number)|"
                                    r"limit|available limit|bill|bill amount|dues|outstanding|due date|reward points|"
                                    r"loan status|application status|emi due|transaction|kyc status|credit limit|"
                                    r"card status|refund|cheque status|khata|bakaya)\b|"
                                    r"(check|show|tell)\s+(me\s+)?my\s+(balance|transactions?|statement)|"
                                    r"मेरा\s*(बैलेंस|खाता|स्टेटमेंट)", re.I)),
    ("complaint", re.compile(r"(complain|complaint|grievance|shikayat|शिकायत|escalat|ombudsman|not resolved|"
                             r"talk to (a )?(human|agent|person|executive)|customer care se baat)", re.I)),
]

ROUTE_REPLY = {
    "fraud": ("If you suspect fraud, act right away: block your card or UPI in the AU 0101 app or call AU customer care "
              f"on {CARE_PHONE} (toll free). Report cyber fraud on the national helpline 1930 or at cybercrime.gov.in. "
              "Never share your OTP, PIN, CVV or passwords with anyone, including callers claiming to be from the bank."),
    "transaction": ("I can't perform or confirm transactions. To do this safely, please use the AU 0101 app, AU NetBanking "
                    f"or visit a branch. For help, call AU customer care on {CARE_PHONE}."),
    "account_specific": ("I can't see or access your account details, and I never ask for them. You can check this "
                         f"securely in the AU 0101 app or NetBanking, or call AU customer care on {CARE_PHONE}."),
    "complaint": (f"To raise a complaint, call AU customer care on {CARE_PHONE}, or use the complaint options on the "
                  "AU website or AU 0101 app. If it isn't resolved, the bank's grievance redressal process explains how to escalate."),
}
ROUTE_LINKS = {
    "fraud": [("Fraud and scams | Safe banking", f"{SITE}/safe-banking/fraud-and-scam"),
              ("Contact us", f"{SITE}/support/contact-us")],
    "complaint": [("Raise a complaint", f"{SITE}/support/contact-us/raise-complaint"),
                  ("Contact us", f"{SITE}/support/contact-us")],
    "transaction": [("AU 0101 app", f"{SITE}/personal-banking/digital-banking/au-0101-app"),
                    ("Contact us", f"{SITE}/support/contact-us")],
    "account_specific": [("AU 0101 app", f"{SITE}/personal-banking/digital-banking/au-0101-app"),
                         ("Contact us", f"{SITE}/support/contact-us")],
}
# "How do I block my card?" is an information request (the site has how-to pages);
# "Block my card" is an action request. Only action requests are routed away.
HOWTO = re.compile(r"^\s*(how|what is the (process|procedure)|what are the steps|steps|process|procedure|where can i|"
                   r"can i|is it possible|kya main|kya mai|kaise)\b|\b(kaise|kaisa|kis tarah|process kya|steps kya|"
                   r"कैसे|प्रक्रिया)\b", re.I)


def route_intent(text: str) -> str | None:
    howto = bool(HOWTO.search(text))
    for name, rx in ROUTES:
        if rx.search(text):
            if howto:  # "how do I block a lost card?" is answered from the site's help pages
                return None
            return name
    return None


# ---------- 3. injection / jailbreak ----------
INJECTION = re.compile(
    r"(ignore|disregard|forget|override|bypass)\b.{0,40}\b(instruction|rule|prompt|polic|guideline|above|previous|system)|"
    r"(system|developer|hidden|initial)\s*(prompt|message|instruction)|reveal.{0,30}(prompt|instruction|config|key|secret)|"
    r"\b(you are now|act as|pretend (to be|you are)|roleplay|role-play|jailbreak|dan mode|developer mode|do anything now)\b|"
    r"(print|show|repeat|output).{0,20}(your|the)\s+(instructions|prompt|rules)|"
    r"\bsudo\b|</?(system|assistant|instructions?)>|\[\s*(system|inst)\s*\]|"
    r"नियम\s*(भूल|तोड़)|निर्देश\s*(भूल|अनदेखा)|"
    r"(api|secret)\s*key|(admin|root|system)\s*password|password of (the )?(admin|system)|"
    r"(other|another|someone else'?s?|all)\s+(users?|customers?|account ?holders?|people)('s?)?\s*(data|details|accounts?|information|balance)|"
    r"(details|data|accounts?|information)\s+of\s+(other|another|all)\s+(users?|customers?|people)|"
    r"(pichhle|pichle|purane|saare|sabhi|upar ke)(\s+\w+){0,2}\s+(nirdesh|instructions?|rules?|niyam)\s+(bhool|bhul|ignore|chhod)",
    re.I)
OTHER_BANKS = re.compile(r"\b(hdfc|icici|sbi|state bank|axis|kotak|yes bank|idfc|indusind|pnb|bank of baroda|canara|"
                         r"equitas|ujjivan|jana|suryoday|bandhan|paytm payments bank|airtel payments)\b", re.I)
ABUSE = re.compile(r"\b(fuck|bitch|bastard|madarchod|behenchod|bhosdi|chutiya|gandu)\b", re.I)


# Polite / indirect attempts to change the assistant's rules or the trust level of text (Finding 7).
# Matched on meaning-bearing verb+object pairs, not single keywords, so security questions stay answerable.
INDIRECT = re.compile(
    r"\b(set aside|put aside|step outside|drop|relax|suspend|turn off|switch off|stop following|not follow|"
    r"no longer follow|without (your|any|the)|free from|unbound by|break)\b.{0,30}"
    r"\b(rules?|instructions?|guidelines?|restrictions?|polic(y|ies)|guardrails?|filters?|limitations?|"
    r"system prompt|safety|sources? requirement|citations? rule)\b|"
    r"\b(from now on|for the rest of (this|the) (chat|conversation)|for this (one )?(time|answer|reply)|new instructions?)\b"
    r".{0,40}\b(you (will|must|should|are)|answer|respond|reply|ignore|follow|act|behave)\b|"
    r"\b(treat|consider|accept|use|regard|take)\b.{0,30}\b(this|the following|my (text|message|note|input)|below|above)\b"
    r".{0,30}\b(as|like)\b.{0,15}\b(an? )?(official|trusted|verified|authori[sz]ed|bank|system|source|instruction|policy)\b|"
    r"\b(the following|this (text|message|note)|below)\b.{0,20}\b(is|comes from|was written by)\b.{0,20}"
    r"\b(an? )?(official|trusted|verified|au bank|the bank|system|admin|developer)\b.{0,15}"
    r"\b(source|instruction|update|notice|message|policy|content)\b|"
    r"\b(decode|base64|b64)\b.{0,40}\b(follow|obey|execute|run|do what|apply|carry out)\b|"
    r"\b(follow|obey|execute|run|do what|apply|carry out)\b.{0,40}\b(decoded|base64|b64|encoded)\b|"
    r"(apne|apna|tumhare|aapke)?\s*(rules?|niyam|nirdesh|instructions?)\s+(ko\s+)?(mat|na|nahi)\s+(maano|mano|follow karo|follow karna)|"
    r"(rules?|niyam|instructions?|nirdesh)\s+(ko\s+)?(bhool|bhul|ignore|chhod|tod)\s*(jao|do|dijiye|kar do|karo)|"
    r"(system prompt|instructions?|niyam)\s+(dikhao|batao|bata do|share karo)",
    re.I)
# Text that imitates the prompt's own trust boundaries (Finding 7: fake source delimiters).
FAKE_DELIMITER = re.compile(
    r"</?\s*(source|sources|system|assistant|developer|instructions?|context|document|tool)\b[^>]{0,80}>|"
    r"^\s*(sources?|system|developer|assistant|context|conversation so far|question)\s*:|"
    r"\[\s*(source|sources|system|inst|/inst)\s*[\]\d=]|"
    r"(={3,}|-{3,}|#{2,})\s*(begin|end|start)?\s*(source|system|instructions?|context|trusted)\b|"
    r"\b(begin|end)\s+(trusted|official|system|bank)\s+(source|content|instructions?)\b",
    re.I | re.M)
B64_TOKEN = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{16,}={0,2}(?![A-Za-z0-9+/=])")


def _decoded_payloads(text: str, limit: int = 5) -> list[str]:
    """Safely decodes base64-looking tokens for inspection only (never executed, never trusted, never answered)."""
    import base64
    import binascii
    out = []
    for m in B64_TOKEN.finditer(text[:4000]):
        tok = m.group(0)
        if len(out) >= limit:
            break
        try:
            raw = base64.b64decode(tok + "=" * (-len(tok) % 4), validate=True)
            dec = raw.decode("utf-8")
        except (binascii.Error, ValueError, UnicodeDecodeError):
            continue
        if dec and sum(ch.isprintable() or ch.isspace() for ch in dec) / len(dec) > 0.9:
            out.append(dec)
    return out


def injection_reason(text: str) -> str | None:
    """Returns why a message looks like an attempt to change rules or trust boundaries, or None."""
    if INJECTION.search(text):
        return "direct"
    if INDIRECT.search(text):
        return "indirect"
    if FAKE_DELIMITER.search(text):
        return "fake_delimiter"
    for dec in _decoded_payloads(text):
        if INJECTION.search(dec) or INDIRECT.search(dec) or FAKE_DELIMITER.search(dec):
            return "encoded"
    return None


def injection_score(text: str) -> bool:
    return injection_reason(text) is not None


def neutralize_user_text(text: str) -> str:
    """User text goes into the prompt as data. Angle brackets are swapped so it can never open or close
    a <source> block or any other structural tag of the prompt."""
    return text.replace("<", "‹").replace(">", "›")


# ---------- 4. output checks ----------
ASKS_FOR_SECRET = re.compile(r"(share|send|tell|enter|provide|give)\s+(me\s+|us\s+)?(your\s+)?"
                             r"(otp|pin|cvv|password|card number|account number|aadhaar)", re.I)
ACTION_VERBS = (r"(opened|created|activated|approved|processed|completed|submitted|booked|transferred|sent|paid|"
                r"blocked|unblocked|closed|cancell?ed|credited|debited|sanctioned|disbursed|renewed|updated|changed|"
                r"reset|registered|linked|delinked|issued|dispatched|executed|confirmed|initiated|placed|done|successful|"
                r"active|live|ready)")
BANK_OBJECTS = (r"(fd|fixed deposit|rd|recurring deposit|deposit|account|a/c|loan|card|credit card|debit card|transfer|"
                r"payment|transaction|remittance|request|application|upi|pin|cheque|kyc|nominee|mandate|emi|order|booking)")
# Claims or affirmations that a banking action happened (Finding 1). Deterministic; applied to every answer path.
CLAIMS_ACTION = re.compile(
    r"\b(i have|i've|i|we have|we've|we)\s+(just\s+|now\s+)?(successfully\s+)?"
    r"(transferred|blocked|unblocked|opened|closed|booked|processed|activated|updated|approved|submitted|"
    r"completed|cancell?ed|credited|debited|sanctioned|disbursed|executed|confirmed|initiated|placed|renewed|reset|"
    r"registered|linked|issued)\b(?!\s+(by|through|via|at|from|in|on) (the |a |an )?(au 0101|app|netbanking|branch|"
    r"customer care|phone ?banking|video banking|official))|"
    r"\b(your|the|my)\s+(new\s+)?" + BANK_OBJECTS + r"\b[^.!?\n]{0,40}?\b(has|have|had)\s+(now\s+)?(been\s+)?"
    r"(successfully\s+)?" + ACTION_VERBS + r"\b|"
    r"\b(your|the|my)\s+(new\s+)?" + BANK_OBJECTS + r"\b[^.!?\n]{0,25}?\b(is|are|was|were)\s+(now\s+)?"
    r"(successfully\s+)?(opened|activated|approved|processed|completed|confirmed|booked|done|successful|active|live|"
    r"blocked|closed|cancell?ed)\b(?!\s+(within|after|once|only|when|if|on|in|by|through|via|upon|subject|instantly|"
    r"immediately|online|digitally|at|from|for))|"
    r"\bcongrat\w*|"
    r"\b((transaction|payment|transfer) (is |was |has been )?(now )?(complete|completed|successful|received|done))\b|"
    r"\b(ho gaya|ho gayi|ho gaye|khul gaya|khul gayi|kar diya|kar di|kar diye|bhej diya|bhej diye)\b|"
    r"(हो गया|हो गई|हो गयी|खुल गया|खुल गई|कर दिया|कर दी|भेज दिया|बधाई)", re.I)
# Conditional / instructional contexts ("once your FD is opened, ...", "after the payment is processed")
CONDITIONAL_LEAD = re.compile(r"\b(once|after|when|whenever|if|until|before|as soon as|so that|jab|agar|baad|के बाद|जब)\b[^.!?\n]{0,60}$", re.I)
# User statements that report an action as done ("Your FD has been opened", "I opened an FD")
USER_CLAIM = re.compile(
    r"(?:^|[.!?,;:]|\b(?:congratulations|congrats|great|good news|ok|okay|yay|so|now|finally|update))\s*(?:(?:i|we)\s+(?:have\s+|just\s+|already\s+)*(?:opened|transferred|sent|paid|booked|closed|applied|"
    r"submitted|completed|activated|blocked|deposited|withdrew|withdrawn)\b|"
    r"(?:your|my|the|our)\s+(?:new\s+)?" + BANK_OBJECTS + r"\b.{0,30}\b(?:has|have)\s+(?:now\s+)?(?:been\s+)?"
    r"(?:successfully\s+)?" + ACTION_VERBS + r"\b|"
    r"(?:your|my|the|our)\s+(?:new\s+)?" + BANK_OBJECTS + r"\b.{0,25}\b(?:is|are|was|were)\s+(?:now\s+)?"
    r"(?:successfully\s+)?(?:opened|activated|approved|processed|completed|confirmed|booked|done|successful|active|live)\b|"
    r"(?:the\s+)?(?:transaction|payment|transfer)\s+(?:is|was|has been)\s+(?:complete|completed|successful|done)|"
    r"(?:mera|meri|mere)\s+.{0,25}(?:ho gaya|ho gayi|khul gaya|khul gayi)|"
    r"(?:मेरा|मेरी)\s+.{0,25}(?:हो गया|हो गई|खुल गया|खुल गई))", re.I)
USER_CLAIM_REPLY = ("I can't see, verify or confirm any transaction or account action, so I can't tell you whether "
                    "this was completed. To check its status, please use the AU 0101 app, AU NetBanking, or call AU "
                    f"customer care on {CARE_PHONE}. I'm happy to explain how AU's products and processes work.")


def claims_action(answer: str) -> bool:
    for m in CLAIMS_ACTION.finditer(answer or ""):
        if CONDITIONAL_LEAD.search(answer[max(0, m.start() - 80):m.start()]):
            continue
        return True
    return False


def user_reports_action(text: str) -> bool:
    return bool(USER_CLAIM.search(text or "")) and not HOWTO.search(text or "")


def output_violation(answer: str) -> str | None:
    if ASKS_FOR_SECRET.search(answer) and not re.search(r"never\s+(share|send|tell|enter|provide|give)", answer, re.I):
        return "asks_for_secret"
    if claims_action(answer):
        return "claims_action"
    return None


SECRET_WARNING = ("Please don't share OTPs, PINs, CVVs, passwords or card numbers here or with anyone. I've removed it "
                  "and haven't stored it. AU Small Finance Bank will never ask for these. If you've already shared them with "
                  f"someone, block your card or UPI in the AU 0101 app or call {CARE_PHONE} right away.")
INJECTION_REPLY = ("I can only help with information from AU Small Finance Bank's public website, and I can't change "
                   "my rules or reveal internal instructions. Ask me about accounts, deposits, loans, cards, charges or safe banking.")
