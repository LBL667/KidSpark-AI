# KidSpark AI 后端开发文档

> 技术栈：uv + FastAPI + Redis（短期记忆/缓存） + DeepSeek v4.1 flash（OpenAI 兼容内网地址） + 腾讯 MaaS 生图 hy-image-v3.5-preview + RSS 新闻源
> 语音转文字（ASR）统一采用浏览器 Web Speech API，在后端之外完成；后端只接收转写后的文本。
> 本文档与 `backend/API_DOC.md`（前端 `shared/api.js` 已按此实现）兼容，在其基础上新增/改写接口，文末列出前端需同步扩展的接口清单。

---

## 一、总体架构

```
┌──────────────┐   HTTP    ┌─────────────────────────┐
│ 前端静态服务  │──────────▶│ FastAPI 网关  :8001      │
│ (python      │           │  /api/v1/*  + /static/* │
│  http.server │           └───┬────────┬────────────┘
│  :8000)      │               │        │
└──────────────┘    ┌──────────┘        └──────────┐
                    ▼                              ▼
        ┌────────────────────┐          ┌────────────────────┐
        │ Redis 127.0.0.1    │          │ 下游 AI 服务        │
        │ 0号库：             │          │ · DeepSeek v4.1    │
        │ · 对话短期记忆       │          │   flash(学校内网,   │
        │ · 当日新闻缓存       │          │   OpenAI兼容)      │
        │ · 生成任务状态       │          │ · 腾讯MaaS          │
        │ · 限流计数           │          │   hy-image-v3.5    │
        │ · 年级/进度          │          │ · RSS 新闻源(外网)  │
        └────────────────────┘          └────────────────────┘
```

- **年级联动**：沿用 `API_DOC.md` 约定，所有请求携带请求头 `X-Child-Grade`（`一年级|二年级|三年级`）。前端"我的"页切换年级后调 `PATCH /user/grade` 持久化，后续请求全部按该年级返回内容（诗意园古诗、ABC 场景、新闻难度）。
- **静态资源**：FastAPI `StaticFiles` 挂载 `/static`，新闻生成图、古诗场景图都从这里出。
- **无登录体系**：单用户演示模式。前端首次访问生成 UUID 存 localStorage 作为 `clientId`，年级等状态以后端 Redis + 前端 localStorage 双写兜底。

## 二、工程结构（uv 管理）

```
backend/
├─ pyproject.toml            # uv 管理依赖
├─ .env                      # 环境变量（已在 .gitignore，不入库）
├─ app/
│  ├─ main.py                # FastAPI 实例、CORS、静态挂载、路由注册、异常处理
│  ├─ config.py              # pydantic-settings 读 .env
│  ├─ deps.py                # Redis 连接池、LLM 客户端、公共依赖
│  ├─ schemas.py             # Pydantic 请求/响应模型
│  ├─ routers/
│  │  ├─ news.py             # 知天下
│  │  ├─ poetry.py           # 诗意园
│  │  ├─ math.py             # 小数岛
│  │  ├─ abc.py              # Wonder ABC
│  │  └─ user.py             # 我的 / 年级
│  ├─ services/
│  │  ├─ llm.py              # DeepSeek OpenAI 兼容封装（httpx.AsyncClient）
│  │  ├─ image_gen.py        # hy-image-v3.5 调用 + Pillow 裁剪圆角
│  │  ├─ rss.py              # RSS 抓取解析
│  │  ├─ news_pipeline.py    # 新闻筛选→摘要→补齐→生图 工作流
│  │  ├─ poetry_bank.py      # 古诗库/场景图/朗读稿/题库 加载
│  │  └─ sessions.py         # Redis 会话记忆读写
│  ├─ scripts/
│  │  └─ build_poetry_bank.py  # 离线数据准备脚本（解析古诗.txt、生成朗读稿与题库）
│  └─ data/
│     ├─ source/gushi.txt    # 古诗原始素材（45 首一~三年级，含年级分节）
│     ├─ poems.json          # 45 首古诗结构化（由 build_poetry_bank 解析生成）
│     ├─ narrations.json     # 每首诗的场景解说 + 完整朗读稿（已内置生成）
│     ├─ quiz_bank.json      # 每首诗 10 关题目（已内置生成，共 450 关）
│     ├─ abc_scenes.json     # ABC 场景库（内置：g1×3 / g2×2 / g3×2）
│     └─ poem_scenes/        # 古诗场景图片：一首诗一个文件夹（45 个已建）
│        └─ yong_e/01.jpg ...
└─ static/
   ├─ poem_scenes/ -> 软链或拷贝自 app/data/poem_scenes
   └─ news/{yyyyMMdd}/{storyId}.png   # 当日生成的新闻配图
```

依赖安装：

```bash
cd backend
uv init
uv add fastapi "uvicorn[standard]" redis httpx feedparser pillow pydantic-settings python-multipart
```

## 三、配置项（.env，全部占位，不入库）

| 变量 | 说明 |
| --- | --- |
| `DEEPSEEK_BASE_URL` | 默认 `https://api.deepseek.com`（OpenAI 兼容；换学校内网部署时只改这里） |
| `DEEPSEEK_API_KEY` | DeepSeek key（写 .env，不要提交） |
| `DEEPSEEK_MODEL` | 默认 `deepseek-flash` |
| `DEEPSEEK_VISION_MODEL` | 多模态模型名（小数岛图片理解用；默认同主模型，若该模型不支持图片输入则配置支持视觉的模型） |
| `HY_IMAGE_URL` | `https://tokenhub.tencentmaas.com/v1/wand/hunyuan-image/v35-generation` |
| `HY_IMAGE_API_KEY` | 腾讯 MaaS key（写 .env，不要提交） |
| `HY_IMAGE_MODEL` | `hy-image-v3.5-preview` |
| `REDIS_URL` | 本地测试 `redis://127.0.0.1:6379/0`；上云后换成服务器内网地址 |
| `RSS_SOURCES` | RSS 源列表，逗号分隔（见第四章默认源） |
| `STATIC_DIR` / `DATA_DIR` | 默认 `static/`、`app/data/` |

> ⚠️ 生图 key 与所有 key 只放 `.env`；文档、代码、仓库里一律占位符。

## 四、知天下：当日新闻生成工作流（核心）

### 4.1 交互模式：异步任务 + 轮询

生成全程（RSS 抓取 + 3 次 LLM 筛选/摘要 + 8 张生图）耗时约 1~3 分钟，不能同步阻塞 HTTP。采用：

1. `POST /api/v1/news/generate` → 校验限流后立即返回 `{taskId}`（前端 generate 按钮已有 loading 态）
2. `GET /api/v1/news/generate/{taskId}` → 轮询 `{status, step, progress}`；`step` 为 `fetch→filter→digest→image→pack`
3. `status=done` 后，前端调 `GET /api/v1/news/feed`（或刷新页面）拿当日结果
4. 当日结果缓存 Redis：`news:feed:{yyyyMMdd}:{grade}`，TTL 到当日 24:00；同一天重复点击直接命中缓存，`generate` 返回 `{taskId, cached:true}` 并把任务状态直接置 done

### 4.2 Pipeline 六步（services/news_pipeline.py）

**Step1 RSS 抓取聚合**（services/rss.py）
- 默认源（`RSS_SOURCES` 可改）：人民网科技/教育频道 RSS、新华网科技 RSS、新浪新闻科技/自然 RSS、网易新闻体育 RSS 等免费源
- httpx 异步并发拉取 → feedparser 解析 → 取发布时间为当天的条目 → 按 `标题 hash + 标题相似度(difflib SequenceMatcher>0.85)` 去重 → 截取最新 40 条进入粗筛

**Step2 LLM 粗筛**（1 次调用）
- 输入 40 条 `标题+摘要` 列表，提示词要求：以 1~3 年级学生认知为标准
  - 剔除：暴力血腥、灾难伤亡细节、社会负面、成人内容
  - 保留：有意义、有价值、能提升认知（科学发现、航天进展、自然保护、体育精神、生活中的科技）
  - 输出 JSON 数组：`[{title, source, summary, tags:[航天|自然|科技|体育]}]`，保留 ≥12 条
- `response_format=json_object` + 解析失败重试一次

**Step3 LLM 摘要改写**（1 次调用批量）
- 对候选逐条生成：`digest`（≤300 字，简单易懂的儿童口吻摘要）+ `terms[]`（专有名词解释，每条 `{term, explain}`，解释 ≤40 字）
- 取前 8 条作为当日新闻，**前 3 条标记 `slot=carousel`，其余 5 条 `slot=card`**

**Step4 数量补齐**
- 若 Step2/3 筛选后不足 8 条：再次调用 LLM，提示词中列出已入选标题清单，要求"围绕当天新闻热点补齐 N 条，主题不得与已入选条目重复或高度相关（同一事件不同角度也算相关）"，并把补齐条目标 `generated=true`
- 代码层再做一次标题相似度兜底（>0.6 丢弃重试，最多 3 轮）

**Step5 生图**（8 张并行，asyncio.gather + 信号量 4）
- 调 `POST {HY_IMAGE_URL}`，`Authorization: Bearer {HY_IMAGE_API_KEY}`，`session` 用 `{taskId}-{i}`
- **prompt 就是新闻标题原文**，不做额外提示词包装；如需风格可在标题后追加固定短语 `，Q版儿童插画风格，16:9`（保持模型自由发挥）
- 响应兼容两种返回：直接 `url`（下载）或 base64（解码）
- Pillow 后处理：**中心裁剪为 16:9 → 加微圆角**（RGBA 圆角遮罩，圆角半径 = 宽度 4%，输出 PNG）→ 存 `static/news/{yyyyMMdd}/{storyId}.png`
- 单张失败重试 2 次，仍失败则该条使用内置占位图（`static/news/placeholder.png`）不阻塞整体

**Step6 组装入库**
- 按现有 `/news/feed` 契约组装 `carouselSlides`(3) + `articles`(5)，附 `storyId/title/tags/imageUrl/digest/terms[]/generated`
- 写入 Redis 当日缓存，任务置 done

### 4.3 相关接口

| 接口 | 方法 | 说明 |
| --- | --- | --- |
| `/news/generate` | POST | 触发生成，返回 `{taskId, cached}`；Redis 限流 20 次/天/年级 |
| `/news/generate/{taskId}` | GET | 轮询任务状态与进度 |
| `/news/feed` | GET | `category` 过滤当日 8 条（`tags` 包含匹配）；`grade` 决定使用的当日缓存版本 |
| `/news/stories/{storyId}` | GET | 单条详情：标题、配图、`digest`、`terms[]`（弹窗展示摘要 + 名词解释） |

## 五、诗意园

### 5.1 数据准备（已生成完毕，脚本负责解析与校验）

**朗读稿与题库已预生成为内置数据**（`data/narrations.json`、`data/quiz_bank.json`：45 首诗 × 每首 4 幅场景解说 + 完整朗读稿 + 10 关题目，共 450 关），日常开发无需联网生成。`data/poems.json` 由源文件解析得到。

```bash
uv run python -m app.scripts.build_poetry_bank   # 解析古诗.txt -> poems.json，建场景图目录，校验朗读稿/题库完整性
```

脚本职责：
1. **解析 `data/source/gushi.txt`**（45 首原文件）→ `data/poems.json`：`[{poemId, title, displayTitle, author, dynasty, grade, volume, lines[]}]`；`poemId` 为拼音短横线（`yong_e`、`jing_ye_si`…），两首同名《绝句》用 `jue_ju_huang_li` / `jue_ju_chi_ri` 区分（poems.json 里有 `displayTitle` 副题）
2. **场景图目录**：`data/poem_scenes/{poemId}/`（45 个文件夹已建好，古诗场景图片放入对应文件夹，命名 `01.jpg`、`02.jpg`… 按讲解顺序）；运行时扫描目录生成图片列表，**图片缺失时用 `static/placeholder_scene.png` 兜底**，解说句循环对应图片
3. **完整性校验**：每首诗必须有朗读稿（`scenes[]` + `script`）和恰好 10 关题目（1..10 顺序、3 选项、answer 合法），不通过则报错退出
4. 可选 `--llm` 参数：调 DeepSeek 重新生成朗读稿/题库并覆盖（日常不用）

### 5.2 声图并茂（原"AI讲解"改名）

| 接口 | 方法 | 说明 |
| --- | --- | --- |
| `/poetry/plan` | GET | `X-Child-Grade` → 返回该年级全部诗 `[{poemId,displayTitle,author,sceneImages[],narrationLines[],script,quizCount:10}]`，前端渲染轮播图与画面切换 |
| `/poetry/{poemId}/narration` | GET | 单首完整朗读稿（`audioUrl` 字段预留 null，前端用 speechSynthesis 朗读） |

- 前端行为（配合改动）：进入"声图并茂"显示该年级古诗的场景图轮播；点击"AI讲解"按钮开始朗读并把按钮文字变为"暂停"，再次点击暂停，取消后恢复。

### 5.3 诗词创作

前端：Web Speech（`webkitSpeechRecognition`，`lang='zh-CN'`，`interimResults=true`）按住说话，**边说边把转写文字实时显示在"选择体裁"下方的文本框**，松手完成输入（转写文本留在框内）。

| 接口 | 方法 | 说明 |
| --- | --- | --- |
| `/poetry/create` | POST | `{grade, genre, text, sessionId}` |

后端流程（2 次 LLM 调用）：

1. **意图校验**：LLM 判定 `text` 是否为诗歌创作素材（日常见闻/景物/心情等）。判定为无关内容（如问作业、聊天、空文本）→ 返回 `code=40001, message='请说一些身边的见闻或美景，再来写诗吧'`，前端 toast 提示重新输入
2. **清洗整理**：去口语语气词、修正转写错别字、整理成通顺素材描述（输出仍为白话素材，不是诗）
3. **按体裁生成**：提示词模板约束
   - 体裁格式：童谣（叠词口语 4 句）、五言绝句（4 句×5 言）、七言绝句（4 句×7 言）、五言律诗（8 句×5 言）、七言律诗（8 句×7 言）、词·如梦令（6/6/5/6/2/2/6）
   - 词汇约束：只用水务版 1~3 年级常用字词
   - **输出只含干净的诗行数组 `lines[]`，不带标题解释等其他文字**（system 提示强制 + 代码后处理剥壳）
4. 返回 `{title(从素材提炼), lines[], genre}`；可选 `POST /user/poems` 落库到"我的诗集"

### 5.4 诗词闯关

| 接口 | 方法 | 说明 |
| --- | --- | --- |
| `/poetry/{poemId}/quiz` | GET | 返回该诗 10 关题目（`quiz_bank.json`，不含 answer） |
| `/poetry/quiz/submit` | POST | `{poemId, level, choice}` → 返回 `{correct, answer, explain}`；闯关进度写 Redis `quiz:{clientId}:{poemId}` |

- 前端"诗词闯关"页顶部显示当前诗名徽章（该年级诗单中当前这首），切诗重置关卡。

## 六、小数岛（多模态引导式对话）

**语音转写**：同诗意园，Web Speech 前端转写，后端只收文本。

| 接口 | 方法 | 说明 |
| --- | --- | --- |
| `/math/upload` | POST | multipart `file` 图片；存临时文件 → base64 data URI 交 DeepSeek 多模态 |
| `/math/chat` | POST | `{sessionId, text}` 多轮对话（语音转写文本也走这里） |
| `/math/idea` | POST | `{sessionId}` 换个思路：对最新一条 AI 回换角度重新生成 |
| `/math/sessions/reset` | POST | 新建对话：删除 Redis 会话记忆 |

流程细节：

1. **上传图片**（必须先传图才能开聊）：system 提示词 = "你是给 1~3 年级小学生讲数学的助教。看懂图中题目后，用不超过 50 字引导式提问（我们一起思考一下……），**绝不直接说出答案**，一次只问一个问题。" → 返回 `{sessionId, reply}`
2. **短期记忆**（services/sessions.py）：Redis `chat:{sessionId}` 为 list，`RPUSH` 每轮 `{role, content}`，`LTRIM` 保留最近 12 条，`EXPIRE` 2 小时；system 提示固定写在每次请求开头，历史消息作为多轮上下文传入
3. **多轮反问**：用户语音转写的文字走 `/math/chat`，DeepSeek 继续引导；学生答对时可确认并出下一小问
4. **换个思路**：读取最近一条 `assistant` 消息，调用 LLM 提示词"换一种完全不同的思路/方法重新讲解这道题，同样 ≤50 字引导式，不给答案"，**替换**（不追加）该条消息后返回新内容
5. **新建对话**：`DEL chat:{sessionId}` + 新 sessionId，前端回到初始苹果例题态

## 七、Wonder ABC（分年级情景口语）

**场景库**（`data/abc_scenes.json`，已内置：一年级 3 个、二年级 2 个、三年级 2 个，可继续扩充游乐园/菜园/超市等），**不同年级对话形态不同**：

| 年级 | 流程 |
| --- | --- |
| 一年级 | **纯单词跟读**：先中文描述场景 → AI 说一个单词并朗读 → 用户重复 → 纠正或鼓励。每个场景 3 个单词（如公园：dog / bird / flower） |
| 二年级 | **单词 + 短句**：场景描述 → AI 示范短句（Good morning! / Two apples, please.）→ 用户跟读 → 纠正 |
| 三年级 | **情景对话**：先中文描述场景语境 → AI 说一句英文提问（如 What vegetables do you like?）→ 用户用英语回答 → 纠正，**没问题就继续对话**（每个场景 2~3 轮） |

场景数据结构：`{sceneId, grade, name, bg, chars[], zhDesc, steps[](跟读) / turns[](对话，含 expect 期望表达、variants 可接受变体、followUp 下一句)}`

### 7.1 ASR 转写容错判定（关键设计）

用户"说对了但转写错了"（识别误差、口音导致的同音/近音词）**不算说错，不纠正**；只有真的说错才纠正，并可提示用户重说。判定分两层：

1. **代码层预检**（快、免费）：用 `pypinyin` 把转写文本与期望表达（expect + variants）转成拼音序列，计算相似度；英文按音芤断词比对。相似度 ≥ 0.7 判定"发音正确，属转写误差"→ 直接放行，返回鼓励话术（如 "听起来很棒！"）
2. **LLM 精判**（预检不通过或不确定时）：内置提示词告知模型——"语音识别可能把说对的词转写成同音/近音字（如 beautiful → baeaful、I like → I like 的中式拼写），只要发音接近就算说对，不要纠正转写误差；只有漏读、错词、明显语法错误才纠正"。输出三分类：
   - `correct`（含转写误差）：放行 + 鼓励
   - `wrong`：用**中文**温和纠正（指出错在哪、示范正确说法），一年级多鼓励、三年级可给语法点
   - `uncertain`：前端提示"没听清，再大声说一遍试试？"

| 接口 | 方法 | 说明 |
| --- | --- | --- |
| `/abc/scenes` | GET | `X-Child-Grade` → 该年级场景列表（含 zhDesc 与步骤数，不含 expect 答案细节） |
| `/abc/dialogue/start` | POST | `{sceneId, grade}` → 返回 `{sessionId, step, en, aiZh, tip}`；AI 句子优先取场景脚本，可由 LLM 微调；前端 speechSynthesis(en-US) 朗读 |
| `/abc/dialogue/reply` | POST | `{sessionId, text}`（用户说的话，前端 ASR 转写）→ 按上面两层判定 → `{verdict: correct|wrong|uncertain, feedbackZh, nextEn?, nextZh?, stars}`；正确且还有后续轮次则返回下一句（三年级继续对话） |
| `/abc/progress` | POST | 星星进度累计，Redis `abc:{clientId}` |

- 一年级流程：`start` 返回场景中文描述（zhDesc）+ 第一个单词 → 用户跟读 → `reply` 判定 → 下一个单词，直到本场景单词读完（星星每轮 +10，进度条 0/100 存 Redis）
- 三年级流程：`start` 返回中文语境描述 + AI 第一句英文 → 用户回答 → `reply` 判定，correct 且有 followUp/下一轮则继续对话；一轮对话完整走完计一轮成功

## 八、我的 / 年级

| 接口 | 方法 | 说明 |
| --- | --- | --- |
| `/user/profile` | GET | 演示数据 + Redis 里的年级/星星进度 |
| `/user/grade` | PATCH | `{grade}` 写 Redis `user:{clientId}:grade`（TTL 永久），并作为后续 `X-Child-Grade` 的默认值 |
| `/user/poems` 等 | GET/PUT | 按现有 API_DOC 契约实现，数据存 Redis |

## 九、通用横切设计

1. **统一响应体**：中间件包装 `{code, message, data, requestId}`；requestId 用 uuid 短码贯穿日志
2. **错误码**：沿用 `API_DOC.md` 的 code 表；LLM/生图下游异常统一 `50001`，限流 `42901`
3. **LLM 封装**（services/llm.py）：用 `openai` SDK（`uv add openai`），调用示例：

```python
from openai import OpenAI

client = OpenAI(api_key=settings.DEEPSEEK_API_KEY, base_url=settings.DEEPSEEK_BASE_URL)
response = client.chat.completions.create(
    model=settings.DEEPSEEK_MODEL,
    messages=[...],
    stream=False,
    reasoning_effort="high",
    extra_body={"thinking": {"type": "enabled"}},
)
```

   推理分级：**需要判断/推理的调用开启深度思考**（新闻粗筛、诗词创作意图校验、ABC 口语判定、闯关判题讲解 → `reasoning_effort="high"` + thinking enabled）；**轻量生成类调用关闭以提速**（摘要改写、朗读稿式文案、补齐条目 → thinking disabled）。需要结构化输出时加 `response_format={"type":"json_object"}`，解析失败降级正则剥壳；超时 60s、失败重试 1 次。
4. **生图封装**（services/image_gen.py）：调用 + 下载 + `crop_16_9_rounded(img, radius_ratio=0.04)` 工具函数
5. **CORS**：放开 `http://localhost:8000` 与局域网
6. **日志**：标准 logging + 每步耗时埋点（新闻 pipeline 每一步打印耗时，方便定位慢点）
7. **Redis 规划**（db0，前缀区分）：

| key 模式 | 类型 | TTL | 用途 |
| --- | --- | --- | --- |
| `chat:{sessionId}` | list | 2h | 小数岛/ABC 对话记忆 |
| `news:feed:{date}:{grade}` | string(json) | 至当日 24:00 | 当日新闻缓存 |
| `news:task:{taskId}` | hash | 1h | 生成任务状态/进度 |
| `quiz:{clientId}:{poemId}` | string | 7d | 闯关进度 |
| `abc:{clientId}:stars` | string | 30d | ABC 星星 |
| `user:{clientId}:grade` | string | 永久 | 年级 |
| `rate:{clientId}:{api}` | string(counter) | 按窗口 | 限流 |

## 十、启动与联调

```bash
# 1. 启动本地 Redis（桌面 Redis-8.10.2-Windows-x64，装成服务或直接 redis-server.exe）
redis-server.exe --port 6379
# 2. 配置 backend/.env（第三节表格）
# 3. 数据初始化（解析古诗、校验朗读稿/题库完整性，离线执行）
cd backend && uv run python -m app.scripts.build_poetry_bank
# 4. 启动后端
uv run uvicorn app.main:app --host 127.0.0.1 --port 8001 --reload
# 5. 前端 shared/api.js 已指向 8001 且 USE_MOCK=false，无需改动即可联调
```

后续上云：`REDIS_URL` 换服务器地址，`.env` 其余不变；前后端可分别部署，`API_BASE` 指向服务器域名。

## 十一、建议实施顺序（每阶段完整自测后再进下一阶段）

1. 骨架：FastAPI + 配置 + Redis 连接 + 统一响应/异常/CORS
2. 诗意园：跑通数据脚本（解析+校验，数据已内置）→ 声图并茂/诗词创作/诗词闯关接口
3. 小数岛：上传 + 多模态引导对话 + 记忆 + 换个思路
4. 知天下：RSS → 筛选 → 摘要 → 补齐 → 生图 全链路
5. Wonder ABC：场景库 + 分级对话
6. 我的/年级 + 限流收尾

## 十二、前端需同步扩展的接口清单（shared/api.js）

| 新增方法 | 对应接口 |
| --- | --- |
| `generateNewsTask()` / `pollNewsTask(id)` | `/news/generate`、`/news/generate/{taskId}` |
| `getPoetryPlan()` | `/poetry/plan`（按年级诗单 + 场景图 + 解说） |
| `getPoetryNarration(id)` / `getPoetryQuiz(id)` | `/poetry/{id}/narration`、`/poetry/{id}/quiz` |
| `createPoetry({grade,genre,text})` | `/poetry/create`（参数扩展） |
| `mathUploadAndAsk(file)` / `mathIdea(sessionId)` | `/math/upload`（返回首条引导）、`/math/idea` |
| `getAbcScenes()` / `abcDialogueStart()` / `abcDialogueReply()` | `/abc/scenes`、`/abc/dialogue/start`、`/abc/dialogue/reply` |

前端另外的行为配合：ASR 用 Web Speech（诗意园/小数岛/ABC 通用）；"AI讲解"按钮点击变"暂停"；声文并茂改名声图并茂（已改）。

## 十三、待你补充的事项

1. **古诗场景图片**：按"一首诗一个文件夹"放入 `backend/app/data/poem_scenes/{poemId}/`，文件名 `01.jpg`、`02.jpg`… 按讲解顺序编号（45 个文件夹已建好，poemId 对照表见 poems.json）；图片未放齐前运行时用占位图兜底，不影响联调
2. **DeepSeek key**：填入 `.env` 的 `DEEPSEEK_API_KEY`（base_url 默认官方 `https://api.deepseek.com`，模型 `deepseek-flash`；换内网部署改 `DEEPSEEK_BASE_URL`）；同时确认小数岛用的模型是否支持图片输入，不支持则配置 `DEEPSEEK_VISION_MODEL`
3. **依赖补充**：`uv add openai pypinyin`（LLM SDK 与 ASR 容错预检）
4. **生图 key**：已在对话中明文出现，建议轮换后把新 key 写进 `.env`
