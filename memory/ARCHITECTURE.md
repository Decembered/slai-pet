# 当前架构

## 总览

```text
浏览器（对话 / Live2D / 状态卡 / 生活记忆作品抽屉）
          │ HTTP + WebSocket
          ▼
FastAPI / pet_routes / pet_events
          │
          ├── PetStateService ── PetGrowth / 四种照料 / Reaction timeline
          ├── WorldService ───── 日程 / LifeEvent / DailyNote / SocialBond / Proactive
          ├── MemoryService ──── Candidate → confirmed MemoryRecord → bounded recall
          ├── ArtifactService ── SkillDefinition → controlled private files + index
          └── PetStateRepository ─────────────── SQLite data/pet.db

BasicMemoryAgent ── MCP(11 tools) ── 同一领域服务与数据库
       │
       └── SLAI Pet 3.0 Persona addendum + StepFun + TTS + pet_speech
```

## 领域层

- `pet_domain/models.py`：`PetState`、`PetGrowth`、`ReactionPlan`、`ReactionStage`、动作结果。成长总经验与等级内经验分开，升级支持溢出。
- `pet_domain/state_service.py`：离线衰减、喂食/陪玩/清洁/睡眠、每日经验上限、连续照料、称号和 Skill 熟练度。状态、成长与事件原子提交。
- `pet_domain/world.py`：本地时间、确定性日程、行为优先级、世界事件恢复、离线摘要、生活事件、每天唯一小记、本地 NPC 社交和事实驱动的主动分享。
- `pet_domain/memory_service.py`：固定记忆分类；候选、确认、敏感信息保护、去重、搜索、限量召回、编辑/置顶/删除和审计。
- `pet_domain/artifact_service.py`：声明式 Skill；写作与节奏表演真实生成本地私有 Markdown；绘画供应商缺失时显式不可用；路径完全由服务端生成。
- `pet_domain/repository.py`：SQLite schema、前向迁移、事务和所有持久对象。

## 数据模型

- 状态/成长：`pet_state`、`pet_growth`、`pet_experience_daily`。
- 事件：`pet_events`、`pet_world_events`、`pet_life_events`、`pet_daily_notes`。
- 社交：`pet_social_bonds`，仅本地虚构 NPC，不是多人社交网络。
- 记忆：`pet_memory_candidates`、`pet_memories`、`pet_memory_audit`。
- 作品：`pet_artifacts`；文件位于受控 `data/artifacts/<type>/<uuid>.md`。

`data/` 不提交。事件载荷只放最小标识与状态差量，不放记忆正文、作品路径、图片或凭据。

## Agent 与人格

- `characters/zh_小太阳.yaml`：可维护人格源，定义温暖、活泼、好奇、边界感和工具诚实性。
- `pet_persona.py`：版本化运行时附加规则。`service_context.construct_system_prompt()` 对小光/`mao_pro` 幂等追加，兼容用户本地配置仍含旧 prompt 的情况。
- `scripts/pet_mcp_server.py`：11 个工具；所有写操作都进入领域服务，不允许模型直接写路径或数据库。
- 长期记忆不会自动把聊天全文持久化。Agent 先创建候选，搜索最多召回 5 条紧凑记录。

## HTTP 与事件

- 状态/世界：`GET /api/pet/state`、`GET /api/pet/world`。
- 行动：`POST /api/pet/feed|play|clean|sleep`。
- 记忆：候选列表/创建/确认/拒绝；记忆列表/创建/编辑/置顶/删除。
- Skill/作品：Skill 列表，写作/绘画/节奏调用；作品列表、内容导出、改名和删除。
- WebSocket：`/api/pet/events`，包括状态、reaction、成长、升级、记忆候选/变更和作品创建。

## 前端表现

- `frontend/pet-status.js`：正向饱腹值、成长卡、称号、四动作、世界条、气泡队列、生活/社交、长期记忆、作品 Skill 中心和事件同步。
- `frontend/pet-status.css`：分阶段动作效果、粒子、状态差量、升级庆祝、抽屉、移动断点和 reduced-motion。
- 头顶气泡区分即时反应、主动分享、记忆和普通说话；使用语义分页与优先队列，reaction 可暂时抢占但不会丢掉普通说话。
- 自定义摄像头画中画已删除。摄像头继续使用上游正常预览与授权流程，避免重复入口和隐私歧义。
- Live2D 只调用模型真实存在的动作/表情；模型内新道具需要 Cubism 源文件，页面不会伪装为模型内资产。

## 关键不变量

1. LLM 文字不能替代真实动作提交。
2. 最近对话不等于长期记忆。
3. 所有作品必须真实存在，能力不可用时必须直说。
4. 主动交流只能来自可验证的状态、生活事件或社交事件，并受冷却和夜间免打扰控制。
5. 用户文本不得控制文件路径，私密正文不得进入事件和审计日志。
