import os
from typing import Any, Dict, List, Optional, Tuple

import psycopg2
import psycopg2.extras

# 连接配置（从环境变量读取；未设置时回退到本地默认值，便于本机开发）
DB_HOST = os.getenv("SQL_HOST", "localhost")
DB_PORT = os.getenv("SQL_PORT", "5432")
DB_DATABASE = os.getenv("SQL_DATABASE", "resource_library")
DB_UID = os.getenv("SQL_USERNAME", "postgres")
DB_PWD = os.getenv("SQL_PASSWORD", "postgres")

# 兼容旧的 SQL Server 风格环境变量名（如有）
if not os.getenv("SQL_HOST") and os.getenv("SQL_SERVER"):
    DB_HOST = os.getenv("SQL_SERVER")


def _connect():
    """建立 PostgreSQL 连接（dict 游标，方便直接转 dict）。"""
    conn = psycopg2.connect(
        host=DB_HOST,
        port=DB_PORT,
        dbname=DB_DATABASE,
        user=DB_UID,
        password=DB_PWD,
    )
    conn.autocommit = False
    return conn


def _row_to_dict(row, cursor) -> Dict[str, Any]:
    """psycopg2.extras.DictCursor 返回的 row 已是字典，直接转换。"""
    if row is None:
        return None
    return dict(row)


def create_tables(conn) -> None:
    """创建全部数据表（幂等，使用 IF NOT EXISTS）。"""
    with conn.cursor() as cur:
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS library_categories (
                id SERIAL PRIMARY KEY,
                slug VARCHAR(100) NOT NULL UNIQUE,
                name VARCHAR(200) NOT NULL,
                description VARCHAR(500) NOT NULL DEFAULT '',
                sort_order INT NOT NULL DEFAULT 0
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS library_items (
                id SERIAL PRIMARY KEY,
                category_slug VARCHAR(100) NOT NULL,
                title VARCHAR(200) NOT NULL,
                author VARCHAR(100) NOT NULL DEFAULT '',
                dynasty VARCHAR(50) NOT NULL DEFAULT '',
                item_type VARCHAR(50) NOT NULL DEFAULT '',
                sub_type VARCHAR(100) NOT NULL DEFAULT '',
                sub_group VARCHAR(100) NOT NULL DEFAULT '',
                highlight VARCHAR(1000) NOT NULL DEFAULT '',
                excerpt VARCHAR(2000) NOT NULL DEFAULT '',
                full_text TEXT NOT NULL DEFAULT '',
                source VARCHAR(200) NOT NULL DEFAULT '',
                sort_order INT NOT NULL DEFAULT 0,
                CONSTRAINT fk_items_category FOREIGN KEY (category_slug)
                    REFERENCES library_categories(slug) ON DELETE CASCADE
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS library_tags (
                id SERIAL PRIMARY KEY,
                category_slug VARCHAR(100) NOT NULL,
                tag_type VARCHAR(50) NOT NULL,
                name VARCHAR(100) NOT NULL,
                CONSTRAINT uq_tags UNIQUE (category_slug, tag_type, name),
                CONSTRAINT fk_tags_category FOREIGN KEY (category_slug)
                    REFERENCES library_categories(slug) ON DELETE CASCADE
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS library_item_tags (
                item_id INT NOT NULL,
                tag_id INT NOT NULL,
                CONSTRAINT pk_item_tags PRIMARY KEY (item_id, tag_id),
                CONSTRAINT fk_it_item FOREIGN KEY (item_id)
                    REFERENCES library_items(id) ON DELETE CASCADE,
                CONSTRAINT fk_it_tag FOREIGN KEY (tag_id)
                    REFERENCES library_tags(id) ON DELETE CASCADE
            )
            """
        )

        # ===== 用户表（登录/注册） =====
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                username VARCHAR(50) NOT NULL UNIQUE,
                password_hash VARCHAR(200) NOT NULL,
                nickname VARCHAR(50) NOT NULL DEFAULT '',
                is_admin BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        )

        # ===== 小宠物对话与知识图谱 =====
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_sessions (
                id SERIAL PRIMARY KEY,
                user_id INT NULL,
                title VARCHAR(200) NOT NULL DEFAULT '',
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                updated_at TIMESTAMP NOT NULL DEFAULT NOW(),
                CONSTRAINT fk_session_user FOREIGN KEY (user_id)
                    REFERENCES users(id)
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS chat_messages (
                id SERIAL PRIMARY KEY,
                session_id INT NOT NULL,
                role VARCHAR(20) NOT NULL,
                content TEXT NOT NULL,
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                CONSTRAINT fk_msg_session FOREIGN KEY (session_id)
                    REFERENCES chat_sessions(id) ON DELETE CASCADE
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS graph_entities (
                id SERIAL PRIMARY KEY,
                user_id INT NULL,
                name VARCHAR(200) NOT NULL,
                entity_type VARCHAR(50) NOT NULL DEFAULT '',
                first_seen_session_id INT NULL,
                first_seen_at TIMESTAMP NOT NULL DEFAULT NOW()
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS graph_relations (
                id SERIAL PRIMARY KEY,
                user_id INT NULL,
                source_id INT NOT NULL,
                target_id INT NOT NULL,
                relation VARCHAR(50) NOT NULL DEFAULT '',
                first_seen_at TIMESTAMP NOT NULL DEFAULT NOW(),
                CONSTRAINT fk_rel_source FOREIGN KEY (source_id)
                    REFERENCES graph_entities(id) ON DELETE CASCADE,
                CONSTRAINT fk_rel_target FOREIGN KEY (target_id)
                    REFERENCES graph_entities(id) ON DELETE CASCADE
            )
            """
        )
        # ===== 收藏（资源库条目 + 生词本） =====
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS user_favorites (
                id SERIAL PRIMARY KEY,
                user_id INT NOT NULL,
                item_type VARCHAR(20) NOT NULL DEFAULT 'poem',
                item_id INT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_at TIMESTAMP NOT NULL DEFAULT NOW(),
                CONSTRAINT fk_fav_user FOREIGN KEY (user_id)
                    REFERENCES users(id) ON DELETE CASCADE,
                CONSTRAINT uq_fav UNIQUE (user_id, item_type, item_id)
            )
            """
        )

        # 兼容旧库缺列的情况（幂等补列）
        _ensure_column(cur, "chat_sessions", "user_id", "INT NULL")
        _ensure_column(cur, "graph_entities", "user_id", "INT NULL")
        _ensure_column(cur, "graph_relations", "user_id", "INT NULL")
        _ensure_column(cur, "users", "is_admin", "BOOLEAN NOT NULL DEFAULT FALSE")
    conn.commit()


def _ensure_column(cur, table: str, column: str, ddl: str) -> None:
    """若表已存在但缺某列，则补充（幂等）。"""
    cur.execute(
        """
        SELECT 1 FROM information_schema.columns
        WHERE table_name = %s AND column_name = %s
        """,
        (table, column),
    )
    if cur.fetchone() is None:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}")


def _seed_categories() -> List[Dict[str, Any]]:
    return [
        {
            "slug": "tang_poems",
            "name": "唐诗三百首",
            "description": "按作者与题材梳理唐诗名作，配核心名句，便于检索与赏读。",
            "sort_order": 10,
        },
        {
            "slug": "song_ci",
            "name": "宋词精选",
            "description": "按流派与词人汇总宋词名篇，配核心名句，便于学习与背诵。",
            "sort_order": 20,
        },
        {
            "slug": "guwen_guanzhi",
            "name": "古文观止",
            "description": "按文体与朝代梳理名篇，配核心段落，便于理解文章结构与思想。",
            "sort_order": 30,
        },
    ]


def ensure_initialized(db_path: str = None) -> None:
    """初始化资源库数据库（建表、分类）。条目数据由 import_poetry.py 负责导入。"""
    conn = _connect()
    try:
        create_tables(conn)

        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(1) AS c FROM library_categories")
            if cur.fetchone()[0] > 0:
                return

            for cat in _seed_categories():
                cur.execute(
                    "INSERT INTO library_categories (slug, name, description, sort_order) VALUES (%s, %s, %s, %s)",
                    (cat["slug"], cat["name"], cat["description"], cat["sort_order"]),
                )
        conn.commit()
    finally:
        conn.close()


def _cursor(conn):
    """返回 DictCursor，便于直接 dict 化。"""
    return conn.cursor(cursor_factory=psycopg2.extras.DictCursor)


def list_categories(db_path: str = None) -> List[Dict[str, Any]]:
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute(
            "SELECT slug, name, description, sort_order FROM library_categories ORDER BY sort_order ASC, id ASC"
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def list_facets(db_path: str, category_slug: str) -> Dict[str, List[str]]:
    """返回该分类可用的筛选维度（作者 / 朝代），直接从条目聚合。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        facets: Dict[str, List[str]] = {}

        cur.execute(
            "SELECT DISTINCT author FROM library_items "
            "WHERE category_slug = %s AND author IS NOT NULL AND author <> '' "
            "ORDER BY author ASC",
            (category_slug,),
        )
        authors = [r["author"] for r in cur.fetchall()]
        if authors:
            facets["author"] = authors

        cur.execute(
            "SELECT DISTINCT dynasty FROM library_items "
            "WHERE category_slug = %s AND dynasty IS NOT NULL AND dynasty <> '' "
            "ORDER BY dynasty ASC",
            (category_slug,),
        )
        dynasties = [r["dynasty"] for r in cur.fetchall()]
        if dynasties:
            facets["dynasty"] = dynasties

        return facets
    finally:
        conn.close()


def list_items(
    db_path: str,
    category_slug: str,
    tag_type: Optional[str] = None,
    tag_name: Optional[str] = None,
    q: Optional[str] = None,
    limit: int = 200,
) -> List[Dict[str, Any]]:
    conn = _connect()
    try:
        cur = _cursor(conn)
        params: List[Any] = []
        where = []
        join = ""

        if category_slug:
            where.append("i.category_slug = %s")
            params.append(category_slug)

        if tag_type and tag_name:
            field_map = {
                "author": "i.author",
                "dynasty": "i.dynasty",
            }
            if tag_type in field_map:
                where.append(f"{field_map[tag_type]} = %s")
                params.append(tag_name)
            else:
                join = """
                JOIN library_item_tags it ON it.item_id = i.id
                JOIN library_tags t ON t.id = it.tag_id
                """
                where.append("t.tag_type = %s AND t.name = %s")
                params.extend([tag_type, tag_name])

        if q:
            where.append(
                "(i.title ILIKE %s OR i.author ILIKE %s OR i.highlight ILIKE %s "
                "OR i.excerpt ILIKE %s OR i.full_text ILIKE %s OR i.source ILIKE %s)"
            )
            like = f"%{q}%"
            params.extend([like, like, like, like, like, like])

        limit_int = int(limit)

        where_clause = (' WHERE ' + ' AND '.join(where)) if where else ''
        sql = f"""
            SELECT
                i.id, i.category_slug, i.title, i.author, i.dynasty, i.item_type,
                i.sub_type, i.sub_group, i.highlight, i.excerpt, i.source, i.sort_order
            FROM library_items i
            {join}
            {where_clause}
            ORDER BY i.sort_order ASC, i.id ASC
            LIMIT {limit_int}
        """
        cur.execute(sql, tuple(params))
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_item(db_path: str, item_id: int) -> Optional[Dict[str, Any]]:
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute(
            """
            SELECT
                id, category_slug, title, author, dynasty, item_type,
                sub_type, sub_group, highlight, excerpt, full_text, source, sort_order
            FROM library_items
            WHERE id = %s
            """,
            (item_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def create_item(item: Dict[str, Any]) -> Optional[int]:
    """新增一条资源库条目。成功返回新 id；失败返回 None。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute(
            """
            INSERT INTO library_items (
                category_slug, title, author, dynasty, item_type, sub_type, sub_group,
                highlight, excerpt, full_text, source, sort_order
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
            """,
            (
                item.get("category_slug", ""),
                item.get("title", ""),
                item.get("author", ""),
                item.get("dynasty", ""),
                item.get("item_type", ""),
                item.get("sub_type", ""),
                item.get("sub_group", ""),
                item.get("highlight", ""),
                item.get("excerpt", ""),
                item.get("full_text", ""),
                item.get("source", ""),
                int(item.get("sort_order", 0) or 0),
            ),
        )
        new_id = cur.fetchone()
        conn.commit()
        return int(new_id["id"]) if new_id else None
    finally:
        conn.close()


def update_item(item_id: int, item: Dict[str, Any]) -> bool:
    """更新一条资源库条目。返回是否成功。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute(
            """
            UPDATE library_items SET
                category_slug = %s, title = %s, author = %s, dynasty = %s,
                item_type = %s, sub_type = %s, sub_group = %s,
                highlight = %s, excerpt = %s, full_text = %s, source = %s, sort_order = %s
            WHERE id = %s
            """,
            (
                item.get("category_slug", ""),
                item.get("title", ""),
                item.get("author", ""),
                item.get("dynasty", ""),
                item.get("item_type", ""),
                item.get("sub_type", ""),
                item.get("sub_group", ""),
                item.get("highlight", ""),
                item.get("excerpt", ""),
                item.get("full_text", ""),
                item.get("source", ""),
                int(item.get("sort_order", 0) or 0),
                item_id,
            ),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def delete_item(item_id: int) -> bool:
    """删除一条资源库条目（级联删除其标签关联）。返回是否成功。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute("DELETE FROM library_items WHERE id = %s", (item_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


# =========================
# 用户账号（登录/注册）
# =========================

def create_user(username: str, password_hash: str, nickname: str = "", is_admin: bool = False) -> Optional[int]:
    """创建用户，成功返回用户 id；用户名已存在返回 None。"""
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
            cur.execute("SELECT 1 FROM users WHERE username = %s", (username,))
            if cur.fetchone():
                return None
            cur.execute(
                "INSERT INTO users (username, password_hash, nickname, is_admin) VALUES (%s, %s, %s, %s) RETURNING id",
                (username, password_hash, nickname, is_admin),
            )
            user_id = int(cur.fetchone()["id"])
        conn.commit()
        return user_id
    finally:
        conn.close()


def get_user_by_username(username: str) -> Optional[Dict[str, Any]]:
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute(
            "SELECT id, username, password_hash, nickname, is_admin, created_at FROM users WHERE username = %s",
            (username,),
        )
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute(
            "SELECT id, username, nickname, is_admin, created_at FROM users WHERE id = %s",
            (user_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


# =========================
# 管理员功能
# =========================

def list_all_users() -> List[Dict[str, Any]]:
    """列出所有用户（管理员用），附带每个用户的会话数、消息数、图谱实体数。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute(
            """
            SELECT u.id, u.username, u.nickname, u.is_admin, u.created_at,
                   (SELECT COUNT(1) FROM chat_sessions s WHERE s.user_id = u.id) AS session_count,
                   (SELECT COUNT(1) FROM chat_messages m
                      JOIN chat_sessions s ON s.id = m.session_id
                      WHERE s.user_id = u.id) AS message_count,
                   (SELECT COUNT(1) FROM graph_entities e WHERE e.user_id = u.id) AS entity_count
            FROM users u
            ORDER BY u.id ASC
            """
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def set_user_admin(user_id: int, is_admin: bool) -> bool:
    """设置/取消用户的管理员身份。返回是否成功。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute("UPDATE users SET is_admin = %s WHERE id = %s", (is_admin, user_id))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def delete_user(user_id: int) -> bool:
    """删除用户（连同其会话、消息、图谱实体与关系）。返回是否成功。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute("SELECT 1 FROM users WHERE id = %s", (user_id,))
        if cur.fetchone() is None:
            return False
        # 手动清理关联数据（外键无级联，避免约束报错）
        cur.execute(
            "DELETE FROM graph_relations WHERE user_id = %s OR "
            "source_id IN (SELECT id FROM graph_entities WHERE user_id = %s) OR "
            "target_id IN (SELECT id FROM graph_entities WHERE user_id = %s)",
            (user_id, user_id, user_id),
        )
        cur.execute("DELETE FROM graph_entities WHERE user_id = %s", (user_id,))
        cur.execute(
            "DELETE FROM chat_messages WHERE session_id IN (SELECT id FROM chat_sessions WHERE user_id = %s)",
            (user_id,),
        )
        cur.execute("DELETE FROM chat_sessions WHERE user_id = %s", (user_id,))
        cur.execute("DELETE FROM users WHERE id = %s", (user_id,))
        conn.commit()
        return True
    finally:
        conn.close()


def get_platform_stats() -> Dict[str, Any]:
    """全局统计（管理员首页看板）。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute("SELECT COUNT(1) AS c FROM users")
        user_count = cur.fetchone()["c"]
        cur.execute("SELECT COUNT(1) AS c FROM library_items")
        item_count = cur.fetchone()["c"]
        cur.execute("SELECT COUNT(1) AS c FROM chat_sessions")
        session_count = cur.fetchone()["c"]
        cur.execute("SELECT COUNT(1) AS c FROM chat_messages")
        message_count = cur.fetchone()["c"]
        cur.execute("SELECT COUNT(1) AS c FROM graph_entities")
        entity_count = cur.fetchone()["c"]
        cur.execute("SELECT COUNT(1) AS c FROM graph_relations")
        relation_count = cur.fetchone()["c"]
        return {
            "user_count": user_count,
            "item_count": item_count,
            "session_count": session_count,
            "message_count": message_count,
            "entity_count": entity_count,
            "relation_count": relation_count,
        }
    finally:
        conn.close()


# =========================
# 小宠物对话与知识图谱
# =========================

def create_session(title: str = "", user_id: Optional[int] = None) -> int:
    """新建一个对话会话，返回会话 id。title 为空时按日期自动命名（YYYYMMDD，同日追加 -001/-002）。"""
    conn = _connect()
    try:
        if not title:
            title = _next_session_title(conn, user_id)
        with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
            cur.execute(
                "INSERT INTO chat_sessions (user_id, title) VALUES (%s, %s) RETURNING id",
                (user_id, title),
            )
            session_id = int(cur.fetchone()["id"])
        conn.commit()
        return session_id
    finally:
        conn.close()


def _next_session_title(conn, user_id: Optional[int]) -> str:
    """生成下一个会话标题：当天日期 YYYYMMDD，若同日已有会话则追加 -001、-002 序号。"""
    cur = _cursor(conn)
    cur.execute("SELECT to_char(NOW(), 'YYYYMMDD') AS d")
    base = cur.fetchone()["d"]

    cur.execute(
        """
        SELECT title FROM chat_sessions
        WHERE title LIKE %s
          AND (user_id = %s OR (%s IS NULL AND user_id IS NULL))
        """,
        (base + '%', user_id, user_id),
    )
    existing = {r["title"] for r in cur.fetchall()}

    if not existing:
        return base
    n = 1
    while True:
        candidate = f"{base}-{n:03d}"
        if candidate not in existing:
            return candidate
        n += 1


def add_message(session_id: int, role: str, content: str) -> int:
    """新增一条消息，返回消息 id。"""
    conn = _connect()
    try:
        with conn.cursor(cursor_factory=psycopg2.extras.DictCursor) as cur:
            cur.execute(
                "INSERT INTO chat_messages (session_id, role, content) VALUES (%s, %s, %s) RETURNING id",
                (session_id, role, content),
            )
            message_id = int(cur.fetchone()["id"])
            cur.execute(
                "UPDATE chat_sessions SET updated_at = NOW() WHERE id = %s",
                (session_id,),
            )
        conn.commit()
        return message_id
    finally:
        conn.close()


def get_session_messages(session_id: int) -> List[Dict[str, Any]]:
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute(
            """
            SELECT id, session_id, role, content, created_at
            FROM chat_messages
            WHERE session_id = %s
            ORDER BY id ASC
            """,
            (session_id,),
        )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def list_sessions(user_id: Optional[int] = None, limit: int = 20) -> List[Dict[str, Any]]:
    """列出最近会话；传入 user_id 时仅返回该用户的会话。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        if user_id is not None:
            cur.execute(
                """
                SELECT s.id, s.title, s.created_at, s.updated_at,
                       (SELECT COUNT(1) FROM chat_messages m WHERE m.session_id = s.id) AS message_count
                FROM chat_sessions s
                WHERE s.user_id = %s
                ORDER BY s.updated_at DESC
                LIMIT %s
                """,
                (user_id, int(limit)),
            )
        else:
            cur.execute(
                """
                SELECT s.id, s.title, s.created_at, s.updated_at,
                       (SELECT COUNT(1) FROM chat_messages m WHERE m.session_id = s.id) AS message_count
                FROM chat_sessions s
                ORDER BY s.updated_at DESC
                LIMIT %s
                """,
                (int(limit),),
            )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def get_session(session_id: int) -> Optional[Dict[str, Any]]:
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute(
            "SELECT id, user_id, title, created_at, updated_at FROM chat_sessions WHERE id = %s",
            (session_id,),
        )
        row = cur.fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def _get_or_create_entity(conn, name: str, entity_type: str, session_id: Optional[int] = None, user_id: Optional[int] = None) -> int:
    """获取实体 id，不存在则创建。返回 id。"""
    cur = _cursor(conn)
    cur.execute(
        "SELECT id FROM graph_entities WHERE user_id IS NOT DISTINCT FROM %s AND name = %s AND entity_type = %s",
        (user_id, name, entity_type),
    )
    row = cur.fetchone()
    if row:
        return int(row["id"])
    cur.execute(
        "INSERT INTO graph_entities (user_id, name, entity_type, first_seen_session_id) VALUES (%s, %s, %s, %s) RETURNING id",
        (user_id, name, entity_type, session_id),
    )
    return int(cur.fetchone()["id"])


def add_graph_triples(
    triples: List[Tuple[str, str, str]],
    session_id: Optional[int] = None,
) -> int:
    """批量写入图谱三元组 (source_name, relation, target_name)。返回新增关系数。"""
    conn = _connect()
    try:
        added = 0
        for source, relation, target in triples:
            source_id = _get_or_create_entity(conn, source, "", session_id)
            target_id = _get_or_create_entity(conn, target, "", session_id)
            cur = _cursor(conn)
            cur.execute(
                "SELECT 1 FROM graph_relations WHERE source_id = %s AND target_id = %s AND relation = %s",
                (source_id, target_id, relation),
            )
            if cur.fetchone() is None:
                cur.execute(
                    "INSERT INTO graph_relations (source_id, target_id, relation) VALUES (%s, %s, %s)",
                    (source_id, target_id, relation),
                )
                added += 1
        conn.commit()
        return added
    finally:
        conn.close()


def add_graph_entities(
    entities: List[Dict[str, str]],
    session_id: Optional[int] = None,
    user_id: Optional[int] = None,
) -> int:
    """批量写入带类型的实体节点。返回新增实体数。"""
    conn = _connect()
    try:
        added = 0
        cur = _cursor(conn)
        for e in entities:
            name = e.get("name", "").strip()
            if not name:
                continue
            etype = e.get("type", "").strip()
            cur.execute(
                "SELECT id FROM graph_entities WHERE user_id IS NOT DISTINCT FROM %s AND name = %s AND entity_type = %s",
                (user_id, name, etype),
            )
            if cur.fetchone() is None:
                cur.execute(
                    "INSERT INTO graph_entities (user_id, name, entity_type, first_seen_session_id) VALUES (%s, %s, %s, %s)",
                    (user_id, name, etype, session_id),
                )
                added += 1
        conn.commit()
        return added
    finally:
        conn.close()


def add_graph_relations(
    relations: List[Dict[str, str]],
    session_id: Optional[int] = None,
    user_id: Optional[int] = None,
) -> int:
    """批量写入关系，返回新增关系数。"""
    conn = _connect()
    try:
        added = 0
        for r in relations:
            source = r.get("source", "").strip()
            target = r.get("target", "").strip()
            relation = r.get("relation", "").strip()
            if not source or not target or not relation:
                continue
            source_type = r.get("source_type", "").strip()
            target_type = r.get("target_type", "").strip()
            source_id = _get_or_create_entity(conn, source, source_type, session_id, user_id)
            target_id = _get_or_create_entity(conn, target, target_type, session_id, user_id)
            cur = _cursor(conn)
            cur.execute(
                "SELECT 1 FROM graph_relations WHERE user_id IS NOT DISTINCT FROM %s AND source_id = %s AND target_id = %s AND relation = %s",
                (user_id, source_id, target_id, relation),
            )
            if cur.fetchone() is None:
                cur.execute(
                    "INSERT INTO graph_relations (user_id, source_id, target_id, relation) VALUES (%s, %s, %s, %s)",
                    (user_id, source_id, target_id, relation),
                )
                added += 1
        conn.commit()
        return added
    finally:
        conn.close()


def get_graph(user_id: Optional[int] = None) -> Dict[str, List[Dict[str, Any]]]:
    """返回知识图谱（节点 + 边），供前端可视化；传入 user_id 时仅返回该用户的图谱。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        if user_id is not None:
            cur.execute(
                "SELECT id, name, entity_type FROM graph_entities WHERE user_id = %s ORDER BY id ASC",
                (user_id,),
            )
        else:
            cur.execute("SELECT id, name, entity_type FROM graph_entities ORDER BY id ASC")
        nodes = [dict(r) for r in cur.fetchall()]

        if user_id is not None:
            cur.execute(
                """
                SELECT r.id, r.source_id, r.target_id, r.relation,
                       s.name AS source_name, t.name AS target_name
                FROM graph_relations r
                JOIN graph_entities s ON s.id = r.source_id
                JOIN graph_entities t ON t.id = r.target_id
                WHERE r.user_id = %s
                ORDER BY r.id ASC
                """,
                (user_id,),
            )
        else:
            cur.execute(
                """
                SELECT r.id, r.source_id, r.target_id, r.relation,
                       s.name AS source_name, t.name AS target_name
                FROM graph_relations r
                JOIN graph_entities s ON s.id = r.source_id
                JOIN graph_entities t ON t.id = r.target_id
                ORDER BY r.id ASC
                """
            )
        edges = [dict(r) for r in cur.fetchall()]
        return {"nodes": nodes, "edges": edges}
    finally:
        conn.close()


def get_graph_stats(user_id: Optional[int] = None) -> Dict[str, Any]:
    """知识图谱统计信息。传入 user_id 时仅统计该用户。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        if user_id is not None:
            cur.execute("SELECT COUNT(1) AS c FROM graph_entities WHERE user_id = %s", (user_id,))
            node_count = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(1) AS c FROM graph_relations WHERE user_id = %s", (user_id,))
            edge_count = cur.fetchone()["c"]
            cur.execute(
                "SELECT entity_type, COUNT(1) AS c FROM graph_entities WHERE user_id = %s GROUP BY entity_type ORDER BY c DESC",
                (user_id,),
            )
            type_dist = [{"type": r["entity_type"] or "未分类", "count": r["c"]} for r in cur.fetchall()]
            cur.execute(
                "SELECT relation, COUNT(1) AS c FROM graph_relations WHERE user_id = %s GROUP BY relation ORDER BY c DESC",
                (user_id,),
            )
            rel_dist = [{"relation": r["relation"], "count": r["c"]} for r in cur.fetchall()]
        else:
            cur.execute("SELECT COUNT(1) AS c FROM graph_entities")
            node_count = cur.fetchone()["c"]
            cur.execute("SELECT COUNT(1) AS c FROM graph_relations")
            edge_count = cur.fetchone()["c"]
            cur.execute(
                "SELECT entity_type, COUNT(1) AS c FROM graph_entities GROUP BY entity_type ORDER BY c DESC"
            )
            type_dist = [{"type": r["entity_type"] or "未分类", "count": r["c"]} for r in cur.fetchall()]
            cur.execute(
                "SELECT relation, COUNT(1) AS c FROM graph_relations GROUP BY relation ORDER BY c DESC"
            )
            rel_dist = [{"relation": r["relation"], "count": r["c"]} for r in cur.fetchall()]
        return {
            "node_count": node_count,
            "edge_count": edge_count,
            "type_distribution": type_dist,
            "relation_distribution": rel_dist,
        }
    finally:
        conn.close()


def delete_graph_entity(entity_id: int, user_id: Optional[int] = None) -> bool:
    """删除指定图谱节点（连同其关联的关系）。返回是否删除成功。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute(
            "SELECT 1 FROM graph_entities WHERE id = %s AND (user_id = %s OR (%s IS NULL AND user_id IS NULL))",
            (entity_id, user_id, user_id),
        )
        if cur.fetchone() is None:
            return False
        cur.execute(
            "DELETE FROM graph_relations WHERE source_id = %s OR target_id = %s",
            (entity_id, entity_id),
        )
        cur.execute("DELETE FROM graph_entities WHERE id = %s", (entity_id,))
        conn.commit()
        return True
    finally:
        conn.close()


def clear_graph(user_id: Optional[int] = None) -> int:
    """清空指定用户的知识图谱（实体 + 关系）。返回删除的关系数。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        if user_id is not None:
            cur.execute("DELETE FROM graph_relations WHERE user_id = %s", (user_id,))
            deleted_relations = cur.rowcount
            cur.execute("DELETE FROM graph_entities WHERE user_id = %s", (user_id,))
        else:
            cur.execute("DELETE FROM graph_relations")
            deleted_relations = cur.rowcount
            cur.execute("DELETE FROM graph_entities")
        conn.commit()
        return deleted_relations
    finally:
        conn.close()


# =========================
# 收藏功能（资源库条目 + 生词本）
# =========================

def add_favorite(user_id: int, item_type: str, item_id: int, note: str = "") -> bool:
    """收藏一个条目（诗词/古文/生词）。已收藏则幂等返回 True。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute(
            "SELECT 1 FROM user_favorites WHERE user_id = %s AND item_type = %s AND item_id = %s",
            (user_id, item_type, item_id),
        )
        if cur.fetchone() is None:
            cur.execute(
                "INSERT INTO user_favorites (user_id, item_type, item_id, note) VALUES (%s, %s, %s, %s)",
                (user_id, item_type, item_id, note),
            )
        conn.commit()
        return True
    finally:
        conn.close()


def remove_favorite(user_id: int, item_type: str, item_id: int) -> bool:
    """取消收藏。返回是否删除成功。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute(
            "DELETE FROM user_favorites WHERE user_id = %s AND item_type = %s AND item_id = %s",
            (user_id, item_type, item_id),
        )
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def is_favorited(user_id: int, item_type: str, item_id: int) -> bool:
    """判断用户是否已收藏某条目。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute(
            "SELECT 1 FROM user_favorites WHERE user_id = %s AND item_type = %s AND item_id = %s",
            (user_id, item_type, item_id),
        )
        return cur.fetchone() is not None
    finally:
        conn.close()


def list_favorites(user_id: int, item_type: Optional[str] = None) -> List[Dict[str, Any]]:
    """列出用户收藏；收藏诗词时联表带出诗文标题/作者/朝代。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        if item_type == "poem":
            # 收藏的古诗文条目：联表 library_items 带出标题等信息
            cur.execute(
                """
                SELECT f.id, f.item_type, f.item_id, f.note, f.created_at,
                       i.title, i.author, i.dynasty, i.highlight, i.excerpt, i.category_slug
                FROM user_favorites f
                LEFT JOIN library_items i ON i.id = f.item_id
                WHERE f.user_id = %s AND f.item_type = %s
                ORDER BY f.created_at DESC
                """,
                (user_id, item_type),
            )
        elif item_type == "word":
            # 生词本：note 字段存释义
            cur.execute(
                """
                SELECT f.id, f.item_type, f.item_id, f.note, f.created_at
                FROM user_favorites f
                WHERE f.user_id = %s AND f.item_type = %s
                ORDER BY f.created_at DESC
                """,
                (user_id, item_type),
            )
        else:
            cur.execute(
                """
                SELECT f.id, f.item_type, f.item_id, f.note, f.created_at
                FROM user_favorites f
                WHERE f.user_id = %s
                ORDER BY f.created_at DESC
                """,
                (user_id,),
            )
        return [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()


def count_favorites(user_id: int, item_type: Optional[str] = None) -> int:
    """统计用户收藏数量。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        if item_type:
            cur.execute(
                "SELECT COUNT(1) AS c FROM user_favorites WHERE user_id = %s AND item_type = %s",
                (user_id, item_type),
            )
        else:
            cur.execute("SELECT COUNT(1) AS c FROM user_favorites WHERE user_id = %s", (user_id,))
        return int(cur.fetchone()["c"])
    finally:
        conn.close()


def list_favorite_item_ids(user_id: int, item_type: str) -> set:
    """返回用户已收藏的该类型条目 id 集合（供前端标记收藏状态）。"""
    conn = _connect()
    try:
        cur = _cursor(conn)
        cur.execute(
            "SELECT item_id FROM user_favorites WHERE user_id = %s AND item_type = %s",
            (user_id, item_type),
        )
        return {int(r["item_id"]) for r in cur.fetchall()}
    finally:
        conn.close()
