import { useState } from 'react'
import { demoLogin, login } from '../api.js'

function Login({ onAuthenticated, sessionExpired }) {
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [working, setWorking] = useState('')

  async function authenticate(action, label) {
    setWorking(label)
    setError('')
    try {
      const session = await action()
      onAuthenticated(session)
    } catch (requestError) {
      setError(requestError.message)
    } finally {
      setWorking('')
    }
  }

  function submitCredentials(event) {
    event.preventDefault()
    authenticate(() => login({ username: username.trim(), password }), 'login')
  }

  return (
    <main className="login-page">
      <section className="login-card" aria-labelledby="login-title">
        <p className="eyebrow">Welcome back</p>
        <h2 id="login-title">Sign in to ScoutDrill</h2>
        <p>Use your account to open the player or coach workspace.</p>
        {sessionExpired && <p className="notice" role="status">Your session expired. Please sign in again.</p>}
        <form className="login-form" onSubmit={submitCredentials}>
          <label>
            <span>Username</span>
            <input
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="username"
              required
            />
          </label>
          <label>
            <span>Password</span>
            <input
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete="current-password"
              required
            />
          </label>
          {error && <p className="notice error" role="alert">Could not sign in: {error}</p>}
          <button type="submit" className="primary-button" disabled={Boolean(working)}>
            {working === 'login' ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
        <div className="demo-login">
          <h3>Local demo access</h3>
          <p>Demo sign-in works only when the server explicitly enables local demo authentication.</p>
          <div className="demo-buttons">
            <button
              type="button"
              className="secondary-button"
              disabled={Boolean(working)}
              onClick={() => authenticate(() => demoLogin('player'), 'player')}
            >
              {working === 'player' ? 'Opening player…' : 'Demo Player'}
            </button>
            <button
              type="button"
              className="secondary-button"
              disabled={Boolean(working)}
              onClick={() => authenticate(() => demoLogin('coach'), 'coach')}
            >
              {working === 'coach' ? 'Opening coach…' : 'Demo Coach'}
            </button>
          </div>
        </div>
      </section>
    </main>
  )
}

export default Login