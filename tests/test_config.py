from __future__ import annotations

from pathlib import Path

from openai_register.config import RegisterConfig


def test_load_config_resolves_defaults(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        '''
[mail.temp_edumail]
poll_timeout_seconds = 90
poll_interval_seconds = 2

[browser]
chrome_path = "/bin/google-chrome"
headless = true
incognito = true

[output]
file = "./result.json"
''',
        encoding="utf-8",
    )

    config = RegisterConfig.load(config_path)
    profile = config.account.resolve()

    assert config.output.file == (tmp_path / "result.json").resolve()
    assert config.mail.temp_edumail.poll_timeout_seconds == 90
    assert config.mail.temp_edumail.poll_interval_seconds == 2
    assert config.browser.incognito is True
    assert config.submit.retools2api.enabled is False
    assert config.submit.retools2api.base_url == "https://retools2api.985100.xyz"
    assert config.submit.retools2api.timeout_seconds == 30.0
    assert profile.password
    assert profile.first_name
    assert profile.last_name
    assert profile.birth_year <= 2008
    assert 1 <= profile.birth_month <= 12
    assert 1 <= profile.birth_day <= 31


def test_load_config_supports_retools2api_submit_settings(tmp_path: Path) -> None:
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        '''
[mail.temp_edumail]
poll_timeout_seconds = 90
poll_interval_seconds = 2

[browser]
chrome_path = "/bin/google-chrome"
headless = true
incognito = true

[output]
file = "./result.json"

[submit.retools2api]
enabled = true
base_url = "https://example.com"
auth_key = "secret-key"
timeout_seconds = 12
verify_tls = false
''',
        encoding="utf-8",
    )

    config = RegisterConfig.load(config_path)

    assert config.submit.retools2api.enabled is True
    assert config.submit.retools2api.base_url == "https://example.com"
    assert config.submit.retools2api.auth_key == "secret-key"
    assert config.submit.retools2api.timeout_seconds == 12.0
    assert config.submit.retools2api.verify_tls is False
