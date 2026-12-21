import { Suspense, lazy } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'
import { Space, Spin, Typography } from 'antd'

import AppLayout from './components/AppLayout'
import { useAuth } from './components/AuthContext'

const AdminPage = lazy(() => import('./pages/AdminPage'))
const AIPreAssessmentPage = lazy(() => import('./pages/AIPreAssessmentPage'))
const AppealsPage = lazy(() => import('./pages/AppealsPage'))
const AuditPage = lazy(() => import('./pages/AuditPage'))
const CollaborationPage = lazy(() => import('./pages/CollaborationPage'))
const CompetitionDetailPage = lazy(() => import('./pages/CompetitionDetailPage'))
const CompetitionListPage = lazy(() => import('./pages/CompetitionListPage'))
const ExportsPage = lazy(() => import('./pages/ExportsPage'))
const JudgeTasksPage = lazy(() => import('./pages/JudgeTasksPage'))
const LoginPage = lazy(() => import('./pages/LoginPage'))
const MyTeamPage = lazy(() => import('./pages/MyTeamPage'))
const NotificationsPage = lazy(() => import('./pages/NotificationsPage'))
const PaperLibraryPage = lazy(() => import('./pages/PaperLibraryPage'))
const ResultsPage = lazy(() => import('./pages/ResultsPage'))
const RegisterPage = lazy(() => import('./pages/RegisterPage'))
const ReviewOpsPage = lazy(() => import('./pages/ReviewOpsPage'))
const SchoolReviewPage = lazy(() => import('./pages/SchoolReviewPage'))
const StatisticsPage = lazy(() => import('./pages/StatisticsPage'))

function RequireAuth({ children }: { children: React.ReactNode }) {
  const { user } = useAuth()
  if (!user) return <Navigate to="/login" replace />
  return <>{children}</>
}

type Role = 'ADMIN' | 'JUDGE' | 'TEACHER' | 'CAPTAIN' | 'MEMBER'

function RequireRole({ roles, children }: { roles: Role[]; children: React.ReactNode }) {
  const { user } = useAuth()
  if (!user) return <Navigate to="/login" replace />
  if (!roles.includes(user.role)) return <Navigate to="/competitions" replace />
  return <>{children}</>
}

export default function AppRoutes() {
  return (
    <Suspense
      fallback={
        <div style={{ minHeight: '60vh', display: 'grid', placeItems: 'center' }}>
          <Space direction="vertical" align="center" size={12}>
            <Spin size="large" />
            <Typography.Text type="secondary">页面加载中…</Typography.Text>
          </Space>
        </div>
      }
    >
      <Routes>
        <Route path="/login" element={<LoginPage />} />
        <Route path="/register" element={<RegisterPage />} />
        <Route
          path="/"
          element={
            <RequireAuth>
              <AppLayout />
            </RequireAuth>
          }
        >
          <Route index element={<Navigate to="/competitions" replace />} />
          <Route path="competitions" element={<CompetitionListPage />} />
          <Route path="competitions/:id" element={<CompetitionDetailPage />} />
          <Route
            path="my-team"
            element={
              <RequireRole roles={['CAPTAIN', 'MEMBER', 'TEACHER', 'ADMIN']}>
                <MyTeamPage />
              </RequireRole>
            }
          />
          <Route
            path="school-review"
            element={
              <RequireRole roles={['TEACHER', 'ADMIN']}>
                <SchoolReviewPage />
              </RequireRole>
            }
          />
          <Route
            path="judge"
            element={
              <RequireRole roles={['JUDGE', 'ADMIN']}>
                <JudgeTasksPage />
              </RequireRole>
            }
          />
          <Route
            path="results"
            element={
              <RequireRole roles={['CAPTAIN', 'MEMBER', 'TEACHER', 'ADMIN']}>
                <ResultsPage />
              </RequireRole>
            }
          />
          <Route path="notifications" element={<NotificationsPage />} />
          <Route
            path="appeals"
            element={
              <RequireRole roles={['CAPTAIN', 'TEACHER', 'ADMIN']}>
                <AppealsPage />
              </RequireRole>
            }
          />
          <Route
            path="review-ops"
            element={
              <RequireRole roles={['ADMIN']}>
                <ReviewOpsPage />
              </RequireRole>
            }
          />
          <Route
            path="ai-assessments"
            element={
              <RequireRole roles={['JUDGE', 'ADMIN']}>
                <AIPreAssessmentPage />
              </RequireRole>
            }
          />
          <Route
            path="statistics"
            element={
              <RequireRole roles={['TEACHER', 'ADMIN']}>
                <StatisticsPage />
              </RequireRole>
            }
          />
          <Route
            path="exports"
            element={
              <RequireRole roles={['ADMIN']}>
                <ExportsPage />
              </RequireRole>
            }
          />
          <Route
            path="collaboration"
            element={
              <RequireRole roles={['CAPTAIN', 'MEMBER', 'TEACHER', 'ADMIN']}>
                <CollaborationPage />
              </RequireRole>
            }
          />
          <Route
            path="paper-library"
            element={
              <RequireRole roles={['ADMIN']}>
                <PaperLibraryPage />
              </RequireRole>
            }
          />
          <Route
            path="audit"
            element={
              <RequireRole roles={['ADMIN']}>
                <AuditPage />
              </RequireRole>
            }
          />
          <Route
            path="admin"
            element={
              <RequireRole roles={['ADMIN']}>
                <AdminPage />
              </RequireRole>
            }
          />
          <Route path="*" element={<Navigate to="/competitions" replace />} />
        </Route>
      </Routes>
    </Suspense>
  )
}
