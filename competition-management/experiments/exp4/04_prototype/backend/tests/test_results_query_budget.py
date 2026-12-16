"""OP-01 回归：成绩汇总的 SELECT 次数不随参赛队伍数线性增长。"""

from __future__ import annotations

from sqlalchemy import event, select

from app.core.constants import (
    CompetitionState,
    EnrollmentStatus,
    ReviewTaskStatus,
    ScoreAuthority,
    SubmissionStatus,
)
from app.db.session import SessionLocal, engine
from app.models import (
    Competition,
    Enrollment,
    ReviewTask,
    ScoreRecord,
    Submission,
    Team,
    User,
)


async def _seed_scored_competition(team_count: int = 10) -> str:
    async with SessionLocal() as session:
        admin = (
            await session.execute(select(User).where(User.email == "admin@test.edu"))
        ).scalar_one()
        judge = (
            await session.execute(select(User).where(User.email == "judge@test.edu"))
        ).scalar_one()
        comp = Competition(
            title="查询预算测试赛事",
            state=CompetitionState.REVIEWING.value,
            created_by=admin.id,
        )
        session.add(comp)
        await session.flush()

        for i in range(team_count):
            team = Team(
                name=f"预算测试队{i}",
                school="测试大学",
                competition_id=comp.id,
            )
            session.add(team)
            await session.flush()

            enr = Enrollment(
                competition_id=comp.id,
                team_id=team.id,
                status=EnrollmentStatus.APPROVED.value,
            )
            session.add(enr)
            await session.flush()

            sub = Submission(
                enrollment_id=enr.id,
                status=SubmissionStatus.SUBMITTED.value,
            )
            session.add(sub)
            await session.flush()

            task = ReviewTask(
                competition_id=comp.id,
                submission_id=sub.id,
                reviewer_id=judge.id,
                status=ReviewTaskStatus.SUBMITTED.value,
                material_ref=f"BUDGET{i:06d}",
            )
            session.add(task)
            await session.flush()

            session.add(
                ScoreRecord(
                    task_id=task.id,
                    reviewer_id=judge.id,
                    total_score=80.0 + i,
                    authority=ScoreAuthority.HUMAN.value,
                )
            )

        await session.commit()
        return comp.id


async def test_calculate_results_select_count_is_bounded(client, admin_headers):
    comp_id = await _seed_scored_competition(team_count=10)

    selects: list[str] = []

    def _before_cursor_execute(
        conn, cursor, statement, parameters, context, executemany
    ) -> None:
        if statement.lstrip().upper().startswith("SELECT"):
            selects.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", _before_cursor_execute)
    try:
        resp = await client.post(
            f"/api/competitions/{comp_id}/results/calculate",
            headers=admin_headers,
        )
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", _before_cursor_execute)

    assert resp.status_code == 200, resp.text
    assert resp.json()["computed"] == 10
    assert len(selects) <= 10, f"SELECT 次数 {len(selects)} 超出预算 10：\n" + "\n".join(
        selects
    )
