import { useEffect, useMemo, useState } from 'react'
import { getResults } from '../api.js'

function CoachDashboard({ user }) {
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

  const latestAnswers = useMemo(() => {
    const latestByPlayerAndChampion = new Map()
    for (const answer of answers) {
      const key = answer.user_id === null
        ? `historical-${answer.answer_id}`
        : `${answer.user_id}-${answer.champion}`
      const current = latestByPlayerAndChampion.get(key)
      if (!current || answer.answer_id > current.answer_id) {
        latestByPlayerAndChampion.set(key, answer)
      }
    }
    return [...latestByPlayerAndChampion.values()].sort((first, second) => second.answer_id - first.answer_id)
  }, [answers])

  const quadrants = useMemo(() => {
    const grouped = {
      sureRight: { confidence: 'Sure', result: 'Right', answers: [] },
      sureWrong: { confidence: 'Sure', result: 'Wrong', answers: [] },
      guessingRight: { confidence: 'Guessing', result: 'Right', answers: [] },
      guessingWrong: { confidence: 'Guessing', result: 'Wrong', answers: [] },
    }
    for (const answer of latestAnswers) {
      const confidence = answer.confidence === 'sure' ? 'sure' : 'guessing'
      const result = answer.result === 'right' ? 'Right' : 'Wrong'
      grouped[`${confidence}${result}`].answers.push(answer)
    }
    return Object.entries(grouped)
  }, [latestAnswers])

  return (
    <section className="page-section" aria-labelledby="coach-dashboard-title">
      <div className="section-heading">
        <div>
          <p className="eyebrow">Coach workspace</p>
          <h2 id="coach-dashboard-title">Latest player answers</h2>
          <p>Signed in as {user.display_name}. Each linked player appears once per champion, using their latest saved answer.</p>
        </div>
      </div>
      {loading && <p className="notice" role="status">Loading player results…</p>}
      {error && <p className="notice error" role="alert">Could not load results: {error}</p>}
      {!loading && !error && latestAnswers.length === 0 && (
        <p className="notice">No quiz answers have been saved yet.</p>
      )}
      {!loading && !error && latestAnswers.length > 0 && (
        <div className="coach-grid">
          {quadrants.map(([key, quadrant]) => (
            <section
              className={`result-quadrant ${key === 'sureWrong' ? 'sure-wrong' : ''}`}
              key={key}
              aria-labelledby={`${key}-title`}
            >
              <h3 id={`${key}-title`}>{quadrant.confidence} · {quadrant.result} <span>({quadrant.answers.length})</span></h3>
              {quadrant.answers.length === 0 ? (
                <p className="empty-quadrant">No latest answers in this group.</p>
              ) : (
                <ul>
                  {quadrant.answers.map((answer) => (
                    <li key={answer.answer_id}>
                      <strong>{answer.player_name}</strong>
                      <span>{answer.champion} · {answer.choice}</span>
                      {answer.user_id === null && <small>Historical answer · ownership not linked</small>}
                    </li>
                  ))}
                </ul>
              )}
            </section>
          ))}
        </div>
      )}
    </section>
  )
}

export default CoachDashboard