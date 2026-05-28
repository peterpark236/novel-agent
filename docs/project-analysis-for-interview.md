# novel-agent 项目面试分析文档

## 1. 项目定位

`novel-agent` 是一个面向中文中短篇小说创作的多智能体生成系统。它把一次完整小说创作拆成“剧情策划、角色设计、导语生成、逐章写作、连续性记忆、剧情审查、终稿润色”等多个可观测节点，并通过前端工作台把生成过程、章节计划、章节校验、RAG 命中片段和最终正文展示出来。

如果面试中用一句话介绍，可以这样说：

> 我做的是一个基于 FastAPI、LangGraph 和 React 的多智能体中文小说生成工作台。后端用 LangGraph 编排策划、角色、章节写作、剧情审查和润色节点，前端通过 SSE 实时展示章节生成、计划和校验结果，并支持 RAG 参考文本、人工确认与失败章节补写。

## 2. 技术栈概览

后端：

- Web 框架：FastAPI，入口在 `backend/app/main.py`。
- 编排框架：LangGraph，核心工作流在 `backend/app/core/graph.py`。
- 模型调用：OpenAI-compatible Chat Completions API，通过 `httpx.AsyncClient` 调用，封装在 `backend/app/core/llm.py`。
- 持久化：LangGraph SQLite checkpoint，封装在 `backend/app/core/checkpoint.py`。
- 数据校验：Pydantic v2，请求和响应 schema 在 `backend/app/schemas.py`。
- 流式输出：FastAPI `StreamingResponse` + SSE，接口在 `backend/app/api/routes.py`。
- RAG：当前是轻量关键词重叠检索，实现在 `backend/app/agents/rag.py`。

前端：

- React 18 + TypeScript + Vite。
- 主应用是单文件工作台：`frontend/src/main.tsx`。
- 样式：`frontend/src/styles.css`。
- 状态恢复：`localStorage`。
- 实时通信：`EventSource` 监听后端 `/api/story/stream`。

## 3. 目录结构与职责

```text
novel-agent/
  backend/
    app/
      main.py                 # FastAPI 应用入口，注册 CORS 与 story 路由
      schemas.py              # 请求/响应模型
      api/routes.py           # HTTP API、SSE、会话状态、生成入口
      core/
        graph.py              # LangGraph 主流程
        llm.py                # LLM 调用、JSON 解析
        config.py             # secrets.toml 模型配置读取
        checkpoint.py         # SQLite checkpoint saver
        state.py              # 早期 StoryState 类型
      agents/
        planner.py            # 故事总纲与章节计划
        character_designer.py # 角色卡生成
        lead_writer.py        # 导语生成
        chapter_writer.py     # 章节正文、事实抽取、记忆更新、审查返修
        humanizer.py          # 中文自然化润色
        rag.py                # 轻量 RAG 检索
        langgraph_orchestrator.py # 早期内存版编排，当前不是主路径
      rag/
        retriever.py          # 旧版 LLM 摘取式参考检索
        embeddings.py         # embedding 配置占位
  frontend/
    src/main.tsx              # 前端工作台
    src/styles.css            # 页面样式
  docs/
    implementation-plan.md
```

项目里有两套编排痕迹：当前主路径是 `core/graph.py` + `api/routes.py`，`agents/langgraph_orchestrator.py` 更像早期内存版 MVP，面试时可以主动说明“我做了从早期顺序编排到 LangGraph 状态图的演进”。

## 4. 后端核心架构

### 4.1 API 层

主要接口集中在 `backend/app/api/routes.py`：

- `POST /api/story/init`：初始化会话，保存标题、剧情、目标字数、RAG 参考文本等。
- `POST /api/story/generate_characters`：生成角色卡。
- `POST /api/story/update_characters`：保存人工编辑后的角色。
- `POST /api/story/generate_lead`：生成导语。
- `POST /api/story/resume`：承接人工确认动作。
- `POST /api/story/generate`：触发完整小说生成流程。
- `POST /api/story/retry_failed_chapters`：补写失败章节。
- `GET /api/story/stream?session_id=...`：SSE 推送进度、章节、校验与最终正文。
- `GET /api/story/debug_state`：调试查看完整状态。

API 层维护了一个进程内 `sessions: dict[str, dict[str, Any]]`，用于前端实时读取状态；同时生成主流程会调用 LangGraph，并配置 SQLite checkpoint。当前 checkpoint 更偏流程恢复能力的基础设施，真正对外读取仍以 `sessions` 为主。

### 4.2 LangGraph 工作流

主状态类型是 `StoryGraphState`，定义在 `backend/app/core/graph.py`。它包含：

- 用户输入：`session_id`、`title`、`user_prompt`、`target_words`。
- RAG 信息：`reference_text`、`reference_context`。
- 规划产物：`story_plan`、`story_bible`、`outline`。
- 角色和导语：`characters`、`lead_paragraph`。
- 章节生成：`chapter_index`、`current_chapter_plan`、`chapter_stream`、`draft_chapters`。
- 连续性记忆：`story_memory`、`history_summary`、`timeline`、`open_threads`、`chapter_facts`。
- 质量控制：`chapter_validation`、`continuity_warnings`、`plot_audit`。
- 前端进度：`node_name`、`node_status`、`interrupt_point`、`node_message`、`progress`。
- 终稿：`reviewed_story`、`humanized_story`、`final_story`。

工作流节点：

```text
plot
  -> character
  -> reference
  -> lead
  -> chapter
  -> chapter_worker
       -> chapter 或 review
  -> review
  -> plot_auditor
  -> humanizer
  -> END
```

关键点：

- `plot_node`：生成故事总纲、故事圣经和章节骨架。
- `character_node`：根据总纲和参考文本生成角色卡。
- `reference_node`：如果开启 RAG，把参考文本检索片段整理成 `reference_context`。
- `lead_node`：生成 120-260 字导语。
- `chapter_worker`：逐章生成详细章节计划、正文、压缩、校验、返修、事实抽取、记忆更新。
- `review_node`：对整稿做轻量审阅。
- `plot_audit_node`：审查剧情硬伤，必要时全稿返修。
- `humanizer_node`：最终中文自然化修订，并写入 `final_story`。

这套设计的核心价值是把“长文本生成”拆成可控的中间产物，而不是一次性让模型输出整篇小说。

### 4.3 story_memory 是什么

`story_memory` 是业务层的“故事连续性记忆”，不是数据库，也不是 LangGraph 的 checkpoint。它的目标是解决长文本小说生成中最常见的问题：模型写到后面忘记前面发生了什么、角色状态变化不连续、伏笔丢失、时间线混乱。

在代码中，`story_memory` 是 `StoryGraphState` 的一个字段，初始化结构大致是：

```python
{
    "character_states": {},
    "timeline": [],
    "open_threads": [],
    "resolved_threads": [],
    "continuity_warnings": [],
    "chapter_summaries": [],
}
```

每章生成后，系统会先调用 `extract_chapter_facts` 从章节正文里抽取关键事实、角色变化、伏笔、时间线和风险；再调用 `update_story_memory` 把这些事实合并进 `story_memory`。下一章生成详细计划和正文时，会把 `story_memory` 作为上下文传给模型。

所以它在项目里的定位可以概括为：

- `story_memory` 记录“小说世界里已经发生了什么”。
- `history_summary` 是更轻量的前文摘要，主要解决短上下文承接。
- `timeline` 和 `open_threads` 是从 `story_memory` 中拆出来给前端展示和章节写作使用的结构化信息。
- 它服务的是文本内容质量和剧情连续性。

面试时可以这样说：

> story_memory 是我设计的业务记忆表。每章生成完后，我让模型抽取本章事实和角色变化，再更新角色状态、时间线、未收束伏笔和章节摘要。下一章写作时，不只看用户原始 prompt，而是看故事圣经、章节计划、前文摘要和 story_memory，这样可以减少人物突然变目标、伏笔丢失、时间线断裂的问题。

### 4.4 SQLite checkpoint 是什么

SQLite checkpoint 是 LangGraph 执行层的状态快照，配置在 `backend/app/core/checkpoint.py`，实际文件是 `backend/novel_agent_checkpoints.sqlite`。它的作用不是专门记小说内容，而是让 LangGraph 在执行节点时把图状态保存下来，为中断恢复、调试和后续持久化演进提供基础。

在 `backend/app/api/routes.py` 中，`_get_graph_app()` 会创建 checkpoint saver：

```python
CHECKPOINT_CONTEXT = get_checkpoint_saver()
CHECKPOINT_SAVER = await CHECKPOINT_CONTEXT.__aenter__()
graph = build_story_graph()
GRAPH_APP = graph.compile(checkpointer=CHECKPOINT_SAVER)
```

然后 `/api/story/generate` 调用 `graph_app.astream(...)` 时，会传入：

```python
config = {
    "configurable": {"thread_id": f"{session_id}:generate:{len(progress)}"},
    "recursion_limit": recursion_limit,
}
```

这里的 `thread_id` 用来区分一次图执行。LangGraph 可以把每次节点推进后的 state 存进 SQLite checkpoint。

它和 `story_memory` 的区别非常重要：

| 概念 | 层级 | 保存什么 | 用来解决什么问题 |
| --- | --- | --- | --- |
| `story_memory` | 业务层 | 角色状态、时间线、伏笔、章节摘要 | 小说内容连续性 |
| SQLite checkpoint | 框架执行层 | LangGraph 节点执行过程中的 state 快照 | 流程中断恢复、调试、长任务状态保存 |
| `sessions` | API 展示层 | 当前会话最新业务状态 | 前端 SSE 实时读取和页面展示 |

当前项目里，前端实时展示主要读取 `sessions`；SQLite checkpoint 已经接入 LangGraph，但还没有完全替代 `sessions` 成为业务状态恢复源。也就是说，checkpoint 是“可恢复架构的地基”，而不是当前前端的主数据源。

面试时可以这样说：

> SQLite checkpoint 是 LangGraph 的执行状态持久化，我用它保存图运行过程中的 state 快照，适合做中断恢复和长任务续跑。story_memory 则是业务意义上的小说记忆，记录角色状态、时间线和伏笔。一个解决流程可靠性，一个解决内容连贯性。当前版本前端实时展示仍主要依赖内存 sessions，后续可以把 sessions 和 checkpoint 统一成完整的持久化恢复链路。

## 5. 多智能体拆分

项目中的“Agent”不是每个都作为独立服务运行，而是按职责拆成函数式智能体：

### 5.1 Planner Agent

文件：`backend/app/agents/planner.py`

职责：

- 根据标题、创意、目标字数生成故事总纲。
- 输出结构化 JSON：标题、核心设定、整体弧线、故事圣经、章节目标。
- 根据目标字数计算章节数，`target_words // 3000`，限制在 4-10 章。
- 对模型输出做 `_normalize_plan`，保证字段完整。
- 模型失败时提供 `_fallback_story_plan`。

面试亮点：

> 我没有直接相信模型一定输出合法 JSON，而是做了 JSON 提取、字段归一化和 fallback，保证后续节点即使在模型异常时也能继续运行。

### 5.2 Character Designer Agent

文件：`backend/app/agents/character_designer.py`

职责：

- 生成 3-6 个角色。
- 字段包括姓名、角色定位、背景、性格、动机、秘密、成长弧、关系、口吻、连续性注意事项。
- 对输出做 `_normalize_characters`。
- 模型失败时根据关键词生成 fallback 角色。

价值：

- 角色卡会作为章节写作和最终润色的约束。
- 前端允许用户编辑角色，再保存回后端。

### 5.3 Lead Writer Agent

文件：`backend/app/agents/lead_writer.py`

职责：

- 生成小说导语/开篇钩子。
- 限制 120-260 字。
- 使用故事计划、角色、参考上下文作为输入。

### 5.4 Chapter Writer Agent

文件：`backend/app/agents/chapter_writer.py`

这是项目最核心的 agent，职责包括：

- 根据当前章节计划、故事圣经、角色、前情摘要、时间线、未收束伏笔和参考文本生成章节正文。
- 根据章节目标字数计算 `min_words`、`max_words` 和模型 `max_tokens`。
- 对超长章节进行压缩，最多尝试两轮。
- 抽取章节事实：关键事实、角色更新、伏笔、时间线、连续性风险。
- 更新 `story_memory`，维护角色状态、时间线、伏笔和章节摘要。
- 章节级返修：修正人物跑偏、时间线冲突、逻辑跳跃、提示词回显。
- 全稿剧情审查与返修。

这是面试时最值得重点讲的部分。

### 5.5 Humanizer Agent

文件：`backend/app/agents/humanizer.py`

职责：

- 最终自然化修订中文小说正文。
- 保留剧情和章节顺序。
- 修复明显生硬、重复和 AI 腔表达。
- 模型失败时使用简单规则替换 fallback。

## 6. RAG 设计

当前 RAG 实现在 `backend/app/agents/rag.py`，属于轻量检索版本。

流程：

1. 前端上传参考文件，读取为 `referenceText`，随 `/api/story/init` 提交。
2. 后端用 `split_rag_text` 按段落和固定窗口切块。
3. `_keywords` 提取 2-4 个中文字符的关键词。
4. `retrieve_rag_matches` 根据 query 与 chunk 的关键词重叠、密度、长度奖励打分。
5. 选出 top_k 片段，写入 `reference_context` 和 `rag_matches`。
6. 后续故事规划、角色、导语、章节写作都会收到参考上下文。

优点：

- 实现轻量，不依赖向量数据库，适合个人项目和演示。
- 结果可解释，前端能展示命中片段、用途和分数。

局限：

- 不是语义检索，长文本、同义改写、抽象风格学习能力有限。
- `backend/app/rag/embeddings.py` 和 `backend/app/rag/retriever.py` 说明项目有向 embedding/LLM 摘取检索演进的空间，但当前主路径还没真正使用向量化。

面试可以说：

> 这个版本我先做了轻量关键词 RAG，目标是把链路跑通并让命中片段可视化。下一步会接 embedding、向量索引和 rerank，把参考小说从“片段引用”升级到“风格与设定检索”。

## 7. 连续性与质量控制

长篇/中短篇生成最容易出的问题是人物跑偏、章节断裂、伏笔丢失、字数失控和提示词回显。项目里做了几层控制。

### 7.1 章节计划与故事圣经

先生成 `story_plan` 和 `story_bible`，再逐章生成 `current_chapter_plan`。章节正文不直接依赖原始 prompt，而是依赖：

- 故事圣经
- 角色设定
- 前情摘要
- 时间线
- 未收束伏笔
- 当前章节详细计划
- RAG 参考上下文

### 7.2 章节校验

在 `core/graph.py` 中有多种校验：

- `_chapter_echo_check`：检查输出开头是否疑似回显提示词。
- `_chapter_keyword_coverage`：章节目标关键词覆盖。
- `_chapter_character_consistency`：主要角色是否出现。
- `_chapter_progression_check`：章节是否过短、与前文是否断裂。
- `_chapter_consistency_issue`：汇总一致性问题。

如果校验失败，会进入 `revise_chapter` 自动返修；返修后仍失败则记录到 `chapter_results`、`chapter_validation` 和 `continuity_warnings`。

### 7.3 事实抽取与故事记忆

每章生成后调用 `extract_chapter_facts`，再用 `update_story_memory` 更新：

- `character_states`
- `timeline`
- `open_threads`
- `resolved_threads`
- `continuity_warnings`
- `chapter_summaries`

后续章节计划和正文会收到这份记忆表，从而减少“上一章发生过的事下一章忘了”的问题。

### 7.4 整稿审查

`plot_audit_node` 调用 `audit_plot_logic` 检查：

- 硬逻辑错误
- 章节不连贯
- 人物动机跳变
- 伏笔断裂
- 设定冲突

如果存在 high 级问题，会触发 `revise_story_for_plot_logic` 全稿返修。

## 8. 前端工作台分析

前端主文件是 `frontend/src/main.tsx`，它是一个完整小说工作台，而不是简单表单。

主要能力：

- 四步流程：输入剧情、生成角色、生成导语、创作小说。
- 本地状态恢复：`localStorage` 保存 session、标题、prompt、生成结果、历史记录等。
- 实时事件监听：`EventSource` 订阅 `/api/story/stream`。
- 章节实时追加：收到 `chapter_chunk` 后追加到章节列表和正文。
- 故事计划可视化：展示总纲、章节骨架、当前章节详细计划。
- 章节校验可视化：展示章节状态、字数、失败原因、目标/人物/推进/字数/回显标签。
- RAG 面板：展示命中片段、用途和分数。
- 调试面板：展示真实字段并支持复制 JSON。
- 失败章节补写：调用 `/api/story/retry_failed_chapters`。

前端 SSE 事件处理逻辑大致是：

```text
story_plan          -> 更新故事总纲面板
characters          -> 更新角色列表
chapter_plan        -> 更新当前章节计划
chapter_plan_stream -> 更新章节计划流
chapter_validation  -> 更新章节校验
chapter_results     -> 更新章节结果
story_memory        -> 更新记忆状态
plot_audit          -> 更新剧情审查结果
node_state          -> 更新节点状态与运行日志
chapter_chunk       -> 追加章节正文
story_chunk_delta   -> 更新最终正文
```

## 9. 数据流全链路

一次典型生成链路：

1. 用户在前端输入标题、剧情、目标字数，可选 RAG 参考文件。
2. 前端调用 `POST /api/story/init`，后端创建 session state。
3. 用户点击生成角色，前端调用 `/generate_characters`，后端使用 Character Designer Agent。
4. 用户可编辑角色并保存。
5. 用户点击生成导语，后端使用 Lead Writer Agent。
6. 用户确认导语后进入小说生成。
7. 前端调用 `POST /api/story/generate`。
8. 后端构建 graph input，调用 `graph_app.astream(...)`。
9. LangGraph 依次执行 plot、character、reference、lead、chapter loop、review、plot_auditor、humanizer。
10. API 层不断把 graph state 合并进 `sessions`。
11. 前端 SSE 每秒轮询 session state 并推送新增事件。
12. 前端展示章节、计划、校验、日志和最终正文。
13. 如果有失败章节，用户可以点击补写失败章节。

## 10. 项目亮点

### 10.1 长文本生成的工程化拆解

项目没有让模型一次性生成 1-3 万字正文，而是拆成“总纲 -> 章节计划 -> 章节正文 -> 事实抽取 -> 记忆更新 -> 审查返修 -> 终稿润色”。这符合长文本生成的工程实践。

### 10.2 状态图编排

使用 LangGraph 显式建模节点和条件循环，`chapter_worker` 根据 `resume_after` 决定继续下一章还是进入审阅。相比普通串行函数，状态图更容易扩展、观测和恢复。

### 10.3 人在回路

前端支持角色编辑、导语确认、失败章节补写。不是完全黑盒生成，而是提供人工干预点。

### 10.4 连续性记忆

每章后抽取事实并更新 `story_memory`，让后续章节有结构化上下文。这个设计可以自然扩展成更强的长期记忆系统。

### 10.5 质量防线

项目有多层 fallback 和校验：

- JSON 输出解析失败有 fallback。
- 角色/规划模型失败有 fallback。
- 章节超长会压缩。
- 章节疑似回显或跑偏会返修。
- 整稿有剧情审查和 humanizer。

### 10.6 过程可视化

前端不只显示最终结果，还展示 story plan、chapter plan、chapter validation、RAG hits、debug state。面试时这能体现你关注“可解释、可调试、可运营”。

## 11. 当前问题与风险

这些问题不一定是扣分点，面试时主动讲出来反而能体现工程判断。

### 11.1 会话状态仍以内存为主

`sessions` 是进程内 dict。服务重启后，前端无法直接从 SQLite checkpoint 恢复完整业务状态；多进程部署时也会状态不一致。

优化方向：

- 把业务状态落库，例如 SQLite/PostgreSQL。
- session state 与 LangGraph checkpoint 做统一恢复。
- SSE 从持久化事件表读取，而不是只读进程内 dict。

### 11.2 SSE 不是严格实时 token streaming

当前 `/stream` 每秒检查 session state，并把新增结构化事件发给前端。它是“状态增量推送”，不是模型 token 级流式输出。

优化方向：

- 在 LLM client 层支持 streaming。
- Graph 节点内把 token delta 写入事件队列。
- 用异步队列或 Redis Stream 做多客户端事件广播。

### 11.3 RAG 仍是关键词检索

适合演示，但语义检索能力有限。

优化方向：

- 使用 embedding 模型生成向量。
- 引入 FAISS/Chroma/SQLite vec。
- 对召回片段做 rerank。
- 分离“设定检索、人物检索、风格检索、章节参考检索”。

### 11.4 API 层和 Graph 层有重复逻辑

`routes.py` 和 `graph.py` 都有章节一致性校验函数，后续维护可能出现不一致。

优化方向：

- 抽到 `core/validation.py`。
- 将 retry failed chapters 也尽量复用 graph node。

### 11.5 前端单文件过大

`main.tsx` 同时承载 API、状态、SSE、调试、面板渲染和业务逻辑。

优化方向：

- 拆成 `api/storyApi.ts`、`hooks/useStoryStream.ts`、`components/StoryPlanPanel.tsx`、`components/ChapterValidationPanel.tsx`。
- 定义共享 TypeScript types。

### 11.6 Pydantic 默认可变值

`StoryResponse` 中有 `dict = {}`、`list = []` 这类默认值。Pydantic v2 通常会处理拷贝，但最佳实践仍是使用 `Field(default_factory=dict/list)`。

优化方向：

- 替换为 `Field(default_factory=dict)` 和 `Field(default_factory=list)`。

### 11.7 安全边界

`reference_file_path` 会被后端读取本地路径，这在生产环境有路径读取风险。

优化方向：

- 只允许上传文件内容，不接受任意文件路径。
- 文件存储使用受控目录和白名单。

## 12. 面试讲解建议

### 12.1 1 分钟版本

> 这个项目是一个中文中短篇小说多智能体生成系统。前端是 React 工作台，用户输入剧情、目标字数和可选参考文本，后端 FastAPI 接收后用 LangGraph 编排多个节点：先生成故事总纲和故事圣经，再生成角色、导语，然后逐章生成详细计划和正文。每章生成后会抽取事实、更新故事记忆、做一致性校验，失败时自动返修，最后做整稿剧情审查和中文自然化润色。前端通过 SSE 实时展示章节、计划、校验结果和 RAG 命中片段。

### 12.2 3 分钟版本

可以按“问题 -> 方案 -> 细节 -> 结果”讲：

> 长文本小说生成最大的问题不是单章能不能写出来，而是长上下文下的结构、连贯性和可控性。所以我把创作流程拆成多个 agent：Planner 负责故事总纲和章节目标，Character Designer 负责角色卡，Lead Writer 负责导语，Chapter Writer 逐章写作，Memory Manager 抽取事实并更新连续性记忆，Plot Auditor 做整稿逻辑审查，Humanizer 做最终润色。
>
> 技术上后端用 FastAPI 提供 API，用 LangGraph 建状态图。状态里保存 story_bible、outline、characters、history_summary、timeline、open_threads、chapter_stream、chapter_validation 等字段。章节节点是一个循环，每生成一章就做字数控制、提示词回显检查、目标覆盖检查、人物一致性检查，并抽取事实更新 story_memory。前端通过 SSE 监听后端状态，把总纲、当前章节计划、章节正文、校验结果和 RAG 命中实时展示出来。
>
> 为了保证稳定性，我对模型 JSON 输出做了解析和 normalize，模型失败时有 fallback；章节超长会自动压缩；剧情审查发现 high 级硬伤会触发整稿返修。这个项目目前还有优化空间，比如把内存 session 持久化、把 RAG 从关键词升级到向量检索、把前端单文件拆组件，但整体链路已经体现了多智能体长文本生成的工程化思路。

### 12.3 被问“为什么用 LangGraph”

回答要点：

- 小说生成不是单次调用，而是有状态、多阶段、可循环的流程。
- 每个节点产物会被后续节点复用。
- 章节生成需要循环，结束条件由 `chapter_index` 和 `outline` 决定。
- LangGraph 的 state 和 checkpoint 适合做中断恢复、调试和可视化扩展。

### 12.4 被问“怎么解决长文本一致性”

回答要点：

- 总纲和故事圣经先行，给全局约束。
- 每章生成前生成详细章节计划。
- 每章生成后抽取事实，更新结构化 `story_memory`。
- 后续章节输入包含前情摘要、时间线、未收束伏笔和角色状态。
- 做章节级校验和整稿 plot audit。

### 12.5 被问“RAG 怎么做的”

回答要点：

- 前端读取参考文本并提交后端。
- 后端切块、提取关键词、按关键词重叠和密度打分。
- 命中片段注入规划、导语、章节写作 prompt。
- 前端展示命中片段，保证可解释。
- 当前是轻量版，下一步升级 embedding + vector store + rerank。

### 12.6 被问“项目难点”

可以讲三个：

1. **结构化输出不稳定**：用 `extract_json_payload`、normalize、fallback 解决。
2. **章节之间容易断裂**：用 story memory、history summary、timeline、open threads 解决。
3. **生成过程黑盒**：用 SSE 把节点状态、章节计划、校验结果和 RAG 命中可视化。

### 12.7 被问“你会怎么继续优化”

优先级建议：

1. 把 session state 持久化，支持服务重启恢复。
2. RAG 升级为 embedding 检索，并增加风格 profile。
3. 前端组件化，抽 API 层和 stream hook。
4. 引入任务队列，生成任务异步化，避免 HTTP 请求长时间占用。
5. 增加自动化测试：planner normalize、RAG split/retrieve、章节校验、API schema。
6. 增加评估体系：连贯性评分、重复率、角色一致性、章节目标覆盖率。

## 13. 可准备的 STAR 表述

### 场景

中文小说生成如果一次性调用大模型，容易出现结构松散、人物前后矛盾、章节断裂和最终结果不可调试的问题。

### 任务

我希望做一个可控、可观测、可人工干预的中短篇小说生成系统，让用户不仅能拿到最终正文，还能看到故事计划、角色、章节计划、校验结果和失败原因。

### 行动

- 用 FastAPI 搭建后端 API。
- 用 LangGraph 把生成流程拆成多个节点。
- 设计 `StoryGraphState` 保存总纲、角色、章节、记忆、校验和最终稿。
- 为每章增加事实抽取、记忆更新和一致性校验。
- 用 SSE 将生成过程推送给 React 前端。
- 前端展示章节计划、章节正文、RAG 命中和校验结果，并支持人工编辑角色与失败章节补写。

### 结果

项目形成了完整的端到端小说生成工作台，支持从剧情输入到最终润色的全链路演示。相比一次性生成，它更容易定位问题、恢复失败章节，也更适合继续扩展到向量 RAG、任务队列和持久化部署。

## 14. 面试中可以主动展示的文件

- `backend/app/core/graph.py`：展示 LangGraph 节点和状态流。
- `backend/app/agents/chapter_writer.py`：展示章节生成、压缩、事实抽取、记忆更新、剧情审查。
- `backend/app/api/routes.py`：展示 API、SSE、Graph 调用和 session 状态合并。
- `backend/app/agents/rag.py`：展示轻量 RAG 的可解释实现。
- `frontend/src/main.tsx`：展示 EventSource 消费和工作台能力。

## 15. 简历表述建议

可以写成：

> 设计并实现多智能体中文小说生成系统，基于 FastAPI + LangGraph 编排剧情策划、角色设计、章节写作、事实抽取、剧情审查与中文润色等节点；设计 StoryGraphState 管理故事圣经、章节计划、连续性记忆、伏笔和校验结果；实现 SSE 实时推送生成进度，React 前端可视化展示章节计划、RAG 命中片段、章节校验与最终正文；支持人工编辑角色、导语确认、失败章节补写和 SQLite checkpoint，为长文本生成提供可控、可观测、可恢复的工程链路。

## 16. 总结

`novel-agent` 的核心价值不是“调用大模型写小说”，而是把长文本创作做成一个工程化系统：有状态、有步骤、有中间产物、有质量控制、有前端观测、有失败恢复入口。面试时建议重点突出 LangGraph 编排、连续性记忆、章节质量控制和前端实时可视化，这些比单纯 prompt 更能体现项目深度。
