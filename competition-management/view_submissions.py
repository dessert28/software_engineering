"""查看后端数据库中的论文：学生正式提交、未正式提交草稿、论文库上传论文（只读脚本）。

用法（在 competition-management 目录下）：
    app\\backend\\.venv\\Scripts\\python.exe view_submissions.py
    app\\backend\\.venv\\Scripts\\python.exe view_submissions.py --event 2027
    app\\backend\\.venv\\Scripts\\python.exe view_submissions.py --export 导出论文

说明：
- 数据库：app/backend/data/mmcm.db（SQLite）
- 论文原文件：app/backend/data/uploads/<storage_key 前两位>/<storage_key>
- 学生队伍提交：submissions → submission_versions → blob_objects
- 论文库上传（管理端「论文库与批量评级」）：paper_library_papers → paper_library_assessments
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


def _local_file(storage_key: str | None) -> Path | None:
    if not storage_key:
        return None
    return UPLOAD_ROOT / storage_key[:2] / storage_key


def _short(text: str | None, n: int = 120) -> str:
    return (text or "").strip().replace("\r", " ").replace("\n", " ")[:n]


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="查看后端数据库里的论文（提交 / 草稿 / 论文库）")
    parser.add_argument("--db", default=str(DB_PATH), help="SQLite 数据库路径")
    parser.add_argument("--event", default="", help="按赛事名称关键字过滤，如 2027、国赛、校预赛")
    parser.add_argument("--export", default="", help="把论文原文件复制到指定目录")
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.is_file():
        print(f"找不到数据库文件：{db_path}")
        return 1

    keyword = args.event.strip()
    kw = f"%{keyword}%"
    export_dir = Path(args.export) if args.export.strip() else None
    if export_dir is not None:
        export_dir.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        print(f"数据库：{db_path}")
        print(f"文件存储根目录：{UPLOAD_ROOT}")
        if keyword:
            print(f"赛事过滤：{keyword}")
        print()

        # ── 1. 学生队伍已正式提交的论文 ──
        where_comp = ""
        params: list[object] = []
        if keyword:
            where_comp = " and (co.title like ? or ple.name like ?)"
            params = [kw, kw]

        submitted = conn.execute(
            f"""
            select co.title as competition, s.id as submission_id, s.status as sub_status,
                   s.school_review_status, s.submitted_at, t.name as team_name, t.school as team_school,
                   v.version_no, v.parse_status, v.parsed_text,
                   b.original_name, b.size_bytes, b.storage_key
            from submissions s
            join enrollments e on e.id = s.enrollment_id
            join teams t on t.id = e.team_id
            join competitions co on co.id = e.competition_id
            left join paper_library_events ple on ple.competition_id = co.id
            left join submission_versions v on v.id = s.current_version_id
            left join blob_objects b on b.id = v.blob_id
            where s.status in ('SUBMITTED', 'LOCKED') {where_comp}
            order by co.title, s.submitted_at desc
            """,
            params,
        ).fetchall()

        print(f"========== 一、学生队伍正式提交的论文：{len(submitted)} 篇 ==========")
        for idx, r in enumerate(submitted, start=1):
            local = _local_file(r["storage_key"])
            print(f"[{idx}] {r['competition']} | 队伍：{r['team_name']}（{r['team_school'] or '-'}）")
            print(f"    提交 ID：{r['submission_id']}  状态：{r['sub_status']}/{r['school_review_status']}")
            print(
                f"    当前版本：v{r['version_no']}  文件：{r['original_name']}  "
                f"大小：{r['size_bytes']} 字节  解析：{r['parse_status']}"
            )
            print(f"    提交时间：{r['submitted_at']}")
            print(f"    正文字数：{len(r['parsed_text'] or '')}")
            exists = bool(local and local.is_file())
            print(f"    文件路径：{local if local else '（无）'}{'' if exists else '  [文件不存在]'}")
            if exists and local:
                if export_dir is not None:
                    safe_team = str(r["team_name"]).replace("/", "_").replace("\\", "_")
                    target = export_dir / f"{safe_team}_v{r['version_no']}_{r['original_name']}"
                    shutil.copy2(local, target)
                    print(f"    已导出：{target}")
                preview = _short(r["parsed_text"])
                if preview:
                    print(f"    正文预览：{preview}…")
            print()
        if not submitted:
            print("（没有符合条件的已正式提交论文）\n")

        # ── 2. 尚未正式提交的作品（草稿 / 待学校审核）──
        pending = conn.execute(
            f"""
            select co.title as competition, t.name as team_name, t.school as team_school,
                   s.id as submission_id, s.status as sub_status, s.school_review_status,
                   s.created_at,
                   (select count(*) from submission_versions v where v.submission_id = s.id) as versions,
                   (select v.version_no || ' · ' || b.original_name
                    from submission_versions v join blob_objects b on b.id = v.blob_id
                    where v.submission_id = s.id order by v.version_no desc limit 1) as latest_file
            from submissions s
            join enrollments e on e.id = s.enrollment_id
            join teams t on t.id = e.team_id
            join competitions co on co.id = e.competition_id
            left join paper_library_events ple on ple.competition_id = co.id
            where s.status not in ('SUBMITTED', 'LOCKED') {where_comp}
            order by s.created_at desc
            """,
            params,
        ).fetchall()

        print(f"========== 二、尚未正式提交的作品（草稿 / 待校审）：{len(pending)} 条 ==========")
        for idx, r in enumerate(pending, start=1):
            print(
                f"[{idx}] {r['competition']} | 队伍：{r['team_name']}（{r['team_school'] or '-'}）"
                f" | 作品：{r['sub_status']}/{r['school_review_status']}"
            )
            if r["versions"]:
                print(f"    已上传版本数：{r['versions']}，最新：{r['latest_file']}；尚未正式提交，不会出现在已提交列表和教师/专家评阅池")
            else:
                print("    还没有上传任何文件（只创建了提交记录）；请在「我的队伍」→上传作品→上传新版本→提交学校审核→正式提交")
        print()

        # ── 3. 论文库上传的论文（管理端「论文库与批量评级」）──
        where_lib = ""
        lib_params: list[object] = []
        if keyword:
            where_lib = " where (e.year || '年' || e.name like ? or p.title like ?)"
            lib_params = [kw, kw]

        library = conn.execute(
            f"""
            select e.year, e.name, p.id as paper_id, p.title, p.original_name, p.size_bytes,
                   p.parse_status, p.parse_reason, p.created_at, p.storage_key,
                   (select count(*) from paper_library_assessments a
                    where a.paper_id = p.id and a.status = 'SUCCEEDED') as assessed,
                   (select a.total_score || ' 分 · ' || coalesce(a.grade, '-')
                    from paper_library_assessments a
                    where a.paper_id = p.id and a.status = 'SUCCEEDED'
                    order by a.assessed_at desc limit 1) as latest_score
            from paper_library_papers p
            join paper_library_events e on e.id = p.event_id
            {where_lib}
            order by p.created_at desc
            """,
            lib_params,
        ).fetchall()

        print(f"========== 三、论文库上传的论文（管理端「论文库与批量评级」）：{len(library)} 篇 ==========")
        for idx, r in enumerate(library, start=1):
            local = _local_file(r["storage_key"])
            print(f"[{idx}] {r['year']}年{r['name']} | 标题：{r['title']}")
            print(
                f"    原文件：{r['original_name']}  大小：{r['size_bytes']} 字节  "
                f"解析：{r['parse_status']}{(' · ' + r['parse_reason']) if r['parse_reason'] else ''}"
            )
            print(
                f"    上传时间：{r['created_at']}  已出评级：{'是（' + str(r['latest_score']) + '）' if r['assessed'] else '否，请点「本赛事全部论文一起评级」'}"
            )
            exists = bool(local and local.is_file())
            print(f"    文件路径：{local if local else '（无）'}{'' if exists else '  [文件不存在]'}")
            if exists and local and export_dir is not None:
                target = export_dir / f"{r['title']}_{r['original_name']}"
                shutil.copy2(local, target)
                print(f"    已导出：{target}")
            print()
        if not library:
            print("（论文库暂无符合条件的论文）\n")

        print("说明：教师端/专家端的「已提交论文 / 匿名评审池」只读取第一部分（学生正式提交）；")
        print("      管理端「论文库」上传的论文在第三部分，需要在该赛事点「本赛事全部论文一起评级」出结果。")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
