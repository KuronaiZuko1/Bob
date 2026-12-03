import React, { useContext, useState, useEffect } from 'react'
import { useSettings } from '../hooks/useApi'
import { ToastContext } from '../App'
import client from '../api/client'

export default function EmailSettings() {
  const { data: settingsData, refetch } = useSettings()
  const addToast = useContext(ToastContext)
  const [status, setStatus] = useState(null)
  const [loading, setLoading] = useState(false)
  const [ccAddress, setCcAddress] = useState('')
  const [testMode, setTestMode] = useState(true)
  const [savingPrefs, setSavingPrefs] = useState(false)

  useEffect(() => {
    if (settingsData) {
      setCcAddress(settingsData.email_default_cc || '')
      setTestMode(settingsData.test_mode ?? true)
    }
  }, [settingsData])

  useEffect(() => {
    // Check live Gmail token status on load
    client.get('/api/settings/gmail/status')
      .then((res) => {
        if (res.data?.connected) {
          setStatus({ msg: `✓ Connected as ${res.data.email || 'Authorized Gmail Account'}`, ok: true })
        }
      })
      .catch(() => {})
  }, [])

  async function startOAuth() {
    setLoading(true)
    try {
      const res = await client.post('/api/settings/gmail/auth-url')
      const authUrl = res.data?.auth_url
      if (authUrl) {
        if (window.electronAPI?.openExternal) {
          window.electronAPI.openExternal(authUrl)
        } else {
          window.open(authUrl, '_blank')
        }
        setStatus({ msg: 'Google OAuth page opened. Complete sign-in in your browser, then click "Check Status".', ok: true })
      }
    } catch (e) {
      setStatus({ msg: `Error: ${e.message}`, ok: false })
    } finally { setLoading(false) }
  }

  async function checkStatus() {
    setLoading(true)
    try {
      const res = await client.get('/api/settings/gmail/status')
      if (res.data?.connected) {
        setStatus({ msg: `✓ Connected as ${res.data.email || 'Authorized Gmail Account'}`, ok: true })
        addToast('Gmail connected successfully', 'success')
      } else {
        setStatus({ msg: 'Not connected yet. Complete the OAuth flow in your browser.', ok: false })
      }
    } catch (e) {
      setStatus({ msg: e.message, ok: false })
    } finally { setLoading(false) }
  }

  async function disconnect() {
    if (!window.confirm('Disconnect Gmail? BOB will not be able to send live email applications.')) return
    try {
      await client.delete('/api/settings/gmail/disconnect')
      addToast('Gmail disconnected', 'success')
      setStatus({ msg: 'Gmail disconnected.', ok: false })
      refetch()
    } catch (e) {
      addToast(e.message, 'error')
    }
  }

  async function saveEmailPrefs() {
    setSavingPrefs(true)
    try {
      await client.put('/api/settings', {
        email_default_cc: ccAddress.trim(),
        test_mode: testMode,
      })
      addToast('Email preferences saved', 'success')
      refetch()
    } catch (e) {
      addToast(`Failed to save: ${e.message}`, 'error')
    } finally {
      setSavingPrefs(false)
    }
  }

  return (
    <div className="page-scroll">
      <div className="section-header">
        <div>
          <div className="section-title">Email Settings (Gmail)</div>
          <div className="section-subtitle">Connect Gmail via official Google OAuth 2.0. BOB never stores your password.</div>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 'var(--space-4)' }}>
        <div className="card-title">Gmail OAuth 2.0</div>

        <div style={{ marginBottom: 'var(--space-4)', fontSize: 'var(--font-size-sm)', color: 'var(--text-secondary)' }}>
          BOB uses Gmail's official API to send job applications. Authentication uses Google OAuth 2.0 — you sign in directly with Google. BOB never sees your password.
        </div>

        <div style={{ display: 'flex', flexDirection: 'column', gap: 10, marginBottom: 'var(--space-4)' }}>
          {[
            'BOB never stores your Gmail password',
            'You can revoke access at any time via Google Account settings',
            'OAuth client credentials loaded securely from your local .env file',
          ].map(rule => (
            <div key={rule} style={{ display: 'flex', gap: 10, alignItems: 'center', fontSize: 'var(--font-size-sm)' }}>
              <span style={{ color: 'var(--success)', fontWeight: 700 }}>✓</span>
              <span style={{ color: 'var(--text-secondary)' }}>{rule}</span>
            </div>
          ))}
        </div>

        {status && (
          <div style={{ marginBottom: 'var(--space-4)', padding: 'var(--space-3)', borderRadius: 'var(--radius-md)', background: status.ok ? 'var(--success-subtle)' : 'var(--warning-subtle)', color: status.ok ? 'var(--success)' : 'var(--warning)', fontSize: 'var(--font-size-sm)' }}>
            {status.msg}
          </div>
        )}

        <div style={{ display: 'flex', gap: 'var(--space-3)', flexWrap: 'wrap' }}>
          <button className="btn btn-primary" onClick={startOAuth} disabled={loading}>Connect Gmail Account</button>
          <button className="btn btn-secondary" onClick={checkStatus} disabled={loading}>Check Status</button>
          <button className="btn btn-secondary" onClick={disconnect} style={{ color: 'var(--danger)' }}>Disconnect</button>
        </div>
      </div>

      <div className="card">
        <div className="card-title">Email Application Settings</div>
        <div className="form-group">
          <label className="form-label">Default CC Address (optional)</label>
          <input
            className="form-input"
            type="email"
            value={ccAddress}
            onChange={(e) => setCcAddress(e.target.value)}
            placeholder="yourcc@example.com"
            style={{ maxWidth: 360 }}
          />
          <div className="form-hint">Optionally CC yourself on every real application email sent.</div>
        </div>
        <div className="form-group">
          <label className="form-label">Test Mode</label>
          <div style={{ display: 'flex', alignItems: 'center', gap: 'var(--space-3)' }}>
            <input
              type="checkbox"
              id="test-mode"
              checked={testMode}
              onChange={(e) => setTestMode(e.target.checked)}
            />
            <label htmlFor="test-mode" style={{ color: 'var(--text-secondary)', fontSize: 'var(--font-size-sm)' }}>
              Simulate email sending without sending to real employers (uncheck when ready for live applications)
            </label>
          </div>
        </div>
        <button className="btn btn-primary" onClick={saveEmailPrefs} disabled={savingPrefs}>
          {savingPrefs ? 'Saving…' : 'Save Email Preferences'}
        </button>
      </div>
    </div>
  )
}
