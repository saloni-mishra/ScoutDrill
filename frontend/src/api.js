const API_BASE_URL = 'http://localhost:8000'
const TOKEN_KEY = 'scoutdrill_access_token'

export function getAccessToken() {
  return sessionStorage.getItem(TOKEN_KEY)
}

export function saveAccessToken(token) {
  sessionStorage.setItem(TOKEN_KEY, token)
}

export function clearAccessToken() {
  sessionStorage.removeItem(TOKEN_KEY)
}

async function request(path, options = {}, authenticated = true) {
  const headers = new Headers(options.headers || {})
  const token = authenticated ? getAccessToken() : null
  if (token) headers.set('Authorization', `Bearer ${token}`)

  const response = await fetch(`${API_BASE_URL}${path}`, { ...options, headers })
  const body = await response.json().catch(() => null)

  if (!response.ok) {
    if (authenticated && response.status === 401) {
      clearAccessToken()
      window.dispatchEvent(new Event('scoutdrill-auth-expired'))
    }
    const error = new Error(body?.detail || `Request failed (${response.status})`)
    error.status = response.status
    throw error
  }

  return body
}

export function login(credentials) {
  return request('/login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(credentials),
  }, false)
}

export function demoLogin(role) {
  return request('/demo-login', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ role }),
  }, false)
}

export function getMe() {
  return request('/me')
}

export function getResults() {
  return request('/results')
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