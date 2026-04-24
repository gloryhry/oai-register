from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .browser import BrowserSession
from .config import ConfigError, RegisterConfig, Retools2APIConfig
from .flows import EmailAlreadyExistsError, PhoneVerificationRequiredError, SignupFlow
from .mail import TempEdumailService
from .oauth import DEFAULT_START_URL
from .submit import Retools2APISubmitError, Retools2APISubmitResult, submit_access_token_to_retools2api
from .token import extract_session_token, write_result_json


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="OpenAI 注册与 accessToken 提取 CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    register_parser = subparsers.add_parser("register", help="执行注册，可按配置循环多次")
    register_parser.add_argument("--config", required=True, help="TOML 配置文件路径")
    register_parser.add_argument("--headed", action="store_true", help="强制有头模式")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command != "register":
        parser.error(f"不支持的命令: {args.command}")

    try:
        config = RegisterConfig.load(args.config)
    except ConfigError as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        return 2

    if args.headed:
        config = config.with_headed()

    output_path = config.output.file
    batch_created_at = datetime.now(timezone.utc).isoformat()
    artifacts_root_dir = output_path.parent / "artifacts" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    artifacts_root_dir.mkdir(parents=True, exist_ok=True)

    results: list[dict[str, Any]] = []
    for run_index in range(1, config.run.count + 1):
        run_artifacts_dir = artifacts_root_dir / f"run-{run_index:03d}"
        result = _execute_register_once(
            config=config,
            artifacts_dir=run_artifacts_dir,
            run_index=run_index,
            total_runs=config.run.count,
        )
        results.append(result)

    payload = _build_batch_payload(
        results=results,
        artifacts_dir=artifacts_root_dir,
        created_at=batch_created_at,
    )
    if config.run.count == 1:
        payload = results[0]

    write_result_json(output_path, payload)
    stream = sys.stdout if payload["status"] == "success" else sys.stderr
    print(json.dumps(payload, ensure_ascii=False, indent=2), file=stream)
    return 0 if payload["status"] == "success" else 1


def _execute_register_once(
    *,
    config: RegisterConfig,
    artifacts_dir: Path,
    run_index: int,
    total_runs: int,
) -> dict[str, Any]:
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    run_result_path = artifacts_dir / "register-result.json"

    browser: BrowserSession | None = None
    mailbox_email = ""
    password = ""
    access_token = ""
    session_payload: dict[str, Any] = {}
    submit_result: Retools2APISubmitResult | None = None
    submit_error = ""
    oauth_url = DEFAULT_START_URL
    created_at = datetime.now(timezone.utc).isoformat()
    try:
        account_profile = config.account.resolve()
        password = account_profile.password

        browser = BrowserSession.launch(config.browser, artifacts_dir)
        browser.log(f"第 {run_index}/{total_runs} 轮：浏览器已启动。")

        mail_service = TempEdumailService(config.mail.temp_edumail, logger=browser.log)
        mailbox = mail_service.create_mailbox()
        mailbox_email = mailbox.email
        browser.log(f"已创建临时邮箱: {mailbox_email}")
        browser.log(f"已跳过步骤 1，准备直接从步骤 2 打开页面：{oauth_url}")

        flow = SignupFlow(browser)
        flow.run(
            oauth_url=oauth_url,
            email=mailbox_email,
            password=password,
            account_profile=account_profile,
            code_supplier=lambda: _fetch_code_with_resend(flow, mail_service, mailbox_email),
        )

        token_result = extract_session_token(browser)
        access_token = token_result.access_token
        session_payload = token_result.session_payload
        try:
            submit_result = submit_access_token_to_retools2api(
                config.submit.retools2api,
                token_result.access_token,
                logger=browser.log,
            )
        except Retools2APISubmitError as exc:
            submit_error = str(exc)
            browser.log(f"步骤 7：Retools2API 提交失败，但 access token 已成功提取并将照常保存。原因: {submit_error}")
        payload = {
            "status": "success",
            "run_index": run_index,
            "total_runs": total_runs,
            "email": mailbox_email,
            "password": password,
            "access_token": access_token,
            "session_payload": session_payload,
            "oauth_url": oauth_url,
            "created_at": created_at,
            "artifacts_dir": str(artifacts_dir),
            "result_file": str(run_result_path),
            # "retools2api_submit": _build_retools2api_submit_payload(
            #     config.submit.retools2api,
            #     submit_result,
            #     submit_error,
            # ),
        }
        write_result_json(run_result_path, payload)
        return payload
    except (EmailAlreadyExistsError, PhoneVerificationRequiredError, Exception) as exc:
        payload = _build_failure_payload(
            error=exc,
            artifacts_dir=artifacts_dir,
            browser=browser,
            email=mailbox_email,
            password=password,
            access_token=access_token,
            session_payload=session_payload,
            oauth_url=oauth_url,
            created_at=created_at,
            submit_config=config.submit.retools2api,
            submit_result=submit_result,
            submit_error=submit_error,
            run_index=run_index,
            total_runs=total_runs,
            result_file=run_result_path,
        )
        write_result_json(run_result_path, payload)
        return payload
    finally:
        if browser is not None:
            browser.close()


def _fetch_code_with_resend(flow: SignupFlow, mail_service: TempEdumailService, email: str) -> str:
    match = mail_service.poll_openai_verification_code(
        email,
        on_first_timeout=lambda: flow.trigger_resend_code(),
        on_each_poll=lambda: flow.monitor_page_progress(),
    )
    return match.code


def _build_failure_payload(
    *,
    error: Exception,
    artifacts_dir: Path,
    browser: BrowserSession | None,
    email: str,
    password: str,
    access_token: str,
    session_payload: dict[str, Any],
    oauth_url: str,
    created_at: str,
    submit_config: Retools2APIConfig,
    submit_result: Retools2APISubmitResult | None,
    submit_error: str,
    run_index: int,
    total_runs: int,
    result_file: Path,
) -> dict[str, Any]:
    diagnostics: dict[str, Any] = {}
    if browser is not None:
        artifact = browser.snapshot("failure")
        diagnostics = {
            "url": artifact.url,
            "html_path": str(artifact.html_path) if artifact.html_path else None,
            "screenshot_path": str(artifact.screenshot_path) if artifact.screenshot_path else None,
            "metadata_path": str(artifact.metadata_path) if artifact.metadata_path else None,
        }
    return {
        "status": "failed",
        "run_index": run_index,
        "total_runs": total_runs,
        "email": email,
        "password": password,
        "access_token": access_token,
        "session_payload": session_payload,
        "oauth_url": oauth_url,
        "created_at": created_at,
        "artifacts_dir": str(artifacts_dir),
        "result_file": str(result_file),
        "error": f"{type(error).__name__}: {error}",
        # "retools2api_submit": _build_retools2api_submit_payload(submit_config, submit_result, submit_error),
        "diagnostics": diagnostics,
    }


def _build_batch_payload(
    *,
    results: list[dict[str, Any]],
    artifacts_dir: Path,
    created_at: str,
) -> dict[str, Any]:
    success_runs = sum(1 for result in results if result.get("status") == "success")
    failed_runs = len(results) - success_runs
    if success_runs == len(results):
        status = "success"
    elif success_runs == 0:
        status = "failed"
    else:
        status = "partial_failed"
    return {
        "status": status,
        "created_at": created_at,
        "artifacts_dir": str(artifacts_dir),
        "total_runs": len(results),
        "success_runs": success_runs,
        "failed_runs": failed_runs,
        "results": results,
    }


def _build_retools2api_submit_payload(
    config: Retools2APIConfig,
    result: Retools2APISubmitResult | None,
    error: str,
) -> dict[str, Any] | None:
    if result is not None:
        return {
            "status": "success",
            **result.to_dict(),
        }
    if error:
        return {
            "status": "failed",
            "request_url": f"{config.base_url.rstrip('/')}/api/accounts",
            "error": error,
        }
    if not config.enabled:
        return {
            "status": "skipped",
            "reason": "disabled",
            "request_url": f"{config.base_url.rstrip('/')}/api/accounts",
        }
    return None


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
