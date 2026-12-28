"""
export_year.py —— 把 data/posts.json 中某一年的微博导出为 data/<年>/ 下的归档格式
（与 data/2022~2025 保持一致：每条微博一个 .md，图片放在 images/ 目录）。

用法：
    python export_year.py 2026
"""

import html
import json
import re
import shutil
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from loguru import logger

from image_downloader import download_image, get_original_pic_url

_SCRIPT_DIR = Path(__file__).resolve().parent
_POSTS_JSON = _SCRIPT_DIR / "data" / "posts.json"
_DATA_ROOT = _SCRIPT_DIR.parent.parent / "data"

# 文件名 = DAY_ZERO + 正文里的"第N天"（与 data/2022~2025 一致，date 字段仍是实际发布日）。
# 补发的微博因此会落在它本该在的那一天，而不是发布当天。
DAY_ZERO = date(2022, 8, 27)

# 正文里天数写错的微博：weibo_id -> 实际应为的天数（按前后几条推断）
DAY_NUMBER_FIXES = {
    "5292237638598845": 1337,  # 正文写 1137
    "5292950911452004": 1338,  # 正文写 1138
    "5311439852014887": 1390,  # 正文写 1930
}

_DAY_NO_RE = re.compile(r"^#[^#\n]+#\s*第\s*(\d+)\s*天", re.MULTILINE)


def _day_number(post: dict) -> int | None:
    n = DAY_NUMBER_FIXES.get(str(post["weibo_id"]))
    if n is not None:
        return n
    m = _DAY_NO_RE.search(post.get("text", ""))
    return int(m.group(1)) if m else None


def _assign_stems(posts: list[dict]) -> dict[str, str]:
    """返回 weibo_id -> 文件名（不含扩展名）。有"第N天"的按天数命名；
    没有的按发布日期命名，与已占用的名字冲突时追加 _2、_3。"""
    stems: dict[str, str] = {}
    used: set[str] = set()
    for p in posts:
        n = _day_number(p)
        if n is None:
            continue
        stem = (DAY_ZERO + timedelta(days=n)).strftime("%Y%m%d")
        post_day = date.fromisoformat(p["created_at"][:10])
        if not 0 <= (post_day - (DAY_ZERO + timedelta(days=n))).days <= 30:
            logger.warning("第{}天 与发布日 {} 相差异常（{}），请检查", n, post_day, p["weibo_id"])
        if stem in used:
            logger.warning("文件名冲突：第{}天（{}）", n, p["weibo_id"])
        stems[str(p["weibo_id"])] = stem
        used.add(stem)
    for p in posts:
        if str(p["weibo_id"]) in stems:
            continue
        base = p["created_at"][:10].replace("-", "")
        stem, k = base, 1
        while stem in used:
            k += 1
            stem = f"{base}_{k}"
        stems[str(p["weibo_id"])] = stem
        used.add(stem)
    return stems


def _clean_body(text_html: str) -> str:
    body = re.sub(r"<br\s*/?>", "\n", text_html)
    body = re.sub(r"<[^>]+>", "", body)
    return html.unescape(body).strip()


def _description(body: str) -> str:
    text = re.sub(r"^#[^#\n]+#\s*", "", body)
    text = re.sub(r"^第\d+天\s*", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:50] + "..." if len(text) > 50 else text


def _owner_counts(posts: list[dict]) -> dict[str, int]:
    """统计每个本地图片路径被几条微博引用（>1 说明旧文件名发生过覆盖）。"""
    counts: dict[str, int] = defaultdict(int)
    for p in posts:
        for path in p.get("local_images", []):
            counts[path] += 1
    return counts


def export_year(year: str) -> None:
    posts = json.loads(_POSTS_JSON.read_text(encoding="utf-8"))
    posts = [p for p in posts if p.get("created_at", "").startswith(year)]
    posts.sort(key=lambda p: p["created_at"])
    shared = _owner_counts(posts)

    out_dir = _DATA_ROOT / year
    img_dir = out_dir / "images"
    img_dir.mkdir(parents=True, exist_ok=True)

    stems = _assign_stems(posts)
    day_img_no: dict[str, int] = defaultdict(int)   # 同一天图片连续编号（按发布日，与旧年份一致）
    stats = {"posts": 0, "images": 0, "copied": 0, "downloaded": 0, "failed": 0}

    for p in posts:
        day = p["created_at"][:10]
        compact = day.replace("-", "")
        stem = stems[str(p["weibo_id"])]

        pics = p.get("pics", [])
        local = p.get("local_images", [])
        img_tags = []
        for i, url in enumerate(pics):
            day_img_no[day] += 1
            name = f"{compact}_{day_img_no[day]:02d}.jpg"
            dest = img_dir / name
            if not dest.exists():
                src = _SCRIPT_DIR / local[i] if len(local) == len(pics) else None
                if src and src.is_file() and shared[local[i]] == 1:
                    shutil.copyfile(src, dest)
                    stats["copied"] += 1
                else:
                    got = download_image(get_original_pic_url(url), str(img_dir), dest.stem)
                    if not got:
                        stats["failed"] += 1
                        continue
                    stats["downloaded"] += 1
            stats["images"] += 1
            img_tags.append(f'<img src="./images/{name}" alt="{name}" />')

        body = _clean_body(p.get("text_html") or p.get("text", ""))
        full_dt = p.get("full_created_at") or p["created_at"].replace("T", " ")
        md = "\n".join([
            "---",
            f"title: {day}",
            f"description: {_description(body)}",
            f"date: {day}",
            "tags: []",
            f"slug: {stem}",
            "draft: false",
            f"article_url: https://weibo.com/detail/{p['weibo_id']}",
            f"location: {p.get('location', '')}",
            f"comments_count: {p.get('comments_count', 0)}",
            f"full_created_at: {full_dt}",
            "---",
            "",
            "",
            body,
            "",
            "",
            *img_tags,
            "",
        ])
        (out_dir / f"{stem}.md").write_text(md, encoding="utf-8")
        stats["posts"] += 1

    logger.info("导出完成：{}", stats)


if __name__ == "__main__":
    if len(sys.argv) != 2 or not re.fullmatch(r"\d{4}", sys.argv[1]):
        print("用法：python export_year.py <YYYY>")
        sys.exit(1)
    export_year(sys.argv[1])
    print(f"已导出到 {_DATA_ROOT / sys.argv[1]}  （生成时间 {datetime.now():%Y-%m-%d %H:%M:%S}）")
