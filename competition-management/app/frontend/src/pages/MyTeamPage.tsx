import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  App,
  Alert,
  Button,
  Card,
  Empty,
  Form,
  Input,
  List,
  Modal,
  Popconfirm,
  Select,
  Space,
  Tag,
  Typography,
} from 'antd'

import { api, type Competition, type Submission, type Team } from '../api/client'
import { useAuth } from '../components/AuthContext'
import CountdownBadge from '../components/CountdownBadge'
import SubmissionModal from '../components/SubmissionModal'
import { ENROLLMENT_LABEL, stateColor, stateLabel } from '../lib/labels'

function enrollmentLabel(status: string): string {
  if (status === 'NEEDS_INFO') return '待补充材料'
  return ENROLLMENT_LABEL[status] ?? status
}

export default function MyTeamPage() {
  const { user } = useAuth()
  const { message } = App.useApp()
  const qc = useQueryClient()
  const [createOpen, setCreateOpen] = useState(false)
  const [joinOpen, setJoinOpen] = useState(false)
  const [joinCode, setJoinCode] = useState('')
  const [createForm] = Form.useForm<{ competition_id: string; name: string; school?: string }>()
  const [uploadCtx, setUploadCtx] = useState<{
    submission: Submission
    competitionState?: string
    submissionClosesAt?: string | null
    requireSchoolReview?: boolean
    teamRole?: string | null
  } | null>(null)
  const [memberModalTeam, setMemberModalTeam] = useState<Team | null>(null)
  const [editTeam, setEditTeam] = useState<Team | null>(null)
  const [editForm] = Form.useForm<{ name: string; school?: string }>()
  const [memberForm] = Form.useForm<{
    role_in_team: 'MEMBER' | 'ADVISOR'
    email: string
    name?: string
    contact?: string
  }>()

  const comps = useQuery({ queryKey: ['competition-options'], queryFn: api.competitionOptions })
  const teams = useQuery({ queryKey: ['my-teams'], queryFn: api.myTeams })
  const enrollments = useQuery({ queryKey: ['enrollments'], queryFn: () => api.enrollments() })

  const createTeam = useMutation({
    mutationFn: (v: { competition_id: string; name: string; school?: string }) =>
      api.createTeam(v.competition_id, v.name, v.school),
    onSuccess: () => {
      message.success('队伍已创建，你已成为队长')
      setCreateOpen(false)
      createForm.resetFields()
      void qc.invalidateQueries({ queryKey: ['my-teams'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const joinTeam = useMutation({
    mutationFn: (code: string) => api.joinTeam(code.trim()),
    onSuccess: (team) => {
      message.success(`已加入队伍：${team.name}`)
      setJoinOpen(false)
      setJoinCode('')
      void qc.invalidateQueries({ queryKey: ['my-teams'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const confirmAdvisor = useMutation({
    mutationFn: (teamId: string) => api.confirmAdvisor(teamId),
    onSuccess: () => {
      message.success('已确认指导教师绑定')
      void qc.invalidateQueries({ queryKey: ['my-teams'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const addMember = useMutation({
    mutationFn: ({
      teamId,
      values,
    }: {
      teamId: string
      values: { role_in_team: 'MEMBER' | 'ADVISOR'; email: string; name?: string; contact?: string }
    }) => {
      const payload: {
        role_in_team: string
        email: string
        name?: string
        contact?: string
      } = {
        role_in_team: values.role_in_team,
        email: values.email.trim(),
        ...(values.name?.trim() ? { name: values.name.trim() } : {}),
        ...(values.contact?.trim() ? { contact: values.contact.trim() } : {}),
      }
      return api.addMember(teamId, payload)
    },
    onSuccess: () => {
      message.success('成员已添加到队伍')
      setMemberModalTeam(null)
      memberForm.resetFields()
      void qc.invalidateQueries({ queryKey: ['my-teams'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const enroll = useMutation({
    mutationFn: ({ cid, tid }: { cid: string; tid: string }) => api.enroll(cid, tid),
    onSuccess: () => {
      message.success('报名已提交，等待审核')
      void qc.invalidateQueries({ queryKey: ['enrollments'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const patchTeam = useMutation({
    mutationFn: ({ teamId, body }: { teamId: string; body: { name?: string; school?: string } }) =>
      api.updateTeam(teamId, body),
    onSuccess: () => {
      message.success('队伍信息已更新')
      setEditTeam(null)
      editForm.resetFields()
      void qc.invalidateQueries({ queryKey: ['my-teams'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const removeMember = useMutation({
    mutationFn: ({ teamId, userId }: { teamId: string; userId: string }) =>
      api.removeTeamMember(teamId, userId),
    onSuccess: () => {
      message.success('成员已移除')
      void qc.invalidateQueries({ queryKey: ['my-teams'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const transferCaptain = useMutation({
    mutationFn: ({ teamId, userId }: { teamId: string; userId: string }) =>
      api.transferCaptain(teamId, userId),
    onSuccess: () => {
      message.success('队长已转让')
      void qc.invalidateQueries({ queryKey: ['my-teams'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const resubmitEnrollment = useMutation({
    mutationFn: (enrollmentId: string) => api.resubmitEnrollment(enrollmentId),
    onSuccess: () => {
      message.success('报名已重新提交，等待审核')
      void qc.invalidateQueries({ queryKey: ['enrollments'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const createSubmission = useMutation({
    mutationFn: ({
      enrollmentId,
    }: {
      enrollmentId: string
      comp?: Competition
      teamRole?: string | null
    }) => api.createSubmission(enrollmentId),
    onSuccess: (sub, vars) => {
      setUploadCtx({
        submission: sub,
        competitionState: vars.comp?.state,
        submissionClosesAt: vars.comp?.submission_closes_at,
        requireSchoolReview: vars.comp?.require_school_review,
        teamRole: vars.teamRole,
      })
      void qc.invalidateQueries({ queryKey: ['enrollments'] })
    },
    onError: (e: Error) => message.error(e.message),
  })

  const compMap = new Map((comps.data ?? []).map((c) => [c.id, c]))
  const enrollMap = new Map((enrollments.data ?? []).map((e) => [e.team_id, e]))
  // 只展示论文库 5 类评级赛事下的队伍，历史演示赛事不再混入
  const visibleTeams = (teams.data ?? []).filter((t) => compMap.has(t.competition_id))

  return (
    <Space direction="vertical" size={16} style={{ width: '100%' }}>
      <Space style={{ width: '100%', justifyContent: 'space-between' }}>
        <div>
          <Typography.Title level={4} style={{ marginBottom: 4 }}>
            我的队伍
          </Typography.Title>
          <Typography.Text type="secondary">
            只有在「报名开放」期内才能建队报名；报名通过审核后才能提交作品。
          </Typography.Text>
        </div>
        <Space>
          {(user?.role === 'CAPTAIN' || user?.role === 'MEMBER') && (
            <>
              <Button onClick={() => setJoinOpen(true)}>凭邀请码加入</Button>
              <Button type="primary" onClick={() => setCreateOpen(true)}>
                创建队伍
              </Button>
            </>
          )}
        </Space>
      </Space>

      {visibleTeams.length === 0 && <Empty description="你还没有队伍" />}

      {visibleTeams.map((t: Team) => {
        const comp = compMap.get(t.competition_id)
        const enrollment = enrollMap.get(t.id)
        const canUpload =
          comp?.state === 'RUNNING' || comp?.state === 'SUBMISSION_OPEN'
        const myMembership = t.members.find((m) => m.user_id === user?.id)
        const isCaptain =
          user?.role === 'ADMIN' || myMembership?.role_in_team === 'CAPTAIN'
        const teamRole =
          user?.role === 'ADMIN' ? 'CAPTAIN' : myMembership?.role_in_team ?? null

        return (
          <Card
            key={t.id}
            className="mmcm-card"
            title={
              <Space wrap>
                <span>{t.name}</span>
                {comp?.require_school_review && <Tag color="cyan">需提交前学校审核</Tag>}
              </Space>
            }
            extra={
              <Space wrap>
                {comp && <CountdownBadge submissionClosesAt={comp.submission_closes_at} state={comp.state} />}
                {comp && <Tag color={stateColor(comp.state)}>{stateLabel(comp.state)}</Tag>}
                <Link to={`/competitions/${t.competition_id}`}>进入赛事</Link>
              </Space>
            }
          >
            <Space direction="vertical" size={14} style={{ width: '100%' }}>
              <Space style={{ width: '100%', justifyContent: 'space-between' }} wrap>
                <Typography.Text type="secondary">
                  赛事：{comp?.title ?? t.competition_id}
                  {t.school ? ` · 学校：${t.school}` : ''}
                  {` · 邀请码：${t.invite_code ?? '—'}`}
                </Typography.Text>
                <Space wrap>
                  {isCaptain && (
                    <>
                      <Button
                        size="small"
                        onClick={() => {
                          editForm.setFieldsValue({ name: t.name, school: t.school ?? '' })
                          setEditTeam(t)
                        }}
                      >
                        编辑队伍
                      </Button>
                      <Button
                        size="small"
                        onClick={() => {
                          memberForm.setFieldsValue({ role_in_team: 'MEMBER' })
                          setMemberModalTeam(t)
                        }}
                      >
                        添加成员 / 指导教师
                      </Button>
                    </>
                  )}
                </Space>
              </Space>

              <List
                size="small"
                header={<Typography.Text strong>成员</Typography.Text>}
                dataSource={t.members}
                renderItem={(m) => (
                  <List.Item
                    actions={
                      m.role_in_team === 'ADVISOR' &&
                      !m.confirmed_at &&
                      m.user_id === user?.id
                        ? [
                            <Button
                              key="confirm"
                              type="link"
                              size="small"
                              loading={confirmAdvisor.isPending}
                              onClick={() => confirmAdvisor.mutate(t.id)}
                            >
                              确认指导绑定
                            </Button>,
                          ]
                        : m.role_in_team !== 'CAPTAIN' &&
                            (user?.role === 'ADMIN' ||
                              t.members.some(
                                (x) => x.user_id === user?.id && x.role_in_team === 'CAPTAIN',
                              ))
                          ? [
                            <Popconfirm
                              key="captain"
                              title="确认转让队长？"
                              onConfirm={() =>
                                transferCaptain.mutate({ teamId: t.id, userId: m.user_id })
                              }
                            >
                              <Button type="link" size="small">
                                设为队长
                              </Button>
                            </Popconfirm>,
                            <Popconfirm
                              key="remove"
                              title="确认移除该成员？"
                              onConfirm={() =>
                                removeMember.mutate({ teamId: t.id, userId: m.user_id })
                              }
                            >
                              <Button type="link" size="small" danger>
                                移除
                              </Button>
                            </Popconfirm>,
                            ]
                          : undefined
                    }
                  >
                    <Space>
                      <Tag
                        color={
                          m.role_in_team === 'CAPTAIN'
                            ? 'blue'
                            : m.role_in_team === 'ADVISOR'
                              ? 'purple'
                              : 'default'
                        }
                      >
                        {m.role_in_team === 'CAPTAIN'
                          ? '队长'
                          : m.role_in_team === 'ADVISOR'
                            ? '指导'
                            : '队员'}
                      </Tag>
                      {m.name ?? m.user_id}{' '}
                      {m.email && <Typography.Text type="secondary">{m.email}</Typography.Text>}
                      {m.role_in_team === 'ADVISOR' && (
                        <Tag color={m.confirmed_at ? 'success' : 'warning'}>
                          {m.confirmed_at ? '已确认绑定' : '待教师确认'}
                        </Tag>
                      )}
                    </Space>
                  </List.Item>
                )}
              />

              {!enrollment ? (
                isCaptain ? (
                  <Button
                    type="primary"
                    loading={enroll.isPending}
                    onClick={() => enroll.mutate({ cid: t.competition_id, tid: t.id })}
                  >
                    报名参赛
                  </Button>
                ) : (
                  <Typography.Text type="secondary">报名由队长提交</Typography.Text>
                )
              ) : (
                <Alert
                  type={
                    enrollment.status === 'APPROVED'
                      ? 'success'
                      : enrollment.status === 'REJECTED'
                        ? 'error'
                        : enrollment.status === 'NEEDS_INFO'
                          ? 'warning'
                          : 'info'
                  }
                  showIcon
                  message={`报名状态：${enrollmentLabel(enrollment.status)}`}
                  description={enrollment.review_comment ?? undefined}
                  action={
                    enrollment.status === 'APPROVED' ? (
                      <Button
                        size="small"
                        type={canUpload && isCaptain ? 'primary' : 'default'}
                        loading={createSubmission.isPending}
                        onClick={() =>
                          createSubmission.mutate({
                            enrollmentId: enrollment.id,
                            comp,
                            teamRole,
                          })
                        }
                      >
                        {canUpload && isCaptain ? '上传 / 提交作品' : '查看提交记录'}
                      </Button>
                    ) : enrollment.status === 'NEEDS_INFO' ? (
                      isCaptain ? (
                        <Button
                          size="small"
                          type="primary"
                          loading={resubmitEnrollment.isPending}
                          onClick={() => resubmitEnrollment.mutate(enrollment.id)}
                        >
                          重新提交报名
                        </Button>
                      ) : undefined
                    ) : undefined
                  }
                />
              )}
            </Space>
          </Card>
        )
      })}

      <Modal
        title="凭邀请码加入队伍"
        open={joinOpen}
        onCancel={() => setJoinOpen(false)}
        onOk={() => joinTeam.mutate(joinCode)}
        confirmLoading={joinTeam.isPending}
        okButtonProps={{ disabled: joinCode.trim().length < 4 }}
        okText="加入"
        cancelText="取消"
      >
        <Typography.Paragraph type="secondary">
          输入队长提供的邀请码加入赛事队伍；仅报名开放期内有效。
        </Typography.Paragraph>
        <Input
          value={joinCode}
          onChange={(e) => setJoinCode(e.target.value)}
          placeholder="邀请码"
        />
      </Modal>

      <Modal
        title="创建队伍"
        open={createOpen}
        onCancel={() => setCreateOpen(false)}
        onOk={() => createForm.submit()}
        confirmLoading={createTeam.isPending}
      >
        <Form form={createForm} layout="vertical" onFinish={(v) => createTeam.mutate(v)}>
          <Form.Item name="competition_id" label="赛事" rules={[{ required: true, message: '请选择赛事' }]}>
            <Select
              showSearch
              optionFilterProp="label"
              options={(comps.data ?? [])
                .filter((c) => c.state === 'REGISTRATION_OPEN' || c.state === 'SUBMISSION_OPEN')
                .map((c) => ({ value: c.id, label: c.title }))}
              placeholder="2027 年起 5 类评级赛事（可按名称搜索）"
            />
          </Form.Item>
          <Form.Item name="name" label="队伍名称" rules={[{ required: true, message: '请输入队伍名称' }]}>
            <Input placeholder="同一赛事内不能重名" />
          </Form.Item>
          <Form.Item name="school" label="所属学校">
            <Input placeholder="选填" />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={`添加成员 / 指导教师${memberModalTeam ? ` · ${memberModalTeam.name}` : ''}`}
        open={!!memberModalTeam}
        onCancel={() => {
          setMemberModalTeam(null)
          memberForm.resetFields()
        }}
        onOk={() => memberForm.submit()}
        confirmLoading={addMember.isPending}
        destroyOnClose
      >
        <Form
          form={memberForm}
          layout="vertical"
          initialValues={{ role_in_team: 'MEMBER' }}
          onFinish={(values) => {
            if (!memberModalTeam) return
            addMember.mutate({ teamId: memberModalTeam.id, values })
          }}
        >
          <Form.Item
            name="role_in_team"
            label="队内角色"
            rules={[{ required: true, message: '请选择角色' }]}
          >
            <Select
              options={[
                { value: 'MEMBER', label: '队员 (MEMBER)' },
                { value: 'ADVISOR', label: '指导教师 (ADVISOR)' },
              ]}
            />
          </Form.Item>
          <Form.Item
            name="email"
            label="邮箱"
            rules={[
              { required: true, message: '请输入邮箱' },
              { type: 'email', message: '请输入有效邮箱地址' },
            ]}
          >
            <Input placeholder="例如：member@example.edu" />
          </Form.Item>
          <Form.Item
            name="name"
            label="姓名"
            extra="若该邮箱尚未注册账号，系统将自动建号（必须填写姓名）"
          >
            <Input placeholder="新账号必填，已注册账号选填" />
          </Form.Item>
          <Form.Item name="contact" label="联系方式">
            <Input placeholder="选填（手机号或微信号）" />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={`编辑队伍${editTeam ? ` · ${editTeam.name}` : ''}`}
        open={!!editTeam}
        onCancel={() => {
          setEditTeam(null)
          editForm.resetFields()
        }}
        onOk={() => editForm.submit()}
        confirmLoading={patchTeam.isPending}
        destroyOnClose
      >
        <Form
          form={editForm}
          layout="vertical"
          onFinish={(values) => {
            if (!editTeam) return
            patchTeam.mutate({ teamId: editTeam.id, body: values })
          }}
        >
          <Form.Item
            name="name"
            label="队伍名称"
            rules={[{ required: true, message: '请输入队伍名称' }]}
          >
            <Input />
          </Form.Item>
          <Form.Item name="school" label="所属学校">
            <Input />
          </Form.Item>
        </Form>
      </Modal>

      <SubmissionModal
        submission={uploadCtx?.submission ?? null}
        competitionState={uploadCtx?.competitionState}
        submissionClosesAt={uploadCtx?.submissionClosesAt}
        requireSchoolReview={uploadCtx?.requireSchoolReview}
        teamRole={uploadCtx?.teamRole}
        onClose={() => setUploadCtx(null)}
      />
    </Space>
  )
}
