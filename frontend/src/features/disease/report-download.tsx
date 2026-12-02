import { useState } from 'react'
import { apiBlobUrl } from '@/lib/api-client'

const PRIMARY = 'rounded-full bg-paper px-4 py-2 text-sm font-medium text-ink-900 hover:bg-wheat-200 disabled:opacity-60'
const COMPACT = 'font-medium text-wheat-300 hover:underline disabled:opacity-60'

/** Downloads the server-made PDF report (result, symptoms, causes, action plan with prevention steps). */
export function DownloadReportButton({ id, compact = false }: { id: number; compact?: boolean }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  async function download() {
    setBusy(true)
    setError(null)
    try {
      const url = await apiBlobUrl(`/vision/disease-checks/${id}/report.pdf`)
      const a = document.createElement('a')
      a.href = url
      a.download = `agri-sense-disease-report-${id}.pdf`
      document.body.appendChild(a)
      a.click()
      a.remove()
      setTimeout(() => URL.revokeObjectURL(url), 10_000)
    } catch {
      setError('Could not download the report. Please try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <span className={compact ? 'block' : 'inline-flex flex-col'}>
      <button type="button" className={compact ? COMPACT : PRIMARY} disabled={busy} onClick={() => void download()}>
        {busy ? 'Preparing PDF…' : compact ? 'Download report (PDF)' : '⬇ Download report (PDF)'}
      </button>
      {error && <span role="alert" className="mt-1 text-xs text-signal-alert">{error}</span>}
    </span>
  )
}
