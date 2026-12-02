# KidSpark AI · 后端（backend）

Mock 后端服务（**Python 标准库，零第三方依赖**），基于 `mock.json` 提供全部 `/api/v1/*` 接口，供前端联调演示。

## 目录内容
- `server.py`：Mock 后端服务（零依赖，`ThreadingHTTPServer` 实现）。
- `API_DOC.md`：前后端接口契约（18+ 组 `/api/v1/*`，含入参 / 出参 / 边界校验）。
- `mock.json`：接口数据源（`news` / `poetry` / `math` / `wonderAbc` / `personalCenter`）。
- `README.md`：本说明。

## 启动
```bash
# 在项目根目录执行
python backend/server.py --port 8001

# 需要局域网访问时
python backend/server.py --host 0.0.0.0 --port 8001
```
- API 基址：`http://127.0.0.1:8001/api/v1`
- 健康检查：`GET /api/v1/health`
- 服务说明页：浏览器打开 `http://127.0.0.1:8001/`
- 已开启 **CORS**（含 `OPTIONS` 预检），前端可跨端口调用。

## 已实现接口
| 模块 | 接口 |
| --- | --- |
| 知天下 | `GET /news/feed` · `GET /news/stories/{storyId}` · `POST /news/generate` |
| 诗意园 | `GET /poetry/current` · `POST /poetry/tts` · `POST /poetry/create` · `POST /poetry/quiz/submit` |
| 小数岛 | `GET /math/problems/current` · `POST /math/upload` · `POST /math/chat` · `POST /math/hint` · `POST /math/sessions/reset` |
| Wonder ABC | `GET /abc/words` · `GET /abc/words/{wordId}/audio` · `POST /abc/progress` |
| 我的 | `GET /user/profile` · `PATCH /user/grade` · `GET /user/poems` · `GET /user/favorites` · `GET /user/report` · `GET/PUT /user/parental-control` · `GET/PUT /user/settings` · `GET /app/about` |
| 通用 | `GET /health`（健康检查） |

> 判题逻辑：`POST /poetry/quiz/submit` 依据 `mock.json` 中选项 `isCorrect` 判分；`POST /math/chat` 依据 `acceptedAnswers` / `answerRegex` 判定答案正确性。

## 前端联调
`frontend/shared/api.js` 已配置为连接本后端：
```js
var API_BASE = 'http://127.0.0.1:8001/api/v1';
var USE_MOCK = false;
```
前端业务通过 `KidSparkAPI.xxx()` 调用即为真实 HTTP 请求。若需纯静态离线演示，把 `USE_MOCK` 改回 `true` 即可。

## 接入真实后端
按 `API_DOC.md` 用任意技术栈实现同样的路由与响应结构，或在前端 `api.js` 中把 `API_BASE` 指向真实服务即可。