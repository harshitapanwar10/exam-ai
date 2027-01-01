import { lazy, Suspense } from 'react'
import { Navigate, Route, Routes, useLocation } from 'react-router-dom'
import { useAuth } from './lib/auth'
import { AdminShell, StudentShell } from './components/Layout'
import { Loading } from './components/ui'
import Landing from './pages/Landing'
import { Login, Register, Forgot, AdminLogin } from './pages/Auth'

const page = (f: () => Promise<any>) => lazy(f)
const Dashboard = page(() => import('./pages/student/Dashboard'))
const Upload = page(() => import('./pages/student/Upload'))
const Papers = page(() => import('./pages/student/Papers'))
const PaperDetail = page(() => import('./pages/student/PaperDetail'))
const AnswerKeyPage = page(() => import('./pages/student/AnswerKey'))
const OmrPage = page(() => import('./pages/student/Omr'))
const Tests = page(() => import('./pages/student/Tests'))
const TestDetail = page(() => import('./pages/student/TestDetail'))
const Exam = page(() => import('./pages/student/Exam'))
const Results = page(() => import('./pages/student/Results'))
const ResultDetail = page(() => import('./pages/student/ResultDetail'))
const Analytics = page(() => import('./pages/student/Analytics'))
const Saved = page(() => import('./pages/student/Saved'))
const Wrong = page(() => import('./pages/student/Wrong'))
const Leaderboard = page(() => import('./pages/student/Leaderboard'))
const Notifications = page(() => import('./pages/student/Notifications'))
const Settings = page(() => import('./pages/student/Settings'))
const AOverview = page(() => import('./pages/admin/Overview'))
const AUsers = page(() => import('./pages/admin/Users'))
const AUser = page(() => import('./pages/admin/UserDetail'))
const APapers = page(() => import('./pages/admin/Papers'))
const ATests = page(() => import('./pages/admin/Tests'))
const AResults = page(() => import('./pages/admin/Results'))
const AActivity = page(() => import('./pages/admin/Activity'))
const AReports = page(() => import('./pages/admin/Reports'))
const AAIEngine = page(() => import('./pages/admin/AIEngine'))
const ALibrary = page(() => import('./pages/admin/Library'))
const ASystem = page(() => import('./pages/admin/System'))
const ASettings = page(() => import('./pages/admin/SiteSettings'))
const StatusPage = page(() => import('./pages/Status'))
const AStaff = page(() => import('./pages/admin/Staff'))

function RequireAuth({ staff, children }: { staff?: boolean; children: JSX.Element }) {
  const { user, loading, isStaff } = useAuth(); const loc = useLocation()
  if (loading) return <Loading text="Restoring your session…" />
  if (!user) return <Navigate to={staff ? '/admin/login' : '/login'} state={{ from: loc.pathname + loc.search }} replace />
  if (staff && !isStaff) return <Navigate to="/app" replace />   // students never see admin screens (the API also refuses them)
  return children
}
function Guest({ children }: { children: JSX.Element }) {
  const { user, loading } = useAuth()
  if (loading) return <Loading />
  return user ? <Navigate to="/app" replace /> : children
}

export default function App() {
  return <Suspense fallback={<Loading />}><Routes>
    <Route path="/" element={<Landing />} />
    <Route path="/login" element={<Guest><Login /></Guest>} />
    <Route path="/register" element={<Guest><Register /></Guest>} />
    <Route path="/forgot-password" element={<Guest><Forgot /></Guest>} />
    <Route path="/status" element={<StatusPage />} />
    <Route path="/admin/login" element={<AdminLogin />} />
    <Route path="/app/exam/:attemptId" element={<RequireAuth><Exam /></RequireAuth>} />
    <Route path="/app" element={<RequireAuth><StudentShell /></RequireAuth>}>
      <Route index element={<Dashboard />} />
      <Route path="upload" element={<Upload />} />
      <Route path="papers" element={<Papers />} />
      <Route path="papers/:id" element={<PaperDetail />} />
      <Route path="papers/:id/answers" element={<AnswerKeyPage />} />
      <Route path="papers/:id/omr" element={<OmrPage />} />
      <Route path="tests" element={<Tests />} />
      <Route path="tests/:id" element={<TestDetail />} />
      <Route path="results" element={<Results />} />
      <Route path="results/:attemptId" element={<ResultDetail />} />
      <Route path="analytics" element={<Analytics />} />
      <Route path="saved" element={<Saved />} />
      <Route path="wrong" element={<Wrong />} />
      <Route path="leaderboard" element={<Leaderboard />} />
      <Route path="notifications" element={<Notifications />} />
      <Route path="settings" element={<Settings />} />
    </Route>
    <Route path="/admin" element={<RequireAuth staff><AdminShell /></RequireAuth>}>
      <Route index element={<AOverview />} />
      <Route path="users" element={<AUsers />} />
      <Route path="users/:id" element={<AUser />} />
      <Route path="papers" element={<APapers />} />
      <Route path="tests" element={<ATests />} />
      <Route path="results" element={<AResults />} />
      <Route path="activity" element={<AActivity />} />
      <Route path="reports" element={<AReports />} />
      <Route path="library" element={<ALibrary />} />
      <Route path="system" element={<ASystem />} />
      <Route path="settings" element={<ASettings />} />
      <Route path="staff" element={<AStaff />} />
      <Route path="ai" element={<AAIEngine />} />
    </Route>
    <Route path="*" element={<Navigate to="/" replace />} />
  </Routes></Suspense>
}
