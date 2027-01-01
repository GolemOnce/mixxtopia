import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'

import { formatDate } from '../lib/date'
import { OFFICIAL_ACCOUNT_LABELS, type OfficialAccount } from '../lib/officialAccounts'

interface PhotoSearchResult {
  official_id: string
  photo_url: string
  account: OfficialAccount
  posted_at: string
  title: string
  link: string
  similarity: number
}

// 서버(nginx·백엔드) 한도는 1MB. 긴 변 1024px JPEG로 줄이면 보통 수백 KB라 충분하고,
// 검색 모델은 어차피 224px로 줄여서 보므로 정확도 손해도 없다.
const MAX_SIDE = 1024
const JPEG_QUALITY = 0.9

async function toUploadJpeg(file: Blob): Promise<Blob> {
  const bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' })
  const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height))
  const canvas = document.createElement('canvas')
  canvas.width = Math.round(bitmap.width * scale)
  canvas.height = Math.round(bitmap.height * scale)
  const ctx = canvas.getContext('2d')
  if (!ctx) throw new Error('canvas')
  ctx.fillStyle = '#fff' // 투명 PNG는 흰 배경으로
  ctx.fillRect(0, 0, canvas.width, canvas.height)
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height)
  bitmap.close()
  return new Promise((resolve, reject) =>
    canvas.toBlob(
      (b) => (b ? resolve(b) : reject(new Error('toBlob'))),
      'image/jpeg',
      JPEG_QUALITY,
    ),
  )
}

function errorMessage(status: number, detail?: string): string {
  if (status === 429) return '검색을 너무 자주 했어요. 잠시 후 다시 시도해 주세요.'
  if (status === 503) return '사진 검색을 잠시 사용할 수 없어요. 잠시 후 다시 시도해 주세요.'
  return detail ?? `검색에 실패했어요. (${status})`
}

export default function PhotoSearch() {
  const inputRef = useRef<HTMLInputElement>(null)
  const [preview, setPreview] = useState<string | null>(null)
  const [results, setResults] = useState<PhotoSearchResult[] | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [dragging, setDragging] = useState(false)

  // 미리보기 주소는 다음 사진을 고르거나 페이지를 떠날 때 풀어준다
  useEffect(() => {
    return () => {
      if (preview) URL.revokeObjectURL(preview)
    }
  }, [preview])

  async function search(file: Blob) {
    if (!file.type.startsWith('image/')) {
      setError('사진 파일만 올릴 수 있어요.')
      return
    }
    setError('')
    setResults(null)
    setLoading(true)
    try {
      let upload: Blob
      try {
        upload = await toUploadJpeg(file)
      } catch {
        setError('이 사진 형식은 읽을 수 없어요. JPEG나 PNG로 올려 주세요.')
        return
      }
      setPreview(URL.createObjectURL(upload))
      const res = await fetch('/api/photos/searches', {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'image/jpeg' },
        body: upload,
      })
      const body = await res.json().catch(() => null)
      if (!res.ok) {
        setError(errorMessage(res.status, body?.detail))
        return
      }
      setResults(body.items)
    } catch {
      setError('검색 중 네트워크 오류가 났어요. 다시 시도해 주세요.')
    } finally {
      setLoading(false)
    }
  }

  function pickFile(files: FileList | null) {
    const file = files?.[0]
    if (file) void search(file)
  }

  // Ctrl+V로 클립보드 사진 바로 검색
  useEffect(() => {
    function onPaste(e: ClipboardEvent) {
      const item = Array.from(e.clipboardData?.items ?? []).find((i) => i.type.startsWith('image/'))
      const file = item?.getAsFile()
      if (file) void search(file)
    }
    window.addEventListener('paste', onPaste)
    return () => window.removeEventListener('paste', onPaste)
  }, [])

  const best = results?.[0]

  return (
    <div className="card">
      <h2>사진으로 찾기</h2>
      <p className="muted">
        사진을 올리면 공식 계정(공트·멤트)에 언제 올라온 사진인지 찾아줘요. 캡처나 잘린 사진도
        괜찮아요.
      </p>

      <div
        className={`photo-search-drop${dragging ? ' dragging' : ''}`}
        role="button"
        tabIndex={0}
        onClick={() => inputRef.current?.click()}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') inputRef.current?.click()
        }}
        onDragOver={(e) => {
          e.preventDefault()
          setDragging(true)
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDragging(false)
          pickFile(e.dataTransfer.files)
        }}
      >
        {preview ? (
          <img src={preview} alt="검색할 사진" className="photo-search-preview" />
        ) : (
          <div className="muted">사진을 끌어다 놓거나, 눌러서 고르거나, Ctrl+V로 붙여넣기</div>
        )}
        <input
          ref={inputRef}
          type="file"
          accept="image/*"
          hidden
          onChange={(e) => {
            pickFile(e.target.files)
            e.target.value = '' // 같은 파일을 다시 골라도 검색되게
          }}
        />
      </div>
      <div className="muted photo-search-note">올린 사진은 검색에만 쓰고 저장하지 않아요.</div>

      {loading && <div className="muted">찾는 중… (처음 검색은 몇 초 걸릴 수 있어요)</div>}
      {error && <div className="photo-search-error">{error}</div>}

      {results && results.length === 0 && <div className="muted">비슷한 사진을 찾지 못했어요.</div>}

      {best && (
        <div className="photo-search-best">
          가장 비슷한 사진: <strong>{formatDate(best.posted_at)}</strong>{' '}
          {OFFICIAL_ACCOUNT_LABELS[best.account]} 게시글
        </div>
      )}

      {results && results.length > 0 && (
        <div className="photo-search-results">
          {results.map((r) => (
            <Link
              key={r.photo_url}
              to={`/official/${r.official_id}`}
              className="photo-search-item"
              title={r.title}
            >
              <img src={r.photo_url} alt={r.title} loading="lazy" />
              <div className="photo-search-meta">
                <span>{formatDate(r.posted_at)}</span>
                <span className="muted">
                  {OFFICIAL_ACCOUNT_LABELS[r.account]} · {Math.round(r.similarity * 100)}%
                </span>
              </div>
            </Link>
          ))}
        </div>
      )}
    </div>
  )
}
