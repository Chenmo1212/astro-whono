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
from datetime import datetime
from pathlib import Path

from loguru import logger

from image_downloader import download_image, get_original_pic_url

_SCRIPT_DIR = Path(__file__).resolve().parent
_POSTS_JSON = _SCRIPT_DIR / "data" / "posts.json"
_DATA_ROOT = _SCRIPT_DIR.parent.parent / "data"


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

    day_img_no: dict[str, int] = defaultdict(int)   # 同一天图片连续编号
    day_post_no: dict[str, int] = defaultdict(int)  # 同一天文件序号
    stats = {"posts": 0, "images": 0, "copied": 0, "downloaded": 0, "failed": 0}

    for p in posts:
        day = p["created_at"][:10]
        compact = day.replace("-", "")
        day_post_no[day] += 1
        stem = compact if day_post_no[day] == 1 else f"{compact}_{day_post_no[day]}"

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
