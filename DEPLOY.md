# Render 部署教程（文言文智能助手 · PostgreSQL 版）

本项目为 Flask + PostgreSQL 应用，采用 **Render 免费云托管 + Render 官方免费 PostgreSQL** 方案，**全程零成本**。

> 数据库已从 SQL Server LocalDB 迁移到 PostgreSQL（见 `resource_library_db.py`）。
> 若你的「数据库大作业」必须体现 SQL Server，请改用 Azure SQL 方案（需付费，另说）。

---

## 一、把项目推到 GitHub

1. 在 GitHub 新建一个**私有**仓库（推荐私有）。
2. 本地执行：
   ```bash
   cd "C:/Users/mengw/Desktop/code/大创二"
   git add -A
   git commit -m "migrate to postgresql for render deploy"
   git remote add origin https://github.com/你的用户名/仓库名.git
   git push -u origin main
   ```
   > `.env` 已在 `.gitignore` 中，不会上传，安全。

---

## 二、在 Render 创建 PostgreSQL 数据库（免费）

1. 登录 [render.com](https://render.com)（可用 GitHub 账号登录）。
2. 点 **New +** → **PostgreSQL**：
   - **Name**：`wenyan-db`（随意）
   - **Database**：`resource_library`
   - **User**：`resource_user`（随意）
   - **Region**：选离你近的（如 Singapore）
   - **Instance Type**：**Free**
3. 点 **Create Database**，创建完成后，页面会显示连接信息，记下以下四项（在 **Connections → External Database URL** 里，形如 `postgres://user:pass@host:5432/db`）：

   | 变量 | 对应 URL 中的部分 |
   |------|------------------|
   | `SQL_HOST` | `@` 和 `:` 之间的主机名，如 `dpg-xxxx-a.singapore-postgres.render.com` |
   | `SQL_PORT` | `5432` |
   | `SQL_DATABASE` | 路径部分，如 `resource_library` |
   | `SQL_USERNAME` | `//` 和 `:` 之间的用户名 |
   | `SQL_PASSWORD` | `:` 和 `@` 之间的密码 |

---

## 三、在 Render 创建 Web Service

1. 点 **New +** → **Web Service** → 选择你的 GitHub 仓库。
2. 填写配置：
   - **Name**：`wenyan-assistant`（随意）
   - **Region**：与数据库同区（Singapore）
   - **Runtime**：Python 3（自动读 `runtime.txt`）
   - **Build Command**：`pip install -r requirements.txt`
   - **Start Command**：`gunicorn api:app --bind 0.0.0.0:$PORT --workers 2 --timeout 120`
   - **Instance Type**：**Free**
3. 展开 **Environment Variables**，添加以下变量（`SQL_*` 用上一步数据库的连接信息填）：

   | Key | Value |
   |-----|-------|
   | `DEEPSEEK_API_KEY` | 你的 DeepSeek Key |
   | `SECRET_KEY` | 随机一串字符（如 `change-me-12345`） |
   | `SQL_HOST` | 数据库主机名 |
   | `SQL_PORT` | `5432` |
   | `SQL_DATABASE` | `resource_library` |
   | `SQL_USERNAME` | 数据库用户名 |
   | `SQL_PASSWORD` | 数据库密码 |

4. 点 **Create Web Service**，等待构建（约 3–5 分钟）。
5. 构建成功后，Render 会给你地址：`https://xxx.onrender.com`，浏览器打开即可访问。

---

## 四、导入古诗文数据到云库

代码里 `ensure_initialized()` 会在首次启动时**自动建表 + 建分类**，但 822 条古诗文需要手动导入。

**推荐做法**：在本机把 `import_poetry.py` 临时指向 Render 的 PostgreSQL，跑一次导入。

1. 准备一个 `.env.prod`（内容用 Render 数据库的连接信息）：
   ```
   SQL_HOST=数据库主机名
   SQL_PORT=5432
   SQL_DATABASE=resource_library
   SQL_USERNAME=数据库用户名
   SQL_PASSWORD=数据库密码
   ```
2. 用该环境变量运行导入脚本（需先确保分类已建，可先跑一次应用或手动执行）：
   ```bash
   set -a; source .env.prod; set +a
   python import_poetry.py
   ```
   > 若分类尚未建立，先执行：
   > ```bash
   > python -c "import resource_library_db as db; db.ensure_initialized()"
   > ```
3. 导入完成后，822 条数据即在云端，网站即可显示资源库内容。

---

## 五、验证

- 打开 `https://xxx.onrender.com`，应跳转到登录页。
- 注册一个账号 → 登录 → 首页解析文言文、资源库筛选、乌格对话 + 图谱，全部正常即部署成功。

---

## 六、常见问题

| 问题 | 原因 | 解决 |
|------|------|------|
| 构建失败 `psycopg2` 报错 | 用了非 binary 版 | 确认 requirements 里是 `psycopg2-binary` |
| 启动后 502 / 崩溃 | 环境变量没配全 | 检查 Render 环境变量，尤其 `SQL_*` |
| 连不上数据库 | 主机/端口/密码错 | 对照 External Database URL 逐一核对 |
| 免费实例冷启动慢 | Render Free 会休眠 | 首次访问等 30–60 秒，属正常 |
| 注册后 session 失效 | `SECRET_KEY` 每次变化 | 务必在 Render 固定 `SECRET_KEY` 环境变量 |

---

## 附：已新增/修改的文件

- `resource_library_db.py` — 从 SQL Server(pyodbc) 迁移到 PostgreSQL(psycopg2)
- `import_poetry.py` — 导入脚本适配 PostgreSQL
- `requirements.txt` — pyodbc → psycopg2-binary，补 opencc
- `Procfile` — Render 启动命令
- `runtime.txt` — 指定 Python 3.11.9
- `.env` — 本机开发默认连本地 PostgreSQL
