# 文言文智能学习管理系统

一个基于 Flask + PostgreSQL + DeepSeek 的文言文智能学习 Web 应用。系统把大模型能力与传统关系型数据库结合，提供文言文断句、翻译、虚词分析、知识图谱、资源库检索、收藏生词本以及管理员后台等功能。

在线演示：<https://wyw.onrender.com>（部署于 Render 平台）

---

## 一、主要功能

| 模块 | 说明 |
|---|---|
| 用户认证 | 注册 / 登录 / 登出，密码 SHA256 加盐存储；注册时可凭管理员密码获得管理员角色 |
| 智能解析 | 调用 DeepSeek 对文言文进行智能断句、现代文翻译、虚词分析 |
| 知识图谱 | 从古文抽取实体与关系，以 ECharts 力导向图可视化，支持按类型 / 关系筛选、统计面板、导出图片与 JSON |
| 乌格小宠物 | 基于会话的 AI 对话助手，保留历史会话与消息记录 |
| 资源库 | 唐诗、宋词、古文观止三大分类，支持分类筛选与关键词搜索 |
| 收藏与生词本 | 收藏诗文与虚词；虚词收藏以「虚词 + 所在小句」为唯一键，支持同字多义分别收藏 |
| 管理后台 | 用户管理（提权 / 删除）、资源条目增删改查，接口级 `@admin_required` 鉴权 |

## 二、技术栈

- **后端**：Flask、gunicorn
- **数据库**：PostgreSQL（Render 免费实例），psycopg2 驱动
- **AI**：DeepSeek API（`deepseek-chat`，通过 openai SDK 调用）
- **前端**：原生 HTML / CSS / JavaScript，ECharts 力导向图
- **部署**：Render Web Service + Render PostgreSQL
- **其他**：OpenCC（繁体转简体）、python-dotenv

## 三、数据集来源

本项目的古诗文资源库数据来自开源项目 **chinese-poetry**：

- 仓库地址：<https://github.com/chinese-poetry/chinese-poetry>
- 开源协议：MIT License（详见 `chinese-poetry/LICENSE`）
- 数据说明：最全的中华古典文集数据库，包含 5.5 万首唐诗、26 万首宋诗、2.1 万首宋词及其他古典文集，数据以 JSON 格式分发，原始数据来源于互联网。

本项目从中选取以下三个精选子集，经 `import_poetry.py` 导入数据库（共约 822 条）：

| 数据集文件 | 内容 | 导入后分类 |
|---|---|---|
| `chinese-poetry/蒙学/tangshisanbaishou.json` | 唐诗三百首 | `tang_poems` |
| `chinese-poetry/宋词/宋词三百首.json` | 宋词三百首 | `song_ci` |
| `chinese-poetry/蒙学/guwenguanzhi.json` | 古文观止 | `guwen_guanzhi` |

导入脚本会自动将繁体转为简体（OpenCC `t2s`），并提取首句作为条目简介（highlight）。数据集目录 `chinese-poetry/` 随仓库一同保留，便于复现导入过程。

## 四、本地运行

1. 安装依赖：

   ```bash
   pip install -r requirements.txt
   ```

2. 配置环境变量（新建 `.env`，**不要提交到 Git**）：

   ```
   DEEPSEEK_API_KEY=你的 DeepSeek API Key
   SECRET_KEY=任意随机字符串
   SQL_HOST=数据库主机
   SQL_PORT=5432
   SQL_DATABASE=resource_library
   SQL_USERNAME=数据库用户名
   SQL_PASSWORD=数据库密码
   ```

3. 初始化数据库并导入古诗文：

   ```bash
   python -c "import resource_library_db as db; db.ensure_initialized()"
   python import_poetry.py
   ```

4. 启动应用：

   ```bash
   flask run
   ```

   默认访问 <http://127.0.0.1:5000>。

## 五、部署说明

项目已部署于 Render，使用免费 Web Service + 免费 PostgreSQL：

- **Build Command**：`pip install -r requirements.txt`
- **Start Command**：`gunicorn api:app --bind 0.0.0.0:$PORT --workers 2 --timeout 120`
- **环境变量**：与本地 `.env` 中的配置项相同，在 Render 控制台的 Environment 中设置。
- Python 版本见 `runtime.txt`，启动命令见 `Procfile`。

## 六、项目结构

| 文件 / 目录 | 说明 |
|---|---|
| `api.py` | Flask 应用入口、路由与业务逻辑 |
| `resource_library_db.py` | 数据库访问层：建表、查询、收藏、图谱、用户与资源管理 |
| `import_poetry.py` | 古诗文数据集批量导入脚本 |
| `templates/` | 前端页面模板（首页、资源库、知识图谱、登录、管理后台） |
| `figure/` | 静态图片资源 |
| `chinese-poetry/` | 古诗文源数据集（chinese-poetry 开源项目子集） |
| `requirements.txt` | Python 依赖清单 |
| `Procfile` / `runtime.txt` | Render 部署配置 |

## 七、注意事项

- `.env`、`.env.prod` 等含密钥的文件已在 `.gitignore` 中忽略，请勿提交。
- 线上免费实例首次访问可能需要 30–60 秒冷启动，属正常现象。
- 管理员密码在注册时使用，仅用于本课程演示的 role 判定。

---

本项目为数据库课程设计作品，数据源自 chinese-poetry 开源项目，在此致谢。
