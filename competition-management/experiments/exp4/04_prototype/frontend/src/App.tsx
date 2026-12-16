import { Suspense, lazy } from 'react'
import { Navigate, Route, Routes } from 'react-router-dom'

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

export default function AppRoutes() {
  return (
    <Suspense fallback={<div style={{ padding: 24 }}>加载中…</div>}>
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
        <Route path="my-team" element={<MyTeamPage />} />
        <Route path="school-review" element={<SchoolReviewPage />} />
        <Route path="judge" element={<JudgeTasksPage />} />
        <Route path="results" element={<ResultsPage />} />
        <Route path="notifications" element={<NotificationsPage />} />
        <Route path="appeals" element={<AppealsPage />} />
        <Route path="review-ops" element={<ReviewOpsPage />} />
        <Route path="ai-assessments" element={<AIPreAssessmentPage />} />
        <Route path="statistics" element={<StatisticsPage />} />
        <Route path="exports" element={<ExportsPage />} />
        <Route path="collaboration" element={<CollaborationPage />} />
        <Route path="audit" element={<AuditPage />} />
        <Route path="admin" element={<AdminPage />} />
        <Route path="*" element={<Navigate to="/competitions" replace />} />
      </Route>
      </Routes>
    </Suspense>
  )
}
