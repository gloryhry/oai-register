from __future__ import annotations

from openai_register.mail.edumail_api import MailMessage
from openai_register.mail.temp_edumail import extract_openai_verification_code


def message(mid: int, sender: str, subject: str, content: str = "") -> MailMessage:
    return MailMessage(
        id=mid,
        subject=subject,
        sender_email=sender,
        sender_name=None,
        timestamp=None,
        date=None,
        datediff=None,
        content=content,
    )


def test_extract_openai_verification_code_prefers_openai_sender() -> None:
    result = extract_openai_verification_code(
        [
            message(1, "spam@example.com", "code 111111"),
            message(2, "noreply@tm.openai.com", "Your ChatGPT code is 222222"),
        ]
    )
    assert result is not None
    assert result.code == "222222"
    assert result.message_id == 2


def test_extract_openai_verification_code_skips_seen_message_ids() -> None:
    result = extract_openai_verification_code(
        [message(7, "noreply@tm.openai.com", "Your code is 333333")],
        seen_message_ids={7},
    )
    assert result is None


def test_extract_openai_verification_code_ignores_unrelated_six_digits_in_html() -> None:
    result = extract_openai_verification_code(
        [
            message(
                9,
                "noreply@tm.openai.com",
                "OpenAI verification code: 654321",
                '<html><body><span data-id="202123"></span><p>reference only</p></body></html>',
            )
        ]
    )
    assert result is not None
    assert result.code == "654321"
