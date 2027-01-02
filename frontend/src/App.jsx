import { useState } from 'react'
import './App.css'
import Scouting from './pages/Scouting.jsx'
import Quiz from './pages/Quiz.jsx'

function App() {
  const [page, setPage] = useState('scouting')
  const [visitedPages, setVisitedPages] = useState(() => new Set(['scouting']))

  function navigate(nextPage) {
    setPage(nextPage)
    setVisitedPages((current) => new Set(current).add(nextPage))
  }

  return (
    <div className="app-shell">
      <header className="app-header">
        <div>
          <p className="eyebrow">League of Legends</p>
          <h1>ScoutDrill</h1>
        </div>
        <nav className="page-nav" aria-label="Main navigation">
          <button
            type="button"
            aria-pressed={page === 'scouting'}
            onClick={() => navigate('scouting')}
          >
            Scouting
          </button>
          <button
            type="button"
            aria-pressed={page === 'quiz'}
            onClick={() => navigate('quiz')}
          >
            Quiz
          </button>
        </nav>
      </header>
      <main className="page-content">
        {visitedPages.has('scouting') && (
          <div className="page-view" hidden={page !== 'scouting'}>
            <Scouting />
          </div>
        )}
        {visitedPages.has('quiz') && (
          <div className="page-view" hidden={page !== 'quiz'}>
            <Quiz />
          </div>
        )}
      </main>
    </div>
  )
}

export default App
