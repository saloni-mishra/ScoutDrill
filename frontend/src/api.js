const API_BASE_URL = 'http://localhost:8000'

async function request(path, options) {
  const response = await fetch(`${API_BASE_URL}${path}`, options)
  const body = await response.json().catch(() => null)

  if (!response.ok) {
    throw new Error(body?.detail || `Request failed (${response.status})`)
  }

  return body
}

export function getTeams() {
  return request('/teams')
}

export function getMatchup(teamId) {
  return request(`/matchup?team_id=${encodeURIComponent(teamId)}`)
}

export function getQuiz(teamId) {
  return request(`/quiz?team_id=${encodeURIComponent(teamId)}`)
}

export function submitAnswer(answer) {
  return request('/answers', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(answer),
  })
}