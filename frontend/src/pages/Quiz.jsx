import { useEffect, useRef, useState } from 'react'
import { getQuiz, getTeams, submitAnswer } from '../api.js'

function Quiz() {
  const [teams, setTeams] = useState([])
  const [teamId, setTeamId] = useState('')
  const [teamsLoading, setTeamsLoading] = useState(true)
  const [teamError, setTeamError] = useState('')
  const [quizRound, setQuizRound] = useState(0)
  const [quizData, setQuizData] = useState(null)
  const [playerName, setPlayerName] = useState('')
  const [questionIndex, setQuestionIndex] = useState(0)
  const [choice, setChoice] = useState('')
  const [confidence, setConfidence] = useState('')
  const [feedback, setFeedback] = useState(null)
  const [submitError, setSubmitError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const requestVersion = useRef(0)
  const submissionInFlight = useRef(false)

  useEffect(() => {
    let active = true
    getTeams()
      .then((teamList) => {
        if (!active) return
        const availableTeams = Array.isArray(teamList) ? teamList : []
        setTeams(availableTeams)
        setTeamId((current) => availableTeams.some((team) => team.team_id === current)
          ? current
          : availableTeams[0]?.team_id || '')
      })
      .catch((error) => {
        if (active) setTeamError(error.message)
      })
      .finally(() => {
        if (active) setTeamsLoading(false)
      })

    return () => { active = false }
  }, [])

  useEffect(() => {
    let active = true
    if (teamId) {
      const version = ++requestVersion.current
      getQuiz(teamId)
        .then((data) => {
          if (active && requestVersion.current === version) {
            setQuizData({
              teamId,
              round: quizRound,
              questions: Array.isArray(data?.questions) ? data.questions : [],
              error: '',
            })
          }
        })
        .catch((error) => {
          if (active && requestVersion.current === version) {
            setQuizData({ teamId, round: quizRound, questions: [], error: error.message })
          }
        })
    }

    return () => { active = false }
  }, [teamId, quizRound])

  function resetProgress() {
    setPlayerName('')
    setQuestionIndex(0)
    setChoice('')
    setConfidence('')
    setFeedback(null)
    setSubmitError('')
    setSubmitting(false)
    submissionInFlight.current = false
  }

  function changeTeam(event) {
    requestVersion.current += 1
    setTeamId(event.target.value)
    setQuizRound((round) => round + 1)
    resetProgress()
  }

  async function submitCurrentAnswer(event) {
    event.preventDefault()
    if (!currentQuestion || !playerName.trim() || !choice || !confidence || submissionInFlight.current) {
      return
    }

    const version = requestVersion.current
    submissionInFlight.current = true
    setSubmitting(true)
    setSubmitError('')
    try {
      const answer = await submitAnswer({
        team_id: teamId,
        player_name: playerName.trim(),
        champion: currentQuestion.champion,
        choice,
        confidence,
      })
      if (requestVersion.current === version) setFeedback(answer)
    } catch (error) {
      if (requestVersion.current === version) setSubmitError(error.message)
    } finally {
      if (requestVersion.current === version) {
        submissionInFlight.current = false
        setSubmitting(false)
      }
    }
  }

  function advanceQuestion() {
    setQuestionIndex((index) => index + 1)
    setChoice('')
    setConfidence('')
    setFeedback(null)
    setSubmitError('')
  }

  function startNewQuiz() {
    requestVersion.current += 1
    resetProgress()
    setQuizRound((round) => round + 1)
  }

  const selectedTeam = teams.find((team) => team.team_id === teamId)
  const currentQuiz = quizData?.teamId === teamId && quizData?.round === quizRound ? quizData : null
  const questions = currentQuiz?.questions || []
  const currentQuestion = questions[questionIndex]
  const quizLoading = Boolean(teamId && !currentQuiz)

  return (
    <section className="page-section" aria-labelledby="quiz-title">
      <div className="section-heading">
        <div>
          <p className="eyebrow">Pick your read</p>
          <h2 id="quiz-title">Team habit quiz</h2>
          <p>Answer each question based on the team’s recent pick rate.</p>
        </div>
        <label className="team-picker">
          <span>Team</span>
          <select
            value={teamId}
            onChange={changeTeam}
            disabled={teamsLoading || teams.length === 0}
          >
            {teams.length === 0 && <option value="">No teams available</option>}
            {teams.map((team) => (
              <option key={team.team_id} value={team.team_id}>
                {team.name || `Team ${team.team_id}`}
              </option>
            ))}
          </select>
        </label>
      </div>

      {teamsLoading && <p className="notice" role="status">Loading teams…</p>}
      {teamError && <p className="notice error" role="alert">Could not load teams: {teamError}</p>}
      {!teamsLoading && !teamError && teams.length === 0 && (
        <p className="notice">No teams with pick data are available.</p>
      )}

      <aside className="thresholds" aria-labelledby="threshold-title">
        <h3 id="threshold-title">How the choices map to pick rates</h3>
        <ul>
          <li><strong>Still picks:</strong> at least 3/4 as often as before.</li>
          <li><strong>Picks less:</strong> at least 4/10 but less than 3/4 as often.</li>
          <li><strong>Stopped:</strong> below 4/10 as often.</li>
        </ul>
      </aside>

      {quizLoading && <p className="notice" role="status">Loading quiz…</p>}
      {currentQuiz?.error && <p className="notice error" role="alert">Could not load quiz: {currentQuiz.error}</p>}
      {currentQuiz && !currentQuiz.error && questions.length === 0 && (
        <p className="notice">No quiz questions are available for this team.</p>
      )}
      {currentQuestion && (
        <div className="quiz-panel">
          {feedback ? (
            <section className={`quiz-feedback ${feedback.result === 'right' ? 'feedback-right' : 'feedback-wrong'}`} aria-live="polite">
              <p className="eyebrow">Question {questionIndex + 1} of {questions.length}</p>
              <h3>{feedback.result === 'right' ? 'Right' : 'Wrong'}</h3>
              <p>{currentQuestion.prompt}</p>
              <dl className="feedback-counts">
                <div>
                  <dt>Older period</dt>
                  <dd>{feedback.old_count}/{feedback.old_total}</dd>
                </div>
                <div>
                  <dt>Recent period</dt>
                  <dd>{feedback.new_count}/{feedback.new_total}</dd>
                </div>
              </dl>
              <button type="button" className="primary-button" onClick={advanceQuestion}>
                {questionIndex + 1 < questions.length ? 'Next question' : 'Finish quiz'}
              </button>
            </section>
          ) : (
            <form className="quiz-form" onSubmit={submitCurrentAnswer}>
              <p className="eyebrow">Question {questionIndex + 1} of {questions.length}</p>
              <h3>{currentQuestion.prompt}</h3>
              <label className="quiz-name">
                <span>Player name (use an invented name)</span>
                <input
                  type="text"
                  value={playerName}
                  onChange={(event) => setPlayerName(event.target.value)}
                  placeholder="For example, Demo Jungler"
                  autoComplete="off"
                  maxLength={60}
                  required
                />
              </label>

              <fieldset className="quiz-fieldset">
                <legend>Your answer</legend>
                <div className="choice-list">
                  {currentQuestion.choices.map((option) => (
                    <label className="choice-option" key={option}>
                      <input
                        type="radio"
                        name="choice"
                        value={option}
                        checked={choice === option}
                        onChange={(event) => setChoice(event.target.value)}
                        disabled={submitting}
                        required
                      />
                      <span>{option}</span>
                    </label>
                  ))}
                </div>
              </fieldset>

              <fieldset className="quiz-fieldset">
                <legend>Confidence</legend>
                <div className="confidence-options">
                  {[
                    ['sure', 'Sure'],
                    ['guessing', 'Guessing'],
                  ].map(([value, label]) => (
                    <label className="choice-option" key={value}>
                      <input
                        type="radio"
                        name="confidence"
                        value={value}
                        checked={confidence === value}
                        onChange={(event) => setConfidence(event.target.value)}
                        disabled={submitting}
                        required
                      />
                      <span>{label}</span>
                    </label>
                  ))}
                </div>
              </fieldset>

              {submitError && <p className="notice error" role="alert">Could not submit answer: {submitError}</p>}
              <button
                type="submit"
                className="primary-button"
                disabled={!playerName.trim() || !choice || !confidence || submitting}
              >
                {submitting ? 'Submitting…' : 'Submit answer'}
              </button>
            </form>
          )}
        </div>
      )}
      {currentQuiz && !currentQuiz.error && questions.length > 0 && !currentQuestion && (
        <section className="quiz-panel quiz-complete" aria-live="polite">
          <h3>Quiz complete</h3>
          <p>All {questions.length} questions have been answered.</p>
          <button type="button" className="primary-button" onClick={startNewQuiz}>Start another quiz</button>
        </section>
      )}
      {selectedTeam && <span className="visually-hidden" aria-live="polite">Selected team: {selectedTeam.name || selectedTeam.team_id}</span>}
    </section>
  )
}

export default Quiz