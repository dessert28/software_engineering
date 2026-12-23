import { useEffect, useMemo, useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  CheckCircleOutlined,
  DownloadOutlined,
  EyeInvisibleOutlined,
  SafetyCertificateOutlined,
  WarningOutlined,
} from '@ant-design/icons'
import {
  Alert,
  App,
  Button,
  Card,
  Col,
  Descriptions,
  Empty,
  Form,
  Input,
  InputNumber,
  List,
  Modal,
  Progress,
  Row,
  Select,
  Slider,
  Space,
  Statistic,
  Tag,
  Tooltip,
  Typography,
} from 'antd'

import { api, type ReviewTask, type SubmittedPaper } from '../api/client'
import { AI_RISK_STATUS_LABEL, RISK_FLAG_CODE_LABEL, TASK_LABEL, formatBytes } from '../lib/labels'

export default function JudgeTasksPage() {
  const { message } = App.useApp()
  const qc = useQueryClient()
  const [active, setActive] = useState<ReviewTask | null>(null)
  const [cid, setCid] = useState<string | undefined>()
  const [claimingId, setClaimingId] = useState<string | null>(null)
  const tasks = useQuery({ queryKey: ['my-tasks'], queryFn: api.myTasks })

  const comps = useQuery({
    queryKey: ['competition-options'],
    queryFn: api.competitionOptions,
  })
  useEffect(() => {
    if (!cid && comps.data?.length) setCid(comps.data[0].id)
  }, [comps.data, cid])

  const pool = useQuery({
    queryKey: ['judge-paper-pool', cid],
    queryFn: () => api.submittedPapers(cid!),
    enabled: !!cid,
  })

  const claim = useMutation({
    mutationFn: (paper: SubmittedPaper) =>
      api.claimReviewTask({ competition_id: cid!, submission_id: paper.submission_id }),
    onSuccess: (task) => {
      setClaimingId(null)
      void qc.invalidateQueries({ queryKey: ['judge-paper-pool', cid] })
      setActive(task)
    },
    onError: (e: Error) => {
      setClaimingId(null)
      message.error(e.message)
    },
  })

  const pending = (tasks.data ?? []).filter((t) => t.status !== 'SUBMITTED' && t.status !== 'REPLACED')
  const done = (tasks.data ?? []).filter((t) => t.status === 'SUBMITTED')
  const replaced = (tasks.data ?? []).filter((t) => t.status === 'REPLACED')
  const activeTotal = pending.length + done.length
  const rate = activeTotal ? Math.round((done.length / activeTotal) * 100) : 0

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <div className="mmcm-hero-banner mmcm-grid-bg">
        <Space direction="vertical" size={8} style={{ width: '100%' }}>
          <Space wrap>
            <span className="mmcm-hero-chip">
              <EyeInvisibleOutlined /> MaterialRef 双盲隔离
            </span>
            <span className="mmcm-hero-chip">
              <SafetyCertificateOutlined /> 防锚定模式（默认隐藏 AI 参考分）
            </span>
          </Space>
          <Typography.Title level={3} style={{ color: '#fff', margin: 0 }}>
            双盲匿名评审工作台
          </Typography.Title>
          <Typography.Text style={{ color: '#cbd5e1' }}>
            系统已彻底剥离参赛队伍名称、所属学校与指导教师信息，专家仅根据匿名作品编号（MaterialRef）与数模评审细则独立打分。评分提交即作为最终专家意见留档。
          </Typography.Text>
        </Space>
      </div>

      <Row gutter={[16, 16]}>
        <Col xs={24} md={8}>
          <Card className="mmcm-card" size="small">
            <Space size={16} align="center">
              <Progress type="circle" size={68} percent={rate} strokeColor="#1e40af" />
              <div>
                <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                  个人评阅进度
                </Typography.Text>
                <div className="mmcm-mono" style={{ fontSize: 20, fontWeight: 700 }}>
                  {done.length} / {activeTotal}
                </div>
              </div>
            </Space>
          </Card>
        </Col>
        <Col xs={12} md={8}>
          <Card className="mmcm-card" size="small">
            <Statistic title="待评阅匿名论文" value={pending.length} valueStyle={{ color: '#1e40af' }} />
          </Card>
        </Col>
        <Col xs={12} md={8}>
          <Card className="mmcm-card" size="small">
            <Statistic title="已完成独立打分" value={done.length} valueStyle={{ color: '#0d9488' }} />
          </Card>
        </Col>
      </Row>

      <Card className="mmcm-card" size="small" title="赛事 · 学生已提交论文（匿名评审池）">
        <Space wrap size={12} style={{ width: '100%' }}>
          <Select
            style={{ width: 320 }}
            value={cid}
            onChange={(v) => setCid(v)}
            placeholder="选择 2027 起 5 类评级赛事"
            showSearch
            optionFilterProp="label"
            options={(comps.data ?? []).map((c) => ({ value: c.id, label: c.title }))}
          />
          <Typography.Text type="secondary" style={{ fontSize: 12 }}>
            仅显示已正式提交且通过教师端学校审核的论文（已隐藏队伍、学校与原始文件名）；教师审核通过前不会出现。领取后进入匿名打分，评分提交即留档。
          </Typography.Text>
        </Space>
        <List
          style={{ marginTop: 12 }}
          loading={pool.isLoading}
          dataSource={pool.data ?? []}
          locale={{ emptyText: <Empty description="该赛事暂无通过学校审核并正式提交的论文" /> }}
          renderItem={(r) => {
            const scored = r.my_task_status === 'SUBMITTED'
            const claimedTask =
              !!r.my_task_id && r.my_task_status !== 'SUBMITTED' && r.my_task_status !== 'REPLACED'
            return (
              <List.Item
                actions={
                  scored
                    ? [<Typography.Text key="done" type="secondary">已评分留档</Typography.Text>]
                    : [
                        <Button
                          key="claim"
                          type={claimedTask ? 'default' : 'primary'}
                          size="small"
                          disabled={!claimedTask && !r.can_review}
                          loading={claimingId === r.submission_id && claim.isPending}
                          onClick={() => {
                            setClaimingId(r.submission_id)
                            claim.mutate(r)
                          }}
                        >
                          {claimedTask ? '继续评审' : '领取并评审'}
                        </Button>,
                      ]
                }
              >
                <List.Item.Meta
                  title={
                    <Space wrap size={8}>
                      <Tag color="geekblue" className="mmcm-mono">
                        {r.paper_code}
                      </Tag>
                      {r.version_no != null && <Tag>v{r.version_no}</Tag>}
                      {scored ? (
                        <Tag color="success">已完成评分</Tag>
                      ) : claimedTask ? (
                        <Tag color="processing">已领取 · {TASK_LABEL[r.my_task_status ?? ''] ?? r.my_task_status}</Tag>
                      ) : r.can_review ? (
                        <Tag color="blue">可评审</Tag>
                      ) : (
                        <Tag color="warning">不可评阅</Tag>
                      )}
                    </Space>
                  }
                  description={
                    <Space wrap size={12}>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        匿名材料大小：{formatBytes(r.file_size)} · 版本 v{r.version_no ?? '-'}
                      </Typography.Text>
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        提交时间：{r.submitted_at ? new Date(r.submitted_at).toLocaleString('zh-CN') : '—'}
                      </Typography.Text>
                      {r.block_reason && (
                        <Typography.Text type="warning" style={{ fontSize: 12 }}>
                          {r.block_reason}
                        </Typography.Text>
                      )}
                    </Space>
                  }
                />
              </List.Item>
            )
          }}
        />
      </Card>

      <Card className="mmcm-card" title="待评阅匿名作品" size="small">
        <List
          dataSource={pending}
          locale={{ emptyText: <Empty description="没有待评审任务" /> }}
          renderItem={(t) => (
            <List.Item
              actions={[
                <Button key="go" type="primary" size="small" onClick={() => setActive(t)}>
                  进入匿名评阅
                </Button>,
              ]}
            >
              <List.Item.Meta
                title={
                  <Space wrap>
                    <Tag color="geekblue" className="mmcm-mono">
                      MaterialRef · {t.material_ref}
                    </Tag>
                    <Tag color={t.status === 'OVERDUE' ? 'red' : 'processing'}>
                      {TASK_LABEL[t.status] ?? t.status}
                    </Tag>
                  </Space>
                }
                description={
                  <Space size={12}>
                    <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                      已屏蔽学校与队伍身份 · 同校专家已自动回避
                    </Typography.Text>
                    {t.due_at && (
                      <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                        截止：{new Date(t.due_at).toLocaleDateString('zh-CN')}
                      </Typography.Text>
                    )}
                  </Space>
                }
              />
            </List.Item>
          )}
        />
      </Card>

      <Card className="mmcm-card" title="已完成评阅" size="small">
        <List
          dataSource={done}
          locale={{ emptyText: <Empty description="暂无已评分任务" /> }}
          renderItem={(t) => (
            <List.Item>
              <Space>
                <CheckCircleOutlined style={{ color: '#0d9488' }} />
                <Tag color="success" className="mmcm-mono">
                  {t.material_ref}
                </Tag>
                <Typography.Text type="secondary">已完成评分并留档（不可篡改）</Typography.Text>
              </Space>
            </List.Item>
          )}
        />
      </Card>

      {replaced.length > 0 && (
        <Card className="mmcm-card" title="已替换任务" size="small">
          <List
            dataSource={replaced}
            renderItem={(t) => (
              <List.Item>
                <Space>
                  <Tag className="mmcm-mono">{t.material_ref}</Tag>
                  <Typography.Text type="secondary">{TASK_LABEL[t.status] ?? '已替换'}</Typography.Text>
                </Space>
              </List.Item>
            )}
          />
        </Card>
      )}

      <ScoreModal task={active} onClose={() => setActive(null)} />
    </Space>
  )
}

function ScoreModal({ task, onClose }: { task: ReviewTask | null; onClose: () => void }) {
  const { message } = App.useApp()
  const qc = useQueryClient()
  const [form] = Form.useForm<Record<string, number>>()
  const [comment, setComment] = useState('')
  const [downloading, setDownloading] = useState(false)
  const watchedValues = Form.useWatch([], form)

  const material = useQuery({
    queryKey: ['material', task?.id],
    queryFn: () => api.material(task!.id),
    enabled: !!task,
  })

  const riskFlags = useQuery({
    queryKey: ['task-risk-flags', task?.id],
    queryFn: () => api.aiRiskFlags(task!.id),
    enabled: !!task,
  })

  const rubric = material.data?.rubric ?? []

  const liveWeightedScore = useMemo(() => {
    if (!rubric.length || !watchedValues) return null
    let weightSum = 0
    let acc = 0
    for (const r of rubric) {
      const val = watchedValues[r.key]
      if (typeof val === 'number' && !Number.isNaN(val)) {
        acc += val * r.weight
        weightSum += r.weight
      }
    }
    if (weightSum <= 0) return null
    return (acc / weightSum).toFixed(2)
  }, [rubric, watchedValues])

  const handleDownload = async () => {
    if (!task) return
    setDownloading(true)
    try {
      const { blob, fileName } = await api.downloadMaterial(task.id)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = fileName
      a.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      message.error(e instanceof Error ? e.message : '下载失败')
    } finally {
      setDownloading(false)
    }
  }

  const submit = useMutation({
    mutationFn: (dimension: Record<string, number>) => api.score(task!.id, dimension, comment),
    onSuccess: (r) => {
      message.success(`评分已提交，加权总分 ${r.total_score}`)
      qc.invalidateQueries({ queryKey: ['my-tasks'] })
      qc.invalidateQueries({ queryKey: ['judge-paper-pool'] })
      onClose()
    },
    onError: (e: Error) => message.error(e.message),
  })

  if (!task) return null

  const flags = riskFlags.data?.risk_flags ?? []

  return (
    <Modal
      title={
        <Space>
          <span>匿名论文评阅打分</span>
          <Tag color="geekblue" className="mmcm-mono">
            {task.material_ref}
          </Tag>
        </Space>
      }
      open
      onCancel={onClose}
      footer={null}
      width={740}
      destroyOnClose
    >
      {material.isLoading && <Card loading />}
      {material.data && (
        <Space direction="vertical" size={16} style={{ width: '100%' }}>
          <Descriptions size="small" column={2} bordered>
            <Descriptions.Item label="脱敏作品编号">
              <span className="mmcm-mono">{material.data.problem_code}</span>
            </Descriptions.Item>
            <Descriptions.Item label="版本">
              <span className="mmcm-mono">v{material.data.version_no}</span>
            </Descriptions.Item>
            <Descriptions.Item label="匿名材料">
              <Space>
                <span>{material.data.file_name ?? '—'}</span>
                <Button
                  size="small"
                  type="primary"
                  ghost
                  icon={<DownloadOutlined />}
                  disabled={!material.data.file_name}
                  loading={downloading}
                  onClick={handleDownload}
                >
                  下载匿名论文
                </Button>
              </Space>
            </Descriptions.Item>
            <Descriptions.Item label="文件大小">{formatBytes(material.data.file_size)}</Descriptions.Item>
          </Descriptions>

          {riskFlags.data && (
            <Alert
              type={flags.length > 0 ? 'warning' : 'info'}
              showIcon
              icon={<WarningOutlined />}
              message={
                <Space>
                  <span>AI 形式风险清单（防锚定模式：不展示 AI 分数）</span>
                  <Tag>{AI_RISK_STATUS_LABEL[riskFlags.data.status] ?? riskFlags.data.status}</Tag>
                </Space>
              }
              description={
                flags.length > 0 ? (
                  <Space wrap size={[6, 6]} style={{ marginTop: 4 }}>
                    {flags.map((f, idx) => (
                      <Tooltip key={`${f.code}-${idx}`} title={f.detail}>
                        <Tag color="orange">{RISK_FLAG_CODE_LABEL[f.code] ?? f.code}</Tag>
                      </Tooltip>
                    ))}
                  </Space>
                ) : (
                  riskFlags.data.notice || '未检出明显形式风险（或暂无 AI 风险标注），请按数模细则独立打分。'
                )
              }
            />
          )}

          <div className="mmcm-score-preview-bar">
            <div>
              <div style={{ fontSize: 12, color: '#cbd5e1' }}>加权总分实时预览（按细则权重折算）</div>
              <div style={{ fontSize: 12, color: '#94a3b8' }}>
                {rubric.map((r) => `${r.label} ${r.weight}%`).join(' + ')}
              </div>
            </div>
            <div className="mmcm-mono" style={{ fontSize: 28, fontWeight: 700, color: '#38bdf8' }}>
              {liveWeightedScore ?? '--.--'}
            </div>
          </div>

          <Form form={form} layout="vertical" onFinish={(v) => submit.mutate(v)}>
            {rubric.map((r) => (
              <Form.Item
                key={r.key}
                name={r.key}
                label={`${r.label}（权重 ${r.weight}%）`}
                rules={[{ required: true, message: `请给出${r.label}分数` }]}
              >
                <InputNumber
                  min={0}
                  max={100}
                  style={{ width: '100%' }}
                  placeholder="0–100 分"
                  addonAfter={
                    <div style={{ width: 180 }}>
                      <Slider
                        min={0}
                        max={100}
                        value={typeof watchedValues?.[r.key] === 'number' ? watchedValues[r.key] : 0}
                        onChange={(val) => form.setFieldValue(r.key, val)}
                        style={{ marginBlock: 4 }}
                      />
                    </div>
                  }
                />
              </Form.Item>
            ))}

            <Form.Item label="评审意见" required extra="不少于 10 字，作为边界复审与申诉核查依据留档">
              <Input.TextArea
                rows={3}
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                placeholder="请说明模型假设合理性、求解算法精度、灵敏度检验与论文表达质量"
              />
            </Form.Item>

            <Space>
              <Button type="primary" htmlType="submit" loading={submit.isPending}>
                提交最终评分
              </Button>
              <Typography.Text type="secondary" style={{ fontSize: 12 }}>
                提交后不可修改（若分差过大或落入奖项边界将自动进入复审队列）
              </Typography.Text>
            </Space>
          </Form>
        </Space>
      )}
    </Modal>
  )
}
