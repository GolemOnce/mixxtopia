import { useMemo, useState } from 'react'

import { SITE_LABELS, totalDurationLabel, type PlaylistSong } from '../lib/playlist'
import { parsePlaylistText, resolveToSongs } from '../lib/playlistImport'
import Modal from './Modal'

// 원클릭 url만 담긴 .txt는 곡이 수백 개여도 수십 KB 수준이라 1MB면 넉넉하다. 잘못 고른
// 큰 파일(영상, 압축파일 등)을 통째로 읽어 브라우저가 멈추는 걸 막기 위한 상한.
const MAX_FILE_BYTES = 1024 * 1024

export default function PlaylistImportModal({
  songs,
  activeTitle,
  onCreate,
  onAppend,
  onClose,
}: {
  songs: PlaylistSong[]
  activeTitle: string
  onCreate: (title: string, songIds: string[]) => void
  onAppend: (songIds: string[]) => void
  onClose: () => void
}) {
  const [text, setText] = useState('')
  const [title, setTitle] = useState('가져온 플레이리스트')
  const [fileError, setFileError] = useState<string | null>(null)

  const parsed = useMemo(() => parsePlaylistText(text), [text])
  const resolved = useMemo(() => resolveToSongs(parsed.links, songs), [parsed, songs])
  const songById = useMemo(() => new Map(songs.map((s) => [s.music_id, s])), [songs])
  const matchedSongs = resolved.songIds
    .map((id) => songById.get(id))
    .filter((s): s is PlaylistSong => !!s)

  const hasInput = text.trim().length > 0
  const canImport = resolved.songIds.length > 0

  // 문제가 있는 파일이면 읽지 않고(또는 읽은 내용을 버리고) 안내만 띄운다 — 이미 입력해 둔
  // 내용은 덮어쓰지 않는다.
  async function handleFile(input: HTMLInputElement) {
    const file = input.files?.[0]
    // 같은 파일을 다시 골라도 onChange가 다시 불리게 선택값을 비운다.
    input.value = ''
    if (!file) return

    const isText = file.type === 'text/plain' || file.name.toLowerCase().endsWith('.txt')
    if (!isText) {
      setFileError('텍스트(.txt) 파일만 불러올 수 있습니다.')
      return
    }
    if (file.size > MAX_FILE_BYTES) {
      setFileError('파일이 너무 큽니다(최대 1MB). 원클릭 url이 담긴 .txt 파일인지 확인해 주세요.')
      return
    }

    let content: string
    try {
      content = await file.text()
    } catch {
      setFileError('파일을 읽지 못했습니다. 다시 시도해 주세요.')
      return
    }
    // 확장자만 .txt인 바이너리 파일(이름만 바꾼 이미지 등)은 널 문자가 섞여 있다.
    if (content.includes('\u0000')) {
      setFileError('텍스트 파일이 아닌 것 같습니다. 원클릭 url이 담긴 .txt 파일을 골라 주세요.')
      return
    }

    setFileError(null)
    setText(content)
  }

  function handleCreate() {
    if (!canImport) return
    onCreate(title.trim() || '가져온 플레이리스트', resolved.songIds)
    onClose()
  }

  function handleAppend() {
    if (!canImport) return
    onAppend(resolved.songIds)
    onClose()
  }

  return (
    <Modal onClose={onClose}>
      <h2>URL로 가져오기</h2>
      <div className="muted">
        원클릭 url을 붙여넣거나 저장해 둔 .txt 파일을 불러오세요. 링크가 여러 개면(멜론, 바이브 등)
        한 줄에 하나씩 순서대로 넣으면 됩니다.
      </div>

      <textarea
        className="playlist-import-input"
        value={text}
        onChange={(e) => {
          setText(e.target.value)
          setFileError(null)
        }}
        placeholder={'melonapp://play?menuid=0&ctype=1&cid=...\nflomusic://play/track?ids=...'}
        rows={6}
      />
      <div className="row">
        <label className="playlist-import-file">
          .txt 불러오기
          <input
            type="file"
            accept=".txt,text/plain"
            onChange={(e) => handleFile(e.currentTarget)}
          />
        </label>
      </div>
      {fileError && <div className="muted warn">{fileError}</div>}

      {hasInput && (
        <div className="playlist-import-summary">
          {parsed.links.length > 0 ? (
            <div>
              {resolved.sites.map((s) => SITE_LABELS[s]).join(', ')} 링크 {parsed.links.length}개 ·{' '}
              {resolved.songIds.length}곡 인식
              {matchedSongs.length > 0 && ` · 총 ${totalDurationLabel(matchedSongs)}`}
            </div>
          ) : (
            <div className="muted warn">인식할 수 있는 원클릭 url이 없습니다.</div>
          )}
          {resolved.unknownCount > 0 && (
            <div className="muted warn">
              {resolved.unknownCount}곡은 곡 목록에 없어 제외됩니다(엔믹스 관련 곡만 가져올 수
              있습니다).
            </div>
          )}
          {parsed.unrecognized.length > 0 && (
            <div className="muted warn">
              지원하지 않는 형식의 url {parsed.unrecognized.length}개는 무시됩니다.
            </div>
          )}
        </div>
      )}

      {matchedSongs.length > 0 && (
        <ol className="playlist-import-preview">
          {matchedSongs.map((s, i) => (
            <li key={`${s.music_id}-${i}`}>
              {s.song} <span className="muted">· {s.album}</span>
            </li>
          ))}
        </ol>
      )}

      <div className="row">
        <label>
          이름 <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={50} />
        </label>
      </div>
      <div className="row">
        <button type="button" className="primary" disabled={!canImport} onClick={handleCreate}>
          새 플레이리스트로 만들기
        </button>
        <button type="button" disabled={!canImport} onClick={handleAppend}>
          '{activeTitle}' 뒤에 추가
        </button>
      </div>
    </Modal>
  )
}
