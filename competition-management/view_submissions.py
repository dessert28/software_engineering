"""查看后端数据库中的论文：学生正式提交、未正式提交草稿、论文库上传论文（只读脚本）。

用法（在 competition-management 目录下）：
    app\\backend\\.venv\\Scripts\\python.exe view_submissions.py
    app\\backend\\.venv\\Scripts\\python.exe view_submissions.py --watch
    app\\backend\\.venv\\Scripts\\python.exe view_submissions.py --event 2027
    app\\backend\\.venv\\Scripts\\python.exe view_submissions.py --export 导出论文

实时监听模式（--watch，双击「查看提交论文.bat」默认进入）：
- 只显示启动之后新上传 / 新提交 / 新评级的论文，启动前已有的论文不再列出；
- 每秒检查一次数据库，网页端上传后会自动刷新显示，无需重新运行脚本；
- 同时跟踪评级结果（AI 预评级、论文库批量评级）与作品状态变化；
- 按 Ctrl+C 退出。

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
import time
from datetime import datetime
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


def _now() -> str:
    return datetime.now().strftime("%H:%M:%S")


def _connect(db_path: Path) -> sqlite3.Connection:
    # 每次查询都新开只读连接：SQLite WAL 模式下能立刻读到服务端最新提交的数据
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def _placeholders(values: set[str]) -> str:
    return ",".join("?" for _ in values)


def _not_in(column: str, values: set[str]) -> str:
    """已出现过的 ID 不再重复显示；空集合时返回空条件避免 `not in ()` 语法错误。"""
    if not values:
        return ""
    return f"where {column} not in ({_placeholders(values)})"


def _kw_match(keyword: str, *fields: object) -> bool:
    if not keyword:
        return True
    return any(keyword in str(f or "") for f in fields)


def _print_new_version(r: sqlite3.Row, export_dir: Path | None) -> None:
    local = _local_file(r["storage_key"])
    exists = bool(local and local.is_file())
    preview = _short(r["parsed_text"])
    print()
    print("=" * 78)
    print(f"[新上传 {_now()}] 学生提交 · {r['competition']}")
    print(f"  队伍：{r['team_name']}（{r['team_school'] or '-'}）  提交 ID：{r['submission_id']}")
    print(
        f"  版本：v{r['version_no']}  文件：{r['original_name']}  "
        f"大小：{r['size_bytes']} 字节  解析：{r['parse_status']}"
    )
    print(
        f"  当前状态：{r['sub_status']} / 校审 {r['school_review_status']}  "
        f"提交时间：{r['submitted_at'] or '未正式提交（草稿 / 待校审）'}"
    )
    print(f"  上传时间：{r['created_at']}  正文字数：{len(r['parsed_text'] or '')}")
    print(f"  文件路径：{local if local else '（无）'}{'' if exists else '  [文件不存在]'}")
    if export_dir is not None and exists and local:
        safe_team = str(r["team_name"]).replace("/", "_").replace("\\", "_")
        target = export_dir / f"{safe_team}_v{r['version_no']}_{r['original_name']}"
        shutil.copy2(local, target)
        print(f"  已导出：{target}")
    if preview:
        print(f"  正文预览：{preview}…")
    print("=" * 78, flush=True)


def _print_new_library_paper(r: sqlite3.Row, export_dir: Path | None) -> None:
    local = _local_file(r["storage_key"])
    exists = bool(local and local.is_file())
    print()
    print("=" * 78)
    print(f"[新上传 {_now()}] 论文库 · {r['year']}年{r['name']}")
    print(f"  标题：{r['title']}")
    print(
        f"  原文件：{r['original_name']}  大小：{r['size_bytes']} 字节  "
        f"解析：{r['parse_status']}{(' · ' + r['parse_reason']) if r['parse_reason'] else ''}"
    )
    print(f"  上传时间：{r['created_at']}  正文字数：{len(r['parsed_text'] or '')}")
    print(f"  文件路径：{local if local else '（无）'}{'' if exists else '  [文件不存在]'}")
    print("  评级：尚未评级（到管理端「论文库与批量评级」点「本赛事全部论文一起评级」后这里会自动显示结果）")
    if export_dir is not None and exists and local:
        target = export_dir / f"{r['title']}_{r['original_name']}"
        shutil.copy2(local, target)
        print(f"  已导出：{target}")
    print("=" * 78, flush=True)


def _print_library_assessment(r: sqlite3.Row) -> None:
    score = "—" if r["total_score"] is None else f"{r['total_score']:.2f} 分"
    conf = "—" if r["confidence"] is None else f"{r['confidence'] * 100:.0f}%"
    print()
    print("-" * 78)
    print(f"[评级结果 {_now()}] 论文库 · {r['year']}年{r['name']} · {r['title']}")
    print(
        f"  模型：{r['model_id']}  状态：{r['status']}  级别：{r['evaluation_level']}  "
        f"总分：{score}  等级：{r['grade'] or '—'}  置信度：{conf}"
    )
    if r["error_message"]:
        print(f"  失败说明：{_short(r['error_message'], 160)}")
    print("-" * 78, flush=True)


def _print_submission_assessment(r: sqlite3.Row) -> None:
    score = "—" if r["suggested_score"] is None else f"{r['suggested_score']:.2f} 分"
    conf = "—" if r["confidence"] is None else f"{r['confidence'] * 100:.0f}%"
    print()
    print("-" * 78)
    print(
        f"[AI 预评级 {_now()}] {r['competition']} · {r['team_name']} · "
        f"v{r['version_no']} {r['original_name'] or ''}"
    )
    print(
        f"  模型：{r['model_id']}  状态：{r['status']}  级别：{r['evaluation_level']}  "
        f"参考分：{score}  置信度：{conf}"
    )
    if r["level_reason"]:
        print(f"  判定说明：{_short(r['level_reason'], 140)}")
    if r["error_message"]:
        print(f"  失败说明：{_short(r['error_message'], 140)}")
    print("-" * 78, flush=True)


def watch(db_path: Path, keyword: str, export_dir: Path | None, interval: float) -> int:
    """实时监听数据库：只打印本次启动之后新出现的论文与评级结果。"""
    conn = _connect(db_path)
    try:
        baseline_versions = {r[0] for r in conn.execute("select id from submission_versions")}
        baseline_submissions = {r[0] for r in conn.execute("select id from submissions")}
        baseline_papers = {r[0] for r in conn.execute("select id from paper_library_papers")}
        baseline_assessments = {r[0] for r in conn.execute("select id from paper_library_assessments")}
        baseline_ai_records = {r[0] for r in conn.execute("select id from ai_review_records")}
        sub_states: dict[str, tuple[object, object, object]] = {
            r["id"]: (r["status"], r["school_review_status"], r["submitted_at"])
            for r in conn.execute(
                "select id, status, school_review_status, submitted_at from submissions"
            )
        }
    finally:
        conn.close()

    print("=" * 78)
    print("  查看提交论文 · 实时监听中（只显示现在起新上传 / 新评级的论文）")
    print(f"  数据库：{db_path}")
    print(f"  文件目录：{UPLOAD_ROOT}")
    if keyword:
        print(f"  赛事过滤：{keyword}")
    print(
        f"  启动前已有的 {len(baseline_versions)} 个学生版本、{len(baseline_papers)} 篇论文库论文、"
        f"{len(baseline_assessments) + len(baseline_ai_records)} 条评级留档不再显示"
    )
    print("  等待新上传…（保持本窗口打开，网页上传后会自动出现；按 Ctrl+C 退出）")
    print("=" * 78, flush=True)

    seen_versions = set(baseline_versions)
    seen_submissions = set(baseline_submissions)
    seen_papers = set(baseline_papers)
    seen_assessments = set(baseline_assessments)
    seen_ai_records = set(baseline_ai_records)

    try:
        while True:
            time.sleep(max(0.2, interval))
            try:
                conn = _connect(db_path)
            except sqlite3.Error:
                continue
            try:
                # 1. 学生新上传的版本
                new_version_rows = conn.execute(
                    f"""
                    select v.id as version_id, v.version_no, v.created_at, v.parse_status, v.parsed_text,
                           s.id as submission_id, s.status as sub_status, s.school_review_status,
                           s.submitted_at, t.name as team_name, t.school as team_school,
                           co.title as competition, b.original_name, b.size_bytes, b.storage_key
                    from submission_versions v
                    join submissions s on s.id = v.submission_id
                    join enrollments e on e.id = s.enrollment_id
                    join teams t on t.id = e.team_id
                    join competitions co on co.id = e.competition_id
                    left join blob_objects b on b.id = v.blob_id
                    {_not_in("v.id", seen_versions)}
                    order by v.created_at
                    """,
                    tuple(seen_versions),
                ).fetchall()
                new_version_sub_ids: set[str] = set()
                for r in new_version_rows:
                    seen_versions.add(r["version_id"])
                    new_version_sub_ids.add(r["submission_id"])
                    if _kw_match(keyword, r["competition"], r["team_name"]):
                        _print_new_version(r, export_dir)

                # 2. 学生新建但尚未上传文件的提交记录
                new_sub_rows = conn.execute(
                    f"""
                    select s.id as submission_id, s.status as sub_status, s.school_review_status,
                           s.created_at, t.name as team_name, t.school as team_school,
                           co.title as competition
                    from submissions s
                    join enrollments e on e.id = s.enrollment_id
                    join teams t on t.id = e.team_id
                    join competitions co on co.id = e.competition_id
                    {_not_in("s.id", seen_submissions)}
                    order by s.created_at
                    """,
                    tuple(seen_submissions),
                ).fetchall()
                for r in new_sub_rows:
                    seen_submissions.add(r["submission_id"])
                    if r["submission_id"] in new_version_sub_ids:
                        continue
                    if _kw_match(keyword, r["competition"], r["team_name"]):
                        print()
                        print("=" * 78)
                        print(f"[新建提交 {_now()}] 学生提交 · {r['competition']}")
                        print(
                            f"  队伍：{r['team_name']}（{r['team_school'] or '-'}）  "
                            f"状态：{r['sub_status']} / 校审 {r['school_review_status']}"
                        )
                        print("  尚未上传文件（只创建了提交记录），上传后会在这里显示")
                        print("=" * 78, flush=True)

                # 3. 论文库新上传的论文
                new_paper_rows = conn.execute(
                    f"""
                    select p.id as paper_id, p.title, p.original_name, p.size_bytes, p.parse_status,
                           p.parse_reason, p.parsed_text, p.created_at, p.storage_key, e.year, e.name
                    from paper_library_papers p
                    join paper_library_events e on e.id = p.event_id
                    {_not_in("p.id", seen_papers)}
                    order by p.created_at
                    """,
                    tuple(seen_papers),
                ).fetchall()
                for r in new_paper_rows:
                    seen_papers.add(r["paper_id"])
                    if _kw_match(keyword, f"{r['year']}年{r['name']}", r["title"]):
                        _print_new_library_paper(r, export_dir)

                # 4. 论文库新出的评级结果
                new_assessment_rows = conn.execute(
                    f"""
                    select a.id as assessment_id, a.status, a.evaluation_level, a.total_score, a.grade,
                           a.confidence, a.model_id, a.error_message, a.assessed_at,
                           p.title, e.year, e.name
                    from paper_library_assessments a
                    join paper_library_papers p on p.id = a.paper_id
                    join paper_library_events e on e.id = p.event_id
                    {_not_in("a.id", seen_assessments)}
                    order by a.assessed_at
                    """,
                    tuple(seen_assessments),
                ).fetchall()
                for r in new_assessment_rows:
                    seen_assessments.add(r["assessment_id"])
                    if _kw_match(keyword, f"{r['year']}年{r['name']}", r["title"]):
                        _print_library_assessment(r)

                # 5. 学生提交新出的 AI 预评级结果
                new_ai_rows = conn.execute(
                    f"""
                    select a.id as record_id, a.status, a.evaluation_level, a.suggested_score,
                           a.confidence, a.model_id, a.level_reason, a.error_message, a.assessed_at,
                           v.version_no, t.name as team_name, co.title as competition,
                           b.original_name
                    from ai_review_records a
                    join submission_versions v on v.id = a.version_id
                    join submissions s on s.id = v.submission_id
                    join enrollments e on e.id = s.enrollment_id
                    join teams t on t.id = e.team_id
                    join competitions co on co.id = e.competition_id
                    left join blob_objects b on b.id = v.blob_id
                    {_not_in("a.id", seen_ai_records)}
                    order by a.assessed_at
                    """,
                    tuple(seen_ai_records),
                ).fetchall()
                for r in new_ai_rows:
                    seen_ai_records.add(r["record_id"])
                    if _kw_match(keyword, r["competition"], r["team_name"], r["original_name"]):
                        _print_submission_assessment(r)

                # 6. 作品状态变化（草稿 → 待校审 → 正式提交）
                for r in conn.execute(
                    """
                    select s.id, s.status, s.school_review_status, s.submitted_at,
                           t.name as team_name, co.title as competition
                    from submissions s
                    join enrollments e on e.id = s.enrollment_id
                    join teams t on t.id = e.team_id
                    join competitions co on co.id = e.competition_id
                    """
                ).fetchall():
                    prev = sub_states.get(r["id"])
                    cur = (r["status"], r["school_review_status"], r["submitted_at"])
                    sub_states[r["id"]] = cur
                    if prev is None or prev == cur:
                        continue
                    if not _kw_match(keyword, r["competition"], r["team_name"]):
                        continue
                    extra = ""
                    if cur[2] and not prev[2]:
                        extra = f"  提交时间：{cur[2]}"
                    elif cur[2] != prev[2] and cur[2]:
                        extra = f"  提交时间：{cur[2]}"
                    print(
                        f"[状态变化 {_now()}] {r['competition']} · {r['team_name']}："
                        f"{prev[0]}/{prev[1]} → {r['status']}/{r['school_review_status']}{extra}",
                        flush=True,
                    )
            except sqlite3.Error as exc:
                print(f"[{_now()}] 读取数据库暂时失败，稍后重试：{exc}", flush=True)
            finally:
                conn.close()
    except KeyboardInterrupt:
        print("\n已停止实时监听。", flush=True)
        return 0


def print_snapshot(conn: sqlite3.Connection, keyword: str, export_dir: Path | None) -> None:
    """一次性打印当前数据库中的全部论文（人手动查看时使用）。"""
    kw = f"%{keyword}%"
    if keyword:
        where_comp = " and (co.title like ? or ple.name like ?)"
        params: list[object] = [kw, kw]
    else:
        where_comp = ""
        params = []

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
            print(
                f"    已上传版本数：{r['versions']}，最新：{r['latest_file']}；"
                "尚未正式提交，不会出现在已提交列表和教师/专家评阅池"
            )
        else:
            print(
                "    还没有上传任何文件（只创建了提交记录）；"
                "请在「我的队伍」→上传作品→上传新版本→提交学校审核→正式提交"
            )
    print()

    if keyword:
        where_lib = " where (e.year || '年' || e.name like ? or p.title like ?)"
        lib_params: list[object] = [kw, kw]
    else:
        where_lib = ""
        lib_params = []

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
            f"    上传时间：{r['created_at']}  已出评级："
            f"{'是（' + str(r['latest_score']) + '）' if r['assessed'] else '否，请点「本赛事全部论文一起评级」'}"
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
    print("提示：双击「查看提交论文.bat」进入实时监听模式，上传后自动显示且不列出启动前已上传的论文。")


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(
        description="查看后端数据库里的论文（提交 / 草稿 / 论文库），支持实时监听新上传"
    )
    parser.add_argument("--db", default=str(DB_PATH), help="SQLite 数据库路径")
    parser.add_argument("--event", default="", help="按赛事名称关键字过滤，如 2027、国赛、校预赛")
    parser.add_argument("--export", default="", help="把论文原文件复制到指定目录")
    parser.add_argument(
        "--watch",
        action="store_true",
        help="实时监听模式：只显示启动后新上传/新评级的论文，旧论文不显示（Ctrl+C 退出）",
    )
    parser.add_argument("--interval", type=float, default=1.0, help="监听刷新间隔秒数，默认 1 秒")
    args = parser.parse_args()

    db_path = Path(args.db)
    if not db_path.is_file():
        print(f"找不到数据库文件：{db_path}")
        return 1

    keyword = args.event.strip()
    export_dir = Path(args.export) if args.export.strip() else None
    if export_dir is not None:
        export_dir.mkdir(parents=True, exist_ok=True)

    if args.watch:
        return watch(db_path, keyword, export_dir, args.interval)

    conn = _connect(db_path)
    try:
        print(f"数据库：{db_path}")
        print(f"文件存储根目录：{UPLOAD_ROOT}")
        if keyword:
            print(f"赛事过滤：{keyword}")
        print()
        print_snapshot(conn, keyword, export_dir)
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
