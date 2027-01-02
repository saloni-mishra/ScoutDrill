import { useEffect, useState } from 'react'
import { getMatchup, getTeams } from '../api.js'

function percentage(count, total) {
  return total === 0 ? '—' : `${Math.round((count / total) * 100)}%`
}

function rate(count, total) {
  return `${count}/${total} (${percentage(count, total)})`
}

function ReceiptList({ title, series }) {
  return (
    <div className="receipt-group">
      <h4>{title}</h4>
      {series.length ? (
        <ul>
          {series.map((seriesId, index) => <li key={`${seriesId}-${index}`}>{seriesId}</li>)}
        </ul>
      ) : <p>No series in this period.</p>}
    </div>
  )
}

function Scouting() {
  const [teams, setTeams] = useState([])
  const [teamId, setTeamId] = useState('')
  const [teamsLoading, setTeamsLoading] = useState(true)
  const [teamError, setTeamError] = useState('')
  const [matchup, setMatchup] = useState(null)
  const [expanded, setExpanded] = useState({ teamId: '', champions: new Set() })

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
      getMatchup(teamId)
        .then((data) => {
          if (active) {
            setMatchup({ teamId, habits: Array.isArray(data) ? data : [], error: '' })
          }
        })
        .catch((error) => {
          if (active) setMatchup({ teamId, habits: [], error: error.message })
        })
    }

    return () => { active = false }
  }, [teamId])

  function toggleReceipts(champion) {
    setExpanded((current) => {
      const next = current.teamId === teamId ? new Set(current.champions) : new Set()
      if (next.has(champion)) next.delete(champion)
      else next.add(champion)
      return { teamId, champions: next }
    })
  }

  const selectedTeam = teams.find((team) => team.team_id === teamId)
  const currentMatchup = matchup?.teamId === teamId ? matchup : null
  const habits = currentMatchup?.habits || []
  const habitsLoading = Boolean(teamId && !currentMatchup)
  const habitsError = currentMatchup?.error || ''

  return (
    <section className="page-section" aria-labelledby="scouting-title">
      <div className="section-heading">
        <div>
          <p className="eyebrow">Pick trends</p>
          <h2 id="scouting-title">Scouting</h2>
          <p>Compare a team’s older and recent champion habits.</p>
        </div>
        <label className="team-picker">
          <span>Team</span>
          <select
            value={teamId}
            onChange={(event) => setTeamId(event.target.value)}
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
      {habitsLoading && <p className="notice" role="status">Loading habits…</p>}
      {habitsError && <p className="notice error" role="alert">Could not load habits: {habitsError}</p>}
      {!habitsLoading && !habitsError && teamId && habits.length === 0 && (
        <p className="notice">No habit data is available for {selectedTeam?.name || `team ${teamId}`}.</p>
      )}

      {habits.length > 0 && !habitsError && (
        <div className="habit-list" aria-label={`${selectedTeam?.name || `Team ${teamId}`} habits`}>
          {habits.map((habit, index) => {
            const isExpanded = expanded.teamId === teamId && expanded.champions.has(habit.champion)
            const detailsId = `receipts-${index}`
            return (
              <article className="habit-card" key={habit.champion}>
                <div className="habit-heading">
                  <div>
                    <h3>{habit.champion}</h3>
                    <span className={`status-badge status-${habit.status.toLowerCase().replaceAll(' ', '-')}`}>
                      {habit.status}
                    </span>
                  </div>
                  <button
                    type="button"
                    className="receipt-toggle"
                    aria-expanded={isExpanded}
                    aria-controls={detailsId}
                    onClick={() => toggleReceipts(habit.champion)}
                  >
                    {isExpanded ? 'Hide series IDs' : 'Show series IDs'}
                  </button>
                </div>
                <dl className="habit-rates">
                  <div>
                    <dt>Team</dt>
                    <dd>{rate(habit.old_count, habit.old_total)} <span aria-hidden="true">→</span> {rate(habit.new_count, habit.new_total)}</dd>
                  </div>
                  <div>
                    <dt>All teams</dt>
                    <dd>{rate(habit.all_old_count, habit.all_old_total)} <span aria-hidden="true">→</span> {rate(habit.all_new_count, habit.all_new_total)}</dd>
                  </div>
                </dl>
                {isExpanded && (
                  <div className="receipts" id={detailsId}>
                    <ReceiptList title="Older series" series={habit.old_series} />
                    <ReceiptList title="Recent series" series={habit.new_series} />
                  </div>
                )}
              </article>
            )
          })}
        </div>
      )}
    </section>
  )
}

export default Scouting