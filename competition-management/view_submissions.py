"""查看后端数据库中「学生队伍提交的论文」（只读脚本，不会修改任何数据）。

用法（在 competition-management 目录下）：
    .\\app\\backend\\.venv\\Scripts\\python.exe 查看提交论文.py
    .\\app\\backend\\.venv\\Scripts\\python.exe 查看提交论文.py --event 2027
    .\\app\\backend\\.venv\\Scripts\\python.exe 查看提交论文.py --export 导出论文

说明：
- 数据库：app/backend/data/mmcm.db（SQLite）
- 论文文件：app/backend/data/uploads/<storage_key 前两位>/<storage_key>
- 对应表：submissions（提交状态）→ submission_versions（版本/解析正文）→ blob_objects（原文件）
"""

from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BACKEND = ROOT / "app" / "backend"
DB_PATH = BACKEND / "data" / "mmcm.db"
UPLOAD_ROOT = BACKEND / "data" / "uploads"


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="查看后端数据库里学生队伍提交的论文")
    parser.add_argument("--db", default=str(DB_PATH), help="SQLite 数据库路径")
    parser.add_argument("--event", default="", help="按赛事名称关键字过滤，如 2027 或 校预赛")
    parser.add_argument("--export", default="", help="把论文原文件复制到指定目录")
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.is_file():
        print(f"找不到数据库文件：{db_path}")
        return 1

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        where = ""
        params: list[object] = []
        if args.event.strip():
            where = " and (co.title like ? or ple.name like ?)"
            kw = f"%{args.event.strip()}%"
            params = [kw, kw]

        rows = conn.execute(
            f"""
            select co.title as competition, s.id as submission_id, s.status as sub_status,
                   s.school_review_status, s.submitted_at, t.name as team_name, t.school as team_school,
                   v.id as version_id, v.version_no, v.parse_status, v.parsed_text,
                   b.original_name, b.size_bytes, b.storage_key, b.mime_type
            from submissions s
            join enrollments e on e.id = s.enrollment_id
            join teams t on t.id = e.team_id
            join competitions co on co.id = e.competition_id
            left join paper_library_events ple on ple.competition_id = co.id
            left join submission_versions v on v.id = s.current_version_id
            left join blob_objects b on b.id = v.blob_id
            where s.status in ('SUBMITTED', 'LOCKED') {where}
            order by co.title, s.submitted_at desc
            """
            ,
            params,
        ).fetchall()

        print(f"数据库：{db_path}")
        print(f"文件存储根目录：{UPLOAD_ROOT}")
        print(f"已正式提交的论文：{len(rows)} 篇\n")

        export_dir = Path(args.export) if args.export.strip() else None
        if export_dir is not None:
            export_dir.mkdir(parents=True, exist_ok=True)

        for idx, r in enumerate(rows, start=1):
            key = r["storage_key"] or ""
            local = UPLOAD_ROOT / key[:2] / key if key else None
            print(f"[{idx}] {r['competition']} | 队伍：{r['team_name']}（{r['team_school'] or '-'}）")
            print(
                f"    提交 ID：{r['submission_id']}  状态：{r['sub_status']}/{r['school_review_status']}"
            )
            print(
                f"    当前版本：v{r['version_no']}  文件：{r['original_name']}  "
                f"大小：{r['size_bytes']} 字节  解析：{r['parse_status']}"
            )
            print(f"    提交时间：{r['submitted_at']}")
            print(f"    正文字数：{len(r['parsed_text'] or '')}")
            print(f"    文件路径：{local if local else '（无）'}{'' if (local and local.is_file()) else '  [文件不存在]'}")
            if local and local.is_file():
                if export_dir is not None:
                    safe_team = str(r["team_name"]).replace("/", "_").replace("\\", "_")
                    target = export_dir / f"{safe_team}_v{r['version_no']}_{r['original_name']}"
                    shutil.copy2(local, target)
                    print(f"    已导出：{target}")
                preview = (r["parsed_text"] or "").strip().replace("\r", " ").replace("\n", " ")
                if preview:
                    print(f"    正文预览：{preview[:120]}…")
            print()

        if not rows:
            print("（没有符合条件的已正式提交论文；草稿/待校审作品可看「学校审核」队列）")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
