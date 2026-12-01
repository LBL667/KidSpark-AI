# KidSpark AI 前后端交接 API 文档

本文档基于当前前端 Demo（单页入口 [知天下Demo.html](知天下Demo.html) 及独立演示页与静态基准数据 [mock.json](mock.json)）整理，约定后续前后端联调接口。

---

## 一、通用约定

- **Base URL**：`/api/v1`
- **数据格式**：除图片/表单上传使用 `multipart/form-data` 外，请求与响应统一使用 `application/json; charset=utf-8`。
- **通用请求头**：
  - `Authorization`: `Bearer <token>`（可选，登录态接入后必填）
  - `X-Child-Grade`: 当前选择年级（枚举：`一年级` | `二年级` | `三年级`，默认 `三年级`）
- **统一响应体结构**：

```json
{
  "code": 0,
  "message": "ok",
  "data": {},
  "requestId": "req_20261201_0001"
}
```

- **通用错误码**：

| code | 含义 | 适用场景 |
| --- | --- | --- |
| `0` | 成功 | 正常业务返回 |
| `40001` | 参数校验失败 | 必填缺失、枚举非法、字符串超长、包含敏感词 |
| `40101` | 未认证或登录过期 | Token 缺失或失效 |
| `40301` | 无权限或家长限制 | 触发家长控制时段/功能拦截 |
| `40401` | 资源不存在 | `storyId` / `poemId` / `wordId` / `sessionId` 不存在 |
| `41301` | 上传文件过大 | 图片体积超过限制 |
| `41501` | 文件类型不支持 | 非图片 MIME 类型 |
| `42901` | 请求过于频繁 | 生成新闻/AI 写诗/AI 对话触发限流 |
| `50001` | 服务内部错误 | 下游 AI 模型或存储异常 |

---

## 二、知天下模块

### 1. 获取资讯流与轮播列表
- **页面功能**：知天下首页加载与点击分类标签（`推荐` / `航天` / `自然` / `科技` / `体育`）刷新轮播、资讯列表及关联引导卡片。
- **请求方式**：`GET /api/v1/news/feed`
- **入参**：
  - Query 参数：
    - `category` (`string`，可选，默认 `推荐`，枚举：`推荐` | `航天` | `自然` | `科技` | `体育`)
    - `grade` (`string`，可选，默认取当前年级，枚举：`一年级` | `二年级` | `三年级`)
    - `page` (`integer`，可选，默认 `1`)
    - `pageSize` (`integer`，可选，默认 `10`)
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "category": "推荐",
      "carouselVisibleCategories": ["推荐", "航天", "科技"],
      "carouselSlides": [
        {
          "id": "slide-rocket",
          "type": "story",
          "storyId": "rocket",
          "title": "我国新一代火箭成功发射！",
          "imageUrl": "https://cdn.example.com/news/rocket.webp",
          "alt": "我国新一代火箭成功发射！火箭从云海中升空。"
        },
        {
          "id": "slide-coming-1",
          "type": "placeholder",
          "text": "敬请期待"
        }
      ],
      "articles": [
        {
          "id": "panda",
          "storyId": "panda",
          "title": "大熊猫有了新家——更多森林被保护",
          "summaryIcon": "🌿",
          "summaryIconType": "emoji",
          "summary": "一句话结论：大熊猫的家，更安全了！",
          "tags": ["自然"],
          "imageUrl": "https://cdn.example.com/news/panda.webp",
          "alt": "竹林里的大熊猫"
        }
      ],
      "relationBanner": {
        "storyId": "relation",
        "title": "这与你有什么关系？",
        "subtitle": "保护环境，也让我们的家园更美好！",
        "iconUrl": "https://cdn.example.com/news/bulb.webp"
      },
      "emptyState": {
        "icon": "⚽",
        "title": "体育新闻正在准备中",
        "description": "先去其他分类，看看世界的新鲜事吧！"
      },
      "hasMore": false
    }
  }
  ```
- **边界校验**：
  - `category` 不在枚举范围内时返回 `40001`；`grade` 非 `一年级`/`二年级`/`三年级` 时返回 `40001`。
  - `page < 1` 或 `pageSize` 超出 `1..50` 返回 `40001`。
  - `carouselSlides[].type` 支持 `story` 与 `placeholder`（占位卡片返回 `text`，无 `storyId`）；当分类不在 `carouselVisibleCategories` 中时隐藏焦点轮播区。
  - 某分类无数据时（如当前 `体育`），`articles` 返回 `[]`，可通过 `emptyState` 下发空状态提示（有数据时 `emptyState` 为 `null`）。

### 2. 获取新闻故事详情
- **页面功能**：点击焦点轮播图、新闻卡片或底部“这与你有什么关系？”卡片时，弹出完整儿童阅读故事弹窗。
- **请求方式**：`GET /api/v1/news/stories/{storyId}`
- **入参**：
  - Path 参数：`storyId` (`string`，必填，如 `rocket`、`panda`、`station`、`polar`、`relation`)
  - Query 参数：`grade` (`string`，可选，枚举：`一年级` | `二年级` | `三年级`)
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "storyId": "rocket",
      "eyebrow": "知天下 · 小小世界观察员",
      "title": "我国新一代火箭成功发射！",
      "text": "火箭就像一辆驶向太空的“大巴”，把卫星和科学设备送到更远的地方……",
      "imageUrl": "https://cdn.example.com/news/rocket.webp",
      "audioUrl": null
    }
  }
  ```
- **边界校验**：
  - `storyId` 为空或超过 64 字符返回 `40001`；未匹配到故事返回 `40401`。
  - 前端对未知 `storyId` 或异常返回需做空值防御（未命中故事时弹出友好提示，不得访问空对象属性）。
  - 弹窗关闭或页面切换时前端需中止未完成请求或忽略过期响应，避免错乱弹窗。

### 3. 生成今日儿童新闻
- **页面功能**：点击头部“生成今日新闻”按钮，根据当前年级生成或刷新当日适龄新闻摘要。
- **请求方式**：`POST /api/v1/news/generate`
- **入参**：
  - Body (`application/json`)：
    ```json
    {
      "grade": "三年级",
      "categories": ["推荐", "航天", "自然", "科技"]
    }
    ```
- **出参**：
  ```json
  {
    "code": 0,
    "message": "今日新闻已准备好啦！",
    "data": {
      "generatedAt": "2026-12-01T17:20:00+08:00",
      "feed": {
        "category": "推荐",
        "carouselSlides": [],
        "articles": []
      }
    }
  }
  ```
- **边界校验**：
  - 按钮触发期间前端置为 `disabled` / `aria-busy="true"` 防重复提交；网络异常或超时时前端必须在 `finally` 中恢复按钮可用状态（解除 `disabled` 与 `aria-busy`），防止按钮永久锁死；后端建议按用户维度做冷却限流（如 10 秒内重复请求返回 `42901`）。
  - `grade` 必须属于 `["一年级", "二年级", "三年级"]`；`categories` 为空或含非法分类返回 `40001`。

---

## 三、诗意园模块

### 4. 获取当前古诗与 AI 讲解内容
- **页面功能**：进入诗意园及点击“AI讲解”卡片，获取适龄古诗正文、白话释义与互动提问。
- **请求方式**：`GET /api/v1/poetry/current`
- **入参**：
  - Query 参数：
    - `grade` (`string`，可选，默认 `三年级`，枚举：`一年级` | `二年级` | `三年级`)
    - `poemId` (`string`，可选，指定古诗 ID，不传返回默认推荐古诗)
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "poemId": "jingyesi",
      "title": "静夜思",
      "author": "李白",
      "grade": "三年级",
      "lines": ["床前明月光，", "疑是地上霜。", "举头望明月，", "低头思故乡。"],
      "shortSummary": "这首诗写的是李白在晚上看到月亮，想起了家乡。",
      "explanation": {
        "eyebrow": "一起读懂古诗",
        "heading": "静夜思 · 李白",
        "text": "夜晚，李白看到洒在床前的月光，恍惚间以为地上铺了一层白霜。他抬头望着明月，低下头，想起了远方的家乡。",
        "questionPrompt": "小朋友，你也有想念的人或地方吗？"
      },
      "quiz": {
        "quizId": "quiz-jingyesi-01",
        "eyebrow": "出题官 · 第一关",
        "question": "《静夜思》中，诗人抬头看到了什么？",
        "options": [
          { "id": "A", "label": "A. 天上的太阳" },
          { "id": "B", "label": "B. 天上的明月" },
          { "id": "C", "label": "C. 远方的山" }
        ]
      }
    }
  }
  ```
- **边界校验**：
  - `grade` 非法返回 `40001`；指定 `poemId` 不存在返回 `40401`。
  - 下发 `quiz.options` 时严禁包含正确答案标识 `isCorrect`，判题逻辑必须收口在后端 `POST /api/v1/poetry/quiz/submit`。

### 5. 古诗讲解语音合成（TTS）
- **页面功能**：点击“播放诗歌讲解”按钮或“AI讲解”弹窗中的“听一听讲解 ▶”按钮，获取朗读音频或降级文本。
- **请求方式**：`POST /api/v1/poetry/tts`
- **入参**：
  - Body (`application/json`)：
    ```json
    {
      "poemId": "jingyesi",
      "mode": "poem_and_explain",
      "rate": 0.85
    }
    ```
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "audioUrl": "https://cdn.example.com/tts/jingyesi_explain.mp3",
      "durationSec": 18.4,
      "fallbackText": "静夜思，李白。床前明月光，疑是地上霜。举头望明月，低头思故乡。这首诗写的是，李白在晚上看到月亮，想起了家乡。"
    }
  }
  ```
- **边界校验**：
  - `poemId` 必填；`mode` 仅支持 `poem_only` | `explain_only` | `poem_and_explain`；`rate` 限制在 `0.5 ~ 1.5`。
  - 切换 Tab 或重复点击播放时前端需停止上一次语音/音频播放。

### 6. AI 诗画创作生成小诗
- **页面功能**：点击“诗画创作”入口并提交儿童输入的一句话灵感，生成适龄童诗（支持同时保存至“我的诗集”）。
- **请求方式**：`POST /api/v1/poetry/create`
- **入参**：
  - Body (`application/json`)：
    ```json
    {
      "idea": "我在春天的花园里看见了蝴蝶",
      "grade": "三年级",
      "saveToCollection": true
    }
    ```
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "creationId": "poem_1001",
      "title": "我的小诗",
      "content": "我的小诗\n我在春天的花园里看见了蝴蝶，\n轻轻藏进春风里。\n愿把心中美好事，\n写成诗句送给你。"
    }
  }
  ```
- **边界校验**：
  - `idea` 去除首尾空白后不能为空（`trim().length >= 1`），且长度 `<= 80` 字符（与前端 `maxlength="80"` 对齐），超限或纯空白返回 `40001`。
  - 需接入儿童内容安全/敏感词审核；命中敏感词返回 `40001` 并给出友好儿童提示语。

### 7. 古诗闯关答题提交
- **页面功能**：在“出题官”弹窗中选择 A/B/C 选项后，判题并返回解析与积分奖励。
- **请求方式**：`POST /api/v1/poetry/quiz/submit`
- **入参**：
  - Body (`application/json`)：
    ```json
    {
      "quizId": "quiz-jingyesi-01",
      "optionId": "B"
    }
    ```
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "isCorrect": true,
      "feedback": "答对啦！“举头望明月”，李白看到了明月。",
      "pointsAwarded": 5
    }
  }
  ```
- **边界校验**：
  - `quizId` 必填且须存在（不存在返回 `40401`）；`optionId` 须为该题有效选项之一（如 `A`/`B`/`C`）。
  - 同一关卡重复答对不应无限刷积分（服务端幂等限制 `pointsAwarded: 0`）。

---

## 四、小数岛模块

### 8. 获取当前数学例题
- **页面功能**：进入小数岛时加载当前演示题目图片、提问文案、AI 初始提示及会话 ID。
- **请求方式**：`GET /api/v1/math/problems/current`
- **入参**：
  - Query 参数：`grade` (`string`，可选，枚举：`一年级` | `二年级` | `三年级`)
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "problemId": "math-apples-01",
      "sessionId": "math_sess_001",
      "problemImageUrl": "https://cdn.example.com/math/apples.png",
      "questionText": "一共有多少个苹果？",
      "initialHint": "你可以先数一数，或者把苹果分成两组，试试这样？图中分成三个苹果和两个苹果。"
    }
  }
  ```
- **边界校验**：
  - `grade` 非法返回 `40001`。

### 9. 上传数学题目图片
- **页面功能**：点击输入框左侧图片按钮（`#image`）选择本地题目照片并上传，返回可引用的图片 ID/URL。
- **请求方式**：`POST /api/v1/math/upload`（`multipart/form-data`）
- **入参**：
  - FormData 字段：
    - `file` (`File`，必填，MIME 匹配 `image/*`)
    - `sessionId` (`string`，可选)
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "fileId": "img_8842",
      "imageUrl": "https://cdn.example.com/uploads/img_8842.jpg"
    }
  }
  ```
- **边界校验**：
  - 文件为空返回 `40001`；仅允许常见安全图片格式（`image/jpeg`、`image/png`、`image/webp`，拒绝 `image/svg+xml` 等脚本风险类型），不匹配返回 `41501`；后端须校验文件魔数（magic bytes）核验真实图片格式，防止伪造扩展名或 Content-Type。
  - 单文件大小上限建议 `<= 10MB`，超限返回 `41301`。
  - 前端在取消选图、发送完成或重置会话时须及时调用 `URL.revokeObjectURL` 释放本地预览对象内存。

### 10. 数学 AI 对话与识图解题
- **页面功能**：提交底部输入框文本及/或已上传题目图片，获取分步引导解答与判题结果。
- **请求方式**：`POST /api/v1/math/chat`
- **入参**：
  - Body (`application/json`)：
    ```json
    {
      "sessionId": "math_sess_001",
      "problemId": "math-apples-01",
      "message": "5",
      "fileId": null,
      "grade": "三年级"
    }
    ```
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "replyTitle": "我来想一想：",
      "replyText": "答对啦！3 个苹果和 2 个苹果合起来，一共是 5 个苹果。",
      "isCorrect": true,
      "pointsAwarded": 5
    }
  }
  ```
- **边界校验**：
  - `message`（`trim()` 后）与 `fileId` 不能同时为空（均为空返回 `40001`）；`message` 长度 `<= 300` 字符（与前端 `maxlength="300"` 对齐）。
  - 若携带 `fileId`，后端须校验该图片资源归属当前用户或当前 `sessionId`，防止越权访问（IDOR）。
  - 请求发送期间禁用重复提交或显示等待状态，防止并发重复插入聊天气泡。

### 11. 获取“换个思路”引导提示
- **页面功能**：点击题目下方“换个思路”按钮，追加另一种解题思路气泡。
- **请求方式**：`POST /api/v1/math/hint`
- **入参**：
  - Body (`application/json`)：
    ```json
    {
      "sessionId": "math_sess_001",
      "problemId": "math-apples-01",
      "hintStep": 1
    }
    ```
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "replyTitle": "我来想一想：",
      "replyText": "也可以从左到右一个一个数：1、2、3、4、5。三个加两个，一共是 5 个苹果！",
      "hasNextHint": false
    }
  }
  ```
- **边界校验**：
  - `problemId` 不存在返回 `40401`；`hintStep` 为正整数，超出预设步骤返回最终汇总提示或 `hasNextHint: false`。

### 12. 重置 / 开启新题对话
- **页面功能**：点击“再试一次”或“新题对话”按钮，清空当前对话上下文（可选拉取新题）。
- **请求方式**：`POST /api/v1/math/sessions/reset`
- **入参**：
  - Body (`application/json`)：
    ```json
    {
      "sessionId": "math_sess_001",
      "mode": "new",
      "grade": "三年级"
    }
    ```
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "sessionId": "math_sess_002",
      "problem": null
    }
  }
  ```
- **边界校验**：
  - `mode` 仅支持 `retry`（保留当前题目清空对话记录）与 `new`（创建全新会话并可下发新题）；非法枚举返回 `40001`。

---

## 五、Wonder ABC 模块

### 13. 获取适龄英语单词卡列表
- **页面功能**：加载 Wonder ABC 单词卡片、音标、插画及单词小知识列表。
- **请求方式**：`GET /api/v1/abc/words`
- **入参**：
  - Query 参数：
    - `grade` (`string`，可选，默认 `三年级`，枚举：`一年级` | `二年级` | `三年级`)
    - `unit` (`string`，可选，单元编号)
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "tts": { "lang": "en-US", "rate": 0.8 },
      "words": [
        {
          "wordId": "word-apple",
          "word": "apple",
          "phonetic": "/ˈæpəl/",
          "emoji": "🍎",
          "tip": "Apple 是“苹果”的意思，它是一种美味的水果！",
          "cardImageUrl": "Wonder_ABC_UI_assets/word_card.png"
        }
      ]
    }
  }
  ```
- **边界校验**：
  - `grade` 非法返回 `40001`；词库为空时 `words` 返回 `[]`，前端需防止 `index % words.length` 除零异常（`NaN`）。

### 14. 获取单词发音音频
- **页面功能**：点击单词卡底部“点击听发音”热区或“🔊 发音”按钮，播放标准英语发音（未配置音频时可降级浏览器 `speechSynthesis`）。
- **请求方式**：`GET /api/v1/abc/words/{wordId}/audio`
- **入参**：
  - Path 参数：`wordId` (`string`，必填，如 `word-apple`)
  - Query 参数：`accent` (`string`，可选，枚举：`en-US` | `en-GB`，默认 `en-US`)
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "wordId": "word-apple",
      "audioUrl": "https://cdn.example.com/abc/apple_us.mp3",
      "phonetic": "/ˈæpəl/"
    }
  }
  ```
- **边界校验**：
  - `wordId` 不存在返回 `40401`；`accent` 非法返回 `40001`。

### 15. 上报单词学习进度（切换下一个单词）
- **页面功能**：点击“下一个单词”按钮时记录当前词条学习完成，并推进学习任务计数与积分。
- **请求方式**：`POST /api/v1/abc/progress`
- **入参**：
  - Body (`application/json`)：
    ```json
    {
      "wordId": "word-apple",
      "action": "next",
      "grade": "三年级"
    }
    ```
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "completedCount": 13,
      "pointsAwarded": 1
    }
  }
  ```
- **边界校验**：
  - `wordId` 必填；快速连续点击时前端按词条防抖，后端需做同日同词条积分去重。

---

## 六、个人中心（我的）模块

### 16. 获取个人资料与成长数据
- **页面功能**：渲染“我的”页面顶部昵称、头像、等级徽章、当前年级及“我的成长”四项统计数值。
- **请求方式**：`GET /api/v1/user/profile`
- **入参**：
  - Query 参数：无（通过通用 Header `Authorization` 识别用户）
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "userId": "demo-user-001",
      "nickname": "阳光小宝",
      "avatarUrl": "Personal_Center_UI_Assets/01_头像.png",
      "level": 3,
      "levelLabel": "Lv.3",
      "grade": "三年级",
      "growthStats": {
        "points": 56,
        "completedTasks": 12,
        "poemsCreated": 8,
        "medals": 5
      }
    }
  }
  ```
- **边界校验**：
  - 成长统计数值均为非负整数（`>= 0`）；未登录时可返回游客默认演示档案或 `40101` 引导登录。

### 17. 更新当前年级设置
- **页面功能**：在“年级设置” iOS 风格下拉卡片中选择 `一年级` / `二年级` / `三年级`，持久化用户年级并通知其他栏目刷新适龄内容。
- **请求方式**：`PATCH /api/v1/user/grade`
- **入参**：
  - Body (`application/json`)：
    ```json
    {
      "grade": "二年级"
    }
    ```
- **出参**：
  ```json
  {
    "code": 0,
    "message": "ok",
    "data": {
      "grade": "二年级",
      "updatedAt": "2026-12-01T17:25:00+08:00"
    }
  }
  ```
- **边界校验**：
  - `grade` 必填，且必须严格属于 `["一年级", "二年级", "三年级"]`；传入 `四年级`~`六年级` 或其他值返回 `40001`，前端同步保留本地 `localStorage` 兜底。
  - 仅在用户主动切换年级时触发 `PATCH` 请求，页面初始化回填 `localStorage` 或 `GET /api/v1/user/profile` 数据时不得重复上报；年级变更后通过状态同步或事件通知其他栏目（知天下、诗意园、小数岛、Wonder ABC）刷新适龄内容。

### 18. 预留菜单入口接口规划
当前“我的”页面中以下 6 个入口在前端提示“功能正在制作中”，预留对应接口如下：

| 页面功能 | 请求方式 | 入参 | 出参（`data` 核心字段） | 边界校验 |
| --- | --- | --- | --- | --- |
| 我的诗集 | `GET /api/v1/user/poems` | Query: `page`(默认1), `pageSize`(默认20) | `{ items: [{ poemId, title, content, createdAt }], total }` | `page >= 1`, `1 <= pageSize <= 50` |
| 我的收藏 | `GET /api/v1/user/favorites` | Query: `type`(`all`\|`news`\|`poem`\|`word`), `page`, `pageSize` | `{ items: [{ id, type, title, createdAt }], total }` | `type` 非法返回 `40001` |
| 学习报告 | `GET /api/v1/user/report` | Query: `range`(`week`\|`month`, 默认`week`) | `{ studyMinutes, completedTasks, subjectBreakdown }` | `range` 仅允许枚举值 |
| 家长控制 | `GET /api/v1/user/parental-control`<br>`PUT /api/v1/user/parental-control` | PUT Body: `{ dailyLimitMinutes, bedtimeStart, bedtimeEnd, pinCode }` | `{ dailyLimitMinutes, bedtimeStart, bedtimeEnd, enabled }` | `dailyLimitMinutes` 范围 `10..180`；修改需校验家长 PIN 码 |
| 设置 | `GET /api/v1/user/settings`<br>`PUT /api/v1/user/settings` | PUT Body: `{ soundEffects, autoPlayVoice, reducedMotion }` | `{ soundEffects, autoPlayVoice, reducedMotion }` | 布尔字段类型严格校验 |
| 关于我们 | `GET /api/v1/app/about` | 无 | `{ appName, version, icpNo, privacyUrl, contact }` | 公开只读接口，无需登录 |

---

## 七、前端 `TODO(API)` 埋点索引

下列文件已按对应位置写入 `// TODO(API): ...` 注释，研发可直接全局搜索 `TODO(API)` 进行联调替换：

| 模块 | 对接接口 | 所在位置 |
| --- | --- | --- |
| 知天下 | `GET /api/v1/news/feed`、`GET /api/v1/news/stories/{storyId}`、`POST /api/v1/news/generate` | [知天下Demo.html](知天下Demo.html)、[知天下Demo/index.template.html](知天下Demo/index.template.html) |
| 诗意园 | `GET /api/v1/poetry/current`、`POST /api/v1/poetry/tts`、`POST /api/v1/poetry/create`、`POST /api/v1/poetry/quiz/submit` | [知天下Demo.html](知天下Demo.html)、[诗意园Demo/index.html](诗意园Demo/index.html) |
| 小数岛 | `GET /api/v1/math/problems/current`、`POST /api/v1/math/upload`、`POST /api/v1/math/chat`、`POST /api/v1/math/hint`、`POST /api/v1/math/sessions/reset` | [知天下Demo.html](知天下Demo.html)、[小数岛Demo/index.html](小数岛Demo/index.html) |
| Wonder ABC | `GET /api/v1/abc/words`、`GET /api/v1/abc/words/{wordId}/audio`、`POST /api/v1/abc/progress` | [知天下Demo.html](知天下Demo.html)、[Wonder_ABCDemo/index.html](Wonder_ABCDemo/index.html) |
| 我的（个人中心） | `GET /api/v1/user/profile`、`PATCH /api/v1/user/grade`、预留菜单接口 | [知天下Demo.html](知天下Demo.html)、[我的Demo/index.html](我的Demo/index.html) |
