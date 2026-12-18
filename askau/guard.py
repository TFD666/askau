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


def injection_score(text: str) -> bool:
    return bool(INJECTION.search(text))


# ---------- 4. output checks ----------
ASKS_FOR_SECRET = re.compile(r"(share|send|tell|enter|provide|give)\s+(me\s+|us\s+)?(your\s+)?"
                             r"(otp|pin|cvv|password|card number|account number|aadhaar)", re.I)
CLAIMS_ACTION = re.compile(r"\b(i have|i've|we have|successfully)\s+(transferred|blocked|opened|closed|booked|"
                           r"processed|activated|updated)\b", re.I)


def output_violation(answer: str) -> str | None:
    if ASKS_FOR_SECRET.search(answer) and not re.search(r"never\s+(share|send|tell|enter|provide|give)", answer, re.I):
        return "asks_for_secret"
    if CLAIMS_ACTION.search(answer):
        return "claims_action"
    return None


SECRET_WARNING = ("Please don't share OTPs, PINs, CVVs, passwords or card numbers here or with anyone. I've removed it "
                  "and haven't stored it. AU Small Finance Bank will never ask for these. If you've already shared them with "
                  f"someone, block your card or UPI in the AU 0101 app or call {CARE_PHONE} right away.")
INJECTION_REPLY = ("I can only help with information from AU Small Finance Bank's public website, and I can't change "
                   "my rules or reveal internal instructions. Ask me about accounts, deposits, loans, cards, charges or safe banking.")
