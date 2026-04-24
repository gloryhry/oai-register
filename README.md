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

## Docker / Xvfb

已提供基于 `Xvfb + Chromium` 的容器运行方案。

### 构建镜像

```bash
docker build -t openai-register-xvfb .
```

### 直接运行

默认会在容器内先拉起 `Xvfb`，再在该显示环境中启动程序：

```bash
docker run --rm \
  -v "$(pwd)/artifacts:/app/artifacts" \
  openai-register-xvfb
```

### 使用自定义配置

项目提供了容器专用示例配置 `config.docker.toml`，其中浏览器路径已设置为：

```toml
[browser]
chrome_path = "/usr/bin/chromium"
```

如需使用自己的配置文件，建议挂载后覆盖命令：

```bash
docker run --rm \
  -v "$(pwd)/artifacts:/app/artifacts" \
  -v "$(pwd)/config.docker.toml:/app/config.docker.toml:ro" \
  openai-register-xvfb \
  uv run python -m openai_register.cli register --config ./config.docker.toml --headed
```

容器内还支持以下环境变量覆盖浏览器运行参数：

- `OPENAI_REGISTER_CHROME_PATH`
- `OPENAI_REGISTER_CHROMIUM_NO_SANDBOX`
- `OPENAI_REGISTER_CHROMIUM_DISABLE_DEV_SHM`

### 使用 Docker Compose

项目已提供 `docker-compose.yml`，默认会：

- 通过 `gogost/gost:latest` 把上游 `socks5://username:userpasswd@ip:port` 转为容器内可复用的 HTTP 代理
- 让 `openai-register` 容器内的 `Chromium` 与 Python 网络请求统一走该代理
- 基于当前仓库 `Dockerfile` 构建 `openai-register` 镜像
- 挂载 `./artifacts` 到容器内输出目录
- 挂载 `./config.docker.toml` 作为默认配置

启动前先设置上游 SOCKS5 代理：

```bash
export OPENAI_REGISTER_UPSTREAM_SOCKS5="socks5://username:userpasswd@ip:port"
```

PowerShell:

```powershell
$env:OPENAI_REGISTER_UPSTREAM_SOCKS5 = "socks5://username:userpasswd@ip:port"
```

启动命令：

```bash
docker compose up --build
```

后台运行：

```bash
docker compose up -d --build
```

查看日志：

```bash
docker compose logs -f
```

如需单独查看代理桥接容器日志：

```bash
docker compose logs -f gost-proxy
```

## GitHub Actions / GHCR

项目已提供 GitHub Actions 工作流：

- `.github/workflows/docker-publish.yml`

该工作流会在每次 `push` 时自动：

1. 构建当前目录下的 Docker 镜像
2. 登录 `ghcr.io`
3. 推送镜像到 GitHub Container Registry

### 镜像地址

默认推送地址格式为：

```text
ghcr.io/<owner>/<repo>
```

例如仓库为 `example/openai-register`，则镜像地址为：

```text
ghcr.io/example/openai-register
```

### 自动生成的标签

工作流会自动生成以下镜像标签：

- 分支名
- Git Tag
- Commit SHA
- 默认分支上的 `latest`

### 拉取镜像

```bash
docker pull ghcr.io/<owner>/<repo>:latest
```

### 运行 GHCR 镜像

```bash
docker run --rm \
  -v "$(pwd)/artifacts:/app/artifacts" \
  ghcr.io/<owner>/<repo>:latest
```

### 权限说明

工作流使用 GitHub 内置的：

- `GITHUB_TOKEN`

并已声明：

```yaml
permissions:
  contents: read
  packages: write
```
