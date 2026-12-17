"""Sanitize structured report data before it enters the normalization pipeline."""

import json
import re

MASK = "[REDACTED]"
KEYS = r"[\w.-]*(?:authorization|cookie|token|password|passwd|secret|credential|api[_-]?key|private[_-]?key|session|database[_-]?(?:url|uri)|access[_-]?key[_-]?id|service[_-]?account[_-]?key|connection[_-]?string)[\w.-]*"
_key_fragments = (
    "authorization", "cookie", "token", "password", "passwd", "secret",
    "credential", "apikey", "privatekey", "session", "databaseurl",
    "databaseuri", "accesskeyid", "serviceaccountkey", "connectionstring",
)


def is_sensitive_key(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]", "", key.casefold())
    return any(fragment in normalized for fragment in _key_fragments)
assignment = re.compile(
    rf"""(?i)(\b{KEYS}\b["']?\s*[:=]\s*)(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s,;&]+)"""
)
header = re.compile(
    r"(?im)(\b(?:authorization|proxy-authorization|cookie|set-cookie)\s*:\s*)[^\r\n]+"
)
bearer = re.compile(r"(?i)\bBearer\s+[^\s,;\"']+")
known = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)|\b(?:gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9_-]{16,}|eyJ[\w-]+\.[\w-]+\.[\w-]+|(?:AKIA|ASIA)[A-Z0-9]{16})\b|(?<![\w-])AIza[A-Za-z0-9_-]{35}(?![\w-])",
    re.DOTALL,
)
embedded_url = re.compile(
    r"(?i)(\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqps?|https?)://[^\s/@:]+:)[^\s/@]+(@)"
)


def clean_text(value: str) -> str:
    if value.lstrip().startswith(("{", "[")):
        try:
            decoded = json.loads(value)
        except ValueError:
            pass
        else:
            cleaned = redact(decoded)
            if cleaned != decoded:
                return json.dumps(cleaned, ensure_ascii=False)
    value = header.sub(r"\1" + MASK, value)
    value = bearer.sub("Bearer " + MASK, value)
    value = embedded_url.sub(r"\1" + MASK + r"\2", value)
    return known.sub(MASK, assignment.sub(r"\1" + MASK, value))


def redact(value: object) -> object:
    if isinstance(value, dict):
        named = value.get("name")
        return {
            str(k): MASK
            if is_sensitive_key(str(k))
            or k in {"body", "buffer"}
            or (k == "value" and isinstance(named, str) and is_sensitive_key(named))
            else redact(v)
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return clean_text(value) if isinstance(value, str) else value
