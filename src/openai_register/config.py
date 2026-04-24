from __future__ import annotations

import random
import secrets
import tomllib
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

FIRST_NAMES = (
    "James", "John", "Robert", "Michael", "William", "David", "Daniel", "Matthew",
    "Emma", "Olivia", "Ava", "Sophia", "Mia", "Charlotte", "Amelia", "Harper",
)

LAST_NAMES = (
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller", "Davis",
    "Rodriguez", "Martinez", "Lee", "White", "Harris", "Clark", "Lewis", "Robinson",
)


class ConfigError(ValueError):
    """配置错误。"""


@dataclass(frozen=True)
class TempEdumailConfig:
    domain: str | None = None
    poll_timeout_seconds: int = 120
    poll_interval_seconds: float = 5.0


@dataclass(frozen=True)
class MailConfig:
    temp_edumail: TempEdumailConfig


@dataclass(frozen=True)
class AccountConfig:
    password: str | None = None
    first_name: str | None = None
    last_name: str | None = None
    birth_year: int | None = None
    birth_month: int | None = None
    birth_day: int | None = None

    def resolve(self) -> "ResolvedAccountProfile":
        first_name, last_name = _random_name()
        first_name = (self.first_name or "").strip() or first_name
        last_name = (self.last_name or "").strip() or last_name

        if all(value is not None for value in (self.birth_year, self.birth_month, self.birth_day)):
            birth_year = int(self.birth_year)
            birth_month = int(self.birth_month)
            birth_day = int(self.birth_day)
        else:
            birth_year, birth_month, birth_day = _random_birthday()
        _validate_birthday(birth_year, birth_month, birth_day)

        return ResolvedAccountProfile(
            password=self.password or generate_password(),
            first_name=first_name,
            last_name=last_name,
            birth_year=birth_year,
            birth_month=birth_month,
            birth_day=birth_day,
        )


@dataclass(frozen=True)
class ResolvedAccountProfile:
    password: str
    first_name: str
    last_name: str
    birth_year: int
    birth_month: int
    birth_day: int

    @property
    def age(self) -> int:
        return max(18, datetime.now().year - self.birth_year)


@dataclass(frozen=True)
class BrowserConfig:
    chrome_path: str
    headless: bool = True
    incognito: bool = True


@dataclass(frozen=True)
class RunConfig:
    count: int = 1


@dataclass(frozen=True)
class OutputConfig:
    file: Path


@dataclass(frozen=True)
class Retools2APIConfig:
    enabled: bool = False
    base_url: str = "https://retools2api.985100.xyz"
    auth_key: str | None = None
    timeout_seconds: float = 30.0
    verify_tls: bool = True


@dataclass(frozen=True)
class SubmitConfig:
    retools2api: Retools2APIConfig


@dataclass(frozen=True)
class RegisterConfig:
    mail: MailConfig
    account: AccountConfig
    browser: BrowserConfig
    run: RunConfig
    output: OutputConfig
    submit: SubmitConfig
    config_path: Path

    @classmethod
    def load(cls, path: str | Path) -> "RegisterConfig":
        config_path = Path(path).expanduser().resolve()
        with config_path.open("rb") as file_obj:
            raw = tomllib.load(file_obj)

        browser = _require_section(raw, "browser")
        output = _require_section(raw, "output")
        run_section = raw.get("run", {})
        mail_section = raw.get("mail", {})
        account_section = raw.get("account", {})
        submit_section = raw.get("submit", {})
        temp_mail = mail_section.get("temp_edumail", {})
        retools2api = submit_section.get("retools2api", {})

        cfg = cls(
            mail=MailConfig(
                temp_edumail=TempEdumailConfig(
                    domain=_optional_str(temp_mail.get("domain")),
                    poll_timeout_seconds=int(temp_mail.get("poll_timeout_seconds", 120)),
                    poll_interval_seconds=float(temp_mail.get("poll_interval_seconds", 5.0)),
                )
            ),
            account=AccountConfig(
                password=_optional_str(account_section.get("password")),
                first_name=_optional_str(account_section.get("first_name")),
                last_name=_optional_str(account_section.get("last_name")),
                birth_year=_optional_int(account_section.get("birth_year")),
                birth_month=_optional_int(account_section.get("birth_month")),
                birth_day=_optional_int(account_section.get("birth_day")),
            ),
            browser=BrowserConfig(
                chrome_path=_require_non_empty_str(browser, "chrome_path"),
                headless=bool(browser.get("headless", True)),
                incognito=bool(browser.get("incognito", True)),
            ),
            run=RunConfig(
                count=int(run_section.get("count", 1)),
            ),
            output=OutputConfig(file=_resolve_path(config_path.parent, _require_non_empty_str(output, "file"))),
            submit=SubmitConfig(
                retools2api=Retools2APIConfig(
                    enabled=bool(retools2api.get("enabled", False)),
                    base_url=_optional_str(retools2api.get("base_url")) or "https://retools2api.985100.xyz",
                    auth_key=_optional_str(retools2api.get("auth_key")),
                    timeout_seconds=float(retools2api.get("timeout_seconds", 30.0)),
                    verify_tls=bool(retools2api.get("verify_tls", True)),
                )
            ),
            config_path=config_path,
        )
        cfg.validate()
        return cfg

    def validate(self) -> None:
        if self.mail.temp_edumail.poll_timeout_seconds <= 0:
            raise ConfigError("mail.temp_edumail.poll_timeout_seconds 必须 > 0。")
        if self.mail.temp_edumail.poll_interval_seconds <= 0:
            raise ConfigError("mail.temp_edumail.poll_interval_seconds 必须 > 0。")
        # if not self.browser.incognito:
        #     raise ConfigError("browser.incognito 必须为 true。")
        if self.run.count <= 0:
            raise ConfigError("run.count 必须 > 0。")
        if self.submit.retools2api.timeout_seconds <= 0:
            raise ConfigError("submit.retools2api.timeout_seconds 必须 > 0。")
        if not self.submit.retools2api.base_url:
            raise ConfigError("submit.retools2api.base_url 不能为空。")
        self.account.resolve()

    def with_headed(self) -> "RegisterConfig":
        return replace(self, browser=replace(self.browser, headless=False))


def generate_password(length: int = 14) -> str:
    upper = "ABCDEFGHJKLMNPQRSTUVWXYZ"
    lower = "abcdefghjkmnpqrstuvwxyz"
    digits = "23456789"
    symbols = "!@#$%&*?"
    if length < 8:
        raise ValueError("密码长度不能小于 8。")

    chars = [
        secrets.choice(upper),
        secrets.choice(lower),
        secrets.choice(digits),
        secrets.choice(symbols),
    ]
    all_chars = upper + lower + digits + symbols
    chars.extend(secrets.choice(all_chars) for _ in range(length - 4))
    random.SystemRandom().shuffle(chars)
    return "".join(chars)


def _random_name() -> tuple[str, str]:
    return random.choice(FIRST_NAMES), random.choice(LAST_NAMES)


def _random_birthday() -> tuple[int, int, int]:
    current_year = datetime.now().year
    age = random.randint(19, 25)
    year = current_year - age
    month = random.randint(1, 12)
    if month == 2:
        max_day = 29 if year % 4 == 0 and (year % 100 != 0 or year % 400 == 0) else 28
    elif month in {4, 6, 9, 11}:
        max_day = 30
    else:
        max_day = 31
    day = random.randint(1, max_day)
    return year, month, day


def _validate_birthday(year: int, month: int, day: int) -> None:
    try:
        datetime(year=year, month=month, day=day)
    except ValueError as exc:
        raise ConfigError(f"无效生日: {year}-{month}-{day}") from exc

    age = datetime.now().year - year
    if age < 18:
        raise ConfigError("账号生日年龄必须 >= 18。")


def _require_section(raw: dict, *keys: str) -> dict:
    current = raw
    chain: list[str] = []
    for key in keys:
        chain.append(key)
        value = current.get(key)
        if not isinstance(value, dict):
            raise ConfigError(f"缺少配置段: {'.'.join(chain)}")
        current = value
    return current


def _require_non_empty_str(raw: dict, key: str) -> str:
    value = _optional_str(raw.get(key))
    if not value:
        raise ConfigError(f"缺少必填配置: {key}")
    return value


def _optional_str(value: object) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _optional_int(value: object) -> int | None:
    if value is None or value == "":
        return None
    return int(value)


def _resolve_path(base_dir: Path, raw_path: str) -> Path:
    path = Path(raw_path).expanduser()
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    return path
