"""
古诗文批量导入脚本

从 chinese-poetry 开源数据集读取精选内容，导入 SQL Server 资源库：
- 唐诗三百首  -> tang_poems 分类
- 宋词三百首  -> song_ci 分类
- 古文观止    -> guwen_guanzhi 分类

数据字段：title / author / dynasty / full_text（原文），
自动繁转简，并提取首句作为 highlight（名句占位）。
"""
import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from opencc import OpenCC

import resource_library_db as db

# 数据集根目录
DATASET_ROOT = Path(__file__).parent / "chinese-poetry"

# 繁转简转换器
_cc = OpenCC("t2s")

CATEGORY_TANG = "tang_poems"
CATEGORY_CI = "song_ci"
CATEGORY_GUWEN = "guwen_guanzhi"


def t2s(text: Optional[str]) -> str:
    """繁体转简体。"""
    if not text:
        return ""
    return _cc.convert(text)


def _first_sentence(paragraphs: List[str]) -> str:
    """取首句（用于 highlight 占位）。"""
    if not paragraphs:
        return ""
    first = paragraphs[0].strip()
    # 截取到第一个句末标点
    for i, ch in enumerate(first):
        if ch in "。！？；":
            return first[: i + 1]
    return first[:20]


def _title_short(paragraphs: List[str]) -> str:
    """取词牌标题用的短首句：去句末标点、限制长度。"""
    if not paragraphs:
        return ""
    first = paragraphs[0].strip()
    # 截取到第一个逗号/顿号或句末标点
    cut = len(first)
    for i, ch in enumerate(first):
        if ch in "，、。！？；":
            cut = i
            break
    short = first[:cut].strip()
    # 去掉残留标点
    short = short.rstrip("，。、！？；·")
    # 限制在 8 字以内
    if len(short) > 8:
        short = short[:8]
    return short


def load_tang_poems() -> List[Dict[str, Any]]:
    """加载唐诗三百首。"""
    path = DATASET_ROOT / "蒙学" / "tangshisanbaishou.json"
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    items: List[Dict[str, Any]] = []
    for volume in data["content"]:
        for poem in volume["content"]:
            title = t2s(poem.get("chapter", ""))
            # subchapter 是更完整的标题（如"杂诗三首·其二"）
            sub = poem.get("subchapter")
            if sub:
                title = t2s(sub)
            author = t2s(poem.get("author", ""))
            paragraphs = [t2s(p) for p in poem.get("paragraphs", [])]
            if not paragraphs:
                continue
            items.append(
                {
                    "title": title,
                    "author": author,
                    "dynasty": "唐",
                    "full_text": "\n".join(paragraphs),
                    "highlight": _first_sentence(paragraphs),
                }
            )
    return items


def load_song_ci() -> List[Dict[str, Any]]:
    """加载宋词三百首。"""
    path = DATASET_ROOT / "宋词" / "宋词三百首.json"
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    items: List[Dict[str, Any]] = []
    for ci in data:
        rhythmic = t2s(ci.get("rhythmic", ""))
        # 清理词牌名中的多余分隔符（如"渡江云三犯・渡江云"取主要词牌）
        rhythmic = rhythmic.split("・")[0].split("·")[0].strip()
        author = t2s(ci.get("author", ""))
        paragraphs = [t2s(p) for p in ci.get("paragraphs", [])]
        if not paragraphs:
            continue
        # 标题用「词牌名·首句」
        short = _title_short(paragraphs)
        first = _first_sentence(paragraphs)
        title = f"{rhythmic}·{short}" if rhythmic else first
        items.append(
            {
                "title": title,
                "author": author,
                "dynasty": "宋",
                "full_text": "\n".join(paragraphs),
                "highlight": first,
            }
        )
    return items


def load_guwen() -> List[Dict[str, Any]]:
    """加载古文观止。"""
    path = DATASET_ROOT / "蒙学" / "guwenguanzhi.json"
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)

    items: List[Dict[str, Any]] = []
    for volume in data["content"]:
        for article in volume["content"]:
            title = t2s(article.get("chapter", ""))
            author_raw = t2s(article.get("author", "")).strip()
            source = t2s(article.get("source", ""))
            paragraphs = [t2s(p) for p in article.get("paragraphs", [])]
            if not paragraphs:
                continue

            # 作者字段形如 "先秦：左丘明"，拆出朝代与作者
            dynasty = ""
            author = author_raw
            if "：" in author_raw:
                dynasty, author = author_raw.split("：", 1)
                dynasty = dynasty.strip()
                author = author.strip()
            elif ":" in author_raw:
                dynasty, author = author_raw.split(":", 1)
                dynasty = dynasty.strip()
                author = author.strip()

            # 若无朝代，从 source 推断或留空
            if not dynasty:
                dynasty = ""

            items.append(
                {
                    "title": title,
                    "author": author,
                    "dynasty": dynasty,
                    "full_text": "\n".join(paragraphs),
                    "highlight": _first_sentence(paragraphs),
                    "source": source,
                }
            )
    return items


def clear_category(category_slug: str) -> None:
    """清空指定分类下的条目（级联删除 item_tags）。"""
    conn = db._connect()
    try:
        cur = conn.cursor()
        cur.execute(
            "DELETE FROM library_item_tags WHERE item_id IN "
            "(SELECT id FROM library_items WHERE category_slug = %s)",
            (category_slug,),
        )
        cur.execute(
            "DELETE FROM library_items WHERE category_slug = %s",
            (category_slug,),
        )
        conn.commit()
    finally:
        conn.close()


def import_items(category_slug: str, items: List[Dict[str, Any]]) -> int:
    """批量导入条目，返回成功数量。"""
    conn = db._connect()
    try:
        cur = conn.cursor()
        count = 0
        for item in items:
            cur.execute(
                """
                INSERT INTO library_items (
                    category_slug, title, author, dynasty, item_type, sub_type, sub_group,
                    highlight, excerpt, full_text, source, sort_order
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    category_slug,
                    item["title"],
                    item.get("author", ""),
                    item.get("dynasty", ""),
                    item.get("item_type", ""),
                    item.get("sub_type", ""),
                    item.get("sub_group", ""),
                    item.get("highlight", ""),
                    item.get("excerpt", ""),
                    item.get("full_text", ""),
                    item.get("source", ""),
                    count,
                ),
            )
            count += 1
        conn.commit()
        return count
    finally:
        conn.close()


def main():
    print("=" * 50)
    print("开始导入古诗文数据（清空重建）")
    print("=" * 50)

    # 1. 唐诗三百首
    tang = load_tang_poems()
    print(f"\n[唐诗三百首] 读取 {len(tang)} 首")
    clear_category(CATEGORY_TANG)
    n = import_items(CATEGORY_TANG, tang)
    print(f"[唐诗三百首] 导入 {n} 首")

    # 2. 宋词三百首
    ci = load_song_ci()
    print(f"\n[宋词三百首] 读取 {len(ci)} 首")
    clear_category(CATEGORY_CI)
    n = import_items(CATEGORY_CI, ci)
    print(f"[宋词三百首] 导入 {n} 首")

    # 3. 古文观止
    guwen = load_guwen()
    print(f"\n[古文观止] 读取 {len(guwen)} 篇")
    clear_category(CATEGORY_GUWEN)
    n = import_items(CATEGORY_GUWEN, guwen)
    print(f"[古文观止] 导入 {n} 篇")

    print("\n" + "=" * 50)
    print("导入完成！")
    print("=" * 50)


if __name__ == "__main__":
    main()
