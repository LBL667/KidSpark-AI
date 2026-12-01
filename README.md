# KidSpark AI

KidSpark AI 是一个面向儿童学习场景的移动端前端演示项目，包含知识探索、古诗、数学、英语和个人中心五个栏目。项目目前使用原生 HTML、CSS 和 JavaScript 实现，重点展示页面与基础交互。

## 页面入口

| 栏目 | 演示内容 | 入口 |
| --- | --- | --- |
| 知天下 | 知识内容分类、轮播和故事展示 | [打开页面](知天下Demo.html) |
| 诗意园 | 古诗讲解、语音朗读、模板诗歌创作和问答 | [打开页面](诗意园Demo/index.html) |
| 小数岛 | 数学对话界面、图片选择和示例提示 | [打开页面](小数岛Demo/index.html) |
| Wonder ABC | 单词卡片、发音和单词切换 | [打开页面](Wonder_ABCDemo/index.html) |
| 我的 | 个人资料、成长数据和年级选择 | [打开页面](我的Demo/index.html) |

页面底部的导航可以在五个栏目之间切换。界面适配移动端，在宽屏下以最大 480px 的容器居中展示。

## 本地运行

项目不需要安装依赖或执行构建。克隆仓库后，可以直接用浏览器打开 `知天下Demo.html`，再通过底部导航浏览其他页面。

也可以在项目根目录启动本地静态服务器，例如使用 Python：

```bash
git clone https://github.com/LBL667/KidSpark-AI.git
cd KidSpark-AI
python -m http.server 8000
```

然后在浏览器访问 `http://localhost:8000/知天下Demo.html`。建议使用支持现代 CSS 和 JavaScript 的浏览器；语音播放依赖浏览器的语音合成能力。

## 目录结构

```text
KidSpark-AI/
├── 知天下Demo.html              # 知天下页面入口
├── 知天下Demo/                  # 知天下素材和模板
├── 诗意园Demo/                  # 古诗学习页面及素材
├── 小数岛Demo/                  # 数学页面及素材
├── Wonder_ABCDemo/              # 英语学习页面
├── 我的Demo/                    # 个人中心页面
├── 共享组件/                    # 页面容器和底部导航
├── Personal_Center_UI_Assets/   # 个人中心 UI 素材
├── Wonder_ABC_UI_assets/        # 英语页面 UI 素材
├── ui_assets/                   # 其他 UI 素材
├── 前端image/、知天下UI/、诗意园UI/、小数岛UI/  # 参考图
├── API_DOC.md                   # 前后端交接 API 文档（18 组 /api/v1/* 接口）
├── mock.json                    # 前端静态基准数据与演示配置
├── AGENTS.md                    # 项目界面规范
├── .gitignore                   # Git 忽略规则
└── LICENSE                      # MIT 许可证
```

## 后端对接与交接资料

- **接口契约文档**：[API_DOC.md](API_DOC.md)（按“页面功能 / 请求方式 / 入参 / 出参 / 边界校验”五要素整理 18 组 `/api/v1/*` 接口）
- **全量静态基准数据**：[mock.json](mock.json)（覆盖五个栏目动态数据、文案与演示配置）
- **前端埋点定位**：在仓库内全局搜索 `TODO(API)` 即可直接定位 6 个 HTML 文件（`知天下Demo.html`、`知天下Demo/index.template.html`、`诗意园Demo/index.html`、`小数岛Demo/index.html`、`Wonder_ABCDemo/index.html`、`我的Demo/index.html`）中所有待替换后端请求的 JS 位置。

## 当前状态

本项目是前端演示，并未接入后端或真实 AI 服务。诗歌生成使用固定模板，数学对话与成长数据为演示内容；个人中心中尚未实现的功能会给出提示。选择的年级保存在当前浏览器的本地存储中，不会同步到其他设备，也尚未驱动其他页面内容变化。

## 开发约定

新增或修改页面时，请遵循 [AGENTS.md](AGENTS.md) 中的界面规范。页面统一引用 `共享组件/app-shell.css`，使用 `.app` 作为容器；底部导航复用 `共享组件/navigation.css` 和 `共享组件/navigation.js`，并通过 `data-shared-nav` 标记当前栏目。

## 许可证

本项目采用 [MIT License](LICENSE)。
