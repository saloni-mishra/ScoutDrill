import { useEffect, useState } from 'react'
import './App.css'
import { clearAccessToken, getAccessToken, getMe, saveAccessToken } from './api.js'
import CoachDashboard from './pages/CoachDashboard.jsx'
import Login from './pages/Login.jsx'
import PlayerDashboard from './pages/PlayerDashboard.jsx'
import Scouting from './pages/Scouting.jsx'
import Quiz from './pages/Quiz.jsx'

function App() {
  const [user, setUser] = useState(null)
  const [authLoading, setAuthLoading] = useState(() => Boolean(getAccessToken()))
  const [sessionExpired, setSessionExpired] = useState(false)
  const [page, setPage] = useState('dashboard')
  const [visitedPages, setVisitedPages] = useState(() => new Set(['dashboard']))

  useEffect(() => {
    let active = true
    const handleExpired = () => {
      setUser(null)
      setSessionExpired(true)
      setPage('dashboard')
      setVisitedPages(new Set(['dashboard']))
    }
    window.addEventListener('scoutdrill-auth-expired', handleExpired)

    if (getAccessToken()) {
      getMe()
        .then((authenticatedUser) => {
          if (active) setUser(authenticatedUser)
        })
        .catch(() => {
          if (active) setUser(null)
        })
        .finally(() => {
          if (active) setAuthLoading(false)
        })
    }

    return () => {
      active = false
      window.removeEventListener('scoutdrill-auth-expired', handleExpired)
    }
  }, [])

  function navigate(nextPage) {
    setPage(nextPage)
    setVisitedPages((current) => new Set(current).add(nextPage))
  }

  function onAuthenticated(session) {
    saveAccessToken(session.access_token)
    setUser(session.user)
    setSessionExpired(false)
    setPage('dashboard')
    setVisitedPages(new Set(['dashboard']))
  }

  function logout() {
    clearAccessToken()
    setUser(null)
    setSessionExpired(false)
    setPage('dashboard')
    setVisitedPages(new Set(['dashboard']))
  }

  if (authLoading) {
    return <main className="app-shell"><p className="notice" role="status">Checking your session…</p></main>
  }

  if (!user) {
    return (
      <div className="app-shell">
        <header className="app-header login-header">
          <div>
            <p className="eyebrow">League of Legends</p>
            <h1>ScoutDrill</h1>
          </div>
        </header>
        <Login onAuthenticated={onAuthenticated} sessionExpired={sessionExpired} />
      </div>
    )
  }

  const navItems = user.role === 'coach'
    ? [['dashboard', 'Coach dashboard'], ['scouting', 'Scouting']]
    : [['dashboard', 'My results'], ['scouting', 'Scouting'], ['quiz', 'Quiz']]

  return (
    <div className="app-shell">
      <header className="app-header">
        <div>
          <p className="eyebrow">League of Legends</p>
          <h1>ScoutDrill</h1>
        </div>
        <div className="header-actions">
          <nav className="page-nav" aria-label="Main navigation">
            {navItems.map(([id, label]) => (
              <button
                type="button"
                key={id}
                aria-pressed={page === id}
                onClick={() => navigate(id)}
              >
                {label}
              </button>
            ))}
          </nav>
          <div className="signed-in-user">
            <span>{user.display_name}</span>
            <small>{user.role}</small>
          </div>
          <button type="button" className="logout-button" onClick={logout}>Log out</button>
        </div>
      </header>
      <main className="page-content">
        {visitedPages.has('dashboard') && (
          <div className="page-view" hidden={page !== 'dashboard'}>
            {user.role === 'coach' ? <CoachDashboard user={user} /> : <PlayerDashboard user={user} />}
          </div>
        )}
        {visitedPages.has('scouting') && (
          <div className="page-view" hidden={page !== 'scouting'}><Scouting /></div>
        )}
        {visitedPages.has('quiz') && (
          <div className="page-view" hidden={page !== 'quiz'}>
            <Quiz user={user} />
          </div>
        )}
      </main>
    </div>
  )
}

export default App
