import { useEffect, useMemo, useState } from 'react'
import { InboxOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  Alert,
  App,
  Button,
  Card,
  Drawer,
  Empty,
  Input,
  Modal,
  Select,
  Space,
  Spin,
  Statistic,
  Table,
  Tag,
  Tooltip,
  Typography,
  Upload,
} from 'antd'
import type { ColumnsType } from 'antd/es/table'

import {
  api,
  type AIRiskFlagsOut,
  type PaperLibraryBatchResult,
  type PaperLibraryPaper,
  type ReviewTask,
} from '../api/client'
import { useAuth } from '../components/AuthContext'
import {
  PaperDetailContent,
  formatTime,
  gradeColor,
  parseStatusTag,
} from '../components/PaperAssessmentDetail'
import {
  AI_REVIEW_STATUS_LABEL,
  AI_RISK_STATUS_LABEL,
  EVALUATION_LEVEL_LABEL,
  RISK_FLAG_CODE_LABEL,
  TASK_LABEL,
} from '../lib/labels'

const { Dragger } = Upload

function aiProviderLabel(provider: string): string {
  switch (provider) {
    case 'ollama':
      return '本地 Ollama 模型'
    case 'openai_compatible':
      return 'OpenAI 兼容端点'
    case 'heuristic':
      return '离线启发式规则'
    default:
      return provider
  }
}

export default function AIPreAssessmentPage() {
  const { hasRole } = useAuth()
  const isAdmin = hasRole('ADMIN')
  const isJudge = hasRole('JUDGE')
  const canView = isAdmin || isJudge
  const { message } = App.useApp()
  const qc = useQueryClient()

  // 管理端：评级赛事来自论文库（2027 年起 5 类），不再使用赛事中心的推荐赛事
  const [eventId, setEventId] = useState<string>()
  const [uploadTitle, setUploadTitle] = useState('')
  const [batchResult, setBatchResult] = useState<PaperLibraryBatchResult | null>(null)
  const [detailPaperId, setDetailPaperId] = useState<string | null>(null)

  // 专家端：我的评审任务与 AI 风险提示（只读风险标记，不含分数）
  const [riskTaskId, setRiskTaskId] = useState<string | null>(null)

  const aiStatus = useQuery({
    queryKey: ['ai-status'],
    queryFn: api.aiStatus,
    enabled: isAdmin,
    staleTime: 30_000,
  })
  const events = useQuery({
    queryKey: ['paper-library-events'],
    queryFn: api.paperLibraryEvents,
    enabled: isAdmin,
  })
  const papers = useQuery({
    queryKey: ['paper-library-papers', eventId],
    queryFn: () => api.paperLibraryPapers(eventId!),
    enabled: isAdmin && !!eventId,
  })
  const detail = useQuery({
    queryKey: ['paper-library-paper', detailPaperId],
    queryFn: () => api.paperLibraryPaperDetail(detailPaperId!),
    enabled: isAdmin && !!detailPaperId,
  })
  const myTasks = useQuery({
    queryKey: ['my-review-tasks'],
    queryFn: api.myTasks,
    enabled: isJudge,
  })
  const risk = useQuery({
    queryKey: ['ai-risk-flags', riskTaskId],
    queryFn: () => api.aiRiskFlags(riskTaskId!),
    enabled: isJudge && !!riskTaskId,
  })

  useEffect(() => {
    if (eventId || !events.data?.length) return
    const preferred = events.data.find((e) => e.paper_count > 0) ?? events.data[0]
    setEventId(preferred.id)
  }, [eventId, events.data])

  const selectedEvent = events.data?.find((e) => e.id === eventId)

  const eventOptions = useMemo(() => {
    const groups = new Map<number, { label: string; value: string }[]>()
    for (const event of events.data ?? []) {
      if (!groups.has(event.year)) groups.set(event.year, [])
      groups.get(event.year)!.push({ label: event.title, value: event.id })
    }
    return Array.from(groups.entries())
      .sort((a, b) => a[0] - b[0])
      .map(([year, options]) => ({ label: `${year} 年`, options }))
  }, [events.data])

  const invalidateLibrary = () => {
    void qc.invalidateQueries({ queryKey: ['paper-library-events'] })
    void qc.invalidateQueries({ queryKey: ['paper-library-papers', eventId] })
    void qc.invalidateQueries({ queryKey: ['paper-library-paper'] })
  }

  const upload = useMutation({
    mutationFn: ({ file, title }: { file: File; title: string }) =>
      api.paperLibraryUpload(eventId!, file, title),
    onSuccess: (paper) => {
      message.success(`已上传到当前评级赛事：${paper.title}`)
      setUploadTitle('')
      setBatchResult(null)
      invalidateLibrary()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const assess = useMutation({
    mutationFn: () => api.paperLibraryAssess(eventId!),
    onSuccess: (result) => {
      setBatchResult(result)
      message.success(
        `预评级完成：共 ${result.total} 篇，成功 ${result.newly_assessed} 篇，复用 ${result.reused} 篇，失败 ${result.failed} 篇`,
      )
      invalidateLibrary()
    },
    onError: (e: Error) => message.error(e.message),
  })

  const resultColumns: ColumnsType<PaperLibraryPaper> = [
    {
      title: '论文',
      key: 'title',
      width: 230,
      render: (_: unknown, row) => (
        <Space direction="vertical" size={0}>
          <Typography.Text strong>{row.title}</Typography.Text>
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            {row.original_name}
          </Typography.Text>
        </Space>
      ),
    },
    {
      title: '解析状态',
      dataIndex: 'parse_status',
      width: 150,
      render: (v: string, row) => {
        const tag = parseStatusTag(v)
        return (
          <Tooltip title={row.parse_reason ?? undefined}>
            <Space direction="vertical" size={0}>
              <Tag color={tag.color}>{tag.label}</Tag>
              <Typography.Text type="secondary" style={{ fontSize: 11 }}>
                正文 {row.parsed_chars} 字
              </Typography.Text>
            </Space>
          </Tooltip>
        )
      },
    },
    {
      title: '评级状态',
      key: 'status',
      width: 150,
      render: (_: unknown, row) => {
        const a = row.latest_assessment
        if (!a) return <Tag>未评级</Tag>
        return (
          <Space size={4} wrap>
            <Tag color={a.status === 'SUCCEEDED' ? 'success' : 'error'}>
              {AI_REVIEW_STATUS_LABEL[a.status] ?? a.status}
            </Tag>
            <Tag color={a.evaluation_level === 'L2' ? 'purple' : 'blue'}>
              {EVALUATION_LEVEL_LABEL[a.evaluation_level] ?? a.evaluation_level}
            </Tag>
          </Space>
        )
      },
    },
    {
      title: 'AI 模型',
      key: 'model',
      width: 160,
      render: (_: unknown, row) => {
        const a = row.latest_assessment
        return a ? (
          <Typography.Text code style={{ fontSize: 11 }}>
            {a.model_id}
          </Typography.Text>
        ) : (
          '—'
        )
      },
    },
    {
      title: 'AI 参考分',
      key: 'score',
      width: 100,
      render: (_: unknown, row) => {
        const a = row.latest_assessment
        return a?.total_score == null ? (
          '—'
        ) : (
          <Typography.Text strong>{a.total_score.toFixed(2)}</Typography.Text>
        )
      },
    },
    {
      title: '质量等级',
      key: 'grade',
      width: 90,
      render: (_: unknown, row) => {
        const g = row.latest_assessment?.grade
        return g ? <Tag color={gradeColor(g)}>{g}</Tag> : '—'
      },
    },
    {
      title: '置信度',
      key: 'confidence',
      width: 90,
      render: (_: unknown, row) => {
        const c = row.latest_assessment?.confidence
        return c == null ? '—' : `${(c * 100).toFixed(0)}%`
      },
    },
    {
      title: '一级指标（4 项）',
      key: 'groups',
      width: 210,
      render: (_: unknown, row) => {
        const groups = row.latest_assessment?.groups ?? []
        if (!groups.length) return '—'
        return (
          <Space direction="vertical" size={1}>
            {groups.map((g) => (
              <Typography.Text key={g.key} style={{ fontSize: 12 }}>
                {g.label}：{g.score.toFixed(1)}
              </Typography.Text>
            ))}
          </Space>
        )
      },
    },
    {
      title: '判定说明',
      key: 'reason',
      width: 220,
      ellipsis: true,
      render: (_: unknown, row) => row.latest_assessment?.level_reason ?? '—',
    },
    {
      title: '操作',
      key: 'actions',
      width: 110,
      fixed: 'right',
      render: (_: unknown, row) => (
        <Button type="link" size="small" onClick={() => setDetailPaperId(row.id)}>
          查看结果
        </Button>
      ),
    },
  ]

  const taskColumns: ColumnsType<ReviewTask> = [
    {
      title: '作品编号（匿名）',
      dataIndex: 'material_ref',
      width: 140,
      render: (v: string | null) => (v ? v.slice(0, 10) : '—'),
    },
    { title: '任务 ID', dataIndex: 'id', width: 150, ellipsis: true },
    { title: '赛事 ID', dataIndex: 'competition_id', width: 150, ellipsis: true },
    {
      title: '任务状态',
      dataIndex: 'status',
      width: 100,
      render: (v: string) => (
        <Tag color={TASK_LABEL[v] ? 'processing' : 'default'}>{TASK_LABEL[v] ?? v}</Tag>
      ),
    },
    {
      title: '截止日期',
      dataIndex: 'due_at',
      width: 170,
      render: (v: string | null) => formatTime(v),
    },
    {
      title: '操作',
      key: 'actions',
      width: 140,
      render: (_: unknown, r: ReviewTask) => (
        <Button type="link" size="small" onClick={() => setRiskTaskId(r.id)}>
          查看 AI 风险提示
        </Button>
      ),
    },
  ]

  if (!canView) {
    return (
      <Card>
        <Typography.Text type="secondary">AI 预评级仅管理员与评审专家可用。</Typography.Text>
      </Card>
    )
  }

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <div>
        <Typography.Title level={4} style={{ marginBottom: 4 }}>
          AI 预评级
        </Typography.Title>
        <Typography.Text type="secondary">
          评级赛事统一为 2027 年起每年 5 类：浙江树人学院校预赛6月 / 校决赛6月 / 数模国赛9月 / 数模国赛决赛10月 / 数模美赛1月；
          四端（学生 / 教师 / 评审专家 / 管理员）使用同一套赛事选项。评级标准：逻辑严密性 22% · 方法合理性 24% · 模型创新性 22% · 结果有效性 32%（11 个二级指标）。
        </Typography.Text>
      </div>

      <Alert
        type="warning"
        showIcon
        message="AI 预评级仅作参考（ADVISORY，永不进入最终成绩）"
        description={
          <span>
            同一评级赛事下的全部论文一起评级，每篇论文都会给出参考分（模型深评为 L2；正文不可提取或模型失败时按 L1
            规则兜底给分并注明非模型结论）。所有 AI 结论的 authority=ADVISORY，分数仅供参考、<strong>永不进入最终成绩</strong>。
            评审专家端仅展示风险提示、不展示 AI 分数以避免锚定。
          </span>
        }
      />

      {isAdmin && (
        <>
          {aiStatus.data && (
            <Alert
              type={aiStatus.data.reachable ? 'info' : 'warning'}
              showIcon
              message={
                <Space wrap size={8}>
                  <span>当前 AI 模型</span>
                  <Tag color={aiStatus.data.reachable ? 'success' : 'error'}>
                    {aiStatus.data.reachable ? '在线' : '不可用'}
                  </Tag>
                  <Typography.Text strong>{aiProviderLabel(aiStatus.data.provider)}</Typography.Text>
                  <Typography.Text code>{aiStatus.data.model_id}</Typography.Text>
                </Space>
              }
              description={
                aiStatus.data.detail ??
                (aiStatus.data.provider === 'heuristic'
                  ? '未接入大模型：使用离线启发式打分，确定性可复现。'
                  : undefined)
              }
            />
          )}

          <Card
            size="small"
            title="选择评级赛事"
            extra={
              <Typography.Text type="secondary">
                四端统一：这些赛事同时用于学生报名提交、教师校审、专家评阅与管理员批量评级
              </Typography.Text>
            }
            loading={events.isLoading}
          >
            <Space wrap size={12} style={{ width: '100%' }}>
              <Select
                style={{ width: '100%', maxWidth: 520 }}
                showSearch
                optionFilterProp="label"
                placeholder="选择评级赛事（2027 年起 5 类赛事）"
                value={eventId}
                onChange={(value) => {
                  setEventId(value)
                  setBatchResult(null)
                }}
                options={eventOptions}
              />
              {selectedEvent && (
                <Space wrap size={8}>
                  <Tag color="blue">{selectedEvent.paper_count} 篇论文</Tag>
                  <Tag color="success">{selectedEvent.assessed_count} 篇已评级</Tag>
                  <Typography.Text type="secondary">
                    {selectedEvent.year} 年 · {selectedEvent.month} 月
                  </Typography.Text>
                </Space>
              )}
            </Space>
          </Card>

          {selectedEvent && (
            <Card
              size="small"
              title={<span>{selectedEvent.title} · 论文上传与评级</span>}
              extra={
                <Button
                  type="primary"
                  icon={<ThunderboltOutlined />}
                  loading={assess.isPending}
                  disabled={!papers.data?.length}
                  onClick={() => assess.mutate()}
                >
                  发起 AI 预评级（本赛事全部论文）
                </Button>
              }
            >
              <Space direction="vertical" size={12} style={{ width: '100%' }}>
                <Space wrap style={{ width: '100%' }}>
                  <Input
                    style={{ width: 280 }}
                    value={uploadTitle}
                    onChange={(e) => setUploadTitle(e.target.value)}
                    placeholder="论文标题（可选，默认使用文件名）"
                    disabled={upload.isPending}
                  />
                  <Typography.Text type="secondary">
                    先上传论文到当前评级赛事，再点右上角「发起 AI 预评级」对同一赛事全部论文一起评级
                  </Typography.Text>
                </Space>
                <Dragger
                  accept=".md,.markdown,.txt,.pdf,.docx,.doc"
                  multiple
                  showUploadList={false}
                  disabled={upload.isPending}
                  beforeUpload={(file) => {
                    upload.mutate({ file, title: uploadTitle })
                    return false
                  }}
                >
                  <p className="ant-upload-drag-icon">
                    <InboxOutlined />
                  </p>
                  <p className="ant-upload-text">
                    点击或拖拽论文文件上传到「{selectedEvent.title}」
                  </p>
                  <p className="ant-upload-hint">
                    支持 PDF / DOCX / DOC / MD / TXT，可一次拖入多篇；同一赛事重复文件自动拦截，不同赛事可分别收录
                  </p>
                </Dragger>

                {assess.isPending && (
                  <Alert
                    type="info"
                    showIcon
                    message="正在对当前赛事全部论文逐篇评级，请稍候…"
                    description="同一赛事所有论文一起评级；模型冷启动或论文较多时可能需要几十秒到数分钟。"
                  />
                )}

                {batchResult && (
                  <>
                    <Card size="small" title="本次预评级摘要">
                      <Space wrap size="large">
                        <Statistic title="论文总数" value={batchResult.total} />
                        <Statistic title="成功" value={batchResult.newly_assessed} />
                        <Statistic title="复用" value={batchResult.reused} />
                        <Statistic title="失败" value={batchResult.failed} />
                      </Space>
                    </Card>
                    <Alert
                      type={batchResult.failed > 0 ? 'warning' : 'success'}
                      showIcon
                      message={`${batchResult.event_title} 批量评级完成`}
                      description="每篇论文的结果见下表，点击「查看结果」可查看 4 个一级指标、11 个二级指标得分、原文证据与辅助检测。"
                    />
                  </>
                )}

                <Table
                  rowKey="id"
                  size="small"
                  loading={papers.isLoading || assess.isPending}
                  columns={resultColumns}
                  dataSource={papers.data ?? []}
                  scroll={{ x: 1450 }}
                  pagination={{ pageSize: 10, showSizeChanger: false }}
                  locale={{
                    emptyText: (
                      <Empty
                        description={
                          <Space direction="vertical" size={4}>
                            <Typography.Text>该评级赛事暂无已收集的论文</Typography.Text>
                            <Typography.Text type="secondary">
                              请先在上方上传论文，再点击「发起 AI 预评级（本赛事全部论文）」
                            </Typography.Text>
                          </Space>
                        }
                      />
                    ),
                  }}
                />
              </Space>
            </Card>
          )}
        </>
      )}

      {isJudge && (
        <Card
          title="我的评审任务"
          size="small"
          extra={
            <Typography.Text type="secondary">
              仅显示风险提示，不展示 AI 分数以避免锚定
            </Typography.Text>
          }
        >
          <Table
            rowKey="id"
            size="small"
            loading={myTasks.isLoading}
            columns={taskColumns}
            dataSource={myTasks.data ?? []}
            pagination={{ pageSize: 10, showSizeChanger: false }}
            locale={{ emptyText: <Empty description="暂无评审任务" /> }}
          />
        </Card>
      )}

      {/* 论文评级结果详情抽屉：11 项二级指标证据 + 辅助检测（仅管理员端） */}
      <Drawer
        title={detail.data ? `论文评级结果 · ${detail.data.title}` : '论文评级结果'}
        open={!!detailPaperId}
        onClose={() => setDetailPaperId(null)}
        width={840}
      >
        {detail.isLoading && (
          <div style={{ textAlign: 'center', padding: 32 }}>
            <Spin tip="正在加载评级结果…" />
          </div>
        )}
        {detail.isError && (
          <Alert type="error" showIcon message={(detail.error as Error).message} />
        )}
        {detail.data && <PaperDetailContent paper={detail.data} />}
      </Drawer>

      {/* 评审专家视角：仅风险提示，绝不含分数/置信度 */}
      <Modal
        title="AI 风险提示"
        open={!!riskTaskId}
        onCancel={() => setRiskTaskId(null)}
        footer={<Button onClick={() => setRiskTaskId(null)}>关闭</Button>}
        width={560}
      >
        {risk.isLoading && (
          <div style={{ textAlign: 'center', padding: 24 }}>
            <Spin tip="正在获取风险提示…" />
          </div>
        )}
        {!risk.isLoading && risk.data && <RiskDetails data={risk.data} />}
      </Modal>
    </Space>
  )
}

/** JUDGE 视角详情：只展示 notice 与风险标记清单，不展示任何分数或置信度。 */
function RiskDetails({ data }: { data: AIRiskFlagsOut }) {
  return (
    <Space direction="vertical" size={12} style={{ width: '100%' }}>
      <Alert type="info" showIcon message={data.notice} />
      <Space direction="vertical" size={4}>
        <Typography.Text>任务 ID：{data.task_id}</Typography.Text>
        <Typography.Text>
          任务状态：{AI_RISK_STATUS_LABEL[data.status] ?? data.status}
        </Typography.Text>
      </Space>
      <Typography.Text strong>风险标记清单</Typography.Text>
      {data.risk_flags.length === 0 ? (
        <Empty description="无风险标记" image={Empty.PRESENTED_IMAGE_SIMPLE} />
      ) : (
        <Table
          rowKey={(r, i) => `${r.code}-${i}`}
          size="small"
          pagination={false}
          dataSource={data.risk_flags}
          columns={[
            {
              title: '类型',
              dataIndex: 'code',
              width: 130,
              render: (v: string) => RISK_FLAG_CODE_LABEL[v] ?? v,
            },
            { title: '说明', dataIndex: 'detail' },
          ]}
        />
      )}
      <Typography.Text type="secondary">
        以上仅为风险提示，不展示 AI 分数或置信度，以避免对人工评审产生锚定效应。
      </Typography.Text>
    </Space>
  )
}
