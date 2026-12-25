# AGENT-GUIDE.md · compute-aggregator（活框架）

面向 Agent 的最短上手说明。本仓只固定下面 4 条安全/数据硬红线，其余平台适配器、目录、部署与凭证载体按自身环境自适应调整。

## 4 条硬红线（不可协商）

1. **只读看板不托管他人凭据**：聚合的是自己的免费/低价算力额度；凭证只走环境变量或本机 `secrets.json`（已 gitignore），绝不写死、提交或回显；不做模型 API 聚合，不代管他人账号。
2. **不绕验证码**：登录、签到、领取由本人在浏览器完成；不破解验证码、不抓网页 JWT、不绕过平台风控。
3. **仅绑 loopback**：看板默认监听 `127.0.0.1:8765`，禁止直接把端口暴露到公网；需要远程访问时走你自己的受信网络并自行加鉴权。
4. **开源与历史卫生**：项目以 AGPL-3.0-only 公开发布；提交前确认不含私有实测记录、本机路径、作者邮箱或任何凭据，内部记录不要合入公开仓库。

## 第一步：按需配置平台

```sh
cp config.example.toml config.toml
```

只启用自己实际用到的平台适配器（`enabled = [...]`），不强制全配；每个平台按需提供环境变量或本机 `manual/<platform>.json`，字段名与变量名见 `README.md` 和 `config.example.toml`。

## 自适应装配（跨平台）

**POSIX（Linux / macOS）：**

```sh
export CNB_TOKEN=...                    # 只导出实际用到的平台
PYTHONPATH=src python3 -m compute_aggregator.cli collect
PYTHONPATH=src python3 -m compute_aggregator.cli serve   # 默认 http://127.0.0.1:8765
```

**Windows（PowerShell）：**

```powershell
Copy-Item config.example.toml config.toml
$env:PYTHONPATH = "src"
python -m compute_aggregator.cli collect
python -m compute_aggregator.cli serve --demo
```

- 要求 Python ≥ 3.11；无第三方依赖（仅 `modal` 可选）。Windows 下外部 CLI 经 `cmd.exe /c` 解析，输出强制 UTF-8。
- 登录态平台可手动录入 `manual/<platform>.json`，或配置 `scrape_url` + `anchor` + `cookie_env`；验证码与签到仍由本人完成。
- 安全提示：`config.toml`、`manual/`、`secrets.json` 已 gitignore；`secrets.json` 在 POSIX 保持 `600`，Windows 用 `icacls` 限制当前用户；不要把 token 写进命令行参数或日志。
- **任务追踪**：用你宿主自带的 Orca Items / GitHub Issues / 本地 TODO；跨端只同步已定案的 `decisions.json`。不要新建 `backlog.json` 或任何双写待办账本。

## 快速验证

```sh
python -m unittest discover -s tests   # 34 tests OK
```

## README 指针（最小改动）

在 `README.md` 顶部加 1 行即可，不复制本指南正文：

```md
> Agent 装配前必读：[AGENT-GUIDE.md](./AGENT-GUIDE.md)
```
