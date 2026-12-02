# KidSpark AI

面向儿童学习场景的移动端前端演示项目，包含 **知天下、诗意园、小数岛、Wonder ABC、我的** 五个栏目。采用原生 HTML / CSS / JavaScript，无需构建工具。

## 目录结构

```text
KidSpark-AI/
├── frontend/                 # 前端（统一入口，分模块管理）
│   ├── index.html            # SPA 外壳：五视图统一入口 + 丝滑切换
│   ├── shared/               # 共享资源
│   │   ├── app-shell.css     # 页面画布（移动端满屏 / 宽屏 480 居中）
│   │   ├── navigation.css    # 底部导航与过渡样式
│   │   ├── navigation.js     # 底部导航 + 视图切换（内嵌模式用 postMessage）
│   │   └── api.js            # ★统一后端接口层（默认 mock，预留全部 /api/v1/* 接口）
│   ├── modules/              # 业务模块
│   │   ├── news/             # 知天下（页面素材内嵌，离线可用）
│   │   ├── poetry/           # 诗意园
│   │   ├── math/             # 小数岛
│   │   ├── abc/              # Wonder ABC
│   │   └── profile/          # 我的（个人中心）
│   └── assets/               # 公共素材
│       ├── Wonder_ABC_UI_assets/
│       ├── Personal_Center_UI_Assets/
│       └── reference/        # 设计参考图（ui_assets、前端image、各 *UI）
├── backend/                  # 后端预留（接口文档 + mock 数据）
│   ├── API_DOC.md
│   ├── mock.json
│   └── README.md
├── AGENTS.md                 # 界面规范
├── LICENSE
└── README.md
```

## 本地运行

前后端均为零依赖（Python 标准库），在项目根目录分别启动：

```bash
# 启动后端（Mock，:8001）
python backend/server.py --port 8001

# 启动前端（静态服务，:8000）
cd frontend
python -m http.server 8000
```

- 前端入口：<http://localhost:8000/>（底部导航可在五个栏目间丝滑切换）
- 后端接口：<http://127.0.0.1:8001/api/v1>（健康检查 `/api/v1/health`）
- 前端接口层 `frontend/shared/api.js` 已指向后端（`API_BASE=http://127.0.0.1:8001/api/v1`，`USE_MOCK=false`）。

## 界面切换说明

- 五个模块通过 `frontend/index.html` 的 SPA 外壳以**同源 iframe** 承载，切换时**交叉淡入淡出**，无整页刷新。
- 支持 URL hash 路由：`#news` / `#poetry` / `#math` / `#abc` / `#profile`，并支持浏览器前进 / 后退。
- 各模块也可单独访问（如 `/modules/poetry/index.html`），此时降级为多页淡入淡出跳转。

## 后端对接

所有 `/api/v1/*` 接口统一在 `frontend/shared/api.js` 预留（与 `backend/API_DOC.md` 一一对应）。默认 mock 模式可直接运行；后端就绪后，修改 `api.js` 中的 `API_BASE` 与 `USE_MOCK` 即可切换。详见 [`backend/README.md`](backend/README.md)。

## 许可

[MIT License](LICENSE)
