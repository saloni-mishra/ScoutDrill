import { useEffect, useState } from 'react'
import { getResults } from '../api.js'

function PlayerDashboard({ user }) {
  const [answers, setAnswers] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  useEffect(() => {
    let active = true
    getResults()
      .then((rows) => {
        if (active) setAnswers(Array.isArray(rows) ? rows : [])
      })
      .catch((requestError) => {
        if (active) setError(requestError.message)
      })
      .finally(() => {
        if (active) setLoading(false)
      })
    return () => { active = false }
  }, [])

  return (
    <section className="page-section" aria-labelledby="player-dashboard-title">
      <div className="section-heading">
        <div>
          <p className="eyebrow">Player workspace</p>
          <h2 id="player-dashboard-title">Your quiz results</h2>
          <p>Signed in as {user.display_name}. These saved answers belong to your account.</p>
        </div>
      </div>
      {loading && <p className="notice" role="status">Loading your results…</p>}
      {error && <p className="notice error" role="alert">Could not load results: {error}</p>}
      {!loading && !error && answers.length === 0 && (
        <p className="notice">You have not submitted any quiz answers yet.</p>
      )}
      {answers.length > 0 && !error && (
        <div className="answer-list">
          {answers.map((answer) => (
            <article className="answer-card" key={answer.answer_id}>
              <div className="answer-card-heading">
                <h3>{answer.champion}</h3>
                <span className={`result-badge result-${answer.result}`}>{answer.result}</span>
              </div>
              <p>{answer.choice} · {answer.confidence === 'sure' ? 'Sure' : 'Guessing'}</p>
              <dl className="answer-counts">
                <div><dt>Older</dt><dd>{answer.old_count}/{answer.old_total}</dd></div>
                <div><dt>Recent</dt><dd>{answer.new_count}/{answer.new_total}</dd></div>
              </dl>
            </article>
          ))}
        </div>
      )}
    </section>
  )
}

export default PlayerDashboard