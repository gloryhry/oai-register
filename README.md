# openai-register

独立的 `uv` Python 3.12 项目，用于：

1. 直接打开 `https://chatgpt.com`
2. 通过 DrissionPage + Chrome 无痕上下文完成注册
3. 使用项目内置的 `temp-edumail` 实现接收验证码
4. 提取 `https://chat.openai.com/api/auth/session` 中的 `accessToken`
5. 将结果落盘为 JSON
6. 按 `chatgpt2api` 的 `POST /api/accounts` 导入方式，把 `accessToken` 提交到 `https://retools2api.985100.xyz`
7. 如果当前环境无法访问 `retools2api`，则自动回退为写入本地 `chatgpt2api/data/accounts.json`

默认不会自动提交到 `retools2api`，需要在配置文件中添加 `[submit.retools2api]` 并启用。

## 示例命令

```bash
uv run python -m openai_register.cli register --config ./config.toml --headed
```

其中循环执行次数由 `config.toml` 中的 `[run].count` 控制，例如：

```toml
[run]
count = 5
```
