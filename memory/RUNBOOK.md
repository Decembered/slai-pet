# 本地运行与验证手册

## 工作目录

```powershell
Set-Location "D:\mineD\Projecttt\0821pet\Open-LLM-VTuber-main\Open-LLM-VTuber-main"
```

Python 要求 `>=3.10,<3.13`，依赖统一使用 `uv`。不要查看、打印或提交 `conf.yaml`、`mcp_servers.json`、`.env` 的凭据。

## 安装与启动

```powershell
uv sync
uv run python run_server.py
```

打开 `http://localhost:12393`，停止时在服务器终端按 `Ctrl+C`。启动入口会把桌面 `localhost` 规范为 `127.0.0.1`。

如果报端口占用，先只读检查，不要直接终止未知进程：

```powershell
Get-NetTCPConnection -LocalPort 12393 -State Listen
```

当前机器直接用 `.venv\Scripts\python.exe` 初始化 SenseVoice 曾遇到 ONNX `No graph was found in the protobuf`，正式运行优先使用 `uv run`。

## 全量测试

当前验证命令：

```powershell
$env:PYTHONPATH=(Resolve-Path "src").Path
uv run --no-sync --with pytest python -m pytest -q
```

2026-08-22 基线：`112 passed`，另有 `64 subtests passed`。12 条 Pydantic 2.12 弃用警告来自上游 classmethod validator，不影响通过状态。

## 静态检查

```powershell
.venv\Scripts\python.exe -m ruff check src\open_llm_vtuber\pet_domain `
  src\open_llm_vtuber\pet_routes.py src\open_llm_vtuber\pet_persona.py `
  src\open_llm_vtuber\service_context.py scripts\pet_mcp_server.py run_server.py tests

.venv\Scripts\python.exe -m compileall -q src\open_llm_vtuber\pet_domain `
  src\open_llm_vtuber\pet_routes.py src\open_llm_vtuber\pet_persona.py

node --check frontend\pet-status.js
```

## MCP 工具检查

```powershell
$env:PYTHONPATH=(Resolve-Path "src").Path
.venv\Scripts\python.exe -c "import asyncio; from scripts.pet_mcp_server import mcp; print([t.name for t in asyncio.run(mcp.list_tools())])"
```

预期 11 个工具：状态、喂食/陪玩/清洁/睡眠、记忆候选/搜索/详情、写作/绘画/节奏表演。

## 手工验收清单

1. 状态卡显示“饱腹”，数值应等于 `100 - state.hunger`。
2. 四种动作 1 秒内出现明显且不同的状态差量、气泡/粒子/屏幕效果；重复 `request_id` 不重复结算。
3. 成长卡显示等级、等级内经验、成熟、相伴、连续照料和称号。
4. “成长生活”里有当前日程、每天唯一小记、最近生活和本地 NPC 关系。
5. “共同记忆”里候选必须确认后才进入长期记忆，并能搜索、编辑、置顶、删除。
6. “作品 Skill”能生成并打开 Markdown，改名后导出文件名变化，删除后索引和文件都不可见；绘画明确显示不可用。
7. 夜间默认不弹主动分享；关闭开关后不再弹出。
8. 开启浏览器 reduced-motion 后不播放大幅动画，但关键信息仍可见。
9. 摄像头只出现上游正常预览，不应再出现 SLAI 自定义画中画。

## 常见问题

- 浏览器仍显示旧 UI：重启后按 `Ctrl+F5`。
- “已连接”只表示 WebSocket 建立，不代表外部 LLM 一定成功；结合服务器日志判断，但不要复制私密正文或 Key。
- 背景素材缺失时会自动显示渐变，不应出现裂图。
- 绘画返回不可用是预期的诚实降级，配置真实供应商前不应生成占位图。
- `data/pet.db` 和 `data/artifacts/` 是本地用户数据，不应提交 Git。
