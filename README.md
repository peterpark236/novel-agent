# novel-agent

多智能体中短篇小说生成系统。

## 结构

- `backend/`：FastAPI + LangGraph 后端
- `frontend/`：小说工作台前端
- `docs/`：实现计划与说明

## 环境准备

建议先创建一个独立的 Conda 环境：

```bash
conda create -n novel-agent python=3.11 -y
conda activate novel-agent
```

## 后端配置

后端模型配置参照 `backend/secrets.toml`。

本项目会在 `backend/novel_agent_checkpoints.sqlite` 中保存 LangGraph checkpoint。

## 生成流程

1. 输入剧情。
2. 生成故事总纲与章节计划。
3. 生成角色。
4. 生成导语。
5. 逐章生成当前章节详细计划与正文。
6. 抽取章节事实并更新角色状态、时间线和伏笔表。
7. 剧情审查节点统一检查硬伤。
8. 使用 `humanizer-zh` 做中文自然化修订。

## 运行方式

### 1. 后端

建议始终显式使用 `novel-agent` 环境里的 Python，避免串到系统 Python：

```powershell
conda activate novel-agent
cd backend
python -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

如果你想完全避免 `conda activate` 失败或 shell 注入问题，也可以直接指定解释器：

```powershell
D:\anaconda3\envs\novel-agent\python.exe -m uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

### 2. 前端

```powershell
cd frontend
npm install
npm run dev -- --host 0.0.0.0 --port 5173
```

## 运行顺序建议

1. 先启动后端。
2. 再启动前端。
3. 打开前端页面后，先创建会话，再初始化剧情。
4. 若需要断点恢复，保持同一个 `session_id`。
5. 生成小说前建议先确认剧情、角色和导语。

## 接口说明

- `POST /api/story/init`
- `POST /api/story/step_action`
- `POST /api/story/resume`
- `POST /api/story/generate_characters`
- `POST /api/story/generate_lead`
- `POST /api/story/generate`
- `GET /api/story/stream?session_id=...`

## 说明

当前版本已把后端接入 LangGraph + SQLite checkpoint store，并把前端接成真实 API 调用与流式显示结构。现在的主流程包括故事总纲、角色、导语、章节生成、章节事实抽取、剧情审查和自然化修订。

章节计划分为两层：

- 故事总纲阶段只生成章节骨架。
- 小说生成阶段会根据前文摘要、角色状态、时间线和伏笔表，逐章生成当前章节详细计划。
