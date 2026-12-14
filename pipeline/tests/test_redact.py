"""Redaction primitives: Secret, Redactor and the logging filter."""

import io
import logging
import pickle

import pytest
from sigapi_pipeline.redact import PLACEHOLDER, RedactingFilter, Redactor, Secret


def test_secret_is_hidden_everywhere_but_reveal(secret):
    value = Secret(secret)
    assert value.reveal() == secret
    assert repr(value) == str(value) == f"{value}" == f"{value!r}" == PLACEHOLDER
    assert value == Secret(secret)
    assert value != Secret(secret + "0")
    with pytest.raises(TypeError):
        pickle.dumps(value)


def test_empty_secret_is_rejected():
    with pytest.raises(ValueError):
        Secret("")


def test_redactor_replaces_every_occurrence(secret):
    redact = Redactor(Secret(secret))
    text = f"GET https://host/api/area/csv/{secret}/SRC failed; retry {secret}"
    assert (
        redact(text)
        == f"GET https://host/api/area/csv/{PLACEHOLDER}/SRC failed; retry {PLACEHOLDER}"
    )


def test_redactor_also_knows_the_url_quoted_form():
    redact = Redactor(Secret("a b/c+d"))
    assert redact("x a b/c+d y a%20b%2Fc%2Bd z") == f"x {PLACEHOLDER} y {PLACEHOLDER} z"


def test_redactor_without_secret_changes_nothing():
    assert Redactor(None)("plain text") == "plain text"


def test_redactor_accepts_non_string_objects(secret):
    assert Redactor(Secret(secret))(ValueError(f"bad {secret}")) == f"bad {PLACEHOLDER}"


def test_logging_filter_redacts_message_arguments_and_traceback(secret):
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.addFilter(RedactingFilter(Redactor(Secret(secret))))
    logger = logging.getLogger("test_redact.filter")
    logger.addHandler(handler)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    try:
        logger.info("url=%s", f"https://host/?MAP_KEY={secret}")
        logger.info("literal " + secret)
        try:
            raise RuntimeError(f"request to /csv/{secret}/ failed")
        except RuntimeError:
            logger.exception("fetch failed")
    finally:
        logger.removeHandler(handler)
    output = stream.getvalue()
    assert secret not in output
    assert output.count(PLACEHOLDER) == 3
    assert "RuntimeError" in output  # the traceback is still there, only the key is gone
