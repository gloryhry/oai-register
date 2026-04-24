from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

from ..browser import BrowserSession
from ..config import ResolvedAccountProfile

SIGNUP_TIMEOUT_SECONDS = 45.0
VERIFICATION_TIMEOUT_SECONDS = 60.0
PROFILE_TIMEOUT_SECONDS = 45.0
PAGE_STATE_STALL_TIMEOUT_SECONDS = 60.0


class SignupFlowError(RuntimeError):
    """注册流程错误。"""


class EmailAlreadyExistsError(SignupFlowError):
    """邮箱已存在。"""


class PhoneVerificationRequiredError(SignupFlowError):
    """流程进入手机号页面。"""


@dataclass(frozen=True)
class SignupFlowResult:
    final_url: str
    final_state: str


def _is_transient_page_error(error: Exception) -> bool:
    name = type(error).__name__
    message = str(error).lower()
    return name in {"ContextLostError", "PageDisconnectedError"} or "页面被刷新" in message or "context lost" in message


class SignupFlow:
    def __init__(self, browser: BrowserSession) -> None:
        self.browser = browser
        self.page = browser.page
        self._last_progress_signature: str | None = None
        self._last_progress_at: float | None = None

    def run(
        self,
        *,
        oauth_url: str,
        email: str,
        password: str,
        account_profile: ResolvedAccountProfile,
        code_supplier,
    ) -> SignupFlowResult:
        self.browser.open(oauth_url, timeout=SIGNUP_TIMEOUT_SECONDS)
        self.browser.wait_until(
            lambda: self._inspect_state(allow_unknown=True),
            timeout_seconds=SIGNUP_TIMEOUT_SECONDS,
            description="等待 OAuth 注册页面可识别",
        )

        self.submit_email(email)
        self.wait_for_states({"password_page"}, timeout_seconds=SIGNUP_TIMEOUT_SECONDS)

        self.submit_password(email=email, password=password)
        state = self.wait_for_post_password_state(password=password, timeout_seconds=VERIFICATION_TIMEOUT_SECONDS)
        if state["state"] == "verification_page":
            code = code_supplier()
            self.fill_verification_code(code)
            state = self.wait_for_states({"profile_page", "consent_page", "done"}, timeout_seconds=VERIFICATION_TIMEOUT_SECONDS)

        if state["state"] == "profile_page":
            self.fill_profile(account_profile)
            state = self.wait_for_states({"consent_page", "done", "unknown"}, timeout_seconds=PROFILE_TIMEOUT_SECONDS, allow_unknown=True)

        if state["state"] == "consent_page":
            self.accept_consent()
            time.sleep(2.0)
            state = self._inspect_state(allow_unknown=True)

        return SignupFlowResult(final_url=self.browser.current_url(self.page), final_state=state["state"])

    def submit_email(self, email: str) -> None:
        state = self._inspect_state(allow_unknown=True)
        if state["state"] == "password_page":
            displayed_email = (state.get("displayedEmail") or "").strip().lower()
            if displayed_email and displayed_email != email.strip().lower():
                raise SignupFlowError(f"当前密码页邮箱为 {displayed_email}，与目标邮箱 {email} 不一致。")
            return
        if state["state"] not in {"entry_home", "email_page", "unknown"}:
            raise SignupFlowError(f"当前页面不在注册入口或邮箱页: {state}")
        if state["state"] == "entry_home":
            click_result = self.page.run_js(_CLICK_SIGNUP_TRIGGER_JS)
            self.browser.log(f"步骤 2 点击注册入口结果: {click_result}")
            if not isinstance(click_result, dict) or not click_result.get("clicked"):
                raise SignupFlowError(f"步骤 2 无法定位注册入口按钮: {click_result}")

            wait_deadline = time.monotonic() + 10.0
            while time.monotonic() < wait_deadline:
                try:
                    state = self._inspect_state(allow_unknown=True)
                except Exception as exc:
                    if _is_transient_page_error(exc):
                        time.sleep(0.25)
                        continue
                    raise
                if state["state"] in {"email_page", "password_page"}:
                    break
                time.sleep(0.25)

            if state["state"] == "password_page":
                displayed_email = (state.get("displayedEmail") or "").strip().lower()
                if displayed_email and displayed_email != email.strip().lower():
                    raise SignupFlowError(f"当前密码页邮箱为 {displayed_email}，与目标邮箱 {email} 不一致。")
                return

        result = self.page.run_js(_SUBMIT_EMAIL_JS, email)
        self.browser.log(f"步骤 2 提交邮箱结果: {result}")
        if not isinstance(result, dict):
            raise SignupFlowError(f"步骤 2 脚本未返回有效结果: {result!r}")
        if not result.get("submitted"):
            raise SignupFlowError(f"步骤 2 提交邮箱失败: {result}")

    def submit_password(self, *, email: str, password: str) -> None:
        deadline = time.monotonic() + SIGNUP_TIMEOUT_SECONDS
        last_result: Any = None
        normalized_email = email.strip().lower()
        while time.monotonic() < deadline:
            try:
                state = self._inspect_state(allow_unknown=True)
            except Exception as exc:
                if _is_transient_page_error(exc):
                    time.sleep(0.25)
                    continue
                raise

            if state["state"] != "password_page":
                raise SignupFlowError(f"当前不在密码页: {state}")

            displayed_email = (state.get("displayedEmail") or "").strip().lower()
            if displayed_email and displayed_email != normalized_email:
                raise SignupFlowError(f"当前密码页邮箱为 {displayed_email}，与目标邮箱 {email} 不一致。")

            result = self.page.run_js(_SUBMIT_PASSWORD_JS, password)
            last_result = result
            self.browser.log(f"步骤 3 提交密码结果: {result}")
            if isinstance(result, dict) and result.get("submitted"):
                return
            time.sleep(0.5)

        raise SignupFlowError(f"步骤 3 提交密码失败: {last_result}")

    def wait_for_post_password_state(self, *, password: str, timeout_seconds: float) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_seconds
        last_state: dict[str, Any] | None = None
        recovery_count = 0
        resubmit_count = 0
        last_submit_at = 0.0

        while time.monotonic() < deadline:
            try:
                state = self._inspect_state(allow_unknown=True)
            except Exception as exc:
                if _is_transient_page_error(exc):
                    time.sleep(0.25)
                    continue
                raise

            last_state = state
            current = state["state"]
            if current in {"verification_page", "profile_page", "consent_page", "done"}:
                return state

            if current == "retry_page":
                recovery_count += 1
                if recovery_count > 3:
                    raise SignupFlowError(f"步骤 3 提交后连续进入重试页 {recovery_count - 1} 次，页面仍未恢复。")
                result = self.page.run_js(_RECOVER_RETRY_PAGE_JS)
                self.browser.log(f"步骤 3 收尾：检测到重试页，恢复结果: {result}")
                time.sleep(1.2)
                continue

            if current == "password_page" and time.monotonic() - last_submit_at >= 1.5:
                resubmit_count += 1
                if resubmit_count > 4:
                    raise SignupFlowError(f"步骤 3 提交后仍停留在密码页，已重试 {resubmit_count - 1} 次。最后状态: {state}")
                result = self.page.run_js(_SUBMIT_PASSWORD_JS, password)
                self.browser.log(f"步骤 3 收尾：页面仍停留在密码页，重提密码结果: {result}")
                last_submit_at = time.monotonic()
                time.sleep(1.0)
                continue

            time.sleep(0.25)

        self.browser.snapshot(f"post-password-timeout-{(last_state or {}).get('state', 'unknown')}", tab=self.page)
        raise SignupFlowError(f"步骤 3 提交后等待下一页面超时，最后状态: {last_state}")

    def fill_verification_code(self, code: str) -> None:
        result = self.page.run_js(_FILL_CODE_JS, code)
        self.browser.log(f"步骤 4 填写验证码结果: {result}")
        if not result or not result.get("submitted"):
            raise SignupFlowError("验证码页存在，但未能填写或提交验证码。")

    def trigger_resend_code(self) -> bool:
        result = self.page.run_js(_RESEND_CODE_JS)
        self.browser.log(f"尝试重发验证码: {result}")
        return bool(result)

    def monitor_page_progress(self) -> dict[str, Any]:
        return self._inspect_state(allow_unknown=True)

    def fill_profile(self, profile: ResolvedAccountProfile) -> None:
        payload = {
            "fullName": f"{profile.first_name} {profile.last_name}",
            "year": profile.birth_year,
            "month": profile.birth_month,
            "day": profile.birth_day,
            "age": profile.age,
        }
        result = self.page.run_js(_FILL_PROFILE_JS, payload)
        self.browser.log(f"步骤 5 填写资料结果: {result}")
        if not result or not result.get("submitted"):
            raise SignupFlowError(f"资料页填写失败: {result}")

    def accept_consent(self) -> None:
        result = self.page.run_js(_CONSENT_CONTINUE_JS)
        self.browser.log(f"同意 OAuth 授权结果: {result}")
        if not result:
            raise SignupFlowError("检测到 consent 页面，但未找到 Continue 按钮。")

    def wait_for_states(
        self,
        states: set[str],
        *,
        timeout_seconds: float,
        allow_unknown: bool = False,
    ) -> dict[str, Any]:
        deadline = time.monotonic() + timeout_seconds
        last_state: dict[str, Any] | None = None
        while time.monotonic() < deadline:
            try:
                state = self._inspect_state(allow_unknown=allow_unknown)
            except Exception as exc:
                if _is_transient_page_error(exc):
                    last_state = {
                        "state": "navigating",
                        "error": f"{type(exc).__name__}: {exc}",
                    }
                    time.sleep(0.25)
                    continue
                raise
            last_state = state
            if state["state"] in states:
                return state
            time.sleep(0.25)
        self.browser.snapshot(f"signup-wait-timeout-{(last_state or {}).get('state', 'unknown')}", tab=self.page)
        raise SignupFlowError(f"等待页面状态超时，最后状态: {last_state}")

    def _inspect_state(self, allow_unknown: bool = False) -> dict[str, Any]:
        state = self.page.run_js(_INSPECT_STATE_JS)
        self.browser.log(f"页面状态: {state}")
        if not isinstance(state, dict):
            raise SignupFlowError(f"页面状态脚本未返回对象，实际返回: {state!r}")
        current = state.get("state", "unknown")
        if current == "email_exists_error":
            raise EmailAlreadyExistsError("检测到邮箱已存在。")
        if current == "add_phone_page":
            raise PhoneVerificationRequiredError("流程进入 add-phone / 手机号页面。")
        if not allow_unknown and current == "unknown":
            text = (state.get("bodyTextPreview") or "").strip()
            if text:
                self.browser.log(f"未知页面正文预览: {text}")
        self._observe_page_progress(state)
        return state

    def _observe_page_progress(self, state: dict[str, Any], *, now: float | None = None) -> None:
        timestamp = time.monotonic() if now is None else now
        signature = self._build_page_progress_signature(state)
        if self._last_progress_signature != signature:
            self._last_progress_signature = signature
            self._last_progress_at = timestamp
            return
        if self._last_progress_at is None:
            self._last_progress_at = timestamp
            return
        stalled_for = timestamp - self._last_progress_at
        if stalled_for < PAGE_STATE_STALL_TIMEOUT_SECONDS:
            return
        state_name = str(state.get("state") or "unknown")
        self.browser.snapshot(f"signup-stalled-{state_name}", tab=self.page)
        raise SignupFlowError(
            f"页面状态已连续 {int(PAGE_STATE_STALL_TIMEOUT_SECONDS)} 秒无变化，当前状态: {state}"
        )

    @staticmethod
    def _build_page_progress_signature(state: dict[str, Any]) -> tuple[str, str, str, str]:
        return (
            str(state.get("state") or ""),
            str(state.get("url") or ""),
            str(state.get("displayedEmail") or ""),
            str(state.get("bodyTextPreview") or ""),
        )


_INSPECT_STATE_JS = r'''
const isVisible = (el) => {
  if (!el) return false;
  const style = window.getComputedStyle(el);
  const rect = el.getBoundingClientRect();
  return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
};
const actionText = (el) => [el?.textContent, el?.value, el?.getAttribute?.('aria-label'), el?.title]
  .filter(Boolean).join(' ').replace(/\s+/g, ' ').trim();
const pageText = (document.body?.innerText || document.body?.textContent || '').replace(/\s+/g, ' ').trim();
const emailInput = Array.from(document.querySelectorAll('input[type="email"], input[name="email"], input[name="username"], input[id*="email"], input[placeholder*="email" i]')).find(isVisible);
const passwordInput = Array.from(document.querySelectorAll('input[type="password"], input[name*="password" i], input[autocomplete="new-password"], input[autocomplete="current-password"]')).find(isVisible);
const signupTrigger = Array.from(document.querySelectorAll('a, button, [role="button"], [role="link"]')).find((el) => isVisible(el) && /免费注册|立即注册|注册|sign\s*up|register|create\s*account|create account/i.test(actionText(el)));
const codeInput = Array.from(document.querySelectorAll('input[name="code"], input[name="otp"], input[autocomplete="one-time-code"], input[type="text"][maxlength="6"], input[type="tel"][maxlength="6"], input[inputmode="numeric"]')).find(isVisible);
const splitInputs = Array.from(document.querySelectorAll('input[maxlength="1"]')).filter(isVisible);
const resendButton = Array.from(document.querySelectorAll('button, a, [role="button"], [role="link"], input[type="button"], input[type="submit"]')).find((el) => isVisible(el) && /重新发送|重发|resend|send again|didn'?t receive/i.test(actionText(el)));
const nameInput = Array.from(document.querySelectorAll('input[name="name"], input[autocomplete="name"], input[placeholder*="全名"], input[placeholder*="name" i]')).find(isVisible);
const ageInput = Array.from(document.querySelectorAll('input[name="age"]')).find(isVisible);
const birthdayInput = document.querySelector('input[name="birthday"]');
const yearSpinner = Array.from(document.querySelectorAll('[role="spinbutton"][data-type="year"]')).find(isVisible);
const phoneInput = Array.from(document.querySelectorAll('input[type="tel"]')).find((el) => isVisible(el) && String(el.maxLength || '') !== '6');
const consentButton = Array.from(document.querySelectorAll('button, input[type="submit"], [role="button"]')).find((el) => isVisible(el) && /继续|continue/i.test(actionText(el)));
const retryButton = Array.from(document.querySelectorAll('button, input[type="submit"], [role="button"]')).find((el) => isVisible(el) && /重试|try\s+again/i.test(actionText(el)));
const displayedEmailMatch = pageText.match(/[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i);
const consentLike = /authorize|授权|codex/i.test(pageText) && /chatgpt/i.test(pageText);
let state = 'unknown';
if (/already exists|帐户已存在|电子邮件地址相关联的帐户已存在/i.test(pageText)) {
  state = 'email_exists_error';
} else if (retryButton && /糟糕，出错了|something\s+went\s+wrong|oops|timed\s+out|operation\s+timed\s+out|405\s+method\s+not\s+allowed/i.test(pageText)) {
  state = 'retry_page';
} else if (phoneInput || /add[\s-]*phone|手机号|phone number|telephone/i.test(pageText)) {
  state = 'add_phone_page';
} else if (nameInput || ageInput || birthdayInput || yearSpinner) {
  state = 'profile_page';
} else if (codeInput || splitInputs.length >= 6 || resendButton || /email verification|check your inbox|输入验证码|we just sent|verification code/i.test(pageText)) {
  state = 'verification_page';
} else if (passwordInput || /\/create-account\/password(?:[/?#]|$)/i.test(location.pathname || '')) {
  state = 'password_page';
} else if (emailInput) {
  state = 'email_page';
} else if (signupTrigger) {
  state = 'entry_home';
} else if (consentButton && consentLike) {
  state = 'consent_page';
} else if (/(chatgpt\.com|chat\.openai\.com)$/i.test(location.hostname || '') && !/sign in|login|register|验证码|verification/i.test(pageText)) {
  state = 'done';
}
return {
  state,
  url: location.href,
  displayedEmail: displayedEmailMatch ? displayedEmailMatch[0].toLowerCase() : '',
  bodyTextPreview: pageText.slice(0, 240),
};
'''

_SUBMIT_EMAIL_JS = r'''
function(email) {
  const isVisible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
  };
  const isEnabled = (el) => Boolean(el) && !el.disabled && el.getAttribute('aria-disabled') !== 'true';
  const actionText = (el) => [el?.textContent, el?.value, el?.getAttribute?.('aria-label'), el?.title]
    .filter(Boolean).join(' ').replace(/\s+/g, ' ').trim();
  const fillInput = (input, value) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    if (setter) {
      setter.call(input, value);
    } else {
      input.value = value;
    }
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
  };
  const triggerSubmit = (button) => {
    const form = button?.form || button?.closest?.('form');
    if (button && typeof button.click === 'function') {
      button.click();
      return;
    }
    if (form && typeof form.requestSubmit === 'function') {
      form.requestSubmit(button);
      return;
    }
  };
  const isSsoButton = (el) => /google|apple|手机|phone/i.test(actionText(el));
  const emailInput = Array.from(document.querySelectorAll('input[type="email"], input[name="email"], input[name="username"], input[id*="email"], input[placeholder*="email" i]')).find(isVisible);
  if (!emailInput) {
    return {
      submitted: false,
      reason: 'email_input_not_found',
      url: location.href,
    };
  }
  emailInput.focus();
  fillInput(emailInput, email);
  emailInput.blur();

  const directSubmit = Array.from(document.querySelectorAll('button[type="submit"], input[type="submit"]'))
    .find((el) => isVisible(el) && !isSsoButton(el));
  const button = directSubmit || Array.from(document.querySelectorAll('button, a, [role="button"], [role="link"], input[type="button"], input[type="submit"]'))
    .find((el) => {
      if (!isVisible(el) || !isEnabled(el) || isSsoButton(el)) return false;
      return /continue|next|submit|继续|下一步/i.test(actionText(el));
    });
  if (!button) {
    return { submitted: false, reason: 'continue_button_not_found' };
  }
  window.setTimeout(() => {
    try {
      triggerSubmit(button);
    } catch (error) {
      console.error('[openai-register] deferred signup email submit failed:', error);
    }
  }, 120);
  return { submitted: true, buttonText: actionText(button) };
}
'''

_CLICK_SIGNUP_TRIGGER_JS = r'''
function() {
  const isVisible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
  };
  const actionText = (el) => [el?.textContent, el?.value, el?.getAttribute?.('aria-label'), el?.title]
    .filter(Boolean).join(' ').replace(/\s+/g, ' ').trim();
  const candidates = Array.from(document.querySelectorAll(
    '[data-testid="signup-button"], button[data-testid*="signup"], a[data-testid*="signup"], button, a, [role="button"], [role="link"]'
  ));
  const trigger = candidates.find((el) => {
    if (!isVisible(el)) return false;
    const text = actionText(el);
    const testId = el.getAttribute?.('data-testid') || '';
    const href = el.getAttribute?.('href') || '';
    return testId === 'signup-button'
      || /免费注册|立即注册|注册|sign\s*up|register|create\s*account|create account|get started|开始使用/i.test(text)
      || /\/auth\/signup/i.test(href);
  });
  if (!trigger) {
    return {
      clicked: false,
      reason: 'signup_trigger_not_found',
      url: location.href,
    };
  }
  trigger.click();
  return {
    clicked: true,
    text: actionText(trigger),
    testId: trigger.getAttribute?.('data-testid') || '',
    href: trigger.getAttribute?.('href') || '',
    url: location.href,
  };
}
'''

_SUBMIT_PASSWORD_JS = r'''
function(password) {
  const isVisible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
  };
  const isEnabled = (el) => Boolean(el) && !el.disabled && el.getAttribute('aria-disabled') !== 'true';
  const actionText = (el) => [el?.textContent, el?.value, el?.getAttribute?.('aria-label'), el?.title]
    .filter(Boolean).join(' ').replace(/\s+/g, ' ').trim();
  const fillInput = (input, value) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    if (setter) {
      setter.call(input, value);
    } else {
      input.value = value;
    }
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
  };
  const triggerSubmit = (button) => {
    const form = button?.form || button?.closest?.('form');
    if (button && typeof button.click === 'function') {
      button.click();
      return;
    }
    if (form && typeof form.requestSubmit === 'function') {
      form.requestSubmit(button);
      return;
    }
  };
  const input = Array.from(document.querySelectorAll('input[type="password"], input[name*="password" i], input[autocomplete="new-password"]')).find(isVisible);
  if (!input) {
    return { submitted: false, reason: 'password_input_not_found' };
  }
  input.focus();
  fillInput(input, password);
  input.blur();

  const directSubmit = Array.from(document.querySelectorAll('button[type="submit"], input[type="submit"]'))
    .find((el) => isVisible(el));
  const button = directSubmit || Array.from(document.querySelectorAll('button, [role="button"], input[type="button"], input[type="submit"]'))
    .find((el) => isVisible(el) && isEnabled(el) && /continue|sign\s*up|submit|注册|创建|create/i.test(actionText(el)));
  if (!button) {
    return { submitted: false, reason: 'submit_button_not_found' };
  }
  window.setTimeout(() => {
    try {
      triggerSubmit(button);
    } catch (error) {
      console.error('[openai-register] deferred signup password submit failed:', error);
    }
  }, 120);
  return { submitted: true, buttonText: actionText(button) };
}
'''

_FILL_CODE_JS = r'''
function(code) {
  const isVisible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
  };
  const isEnabled = (el) => Boolean(el) && !el.disabled && el.getAttribute('aria-disabled') !== 'true';
  const actionText = (el) => [el?.textContent, el?.value, el?.getAttribute?.('aria-label'), el?.title]
    .filter(Boolean).join(' ').replace(/\s+/g, ' ').trim();
  const setInputValue = (input, value) => {
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    if (setter) {
      setter.call(input, String(value));
    } else {
      input.value = String(value);
    }
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
  };
  const triggerSubmit = (button) => {
    const form = button?.form || button?.closest?.('form');
    if (button && typeof button.click === 'function') {
      button.click();
      return;
    }
    if (form && typeof form.requestSubmit === 'function') {
      form.requestSubmit(button);
      return;
    }
  };
  const isSsoButton = (el) => /google|apple|手机|phone/i.test(actionText(el));
  const splitInputs = Array.from(document.querySelectorAll('input[maxlength="1"]')).filter(isVisible);
  if (splitInputs.length >= 6) {
    code.split('').slice(0, 6).forEach((char, index) => {
      const el = splitInputs[index];
      el.focus();
      setInputValue(el, char);
      el.blur();
    });
  } else {
    const input = Array.from(document.querySelectorAll('input[name="code"], input[name="otp"], input[autocomplete="one-time-code"], input[type="text"][maxlength="6"], input[type="tel"][maxlength="6"], input[inputmode="numeric"]')).find(isVisible);
    if (!input) {
      return { submitted: false, reason: 'code_input_not_found' };
    }
    input.focus();
    setInputValue(input, code);
    input.blur();
  }
  const directSubmit = Array.from(document.querySelectorAll('button[type="submit"], input[type="submit"]'))
    .find((el) => isVisible(el) && !isSsoButton(el));
  const button = directSubmit || Array.from(document.querySelectorAll('button, [role="button"], input[type="button"], input[type="submit"]'))
    .find((el) => isVisible(el) && isEnabled(el) && !isSsoButton(el) && /continue|next|submit|继续|下一步|verify/i.test(actionText(el)));
  if (button) {
    window.setTimeout(() => {
      try {
        triggerSubmit(button);
      } catch (error) {
        console.error('[openai-register] deferred verification submit failed:', error);
      }
    }, 120);
  }
  return { submitted: true };
}
'''

_RESEND_CODE_JS = r'''
const isVisible = (el) => {
  if (!el) return false;
  const style = window.getComputedStyle(el);
  const rect = el.getBoundingClientRect();
  return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
};
const actionText = (el) => [el?.textContent, el?.value, el?.getAttribute?.('aria-label'), el?.title]
  .filter(Boolean).join(' ').replace(/\s+/g, ' ').trim();
const button = Array.from(document.querySelectorAll('button, a, [role="button"], [role="link"], input[type="button"], input[type="submit"]')).find((el) => isVisible(el) && /重新发送|重发|resend|send again|didn'?t receive/i.test(actionText(el)));
if (!button) {
  return false;
}
button.click();
return true;
'''

_FILL_PROFILE_JS = r'''
function(payload) {
  const isVisible = (el) => {
    if (!el) return false;
    const style = window.getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
  };
  const isEnabled = (el) => Boolean(el) && !el.disabled && el.getAttribute('aria-disabled') !== 'true';
  const actionText = (el) => [el?.textContent, el?.value, el?.getAttribute?.('aria-label'), el?.title]
    .filter(Boolean).join(' ').replace(/\s+/g, ' ').trim();
  const normalizeText = (text) => String(text || '').replace(/\s+/g, ' ').trim();
  const setInputValue = (input, value) => {
    input.focus();
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, 'value')?.set;
    if (setter) {
      setter.call(input, String(value));
    } else {
      input.value = String(value);
    }
    input.dispatchEvent(new Event('input', { bubbles: true }));
    input.dispatchEvent(new Event('change', { bubbles: true }));
    input.blur();
  };
  const setSelectValue = (select, value) => {
    select.value = String(value);
    select.dispatchEvent(new Event('input', { bubbles: true }));
    select.dispatchEvent(new Event('change', { bubbles: true }));
  };
  const findStep5AllConsentCheckbox = () => {
    const isAllConsentText = (text) => {
      const normalized = normalizeText(text).toLowerCase();
      return /i\s+agree\s+to\s+all\s+of\s+the\s+following/i.test(normalized)
        || normalized.includes('我同意以下所有各项')
        || normalized.includes('同意以下所有各项')
        || normalized.includes('我同意所有')
        || normalized.includes('全部同意');
    };
    const candidates = Array.from(document.querySelectorAll('input[type="checkbox"]'));
    return candidates.find((el) => {
      const label = el.closest?.('label');
      if (!isVisible(el) && !(label && isVisible(label))) return false;
      return isAllConsentText([
        label?.textContent || '',
        el.getAttribute?.('aria-label') || '',
        el.getAttribute?.('title') || '',
        el.getAttribute?.('name') || '',
      ].join(' '));
    }) || null;
  };
  const isCheckboxChecked = (checkbox) => {
    if (!checkbox) return false;
    if (checkbox.checked === true) return true;
    const ariaChecked = String(
      checkbox.getAttribute?.('aria-checked')
      || checkbox.closest?.('[role="checkbox"]')?.getAttribute?.('aria-checked')
      || ''
    ).toLowerCase();
    return ariaChecked === 'true';
  };
  const findBirthdayReactAriaSelect = (labelText) => {
    const normalizedLabel = normalizeText(labelText);
    const roots = document.querySelectorAll('.react-aria-Select');
    for (const root of roots) {
      const labelEl = Array.from(root.querySelectorAll('span')).find((el) => normalizeText(el.textContent) === normalizedLabel);
      if (!labelEl) continue;
      const item = root.closest('[class*="selectItem"], ._selectItem_ppsls_113') || root.parentElement;
      const nativeSelect = item?.querySelector('[data-testid="hidden-select-container"] select') || null;
      const button = root.querySelector('button[aria-haspopup="listbox"]') || null;
      return { root, item, labelEl, nativeSelect, button };
    }
    return null;
  };
  const setSpinButton = (el, value) => {
    el.focus();
    document.execCommand?.('selectAll', false, null);
    const valueStr = String(value);
    for (const char of valueStr) {
      el.dispatchEvent(new KeyboardEvent('keydown', { key: char, code: `Digit${char}`, bubbles: true }));
      el.dispatchEvent(new KeyboardEvent('keypress', { key: char, code: `Digit${char}`, bubbles: true }));
      el.dispatchEvent(new InputEvent('beforeinput', { inputType: 'insertText', data: char, bubbles: true }));
      el.dispatchEvent(new InputEvent('input', { inputType: 'insertText', data: char, bubbles: true }));
    }
    el.dispatchEvent(new KeyboardEvent('keyup', { key: 'Tab', code: 'Tab', bubbles: true }));
    el.blur();
  };
  const triggerSubmit = (button) => {
    const form = button?.form || button?.closest?.('form');
    if (button && typeof button.click === 'function') {
      button.click();
      return;
    }
    if (form && typeof form.requestSubmit === 'function') {
      form.requestSubmit(button);
      return;
    }
  };
  const fullNameInput = Array.from(document.querySelectorAll('input[name="name"], input[autocomplete="name"], input[placeholder*="全名"], input[placeholder*="name" i]')).find(isVisible);
  if (!fullNameInput) {
    return { submitted: false, reason: 'name_input_not_found' };
  }
  setInputValue(fullNameInput, payload.fullName);

  const ageInput = Array.from(document.querySelectorAll('input[name="age"]')).find(isVisible);
  const birthdayHidden = document.querySelector('input[name="birthday"]');
  const yearSelect = document.querySelector('select[name*="year" i]');
  const monthSelect = Array.from(document.querySelectorAll('select')).find((el) => /月|month/i.test(el.closest('div, label, form')?.textContent || ''));
  const daySelect = Array.from(document.querySelectorAll('select')).find((el) => /天|日|day/i.test(el.closest('div, label, form')?.textContent || ''));
  const yearSpinner = Array.from(document.querySelectorAll('[role="spinbutton"][data-type="year"]')).find(isVisible);
  const monthSpinner = Array.from(document.querySelectorAll('[role="spinbutton"][data-type="month"]')).find(isVisible);
  const daySpinner = Array.from(document.querySelectorAll('[role="spinbutton"][data-type="day"]')).find(isVisible);
  const yearReactSelect = findBirthdayReactAriaSelect('年');
  const monthReactSelect = findBirthdayReactAriaSelect('月');
  const dayReactSelect = findBirthdayReactAriaSelect('天');

  if (ageInput) {
    setInputValue(ageInput, payload.age);
  } else {
    const dateValue = `${payload.year}-${String(payload.month).padStart(2, '0')}-${String(payload.day).padStart(2, '0')}`;
    if (yearReactSelect?.nativeSelect && monthReactSelect?.nativeSelect && dayReactSelect?.nativeSelect) {
      setSelectValue(yearReactSelect.nativeSelect, payload.year);
      setSelectValue(monthReactSelect.nativeSelect, payload.month);
      setSelectValue(dayReactSelect.nativeSelect, payload.day);
    } else if (yearSelect || monthSelect || daySelect) {
      if (yearSelect) setSelectValue(yearSelect, payload.year);
      if (monthSelect) setSelectValue(monthSelect, payload.month);
      if (daySelect) setSelectValue(daySelect, payload.day);
    } else if (yearSpinner && monthSpinner && daySpinner) {
      setSpinButton(yearSpinner, payload.year);
      setSpinButton(monthSpinner, String(payload.month).padStart(2, '0'));
      setSpinButton(daySpinner, String(payload.day).padStart(2, '0'));
    } else {
      return { submitted: false, reason: 'birthday_input_not_found' };
    }
    if (birthdayHidden) {
      birthdayHidden.value = dateValue;
      birthdayHidden.dispatchEvent(new Event('input', { bubbles: true }));
      birthdayHidden.dispatchEvent(new Event('change', { bubbles: true }));
    }
  }

  const consentCheckbox = findStep5AllConsentCheckbox();
  if (consentCheckbox && !isCheckboxChecked(consentCheckbox)) {
    const checkboxLabel = consentCheckbox.closest('label');
    if (checkboxLabel && isVisible(checkboxLabel)) {
      checkboxLabel.click();
    } else {
      consentCheckbox.click();
    }
  }

  const submitButton = Array.from(document.querySelectorAll('button[type="submit"], input[type="submit"], button, [role="button"]'))
    .find((el) => isVisible(el) && isEnabled(el) && /完成|create|continue|finish|done|agree/i.test(actionText(el)));
  if (!submitButton) {
    return { submitted: false, reason: 'submit_button_not_found' };
  }
  window.setTimeout(() => {
    try {
      triggerSubmit(submitButton);
    } catch (error) {
      console.error('[openai-register] deferred signup profile submit failed:', error);
    }
  }, 120);
  return { submitted: true, ageMode: Boolean(ageInput), birthdayMode: !ageInput };
}
'''

_CONSENT_CONTINUE_JS = r'''
const isVisible = (el) => {
  if (!el) return false;
  const style = window.getComputedStyle(el);
  const rect = el.getBoundingClientRect();
  return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
};
const actionText = (el) => [el?.textContent, el?.value, el?.getAttribute?.('aria-label'), el?.title]
  .filter(Boolean).join(' ').replace(/\s+/g, ' ').trim();
const button = Array.from(document.querySelectorAll('form[action*="/sign-in-with-chatgpt/"] button[type="submit"], button[type="submit"], input[type="submit"], button, [role="button"]'))
  .find((el) => isVisible(el) && /继续|continue/i.test(actionText(el)));
if (!button) {
  return false;
}
button.click();
return true;
'''

_RECOVER_RETRY_PAGE_JS = r'''
const isVisible = (el) => {
  if (!el) return false;
  const style = window.getComputedStyle(el);
  const rect = el.getBoundingClientRect();
  return style.display !== 'none' && style.visibility !== 'hidden' && rect.width > 0 && rect.height > 0;
};
const actionText = (el) => [el?.textContent, el?.value, el?.getAttribute?.('aria-label'), el?.title]
  .filter(Boolean).join(' ').replace(/\s+/g, ' ').trim();
const button = Array.from(document.querySelectorAll('button, input[type="submit"], [role="button"]'))
  .find((el) => isVisible(el) && /重试|try\s+again/i.test(actionText(el)));
if (!button) {
  return { recovered: false, reason: 'retry_button_not_found' };
}
button.click();
return { recovered: true, text: actionText(button) };
'''
