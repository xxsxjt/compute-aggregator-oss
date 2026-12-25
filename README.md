# compute-aggregator · 算力聚合
> Agent 装配前必读：[AGENT-GUIDE.md](./AGENT-GUIDE.md)

把各云计算平台的免费/低价算力额度聚合到一个本地只读看板：余额 / 今日已签 / 过期提醒 + 一键跳转。
第一个小目标：用聚合算力跑 MiniMax H3。不做模型 API 聚合，不托管他人凭证。

License: AGPL-3.0-only

## 已接平台

| 平台 | 方式 | 凭证（环境变量） |
|---|---|---|
| 腾讯云 CNB | 官方 OpenAPI 查额度 | `CNB_TOKEN` + config `slug` |
| Kaggle | CLI `kaggle quota --format json` | `KAGGLE_API_TOKEN` |
| GitHub Codespaces | Billing Usage REST，剩余推算 | `GITHUB_TOKEN`（classic PAT）+ config `username` |
| AutoDL | 官方开发者 API 查余额 | `AUTODL_TOKEN` |
| 雨云 | 官方 API `GET /user/`（积分字段首跑确认） | `RAINYUN_API_KEY` |
| Cloudflare Workers | GraphQL Analytics 当日请求 | `CLOUDFLARE_API_TOKEN` + config `account_id` |
| Railway | 官方 CLI `railway usage --json`（字段首跑确认） | CLI 登录态 |
| Modal | Python SDK `billing.summary()` 估算，失败降级跳转 | `MODAL_TOKEN_ID` / `MODAL_TOKEN_SECRET` |
| Cloud Studio / 魔搭 / 百度 AI Studio / OpenI / AMD 计划 | 登录态：手动录入文件 + 文本锚点抓取骨架，失效告警 | cookie 经环境变量注入（可选） |
| Google Colab | 无余额接口，只跳转 | — |

统一数据模型 `QuotaSnapshot`（platform/items/fetched_at/source/stale/status/launch_url/checkin_url/checked_in_today）。

## 运行

```bash
cp config.example.toml config.toml   # 按需填 slug/username/account_id
export CNB_TOKEN=... AUTODL_TOKEN=... # 等等，凭证只走环境变量
PYTHONPATH=src python3 -m compute_aggregator.cli collect          # JSON 输出
PYTHONPATH=src python3 -m compute_aggregator.cli serve            # http://127.0.0.1:8765
PYTHONPATH=src python3 -m compute_aggregator.cli serve --demo     # 演示数据
python3 -m unittest discover -s tests -v                          # 测试
# 或 pip install -e . 后用 compute-aggregator 命令
```

Windows PowerShell（保持上面 POSIX 命令不变，Windows 用等价写法）：

```powershell
Copy-Item config.example.toml config.toml
$env:CNB_TOKEN = "..."
$env:AUTODL_TOKEN = "..."   # 凭证只走环境变量或本机 secrets.json
$env:PYTHONPATH = "src"
python -m compute_aggregator.cli collect
python -m compute_aggregator.cli serve --demo   # http://127.0.0.1:8765
python -m unittest discover -s tests -v
# 或 pip install -e . 后用 compute-aggregator 命令
```

跨平台（Windows / Linux / macOS）：文件读写与路径使用 `pathlib` / `os.path`，
Windows 下外部 CLI（`.cmd`/`.bat` shim）经 `cmd.exe /c` 解析，标准输出在 Windows
重定向下也强制 UTF-8，避免中文/JSON 编码错误。

登录态平台手动录入：把 `manual.example.json` 复制到 `manual/<platform>.json` 改数值与
`checked_in_date`（签到日期，跨日自动失效）；或在 config 里配 `scrape_url` + `anchor`
（含数字捕获组的正则）+ `cookie_env`。

## GUI 登录/授权（推荐）

```bash
PYTHONPATH=src python3 -m compute_aggregator.cli serve   # 打开 http://127.0.0.1:8765
# Windows PowerShell: $env:PYTHONPATH="src"; python -m compute_aggregator.cli serve
```

每个平台卡片有「登录/授权」按钮，点进去三步：①打开平台登录 ②创建/查看 Token
③把 token 粘回表单（CNB/AutoDL/雨云/Cloudflare/Kaggle/Codespaces/Modal），
保存后立即采集刷新该平台并显示成功/失败。登录态平台（Cloud Studio/魔搭/
百度 AI Studio/OpenI/AMD）是手动录入表单（剩余/总量/已用/过期/今日已签），
存 `manual/<platform>.json`。Railway 本机 `railway login` 后点刷新验证。

token 存本机 `secrets.json`（POSIX 权限 600，Windows 下尽量用 `icacls` 限制为当前用户；
已 gitignore，不进仓库、不回显）；也可继续用环境变量，二者等效。看板默认只绑 127.0.0.1，
POST 有同源校验，不要把端口暴露到公网。

## 告警规则

- 今日未签到/未领取；数据失效（stale/error）；48 小时内过期且有剩余；剩余不足总量 10%。
- Cloud Studio 机时 < 2 强提醒：耗尽自动转按量扣腾讯云余额，用完手动停止。

## 红线

- 凭证只走环境变量或本机 `secrets.json`（600），绝不写死 key、绝不进仓库
  （config.toml、manual/、secrets.json 已 gitignore）。
- 签到不绕验证码（雨云 Cap、Cloud Studio 领取均本人浏览器操作）；不抓网页 JWT。
- 未核实字段（雨云积分、Railway usage、CNB 用量）首跑落 raw 确认，不编数字。
