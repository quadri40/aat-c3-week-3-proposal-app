"""Swap client identifiers for placeholders before text leaves, and swap them back after.

Covers the known form values, plus emails and phone numbers found by pattern. It does not
find other names in free text; that is a go-live checklist item.
"""

import re
import unicodedata
from typing import Any

from app.schemas import Intake

_TOKEN = re.compile(r"\[\[([^\[\]]*)\]\]")
_EMAIL = r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+"
_PHONE = (
    r"\+\d[\d\s().-]{6,17}\d"
    r"|\(\d{2,5}\)[\s.-]?\d[\d\s.-]{4,10}\d"
    r"|(?<![\d.,$£€₦])0\d{2,4}[\s.-]?\d{3,4}[\s.-]?\d{3,4}(?![\d,])"
    r"|(?<![\d.,$£€₦])\d{3}[\s.-]\d{3}[\s.-]\d{4}(?![\d,])"
)
_HONORIFICS = {"mr", "mrs", "ms", "miss", "mx", "dr", "prof", "sir"}
_COMPANY_SUFFIX = re.compile(
    r"[\s,]+(?:ltd|limited|llc|llp|inc|incorporated|corp|corporation|plc|gmbh|co|company)\.?$", re.I
)


class PlaceholderError(ValueError):
    """Messages name placeholders only, never the values behind them."""


def _known_values(intake: Intake) -> dict[str, str]:
    known = {
        "CLIENT_NAME": intake.client_name,
        "CLIENT_EMAIL": intake.client_email,
        "COMPANY_NAME": intake.company_name,
        "SALESPERSON_NAME": intake.salesperson_name,
        "COMPANY_SHORT_NAME": _COMPANY_SUFFIX.sub("", intake.company_name),
    }
    for person in ("CLIENT", "SALESPERSON"):
        words = [
            w.strip(".,") for w in known[f"{person}_NAME"].split() if w.strip(".,").lower() not in _HONORIFICS
        ]
        if len(words) > 1:
            known[f"{person}_FIRST_NAME"] = words[0]
            known[f"{person}_LAST_NAME"] = words[-1]
    return {k: unicodedata.normalize("NFC", v) for k, v in known.items() if len(v.strip()) > 1}


class Masker:
    def __init__(self, intake: Intake, previous: dict[str, str] | None = None):
        self._known = _known_values(intake)
        # Values found by pattern keep their number for the life of the proposal.
        self._found = {k: v for k, v in (previous or {}).items() if re.match(r"(EMAIL|PHONE)_\d+$", k)}
        self._by_value: dict[str, str] = {}
        for key, value in {**self._known, **self._found}.items():
            self._by_value.setdefault(value.casefold(), key)
        self._pattern = self._build_pattern()

    @property
    def mapping(self) -> dict[str, str]:
        return {**self._known, **self._found}

    def _build_pattern(self) -> re.Pattern[str]:
        # One pass over the original text, so a placeholder is never itself masked.
        parts = [f"(?P<email>{_EMAIL})", f"(?P<phone>{_PHONE})"]
        for key in sorted(self._known, key=lambda k: -len(self._known[k])):
            if key == "CLIENT_EMAIL":
                continue
            value = r"\s+".join(re.escape(word) for word in self._known[key].split())
            # A first name alone is matched with its capital, so "will" isn't read as "Will".
            flags = "" if key.endswith(("FIRST_NAME", "LAST_NAME")) else "i"
            parts.append(f"(?P<{key}>(?<!\\w)(?{flags}:{value})(?!\\w))")
        return re.compile("|".join(parts))

    def mask(self, text: str) -> str:
        text = unicodedata.normalize("NFC", text)
        # Text that already looks like a placeholder must not be restored as if it were ours.
        text = re.sub(r"\[{2,}", "[", text)
        text = re.sub(r"\]{2,}", "]", text)
        return self._pattern.sub(self._replace, text)

    def _replace(self, match: re.Match[str]) -> str:
        kind = match.lastgroup or ""
        value = match.group()
        if kind not in ("email", "phone"):
            return f"[[{kind}]]"
        key = self._by_value.get(value.casefold())
        if key is None:
            prefix = kind.upper()
            key = f"{prefix}_{sum(k.startswith(prefix) for k in self._found) + 1}"
            self._found[key] = value
            self._by_value[value.casefold()] = key
        return f"[[{key}]]"

    def problems(self, text: str) -> list[str]:
        """Altered or invented placeholders in model output."""
        mapping = self.mapping
        found = [
            f"Unknown placeholder [[{name[:40]}]]" for name in _TOKEN.findall(text) if name not in mapping
        ]
        rest = _TOKEN.sub(" ", text)
        if "[[" in rest or "]]" in rest:
            found.append("A placeholder has broken brackets")
        for key in mapping:
            if re.search(rf"(?<!\w){key}(?!\w)", rest):
                found.append(f"Placeholder {key} is missing its double brackets")
        return found

    def restore(self, value: Any) -> Any:
        if isinstance(value, str):
            if self.problems(value):
                raise PlaceholderError("Refusing to restore text with altered placeholders")
            return _TOKEN.sub(lambda m: self.mapping[m.group(1)], value)
        if isinstance(value, list):
            return [self.restore(item) for item in value]
        if isinstance(value, dict):
            return {key: self.restore(item) for key, item in value.items()}
        return value
