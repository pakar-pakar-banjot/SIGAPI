"""MAP_KEY redaction for logs, errors and run-log text (03-etl-spec §8: the key is replaced by ``<MAP_KEY>``).

The key travels in the URL path of the Area API and in the query string of ``mapkey_status``, so every text
that may quote a URL, an exception or a response body goes through a :class:`Redactor` before it is logged,
raised or stored.
"""

import logging
from urllib.parse import quote

PLACEHOLDER = "<MAP_KEY>"


class Secret:
    """A secret value that never shows up in ``repr``/``str``/f-strings; call :meth:`reveal` to use it."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        if not value:
            raise ValueError("empty secret")
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return PLACEHOLDER

    __str__ = __repr__

    def __format__(self, format_spec: str) -> str:
        return PLACEHOLDER

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Secret) and other._value == self._value

    def __hash__(self) -> int:
        return hash(self._value)

    def __reduce__(self):
        raise TypeError("Secret cannot be pickled")


class Redactor:
    """Replaces every known form of the secret (raw and URL-quoted) with the placeholder."""

    def __init__(self, *secrets: Secret | None) -> None:
        forms: set[str] = set()
        for secret in secrets:
            if secret is not None:
                value = secret.reveal()
                forms.update({value, quote(value, safe="")})
        # Longest first, so a form that contains another one is replaced as a whole.
        self._forms = tuple(sorted(forms, key=len, reverse=True))

    def __call__(self, text: object) -> str:
        out = str(text)
        for form in self._forms:
            out = out.replace(form, PLACEHOLDER)
        return out


class RedactingFilter(logging.Filter):
    """Defence in depth for handlers: redacts the formatted message and any traceback of a log record.

    Add it to every handler of a process that holds the MAP_KEY (``handler.addFilter(...)``); a filter on a
    logger would not see records of child loggers.
    """

    def __init__(self, redactor: Redactor) -> None:
        super().__init__()
        self._redact = redactor

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self._redact(record.getMessage())
        record.args = None
        if record.exc_info:
            if not record.exc_text:
                record.exc_text = logging.Formatter().formatException(record.exc_info)
            record.exc_text = self._redact(record.exc_text)
        if record.stack_info:
            record.stack_info = self._redact(record.stack_info)
        return True
