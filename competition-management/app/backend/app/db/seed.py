"""种子数据：首次启动时写入最小可运行数据集。"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import (
    DEFAULT_AI_MODEL_ID,
    RUBRIC_ITEMS,
    CompetitionState,
    EnrollmentStatus,
    NotificationStatus,
    ReviewTaskStatus,
    Role,
    SchoolReviewStatus,
    ScoreAuthority,
    SubmissionStatus,
    TeamMemberRole,
)
from app.core.security import hash_password
from app.models import (
    Announcement,
    BlobObject,
    Competition,
    Enrollment,
    Notification,
    PaperLibraryEvent,
    ProblemAttachment,
    ProblemSet,
    ReviewTask,
    RuleProfile,
    ScoreRecord,
    Submission,
    SubmissionVersion,
    Team,
    TeamMember,
    User,
)
from app.services import ai as ai_service
from app.services.rules import compute_total
from app.services.storage import get_storage

DEFAULT_PASSWORD = "Passw0rd!"

DEMO_RUNNING_COMPETITION_TITLE = "2026 数学建模实战演示赛（竞赛进行中）"

DEMO_REVIEW_COMPETITION_TITLE = "2026 数学建模校赛评审演示（AI 已分级）"

DEMO_SCHOOL_REVIEW_COMPETITION_TITLE = "2026 全国大学生数学建模校际选拔赛（含学校审核）"

DEMO_REGISTRATION_COMPETITION_TITLE = "2026 数学建模冬季邀请赛（报名组队中）"

SEED_USERS = [
    ("admin@example.edu", "赛事管理员", Role.ADMIN, "浙江树人学院"),
    ("teacher@example.edu", "李指导", Role.TEACHER, "浙江树人学院"),
    ("judge@example.edu", "王评审", Role.JUDGE, "外校评审中心"),
    ("judge2@example.edu", "赵教授", Role.JUDGE, "外部高校评审中心"),
    ("captain@example.edu", "张明", Role.CAPTAIN, "浙江树人学院"),
    ("member@example.edu", "李华", Role.MEMBER, "浙江树人学院"),
]


async def _attach_demo_file(
    session: AsyncSession,
    *,
    problem: ProblemSet,
    display_name: str,
    content: bytes,
    mime_type: str,
    uploaded_by: str | None,
) -> None:
    storage = get_storage()
    ext = Path(display_name).suffix.lower()
    storage_key = f"{uuid.uuid4().hex}{ext}"
    md5, size = await asyncio.to_thread(storage.put_bytes, storage_key, content)

    blob = (
        await session.execute(
            select(BlobObject).where(BlobObject.md5 == md5, BlobObject.size_bytes == size)
        )
    ).scalar_one_or_none()
    if blob is None:
        blob = BlobObject(
            md5=md5,
            size_bytes=size,
            storage_key=storage_key,
            original_name=display_name,
            mime_type=mime_type,
            ref_count=1,
        )
        session.add(blob)
        await session.flush()
    else:
        blob.ref_count += 1
        await asyncio.to_thread(storage.delete, storage_key)

    session.add(
        ProblemAttachment(
            problem_id=problem.id,
            blob_id=blob.id,
            display_name=display_name,
            file_size=size,
            mime_type=mime_type,
            uploaded_by=uploaded_by,
        )
    )


async def seed_demo_running_competition(session: AsyncSession) -> bool:
    """幂等写入一场处于 RUNNING 状态的演示赛事（含公告、赛题、附件与已审核队伍）。"""
    exists = (
        await session.execute(
            select(Competition).where(Competition.title == DEMO_RUNNING_COMPETITION_TITLE)
        )
    ).scalar_one_or_none()
    if exists is not None:
        return False

    rule = (
        await session.execute(select(RuleProfile).order_by(RuleProfile.created_at))
    ).scalars().first()
    if rule is None:
        rule = RuleProfile(
            name="校赛标准评分细则",
            version=1,
            rubric_json=json.dumps(
                {"items": RUBRIC_ITEMS, "trim_high": 0, "trim_low": 0}, ensure_ascii=False
            ),
            aggregation="MEAN",
        )
        session.add(rule)
        await session.flush()

    async def _user_by_email(email: str) -> User | None:
        return (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()

    admin = await _user_by_email("admin@example.edu")
    captain = await _user_by_email("captain@example.edu")
    member = await _user_by_email("member@example.edu")
    teacher = await _user_by_email("teacher@example.edu")

    now = datetime.now(UTC)
    comp = Competition(
        title=DEMO_RUNNING_COMPETITION_TITLE,
        edition="2026 春季演示",
        organizer="数学建模竞赛组委会",
        description="处于竞赛进行中状态的实战演示赛：已发布赛题与附件，可直接体验论文提交与后续评审流程。",
        state=CompetitionState.RUNNING.value,
        min_team_size=1,
        max_team_size=3,
        registration_opens_at=now - timedelta(days=10),
        registration_closes_at=now - timedelta(days=3),
        submission_opens_at=now - timedelta(days=1),
        submission_closes_at=now + timedelta(days=7),
        rule_profile_id=rule.id,
        created_by=admin.id if admin else None,
    )
    session.add(comp)
    await session.flush()

    session.add(
        Announcement(
            competition_id=comp.id,
            title="【开赛通知】2026 春季演示赛赛题已发布，请各参赛队按时提交论文",
            body=(
                "各位参赛同学与指导老师：\n\n"
                "本届实战演示赛已正式进入竞赛进行中（RUNNING）阶段，A、B 两道赛题及配套数据附件已上线。"
                "请各参赛队在提交截止时间前完成论文及支撑材料上传，并确认正式提交。"
            ),
            visible_to="ALL",
            is_withdrawn=False,
            published_by=admin.id if admin else None,
        )
    )

    prob_a = ProblemSet(
        competition_id=comp.id,
        code="A",
        title="城市共享单车动态调度优化模型",
        statement=(
            "针对城市早晚高峰期共享单车潮汐分布失衡问题，结合给定站点骑行需求示例数据，"
            "建立需求预测与调度路径联合优化模型，给出调度车数量、调度路线及运营成本分析。"
        ),
        is_published=True,
    )
    prob_b = ProblemSet(
        competition_id=comp.id,
        code="B",
        title="校园光伏微电网储能容量规划",
        statement=(
            "面向高校校园屋顶光伏与教学区负荷特性，构建风光储微电网规划与运行优化模型，"
            "在满足供电可靠性与削峰填谷要求的前提下最小化全生命周期成本。"
        ),
        is_published=True,
    )
    session.add_all([prob_a, prob_b])
    await session.flush()

    admin_id = admin.id if admin else None
    await _attach_demo_file(
        session,
        problem=prob_a,
        display_name="A题_城市共享单车动态调度优化赛题说明.md",
        content=(
            "# A 题：城市共享单车动态调度优化模型\n\n"
            "## 背景\n城市核心区地铁站与居民区之间存在显著潮汐骑行特征。\n\n"
            "## 问题要求\n"
            "1. 基于 `A题_站点骑行需求示例数据.csv` 分析各站点净流入/净流出规律；\n"
            "2. 建立多车场带容量约束的动态调度优化模型；\n"
            "3. 设计启发式或精确求解算法并给出灵敏度分析。\n"
        ).encode("utf-8"),
        mime_type="text/markdown",
        uploaded_by=admin_id,
    )
    await _attach_demo_file(
        session,
        problem=prob_a,
        display_name="A题_站点骑行需求示例数据.csv",
        content=(
            "station_id,station_name,hour,inflow,outflow,capacity,initial_bikes\n"
            "S01,地铁东站,08,42,118,60,48\n"
            "S02,科技园南门,08,135,29,80,18\n"
            "S03,学府路社区,08,18,96,50,42\n"
            "S04,中心图书馆,08,64,45,45,25\n"
            "S01,地铁东站,18,128,36,60,15\n"
            "S02,科技园南门,18,22,121,80,70\n"
        ).encode("utf-8"),
        mime_type="text/csv",
        uploaded_by=admin_id,
    )
    await _attach_demo_file(
        session,
        problem=prob_b,
        display_name="B题_光伏微电网储能规划赛题说明.md",
        content=(
            "# B 题：校园光伏微电网储能容量规划\n\n"
            "## 背景\n校园建筑屋顶分布式光伏出力具有波动性，需合理配置电化学储能。\n\n"
            "## 问题要求\n"
            "1. 刻画典型晴天/阴天光伏出力与教学区负荷曲线；\n"
            "2. 建立考虑电池衰减与分时电价的储能容量双层优化模型；\n"
            "3. 评估不同电价政策下的经济性与碳减排效益。\n"
        ).encode("utf-8"),
        mime_type="text/markdown",
        uploaded_by=admin_id,
    )

    team = Team(
        name="树人建模先锋队",
        school="浙江树人学院",
        competition_id=comp.id,
    )
    session.add(team)
    await session.flush()

    for u, role_in_team in (
        (captain, TeamMemberRole.CAPTAIN.value),
        (member, TeamMemberRole.MEMBER.value),
        (teacher, TeamMemberRole.ADVISOR.value),
    ):
        if u is not None:
            session.add(
                TeamMember(
                    team_id=team.id,
                    user_id=u.id,
                    role_in_team=role_in_team,
                )
            )

    session.add(
        Enrollment(
            competition_id=comp.id,
            team_id=team.id,
            status=EnrollmentStatus.APPROVED.value,
            review_comment="演示队伍资格审核已通过",
            reviewed_by=admin_id,
            reviewed_at=now,
        )
    )
    await session.flush()
    return True


async def seed_demo_school_review_competition(session: AsyncSession) -> bool:
    """幂等写入一场开启「提交前学校审核」的 72h 赛期演示赛，含 1 份待校审论文。"""
    exists = (
        await session.execute(
            select(Competition).where(Competition.title == DEMO_SCHOOL_REVIEW_COMPETITION_TITLE)
        )
    ).scalar_one_or_none()
    if exists is not None:
        return False

    rule = (
        await session.execute(select(RuleProfile).order_by(RuleProfile.created_at))
    ).scalars().first()
    users_by_email = {
        u.email: u
        for u in (
            await session.execute(
                select(User).where(
                    User.email.in_(
                        [
                            "admin@example.edu",
                            "teacher@example.edu",
                            "captain@example.edu",
                            "member@example.edu",
                        ]
                    )
                )
            )
        )
        .scalars()
        .all()
    }
    admin = users_by_email.get("admin@example.edu")
    teacher = users_by_email.get("teacher@example.edu")
    captain = users_by_email.get("captain@example.edu")
    member = users_by_email.get("member@example.edu")
    admin_id = admin.id if admin else None

    now = datetime.now(UTC)
    comp = Competition(
        title=DEMO_SCHOOL_REVIEW_COMPETITION_TITLE,
        edition="2026 校际联考 · 72h 集中赛期",
        organizer="浙江树人学院数理建模竞赛组委会",
        description=(
            "面向校内与省内兄弟高校开放的 72 小时集中数学建模选拔赛。"
            "赛题强调「匿名盲审 + 名额比例划线 + 边界复审」全链条规范，"
            "所有参赛队在正式提交锁窗前须先经过本校指导教师/校审员完成脱敏与格式审核。"
        ),
        state=CompetitionState.SUBMISSION_OPEN.value,
        registration_opens_at=now - timedelta(days=10),
        registration_closes_at=now - timedelta(days=3),
        submission_opens_at=now - timedelta(hours=16),
        submission_closes_at=now + timedelta(hours=56),
        min_team_size=1,
        max_team_size=3,
        require_school_review=True,
        rule_profile_id=rule.id if rule else None,
        created_by=admin_id,
    )
    session.add(comp)
    await session.flush()

    prob_a = ProblemSet(
        competition_id=comp.id,
        code="A",
        title="城市新能源汽车充电网络时空调度与排队优化",
        statement=(
            "针对早晚高峰城市快充站排队拥堵与电网负荷峰谷差问题，结合行程链与电网分时电价，"
            "构建随机用户均衡与多目标动态定价调度模型。"
        ),
        is_published=True,
    )
    prob_b = ProblemSet(
        competition_id=comp.id,
        code="B",
        title="复杂山地光伏电站微气候发电功率短期预测建模",
        statement=(
            "基于山地气象站时序观测与卫星云图特征，建立融合物理辐照衰减机理与机器学习残差修正的"
            "短期光伏出力区间预测模型。"
        ),
        is_published=True,
    )
    session.add_all([prob_a, prob_b])
    await session.flush()

    await _attach_demo_file(
        session,
        problem=prob_a,
        display_name="A题_新能源汽车充电站负荷数据集.csv",
        content=(
            "station_id,fast_piles,peak_queue_min,tariff_yuan\n"
            "ST01,16,38,1.45\n"
            "ST02,12,52,1.38\n"
            "ST03,24,19,1.52\n"
        ).encode("utf-8"),
        mime_type="text/csv",
        uploaded_by=admin_id,
    )
    await _attach_demo_file(
        session,
        problem=prob_b,
        display_name="B题_山地光伏微气候观测说明.md",
        content=(
            "# B 题：山地光伏微气候发电预测\n\n"
            "1. 给出云团遮挡突变下的辐照度降阶建模方案；\n"
            "2. 量化 15 分钟步长置信区间覆盖率（PICP）与误差分布。\n"
        ).encode("utf-8"),
        mime_type="text/markdown",
        uploaded_by=admin_id,
    )

    team = Team(
        name="树人求索建模队",
        school="浙江树人学院",
        competition_id=comp.id,
    )
    session.add(team)
    await session.flush()

    for u, role_in_team in (
        (captain, TeamMemberRole.CAPTAIN.value),
        (member, TeamMemberRole.MEMBER.value),
        (teacher, TeamMemberRole.ADVISOR.value),
    ):
        if u is not None:
            session.add(
                TeamMember(
                    team_id=team.id,
                    user_id=u.id,
                    role_in_team=role_in_team,
                )
            )

    enr = Enrollment(
        competition_id=comp.id,
        team_id=team.id,
        status=EnrollmentStatus.APPROVED.value,
        review_comment="校级选拔赛资格核验通过",
        reviewed_by=admin_id,
        reviewed_at=now - timedelta(days=2),
    )
    session.add(enr)
    await session.flush()

    sub = Submission(
        enrollment_id=enr.id,
        status=SubmissionStatus.DRAFT.value,
    )
    session.add(sub)
    await session.flush()

    blob = await _store_demo_blob(
        session,
        display_name="A题_新能源汽车充电调度模型_v1.md",
        content=(
            "# 城市新能源汽车充电网络时空协同调度模型\n\n"
            "## 摘要\n"
            "本文针对快充站排队拥堵与峰谷负荷失衡问题，建立基于时间窗约束与分时电价引导的"
            "双层动态调度模型，并利用改进 NSGA-II 求解帕累托前沿。\n\n"
            "## 1. 问题重述与模型假设\n"
            "假设车主对排队等待成本与电价变化具有有限理性响应...\n\n"
            "## 2. 灵敏度分析与误差检验\n"
            "验证参数扰动 ±10% 下系统平均排队时长仍降低 23.4%。\n"
        ).encode("utf-8"),
        mime_type="text/markdown",
    )
    ver = SubmissionVersion(
        submission_id=sub.id,
        version_no=1,
        blob_id=blob.id,
        note="已完成全稿脱敏检查（无校名/姓名），提交学校初审",
        uploaded_by=captain.id if captain else admin_id,
    )
    session.add(ver)
    await session.flush()

    sub.current_version_id = ver.id
    sub.school_review_status = SchoolReviewStatus.PENDING.value
    sub.school_reviewed_version_id = ver.id
    sub.school_review_requested_at = now - timedelta(hours=1)
    await session.flush()
    return True


async def _store_demo_blob(
    session: AsyncSession,
    *,
    display_name: str,
    content: bytes,
    mime_type: str,
) -> BlobObject:
    """把作品正文写进存储并登记 BlobObject（内容相同则复用同一 blob）。"""
    storage = get_storage()
    ext = Path(display_name).suffix.lower()
    storage_key = f"{uuid.uuid4().hex}{ext}"
    md5, size = await asyncio.to_thread(storage.put_bytes, storage_key, content)

    blob = (
        await session.execute(
            select(BlobObject).where(BlobObject.md5 == md5, BlobObject.size_bytes == size)
        )
    ).scalar_one_or_none()
    if blob is not None:
        blob.ref_count += 1
        await asyncio.to_thread(storage.delete, storage_key)
        return blob

    blob = BlobObject(
        md5=md5,
        size_bytes=size,
        storage_key=storage_key,
        original_name=display_name,
        mime_type=mime_type,
        ref_count=1,
    )
    session.add(blob)
    await session.flush()
    return blob


# 演示作品：质量梯度刻意拉开，让 L1 粗筛与 L2 深评都能落到不同分支。
# \f 是分页符，L1 用它估算页数（真实 PDF 抽取文本时也会带上）。
_DEMO_PAPER_1 = (
    "# A 题：城市共享单车动态调度优化模型\n\n"
    "一、摘要\n"
    "本文围绕城市核心区共享单车早晚高峰潮汐失衡问题，构建「需求预测—调度优化—效果检验」三段式模型。"
    "首先以站点小时级净流入序列为基础，采用带外生变量的季节性差分自回归模型刻画需求波动；"
    "其次建立以缺车缺桩惩罚与调度成本之和最小为目标的多车场带容量约束车辆路径模型；"
    "最后设计自适应大邻域搜索算法求解，并用滚动时域策略处理动态需求。"
    "以某市 126 个站点实测数据为例，模型将高峰时段缺车率由 18.6% 降至 6.3%，调度总里程仅增加 9.4%。\n\f\n"
    "二、问题重述\n"
    "题目给出站点编号、时刻、流入量、流出量与容量等字段的示例数据，要求完成三项任务："
    "其一，识别各站点净流入的时空规律；其二，建立调度车数量与路线联合优化模型；其三，给出算法与灵敏度分析。\n\f\n"
    "三、问题分析\n"
    "潮汐现象本质上是通勤需求在空间上的集中释放。若仅做静态调度，难以覆盖早高峰的急剧变化，"
    "因此必须引入短时需求预测，并让调度决策随预测滚动更新。\n\n"
    "四、模型假设\n"
    "假设一：调度车匀速行驶，路段行程时间由距离与平均车速决定；"
    "假设二：站点容量在调度周期内保持不变；"
    "假设三：用户到达服从非齐次泊松过程，其强度由预测模型给出。\n\n"
    "五、符号说明\n"
    "记站点集合为 $S$，调度车集合为 $V$，时段集合为 $T$；"
    "站点 $i$ 在时段 $t$ 的需求记为 $d_{i,t}$，初始车辆数为 $q_{i,0}$，容量为 $C_i$。\n\f\n"
    "六、模型建立\n"
    "站点动态平衡方程可写为 $q_{i,t+1}=q_{i,t}+in_{i,t}-out_{i,t}+x_{i,t}$，其中 $x_{i,t}$ 为调度净调入量。\n"
    "目标函数为 $\\min Z=\\sum_t\\sum_i(\\alpha\\max(0,d_{i,t}-q_{i,t})+\\beta\\max(0,q_{i,t}-C_i))+\\gamma\\sum_v\\sum_{(i,j)}c_{ij}y_{ijv}$。\n"
    "约束包括车辆容量约束、路径连续性约束与调度量非负约束。\n\n"
    "七、模型求解\n"
    "将问题分解为预测层与调度层：预测层输出未来两小时的分时需求；"
    "调度层以自适应大邻域搜索求解带时间窗的车辆路径问题，破坏算子采用随机移除与最差移除混合策略，修复算子采用贪婪插入。\n\n"
    "八、模型检验\n"
    "在历史数据上回放一周。图1 给出各站点高峰净流入的热力分布，图2 为算法收敛曲线，目标值在第 240 次迭代后趋于稳定。"
    "灵敏度分析显示，调度车由 4 辆增至 6 辆时缺车率下降趋缓，边际收益递减明显。\n\n"
    "九、模型评价\n"
    "模型优点在于预测与优化耦合、可滚动更新；不足是未考虑用户骑行偏好与天气突变，后续可引入强化学习实现在线调度。\n\n"
    "十、参考文献\n"
    "[1] 姜启源. 数学模型. 北京: 高等教育出版社, 2018.\n"
    "[2] Ropke S, Pisinger D. An adaptive large neighborhood search heuristic for the pickup and delivery problem with time windows. Transportation Science, 2006.\n"
)

_DEMO_PAPER_2 = (
    "# A 题：共享单车潮汐调度模型\n\n"
    "一、摘要\n"
    "本文建立需求预测与调度优化两阶段模型。预测阶段使用梯度提升树，以历史同期流入流出、天气与节假日为特征；"
    "优化阶段以缺车惩罚最小为目标，采用遗传算法给出调度方案。算例表明方案可降低高峰缺车率约十个百分点。\n\f\n"
    "二、问题重述\n"
    "结合示例数据，分析站点净流入规律，给出调度车数量与路线，并讨论运营成本。\n\f\n"
    "三、模型假设\n"
    "假设调度周期内站点容量不变，调度车速度恒定，用户到达强度由预测值给出。\n\n"
    "四、模型建立\n"
    "需求预测采用梯度提升树，损失函数为 $L=\\sum_i(y_i-\\hat y_i)^2$。\n"
    "优化模型为 $\\min \\sum_i w_i u_i + \\lambda \\sum_{v}\\sum_{(i,j)} c_{ij} y_{ijv}$，"
    "其中缺车量满足 $u_i \\ge d_i - q_i$ 且 $u_i \\ge 0$。\n"
    "调度量守恒约束为 $\\sum_j x_{ij} = \\sum_j x_{ji}$。\n\f\n"
    "五、模型求解\n"
    "遗传算法种群规模取 80，交叉概率 0.85，变异概率 0.1，迭代 300 代后目标值稳定。\n\n"
    "六、结果分析\n"
    "与人工经验调度相比，模型方案在早高峰缺车率与调度里程两项指标上均有改善，"
    "但预测误差在雨天偏大，说明外生变量刻画仍不充分。\n"
)

_DEMO_PAPER_3 = (
    "# A 题：共享单车调度优化\n\n"
    "一、摘要\n"
    "本文用时间序列方法预测站点需求，并建立整数规划模型安排调度路线，给出一个可执行的调度方案。\n\n"
    "二、问题重述\n"
    "根据站点骑行数据，分析潮汐规律，建立调度模型并求解。\n\n"
    "三、模型建立\n"
    "以缺车量最小为目标：$\\min \\sum_i u_i$，约束为 $u_i \\ge d_i - q_i$，$u_i \\ge 0$。"
    "调度车路径用 0-1 变量 $y_{ij}$ 表示，满足流量守恒 $\\sum_j y_{ij}=\\sum_j y_{ji}$。\n\n"
    "四、模型求解\n"
    "用贪心算法逐时段插入调度任务，得到图1 所示的调度路线示意，总里程约 63 公里。"
    "求解结果未做灵敏度分析，参数取值主要来自经验。\n"
)

_DEMO_PAPER_4 = (
    "# 共享单车调度的一点想法\n\n"
    "一、摘要\n"
    "我们用线性回归预测站点需求，再用贪心策略安排调度车辆，在某天的数据上跑了一遍，效果还可以，"
    "高峰时段缺车情况比不调度时有所缓解。整体思路比较简单，先把需求估出来，再按缺口从最近的站点调车。\n\n"
    "二、模型建立\n"
    "假设需求随时间线性变化，记 $d=a+b\\cdot t$，其中系数由最小二乘拟合得到。"
    "调度时按预测缺口从大到小排序，依次由最近的空闲车辆补足，直到车辆用尽或缺口填平。"
    "该策略没有考虑车辆容量的耦合约束，也没有讨论多车协同时的路径冲突问题，"
    "实际执行时需要人工再调整一次顺序。\n"
)

_DEMO_PAPER_6 = (
    "# 我们的思路\n\n"
    "一、摘要\n"
    "本文用线性回归预测共享单车需求，并用贪心算法安排调度路线，得到初步结果。\n"
)


async def _assess_demo_review_competition(session: AsyncSession, comp: Competition) -> None:
    """对演示赛事的作品补跑 AI 预评级与确定性分流（幂等，可在已有库上补数据）。"""
    admin = (
        await session.execute(select(User).where(User.email == "admin@example.edu"))
    ).scalar_one_or_none()
    judge1 = (
        await session.execute(select(User).where(User.email == "judge@example.edu"))
    ).scalar_one_or_none()
    actor = admin or judge1
    if actor is None:
        return

    rows = (
        await session.execute(
            select(Submission.current_version_id)
            .join(Enrollment, Submission.enrollment_id == Enrollment.id)
            .where(
                Enrollment.competition_id == comp.id,
                Submission.current_version_id.is_not(None),
            )
        )
    ).scalars().all()
    # 演示数据固定用离线启发式：种子每次启动都会幂等补跑，不能因为本地切了真实模型
    # 就让启动过程去调 LLM（慢且结果不确定）；管理端在页面上手动发起预评级时才会用当前模型。
    seed_provider = ai_service.HeuristicProvider(DEFAULT_AI_MODEL_ID)
    for version_id in rows:
        try:
            await ai_service.assess_version(
                session, version_id, comp, actor, provider=seed_provider
            )
        except LookupError:
            continue
    await session.commit()

    await ai_service.evaluate_escalations(session, comp, actor)
    await session.flush()


async def seed_demo_review_competition(session: AsyncSession) -> bool:
    """幂等写入一场「评审中」的演示赛事：作品已提交、AI 预评级已跑完、部分已人工评分。

    数据刻意覆盖 AI 分级的各个分支：
    - 规范论文：L1 未发现风险 → 跳过 L2（无 AI 参考分）；
    - 缺图/结构薄弱/页数异常的论文：命中风险 → 进入 L2 深评，参考分拉开梯度；
    - PDF 与超短文本：L1 标 OCR_REQUIRED / UNUSUAL_LENGTH，转人工核实。
    随后写入专家评分并跑一遍确定性分流，管理端可直接看到复审触发队列。
    """
    exists = (
        await session.execute(
            select(Competition).where(Competition.title == DEMO_REVIEW_COMPETITION_TITLE)
        )
    ).scalar_one_or_none()
    if exists is not None:
        # 老库或上次启动中断时，作品可能已建但 AI 结果缺失，这里补齐后再返回
        await _assess_demo_review_competition(session, exists)
        return False

    rule = (
        await session.execute(select(RuleProfile).order_by(RuleProfile.created_at))
    ).scalars().first()
    if rule is None:
        rule = RuleProfile(
            name="校赛标准评分细则",
            version=1,
            rubric_json=json.dumps(
                {"items": RUBRIC_ITEMS, "trim_high": 0, "trim_low": 0}, ensure_ascii=False
            ),
            aggregation="MEAN",
        )
        session.add(rule)
        await session.flush()

    async def _user_by_email(email: str) -> User | None:
        return (
            await session.execute(select(User).where(User.email == email))
        ).scalar_one_or_none()

    admin = await _user_by_email("admin@example.edu")
    judge1 = await _user_by_email("judge@example.edu")
    judge2 = await _user_by_email("judge2@example.edu")
    captain = await _user_by_email("captain@example.edu")
    reviewers = {
        "judge@example.edu": judge1,
        "judge2@example.edu": judge2,
    }

    now = datetime.now(UTC)
    comp = Competition(
        title=DEMO_REVIEW_COMPETITION_TITLE,
        edition="2026 秋季校赛",
        organizer="数学建模竞赛组委会",
        description=(
            "评审阶段的演示赛事：6 份作品已提交并完成 AI 预评级（L1 粗筛与 L2 深评都有落点，"
            "另有 PDF 与超短文本被标记为需人工核实），其中 5 份已由两位专家打分、1 份待评审，"
            "复审队列里已有确定性规则触发的记录。"
        ),
        state=CompetitionState.REVIEWING.value,
        min_team_size=1,
        max_team_size=3,
        registration_opens_at=now - timedelta(days=30),
        registration_closes_at=now - timedelta(days=20),
        submission_opens_at=now - timedelta(days=18),
        submission_closes_at=now - timedelta(days=2),
        review_closes_at=now + timedelta(days=5),
        rule_profile_id=rule.id,
        created_by=admin.id if admin else None,
    )
    session.add(comp)
    await session.flush()

    session.add(
        ProblemSet(
            competition_id=comp.id,
            code="A",
            title="城市共享单车动态调度优化模型",
            statement=(
                "针对城市早晚高峰共享单车潮汐分布失衡问题，结合站点骑行需求示例数据，"
                "建立需求预测与调度路径联合优化模型，给出调度车数量、调度路线及运营成本分析。"
            ),
            is_published=True,
        )
    )
    await session.flush()

    # 作品清单：team / 文件名 / 正文 / 是否 PDF / 专家评分（维度分 + 评语）
    papers: list[dict[str, object]] = [
        {
            "team": "高维数学队",
            "school": "浙江树人学院",
            "file": "A题_共享单车调度_高维数学队.md",
            "mime": "text/markdown",
            "content": _DEMO_PAPER_1,
            "reviews": [
                ("judge@example.edu", {"modeling": 92, "solving": 91, "writing": 90},
                 "结构完整，模型与求解一一对应，检验部分扎实，同意推荐一等奖。"),
                ("judge2@example.edu", {"modeling": 91, "solving": 90, "writing": 88},
                 "摘要信息量大，灵敏度分析到位，可作为优秀范例。"),
            ],
        },
        {
            "team": "数据蜜蜂队",
            "school": "浙江树人学院",
            "file": "A题_共享单车调度_数据蜜蜂队.md",
            "mime": "text/markdown",
            "content": _DEMO_PAPER_2,
            "reviews": [
                ("judge@example.edu", {"modeling": 88, "solving": 86, "writing": 84},
                 "模型框架合理，遗传算法参数交代清楚，但缺少图表支撑。"),
                ("judge2@example.edu", {"modeling": 84, "solving": 82, "writing": 80},
                 "预测部分偏简，结果分析略浅，给分相对保守。"),
            ],
        },
        {
            "team": "拓扑小分队",
            "school": "浙江树人学院",
            "file": "A题_共享单车调度_拓扑小分队.md",
            "mime": "text/markdown",
            "content": _DEMO_PAPER_3,
            "reviews": [
                ("judge@example.edu", {"modeling": 82, "solving": 76, "writing": 74},
                 "模型建立完整，求解以贪心为主，未做灵敏度分析，深度有限。"),
                ("judge2@example.edu", {"modeling": 62, "solving": 58, "writing": 56},
                 "多处结论缺少推导过程，模型与结果之间衔接不足，分数下调。"),
            ],
        },
        {
            "team": "统计建模队",
            "school": "浙江树人学院",
            "file": "A题_共享单车调度_统计建模队.pdf",
            "mime": "application/pdf",
            "content": b"%PDF-1.4\n% demo submission paper (text layer omitted)\n%%EOF\n",
            "reviews": [
                ("judge@example.edu", {"modeling": 86, "solving": 84, "writing": 82},
                 "PDF 排版规范，结论清楚，公式推导完整。"),
                ("judge2@example.edu", {"modeling": 84, "solving": 82, "writing": 80},
                 "整体工作量充分，建议补充数据来源说明。"),
            ],
        },
        {
            "team": "矩阵引擎队",
            "school": "浙江树人学院",
            "file": "A题_共享单车调度_矩阵引擎队.md",
            "mime": "text/markdown",
            "content": _DEMO_PAPER_4,
            "reviews": [
                ("judge@example.edu", {"modeling": 56, "solving": 50, "writing": 48},
                 "已确认存在章节缺失风险，公式与图表明显不足，建议规范审查。"),
                ("judge2@example.edu", {"modeling": 50, "solving": 46, "writing": 44},
                 "论述过简，缺少模型检验环节。"),
            ],
        },
        {
            "team": "青云直上队",
            "school": "浙江树人学院",
            "file": "A题_共享单车调度_青云直上队.md",
            "mime": "text/markdown",
            "content": _DEMO_PAPER_6,
            "reviews": [],
        },
    ]

    for paper in papers:
        team = Team(
            name=str(paper["team"]),
            school=str(paper["school"]),
            competition_id=comp.id,
        )
        session.add(team)
        await session.flush()

        if captain is not None:
            session.add(
                TeamMember(team_id=team.id, user_id=captain.id, role_in_team=TeamMemberRole.CAPTAIN.value)
            )

        enrollment = Enrollment(
            competition_id=comp.id,
            team_id=team.id,
            status=EnrollmentStatus.APPROVED.value,
            review_comment="演示队伍资格审核已通过",
            reviewed_by=admin.id if admin else None,
            reviewed_at=now,
        )
        session.add(enrollment)
        await session.flush()

        blob = await _store_demo_blob(
            session,
            display_name=str(paper["file"]),
            content=str(paper["content"]).encode("utf-8")
            if isinstance(paper["content"], str)
            else paper["content"],
            mime_type=str(paper["mime"]),
        )

        submission = Submission(
            enrollment_id=enrollment.id,
            status=SubmissionStatus.SUBMITTED.value,
            submitted_at=now - timedelta(days=2),
        )
        session.add(submission)
        await session.flush()

        version = SubmissionVersion(
            submission_id=submission.id,
            version_no=1,
            blob_id=blob.id,
            note="演示作品终稿",
            uploaded_by=captain.id if captain else None,
        )
        session.add(version)
        await session.flush()
        submission.current_version_id = version.id

        reviews: list[tuple[str, dict[str, int], str]] = list(paper["reviews"])  # type: ignore[arg-type]
        if not reviews:
            # 未评分的作品也要有任务，专家端才能看到「待评审 + AI 风险提示」
            for reviewer in reviewers.values():
                if reviewer is None:
                    continue
                session.add(
                    ReviewTask(
                        competition_id=comp.id,
                        submission_id=submission.id,
                        reviewer_id=reviewer.id,
                        status=ReviewTaskStatus.ASSIGNED.value,
                        due_at=now + timedelta(days=3),
                        material_ref=uuid.uuid4().hex,
                    )
                )

        for email, dims, comment in reviews:
            reviewer = reviewers.get(email)
            if reviewer is None:
                continue
            task = ReviewTask(
                competition_id=comp.id,
                submission_id=submission.id,
                reviewer_id=reviewer.id,
                status=ReviewTaskStatus.SUBMITTED.value,
                due_at=now + timedelta(days=3),
                material_ref=uuid.uuid4().hex,
            )
            session.add(task)
            await session.flush()
            session.add(
                ScoreRecord(
                    task_id=task.id,
                    reviewer_id=reviewer.id,
                    dimension_json=json.dumps(dims, ensure_ascii=False),
                    total_score=compute_total({k: float(v) for k, v in dims.items()}, RUBRIC_ITEMS),
                    comment=comment,
                    authority=ScoreAuthority.HUMAN.value,
                    is_final=True,
                )
            )

    # 先落库再跑 AI 与分流：分流引擎命中唯一约束时会 rollback，
    # 未提交的种子数据会被一并回滚，所以这里必须先 commit。
    await session.commit()

    await _assess_demo_review_competition(session, comp)
    return True


async def seed_demo_registration_competition(session: AsyncSession) -> bool:
    """幂等写入一场报名开放（REGISTRATION_OPEN）的演示赛，报名窗口覆盖当前时间。

    用于体验报名组队主链路：队长建队 → 邀请码入队 → 提交报名 → 资格审核。
    """
    exists = (
        await session.execute(
            select(Competition).where(Competition.title == DEMO_REGISTRATION_COMPETITION_TITLE)
        )
    ).scalar_one_or_none()
    if exists is not None:
        return False

    rule = (
        await session.execute(select(RuleProfile).order_by(RuleProfile.created_at))
    ).scalars().first()
    if rule is None:
        rule = RuleProfile(
            name="校赛标准评分细则",
            version=1,
            rubric_json=json.dumps(
                {"items": RUBRIC_ITEMS, "trim_high": 0, "trim_low": 0}, ensure_ascii=False
            ),
            aggregation="MEAN",
        )
        session.add(rule)
        await session.flush()

    admin = (
        await session.execute(select(User).where(User.email == "admin@example.edu"))
    ).scalar_one_or_none()

    now = datetime.now(UTC)
    comp = Competition(
        title=DEMO_REGISTRATION_COMPETITION_TITLE,
        edition="2026 冬季",
        organizer="数学建模竞赛组委会",
        description=(
            "处于报名开放状态的演示赛：报名窗口覆盖当前时间，"
            "可直接体验创建队伍、邀请码组队与报名资格审核。赛题将于竞赛开始阶段发布。"
        ),
        state=CompetitionState.REGISTRATION_OPEN.value,
        min_team_size=2,
        max_team_size=3,
        registration_opens_at=now - timedelta(days=2),
        registration_closes_at=now + timedelta(days=10),
        submission_opens_at=now + timedelta(days=12),
        submission_closes_at=now + timedelta(days=15),
        rule_profile_id=rule.id,
        created_by=admin.id if admin else None,
    )
    session.add(comp)
    await session.flush()

    session.add(
        Announcement(
            competition_id=comp.id,
            title="【报名通知】2026 冬季邀请赛报名通道已开启，请组队报名",
            body=(
                "各位参赛同学：\n\n"
                "本届冬季邀请赛已开放报名。每队 2–3 人，由队长创建队伍后凭邀请码邀请队员，"
                "组队完成后请在报名截止前提交报名，等待资格审核。"
            ),
            visible_to="ALL",
            is_withdrawn=False,
            published_by=admin.id if admin else None,
        )
    )
    await session.flush()
    return True


async def seed_event_demo_submissions(session: AsyncSession) -> int:
    """为最近的论文库评级赛事（2027 年校预赛6月）幂等写入示例学生提交。

    让教师端 / 专家端一打开就有真实可看、可评的已提交论文：
    3 篇已正式提交（已通过学校审核），1 篇待学校审核（演示教师校审动作）。
    """
    event = (
        await session.execute(
            select(PaperLibraryEvent).order_by(
                PaperLibraryEvent.year.asc(), PaperLibraryEvent.sort_order.asc()
            )
        )
    ).scalars().first()
    if event is None or not event.competition_id:
        return 0
    comp = await session.get(Competition, event.competition_id)
    if comp is None:
        return 0
    exists = (
        await session.execute(
            select(func.count())
            .select_from(Submission)
            .join(Enrollment, Submission.enrollment_id == Enrollment.id)
            .where(Enrollment.competition_id == comp.id)
        )
    ).scalar_one()
    if int(exists) > 0:
        return 0

    admin = (
        await session.execute(select(User).where(User.email == "admin@example.edu"))
    ).scalar_one_or_none()
    teacher = (
        await session.execute(select(User).where(User.email == "teacher@example.edu"))
    ).scalar_one_or_none()
    captain = (
        await session.execute(select(User).where(User.email == "captain@example.edu"))
    ).scalar_one_or_none()
    member = (
        await session.execute(select(User).where(User.email == "member@example.edu"))
    ).scalar_one_or_none()

    now = datetime.now(UTC)
    samples: list[dict[str, object]] = [
        {
            "team": "校预赛·潮汐调度队",
            "school": "浙江树人学院",
            "file": "A题_城市共享单车动态调度优化模型.md",
            "content": _DEMO_PAPER_1,
            "submit": True,
            "owner": captain,
        },
        {
            "team": "校预赛·预测建模队",
            "school": "浙江树人学院",
            "file": "A题_共享单车潮汐调度模型.md",
            "content": _DEMO_PAPER_2,
            "submit": True,
            "owner": member,
        },
        {
            "team": "校预赛·综合评价队",
            "school": "浙江树人学院",
            "file": "A题_共享单车调度优化.md",
            "content": _DEMO_PAPER_3,
            "submit": True,
            "owner": captain,
        },
        {
            "team": "校预赛·待校审队",
            "school": "浙江树人学院",
            "file": "A题_共享单车调度_待校审稿.md",
            "content": _DEMO_PAPER_1,
            "submit": False,
            "owner": captain,
        },
    ]

    for index, item in enumerate(samples):
        team = Team(
            name=str(item["team"]),
            school=str(item["school"]),
            competition_id=comp.id,
        )
        session.add(team)
        await session.flush()
        owner: User | None = item["owner"] if isinstance(item["owner"], User) else None
        if owner is not None:
            session.add(
                TeamMember(
                    team_id=team.id,
                    user_id=owner.id,
                    role_in_team=(
                        TeamMemberRole.CAPTAIN.value
                        if index in (0, 2, 3)
                        else TeamMemberRole.MEMBER.value
                    ),
                )
            )
        enrollment = Enrollment(
            competition_id=comp.id,
            team_id=team.id,
            status=EnrollmentStatus.APPROVED.value,
            review_comment="论文库评级赛事自动通过报名",
            reviewed_by=admin.id if admin else None,
            reviewed_at=now - timedelta(days=3),
        )
        session.add(enrollment)
        await session.flush()

        # 末尾附赛事示例标记，避免与旧演示赛论文共用同一 blob 导致原始文件名串用
        content = str(item["content"]) + f"\n\n<!-- paper-library-event-demo-{index} -->"
        blob = await _store_demo_blob(
            session,
            display_name=str(item["file"]),
            content=content.encode("utf-8"),
            mime_type="text/markdown",
        )
        submit = bool(item["submit"])
        submission = Submission(
            enrollment_id=enrollment.id,
            status=(
                SubmissionStatus.SUBMITTED.value if submit else SubmissionStatus.DRAFT.value
            ),
            submitted_at=now - timedelta(hours=6) if submit else None,
            school_review_status=(
                SchoolReviewStatus.APPROVED.value
                if submit
                else SchoolReviewStatus.PENDING.value
            ),
            school_review_comment=(
                "格式规范、已核查无校名与队员信息泄密，准予提交。" if submit else None
            ),
            school_reviewed_by=teacher.id if (submit and teacher) else None,
            school_reviewed_at=now - timedelta(days=1) if submit else None,
            school_review_requested_at=now - timedelta(days=2),
        )
        session.add(submission)
        await session.flush()

        version = SubmissionVersion(
            submission_id=submission.id,
            version_no=1,
            blob_id=blob.id,
            note="论文库赛事示例论文",
            uploaded_by=owner.id if owner else (admin.id if admin else None),
            parse_status="PARSED",
            parse_method="text",
            parsed_text=content,
        )
        session.add(version)
        await session.flush()
        submission.current_version_id = version.id
        # 记录送审/已审核的版本号（正式提交示例：校审通过即当前版本；待审示例：送审版本）
        submission.school_reviewed_version_id = version.id

    await session.flush()
    return len(samples)


async def seed_if_empty(session: AsyncSession) -> dict[str, int]:
    created = {"users": 0, "competitions": 0, "rules": 0}

    for email, name, role, school in SEED_USERS:
        exists = (await session.execute(select(User).where(User.email == email))).scalar_one_or_none()
        if exists:
            continue
        session.add(
            User(
                email=email,
                name=name,
                role=role.value,
                school=school,
                password_hash=hash_password(DEFAULT_PASSWORD),
            )
        )
        created["users"] += 1
    await session.flush()

    rule_count = (await session.execute(select(func.count()).select_from(RuleProfile))).scalar_one()
    rule: RuleProfile | None = None
    if rule_count == 0:
        rule = RuleProfile(
            name="校赛标准评分细则",
            version=1,
            rubric_json=json.dumps(
                {"items": RUBRIC_ITEMS, "trim_high": 0, "trim_low": 0}, ensure_ascii=False
            ),
            aggregation="MEAN",
        )
        session.add(rule)
        created["rules"] += 1
        await session.flush()
    else:
        rule = (await session.execute(select(RuleProfile).order_by(RuleProfile.created_at))).scalars().first()

    comp_count = (await session.execute(select(func.count()).select_from(Competition))).scalar_one()
    if comp_count == 0:
        admin = (
            await session.execute(select(User).where(User.email == SEED_USERS[0][0]))
        ).scalar_one()
        comp = Competition(
            title="2026 年浙江树人学院数学建模竞赛",
            edition="2026 秋季",
            organizer="教务处",
            description="示例赛事，用于验证赛事主链路。",
            state=CompetitionState.REGISTRATION_OPEN.value,
            min_team_size=2,
            max_team_size=3,
            rule_profile_id=rule.id if rule else None,
            created_by=admin.id,
        )
        session.add(comp)
        created["competitions"] += 1
        await session.flush()

    if await seed_demo_running_competition(session):
        created["competitions"] += 1

    if await seed_demo_review_competition(session):
        created["competitions"] += 1

    if await seed_demo_school_review_competition(session):
        created["competitions"] += 1

    if await seed_demo_registration_competition(session):
        created["competitions"] += 1

    await seed_demo_notifications(session)

    # 论文库：2027 年起每年的 5 类赛事档案（幂等，独立于赛事业务表）
    from app.services.paper_library import seed_paper_library_events

    created["paper_library_events"] = await seed_paper_library_events(session)
    created["event_demo_submissions"] = await seed_event_demo_submissions(session)

    await session.flush()
    return created


DEMO_NOTIFICATION_TITLE = "【开赛提醒】演示赛赛题已开放下载，请按时提交论文"


async def seed_demo_notifications(session: AsyncSession) -> int:
    """幂等为演示队伍成员补齐站内演示通知（兼容既有数据库升级）。"""
    comp = (
        await session.execute(
            select(Competition).where(Competition.title == DEMO_RUNNING_COMPETITION_TITLE)
        )
    ).scalar_one_or_none()
    if comp is None:
        return 0

    users = (
        await session.execute(
            select(User).where(
                User.email.in_(
                    ["captain@example.edu", "member@example.edu", "teacher@example.edu"]
                )
            )
        )
    ).scalars().all()

    inserted = 0
    for u in users:
        exists = (
            await session.execute(
                select(Notification.id).where(
                    Notification.competition_id == comp.id,
                    Notification.recipient_id == u.id,
                    Notification.title == DEMO_NOTIFICATION_TITLE,
                )
            )
        ).scalar_one_or_none()
        if exists is not None:
            continue
        session.add(
            Notification(
                competition_id=comp.id,
                recipient_id=u.id,
                target_role=None,
                title=DEMO_NOTIFICATION_TITLE,
                body=(
                    "「树人建模先锋队」的报名资格已通过审核！\n\n"
                    "当前《2026 数学建模实战演示赛（竞赛进行中）》已开放 A、B 两道赛题及数据附件下载，"
                    "您可直接进入赛事详情页下载赛题说明与示例数据，并上传提交论文。"
                ),
                status=NotificationStatus.SENT.value,
                channel="IN_APP",
            )
        )
        inserted += 1
    await session.flush()
    return inserted
