"""数据访问层骨架：演示用内存实现。

真实系统使用 SQLAlchemy async DAO → PostgreSQL；这里只暴露契约需要的读写口，
保证代码骨架可离线运行、可被 selftest 直接验证。
"""

from __future__ import annotations

from typing import Protocol

from .model import Competition, ReviewTask, ScoreRecord, Submission


class CompetitionDAO(Protocol):
    def find_by_id(self, competition_id: str) -> Competition | None: ...


class SubmissionDAO(Protocol):
    def find_by_id(self, submission_id: str) -> Submission | None: ...

    def save(self, submission: Submission) -> None: ...


class ReviewDAO(Protocol):
    def find_by_material_ref(self, ref: str) -> ReviewTask | None: ...

    def save(self, task: ReviewTask) -> None: ...


class ScoreDAO(Protocol):
    def find_by_task(self, task_id: str) -> list[ScoreRecord]: ...

    def save(self, record: ScoreRecord) -> None: ...


class InMemorySubmissionDAO:
    """最小演示实现：提交对象按 ID 存放。"""

    def __init__(self) -> None:
        self._items: dict[str, Submission] = {}

    def add(self, submission: Submission) -> None:
        self._items[submission.id] = submission

    def find_by_id(self, submission_id: str) -> Submission | None:
        return self._items.get(submission_id)

    def save(self, submission: Submission) -> None:
        self._items[submission.id] = submission


class InMemoryScoreDAO:
    def __init__(self) -> None:
        self._items: dict[str, list[ScoreRecord]] = {}

    def find_by_task(self, task_id: str) -> list[ScoreRecord]:
        return list(self._items.get(task_id, []))

    def save(self, record: ScoreRecord) -> None:
        raise NotImplementedError("骨架：由实验四实现持久化")
