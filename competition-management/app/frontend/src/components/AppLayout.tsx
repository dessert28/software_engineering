import { useMemo, useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom'
import {
  AuditOutlined,
  BankOutlined,
  BarChartOutlined,
  BellOutlined,
  CheckCircleOutlined,
  ExportOutlined,
  FileSearchOutlined,
  FolderOpenOutlined,
  LogoutOutlined,
  RobotOutlined,
  SafetyCertificateOutlined,
  SettingOutlined,
  SolutionOutlined,
  TeamOutlined,
  TrophyOutlined,
} from '@ant-design/icons'
import {
  App,
  Avatar,
  Badge,
  Button,
  Form,
  Input,
  Layout,
  Menu,
  Modal,
  Space,
  Tabs,
  Tag,
  Typography,
} from 'antd'
import type { MenuProps } from 'antd'

import { api } from '../api/client'
import { useAuth } from './AuthContext'
import { roleLabel } from '../lib/labels'

const { Header, Sider, Content } = Layout

const ROUTE_META: { prefix: string; title: string; badge: string }[] = [
  { prefix: '/competitions/', title: '赛事详情与全流程工作台', badge: '12 态生命周期 · 72h 锁窗' },
  { prefix: '/competitions', title: '数模赛事中心', badge: '校内与校际建模赛事' },
  { prefix: '/my-team', title: '参赛队伍与论文提交', badge: '校审前置 · 脱敏自检 · MD5 回执' },
  { prefix: '/school-review', title: '提交前学校审核工作台', badge: '校级格式规范与脱敏初审' },
  { prefix: '/judge', title: '双盲匿名评审工作台', badge: 'MaterialRef 隔离 · 防锚定模式' },
  { prefix: '/ai-assessments', title: 'AI 预评级与分流队列', badge: 'ADVISORY 路由参考 · 永不进加权' },
  { prefix: '/paper-library', title: '论文库与赛事批量评级', badge: '5 类赛事 · 2027 起分类收集' },
  { prefix: '/review-ops', title: '评审运营与复核调度', badge: '回避冲突 · 异常替换 · 边界复核' },
  { prefix: '/results', title: '成绩公示与名额划线', badge: '比例划线 · 人工裁定后统一发布' },
  { prefix: '/appeals', title: '申诉与复核受理', badge: '异议留痕 · 人工裁定' },
  { prefix: '/collaboration', title: '队内协作与版本复审', badge: '版本问题闭环追踪' },
  { prefix: '/statistics', title: '赛事统计与质量看板', badge: '全链条过程指标' },
  { prefix: '/exports', title: '数据导出与只读归档', badge: '完整可追溯快照' },
  { prefix: '/notifications', title: '站内通知中心', badge: '校审 / 评阅 / 成绩推送' },
  { prefix: '/audit', title: '全操作审计日志', badge: '只 INSERT 不可篡改' },
  { prefix: '/admin', title: '系统管理与规则配置', badge: '账号管理 · 规则档案版本' },
]

/** 菜单按角色与数模核心链路分组：评审专家看不到报名管理，参赛方看不到审计。 */
export default function AppLayout() {
  const { user, logout, refresh, hasRole } = useAuth()
  const { message } = App.useApp()
  const navigate = useNavigate()
  const location = useLocation()
  const [collapsed, setCollapsed] = useState(false)
  const [accountOpen, setAccountOpen] = useState(false)
  const [savingProfile, setSavingProfile] = useState(false)
  const [savingPassword, setSavingPassword] = useState(false)
  const [profileForm] = Form.useForm()
  const [passwordForm] = Form.useForm()

  const unread = useQuery({
    queryKey: ['unread-count'],
    queryFn: api.unreadCount,
    refetchInterval: 30_000,
  })

  const canSchoolReview = hasRole('TEACHER', 'ADMIN')
  const pendingSchoolReviews = useQuery({
    queryKey: ['school-review-queue', 'PENDING'],
    queryFn: () => api.schoolReviewQueue(undefined, 'PENDING'),
    enabled: canSchoolReview,
    refetchInterval: 30_000,
  })

  const items: MenuProps['items'] = useMemo(() => {
    const unreadCount = unread.data?.count ?? 0
    const pendingSchoolCount = pendingSchoolReviews.data?.length ?? 0

    const groups: NonNullable<MenuProps['items']> = [
      {
        type: 'group',
        label: collapsed ? '赛事' : '赛事中心',
        children: [
          {
            key: '/competitions',
            icon: <BankOutlined />,
            label: <Link to="/competitions">赛事列表</Link>,
          },
          {
            key: '/notifications',
            icon: <BellOutlined />,
            label: (
              <Space size={8}>
                <Link to="/notifications">站内通知</Link>
                {unreadCount > 0 && <Badge count={unreadCount} size="small" />}
              </Space>
            ),
          },
        ],
      },
    ]

    const teamChildren: NonNullable<MenuProps['items']> = []
    if (hasRole('CAPTAIN', 'MEMBER', 'TEACHER')) {
      teamChildren.push({
        key: '/my-team',
        icon: <TeamOutlined />,
        label: <Link to="/my-team">我的队伍与提交</Link>,
      })
    }
    if (canSchoolReview) {
      teamChildren.push({
        key: '/school-review',
        icon: <CheckCircleOutlined />,
        label: (
          <Space size={8}>
            <Link to="/school-review">学校审核</Link>
            {pendingSchoolCount > 0 && <Badge count={pendingSchoolCount} size="small" />}
          </Space>
        ),
      })
    }
    if (hasRole('CAPTAIN', 'MEMBER', 'TEACHER', 'ADMIN')) {
      teamChildren.push({
        key: '/collaboration',
        icon: <TeamOutlined />,
        label: <Link to="/collaboration">协作复审</Link>,
      })
    }
    if (teamChildren.length > 0) {
      groups.push({
        type: 'group',
        label: collapsed ? '校审' : '参赛与校审',
        children: teamChildren,
      })
    }

    const reviewChildren: NonNullable<MenuProps['items']> = []
    if (hasRole('JUDGE', 'ADMIN')) {
      reviewChildren.push(
        {
          key: '/judge',
          icon: <SolutionOutlined />,
          label: <Link to="/judge">双盲评审任务</Link>,
        },
        {
          key: '/ai-assessments',
          icon: <RobotOutlined />,
          label: <Link to="/ai-assessments">AI 预评级分流</Link>,
        },
      )
    }
    if (hasRole('ADMIN')) {
      reviewChildren.push(
        {
          key: '/paper-library',
          icon: <FolderOpenOutlined />,
          label: <Link to="/paper-library">论文库与批量评级</Link>,
        },
        {
          key: '/review-ops',
          icon: <SafetyCertificateOutlined />,
          label: <Link to="/review-ops">评审运营台</Link>,
        },
      )
    }
    if (hasRole('CAPTAIN', 'MEMBER', 'TEACHER', 'ADMIN')) {
      reviewChildren.push({
        key: '/results',
        icon: <TrophyOutlined />,
        label: <Link to="/results">成绩与划线</Link>,
      })
    }
    if (hasRole('CAPTAIN', 'TEACHER', 'ADMIN')) {
      reviewChildren.push({
        key: '/appeals',
        icon: <FileSearchOutlined />,
        label: <Link to="/appeals">申诉复核</Link>,
      })
    }
    groups.push({
      type: 'group',
      label: collapsed ? '评审' : '双盲评审与定奖',
      children: reviewChildren,
    })

    if (hasRole('ADMIN', 'TEACHER')) {
      const govChildren: NonNullable<MenuProps['items']> = [
        {
          key: '/statistics',
          icon: <BarChartOutlined />,
          label: <Link to="/statistics">统计看板</Link>,
        },
      ]
      if (hasRole('ADMIN')) {
        govChildren.push(
          {
            key: '/exports',
            icon: <ExportOutlined />,
            label: <Link to="/exports">导出归档</Link>,
          },
          {
            key: '/audit',
            icon: <AuditOutlined />,
            label: <Link to="/audit">审计日志</Link>,
          },
          {
            key: '/admin',
            icon: <SettingOutlined />,
            label: <Link to="/admin">系统管理</Link>,
          },
        )
      }
      groups.push({
        type: 'group',
        label: collapsed ? '治理' : '治理与归档',
        children: govChildren,
      })
    }

    return groups
  }, [canSchoolReview, collapsed, hasRole, pendingSchoolReviews.data?.length, unread.data?.count])

  const allKeys = [
    '/competitions',
    '/notifications',
    '/my-team',
    '/school-review',
    '/collaboration',
    '/judge',
    '/ai-assessments',
    '/paper-library',
    '/review-ops',
    '/results',
    '/appeals',
    '/statistics',
    '/exports',
    '/audit',
    '/admin',
  ]
  const selected = allKeys.find((k) => location.pathname.startsWith(k)) ?? '/competitions'
  const routeInfo =
    ROUTE_META.find((r) => location.pathname.startsWith(r.prefix)) ?? ROUTE_META[1]

  return (
    <Layout style={{ minHeight: '100vh' }}>
      <Sider
        className="mmcm-sider"
        theme="dark"
        width={236}
        collapsible
        collapsed={collapsed}
        onCollapse={setCollapsed}
      >
        <div
          style={{
            padding: collapsed ? '18px 14px 14px' : '20px 18px 14px',
            borderBottom: '1px solid rgba(255,255,255,0.08)',
            display: 'flex',
            alignItems: 'center',
            gap: 10,
          }}
        >
          <div
            style={{
              width: 36,
              height: 36,
              borderRadius: 10,
              background: 'linear-gradient(135deg, #2563eb 0%, #0d9488 100%)',
              display: 'grid',
              placeItems: 'center',
              flexShrink: 0,
              boxShadow: '0 6px 14px rgba(37,99,235,0.35)',
            }}
          >
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none">
              <path
                d="M17 5H7l5 7-5 7h10"
                stroke="#fff"
                strokeWidth="2.2"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </div>
          {!collapsed && (
            <div style={{ lineHeight: 1.25 }}>
              <div style={{ color: '#f8fafc', fontWeight: 700, fontSize: 15, letterSpacing: 0.3 }}>
                数模竞赛评审平台
              </div>
              <div style={{ color: '#94a3b8', fontSize: 11 }}>
                MMCM · 评阅驱动架构
              </div>
            </div>
          )}
        </div>

        <Menu
          theme="dark"
          mode="inline"
          selectedKeys={[selected]}
          items={items}
          style={{ borderInlineEnd: 0, paddingBottom: 16 }}
        />
      </Sider>

      <Layout>
        <Header
          className="mmcm-header"
          style={{
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 16,
            paddingInline: 24,
            height: 62,
          }}
        >
          <Space size={10} wrap>
            <Typography.Text strong style={{ fontSize: 15, color: '#0f172a' }}>
              {routeInfo.title}
            </Typography.Text>
            <Tag color="geekblue" style={{ borderRadius: 999, marginInlineEnd: 0 }}>
              {routeInfo.badge}
            </Tag>
          </Space>

          <Space size={14} wrap>
            {user?.school && (
              <Tag color="cyan" style={{ borderRadius: 999 }}>
                {user.school}
              </Tag>
            )}
            <Space size={8}>
              <Button
                type="text"
                size="small"
                onClick={() => {
                  profileForm.setFieldsValue({
                    name: user?.name,
                    school: user?.school ?? '',
                  })
                  setAccountOpen(true)
                }}
              >
                <Avatar
                  size="small"
                  style={{
                    background: 'linear-gradient(135deg, #1e40af 0%, #0d9488 100%)',
                    fontWeight: 600,
                    marginRight: 6,
                  }}
                >
                  {user?.name?.[0] ?? '?'}
                </Avatar>
                <Typography.Text strong>{user?.name}</Typography.Text>
              </Button>
              {user && <Tag color="blue">{roleLabel(user.role)}</Tag>}
            </Space>
            <Button
              size="small"
              type="text"
              icon={<LogoutOutlined />}
              onClick={() => {
                logout()
                navigate('/login', { replace: true })
              }}
            >
              退出
            </Button>
          </Space>
        </Header>

        <Content className="mmcm-content" style={{ padding: '24px 28px' }}>
          <div style={{ maxWidth: 1320, margin: '0 auto' }}>
            <div key={location.pathname} className="mmcm-page-enter">
              <Outlet />
            </div>
          </div>
        </Content>
      </Layout>

      <Modal
        title="账号设置"
        open={accountOpen}
        onCancel={() => setAccountOpen(false)}
        footer={null}
        destroyOnClose
      >
        <Tabs
          items={[
            {
              key: 'profile',
              label: '个人资料',
              children: (
                <Form
                  form={profileForm}
                  layout="vertical"
                  onFinish={async (values: { name: string; school?: string }) => {
                    setSavingProfile(true)
                    try {
                      await api.updateMe({
                        name: values.name,
                        school: values.school?.trim() || undefined,
                      })
                      await refresh()
                      message.success('个人资料已更新')
                    } catch (e) {
                      message.error((e as Error).message)
                    } finally {
                      setSavingProfile(false)
                    }
                  }}
                >
                  <Form.Item name="name" label="姓名" rules={[{ required: true, min: 2 }]}>
                    <Input />
                  </Form.Item>
                  <Form.Item name="school" label="学校">
                    <Input />
                  </Form.Item>
                  <Button type="primary" htmlType="submit" loading={savingProfile}>
                    保存资料
                  </Button>
                </Form>
              ),
            },
            {
              key: 'password',
              label: '修改密码',
              children: (
                <Form
                  form={passwordForm}
                  layout="vertical"
                  onFinish={async (values: {
                    old_password: string
                    new_password: string
                    confirm: string
                  }) => {
                    if (values.new_password !== values.confirm) {
                      message.error('两次输入的新密码不一致')
                      return
                    }
                    setSavingPassword(true)
                    try {
                      await api.changePassword({
                        old_password: values.old_password,
                        new_password: values.new_password,
                      })
                      message.success('密码已修改')
                      passwordForm.resetFields()
                    } catch (e) {
                      message.error((e as Error).message)
                    } finally {
                      setSavingPassword(false)
                    }
                  }}
                >
                  <Form.Item
                    name="old_password"
                    label="原密码"
                    rules={[{ required: true, message: '请输入原密码' }]}
                  >
                    <Input.Password />
                  </Form.Item>
                  <Form.Item
                    name="new_password"
                    label="新密码"
                    rules={[{ required: true, min: 8, message: '至少 8 位' }]}
                  >
                    <Input.Password />
                  </Form.Item>
                  <Form.Item
                    name="confirm"
                    label="确认新密码"
                    rules={[{ required: true, message: '请再次输入新密码' }]}
                  >
                    <Input.Password />
                  </Form.Item>
                  <Button type="primary" htmlType="submit" loading={savingPassword}>
                    修改密码
                  </Button>
                </Form>
              ),
            },
          ]}
        />
      </Modal>
    </Layout>
  )
}
