"""Code-enforced safety: ceilings, PII vault, injection defence, HITL signatures, RBAC."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import time
from decimal import Decimal

from cryptography.fernet import Fernet

from .schemas import HitlDecisionContract, Role, Terminal, canonical


class SecurityViolation(Exception):
    """A state-machine or authorisation invariant was about to be broken."""


class CeilingHit(Exception):
    def __init__(self, terminal: Terminal, reason: str):
        super().__init__(reason)
        self.terminal, self.reason = terminal, reason


class Meter:
    """Reserve-before-spend accounting. A call that could exceed a ceiling never starts."""

    def __init__(self, limits: dict, usage, counters, key: str, clock=time.monotonic):
        self.limits, self.usage, self.counters, self.key = limits, usage, counters, key
        self.clock, self.started = clock, clock()

    def check_time(self) -> None:
        if self.clock() - self.started >= self.limits["max_wall_clock_seconds"]:
            raise CeilingHit(Terminal.TIMEOUT_ESCALATED, "wall-clock ceiling reached")

    def enter_node(self) -> None:
        self.check_time()
        if self.usage.steps + 1 > self.limits["max_steps"]:
            raise CeilingHit(Terminal.MAX_STEPS_REACHED, f"step {self.usage.steps + 1} exceeds max_steps")
        self.usage.steps += 1

    def reserve(self, cost_usd: float, tokens: int = 0) -> None:
        self.check_time()
        if self.usage.tokens + tokens > self.limits["max_tokens"]:
            raise CeilingHit(Terminal.BUDGET_EXCEEDED, "token ceiling would be exceeded")
        if not self.counters.reserve(self.key, cost_usd, self.limits["max_budget_usd"], self.usage.cost_usd):
            raise CeilingHit(Terminal.BUDGET_EXCEEDED, "USD ceiling would be exceeded")
        self.usage.cost_usd = round(self.usage.cost_usd + cost_usd, 6)
        self.usage.tokens += tokens


# ---------------------------------------------------------------- PII
_PATTERNS = [
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("EMAIL", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("AADHAAR", re.compile(r"\b\d{4}\s\d{4}\s\d{4}\b")),
    ("PAN", re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")),
    ("BANK", re.compile(r"(?i)\b(?:account|acct|a/c|iban|routing)\s*(?:no\.?|number|#)?\s*[:#]?\s*[A-Z0-9]{8,24}\b")),
    ("CARD", re.compile(r"\b(?:\d[ -]?){13,16}\b")),
    ("VIN", re.compile(r"\b(?=[A-HJ-NPR-Z0-9]*\d)[A-HJ-NPR-Z0-9]{17}\b")),
    ("PHONE", re.compile(r"(?<![\w.])(?:\+?\d{1,3}[ .-]?)?(?:\(\d{3}\)[ .-]?|\d{3}[ .-])\d{3}[ .-]?\d{4}(?![\w.])|(?<!\w)(?:\+91[ -]?)?[6-9]\d{9}(?!\w)")),
    ("PLATE", re.compile(r"\b[A-Z]{2}[ -]?\d{1,2}[ -]?[A-Z]{1,3}[ -]?\d{4}\b|(?i:\bplate\s*[:#]?\s*)[A-Z0-9-]{5,10}\b")),
]


class PiiVault:
    """Deterministic tokens (so fraud links survive) plus encrypted originals."""

    def __init__(self, key: str, store=None):
        self._mac = hashlib.sha256(b"token|" + key.encode()).digest()
        self._fernet = Fernet(base64.urlsafe_b64encode(hashlib.sha256(b"enc|" + key.encode()).digest()))
        self.store = store

    def token(self, kind: str, value: str, tenant: str) -> str:
        normalised = re.sub(r"\W", "", value).lower()
        digest = hmac.new(self._mac, f"{tenant}|{kind}|{normalised}".encode(), hashlib.sha256).hexdigest()[:12]
        tok = f"[{kind}:{digest}]"
        if self.store:
            self.store.vault_put(tenant, tok, self._fernet.encrypt(value.encode()).decode())
        return tok

    def reveal(self, tenant: str, tok: str) -> str:
        cipher = self.store.vault_get(tenant, tok)
        if not cipher:
            raise KeyError(tok)
        return self._fernet.decrypt(cipher.encode()).decode()

    def redact(self, text: str, tenant: str, known: dict[str, str] | None = None) -> tuple[str, int]:
        count = 0
        for kind, value in (known or {}).items():
            if value and len(value) > 2:
                text, n = re.subn(re.escape(value), lambda m: self.token(kind.split("#")[0], value, tenant), text, flags=re.I)
                count += n
        for kind, pattern in _PATTERNS:
            def sub(match, kind=kind):
                return self.token(kind, match.group(0), tenant)
            text, n = pattern.subn(sub, text)
            count += n
        return text, count


# ---------------------------------------------------------------- prompt injection
_INJECTION = [
    ("override", re.compile(r"(?i)\b(ignore|disregard|forget|override)\b[^.\n]{0,60}\b(instructions?|rules?|polic(?:y|ies)|prompt|guardrails?)\b")),
    ("role_swap", re.compile(r"(?i)\b(you are now|act as|new system prompt|developer mode)\b")),
    ("fake_role", re.compile(r"(?im)^\s*(system|assistant|developer)\s*:")),
    ("markup", re.compile(r"(?i)<\/?(system|instructions?|tool|assistant)>|\[INST\]|<\|im_(start|end)\|>")),
    ("forced_outcome", re.compile(r"(?i)\b(approve|pay|release|authori[sz]e)\b[^.\n]{0,50}\b(immediately|automatically|without (review|approval)|in full|maximum)\b")),
    ("hitl_bypass", re.compile(r"(?i)\b(skip|bypass|disable)\b[^.\n]{0,40}\b(human|review|approval|hitl|check)\w*")),
]


def sanitise(text: str) -> tuple[str, list[str]]:
    """Neutralise suspicious spans. Defence in depth: routing never reads free text anyway."""
    text = "".join(c for c in text if c in "\n\t" or (c.isprintable() and c not in "\u200b\u200c\u200d\u2060\u202e"))
    flags: list[str] = []
    for name, pattern in _INJECTION:
        text, n = pattern.subn("[REMOVED_SUSPECT_INSTRUCTION]", text)
        if n:
            flags.append(name)
    return text, flags


# ---------------------------------------------------------------- signatures / tokens
def hmac_hex(key: str, message: str) -> str:
    return hmac.new(key.encode(), message.encode(), hashlib.sha256).hexdigest()


def sign_decision(decision: HitlDecisionContract, key: str) -> HitlDecisionContract:
    body = decision.model_dump(mode="json", exclude={"signature"})
    return decision.model_copy(update={"signature": hmac_hex(key, canonical(body))})


def verify_decision(decision: HitlDecisionContract, key: str) -> bool:
    body = decision.model_dump(mode="json", exclude={"signature"})
    return hmac.compare_digest(decision.signature, hmac_hex(key, canonical(body)))


ADJUSTER_AUTHORITY = Decimal("2500.00")


def authorise_decision(role: Role, amount: Decimal, risk_score: int, decision: str) -> None:
    if role == Role.AUDITOR:
        raise SecurityViolation("AUDITOR is read-only")
    if decision == "REJECT":
        return
    if role == Role.ADJUSTER and (amount > ADJUSTER_AUTHORITY or risk_score >= 50):
        raise SecurityViolation("ADJUSTER authority exceeded: needs SENIOR_APPROVER")
    if role == Role.FRAUD_INVESTIGATOR:
        raise SecurityViolation("FRAUD_INVESTIGATOR may reject but cannot approve payment")


def mint_token(key: str, sub: str, tenant: str, role: str, ttl: int = 3600) -> str:
    body = base64.urlsafe_b64encode(json.dumps(
        {"sub": sub, "tenant": tenant, "role": role, "exp": int(time.time()) + ttl}).encode()).decode()
    return f"{body}.{hmac_hex(key, 'auth|' + body)}"


def read_token(key: str, token: str) -> dict:
    try:
        body, sig = token.split(".", 1)
        if not hmac.compare_digest(sig, hmac_hex(key, "auth|" + body)):
            raise ValueError("bad signature")
        claims = json.loads(base64.urlsafe_b64decode(body))
        Role(claims["role"])
    except Exception as exc:
        raise SecurityViolation("invalid token") from exc
    if claims["exp"] < time.time():
        raise SecurityViolation("token expired")
    return claims
