import { useEffect, useMemo, useState } from 'react'

import { api, authErrorMessage } from '../api/client'
import { useCurrentUser } from '../auth/useCurrentUser'
import VoteFormModal from '../components/VoteFormModal'
import { formatDate } from '../lib/date'
import { VOTE_CATEGORY_LABELS, type VoteCategory } from '../lib/voteCategories'

interface VoteItem {
  vote_id: string
  title: string
  content: string
  member: string[]
  category: VoteCategory
  link: string
  organizer: string
  start_at: string
  end_at: string
}

type VoteStatus = 'ongoing' | 'upcoming' | 'ended'

function getStatus(v: VoteItem, now: number): VoteStatus {
  const start = new Date(v.start_at).getTime()
  const end = new Date(v.end_at).getTime()
  if (now < start) return 'upcoming'
  if (now > end) return 'ended'
  return 'ongoing'
}

const STATUS_LABELS: Record<VoteStatus, string> = {
  ongoing: '진행중',
  upcoming: '예정',
  ended: '종료',
}

const STATUS_ORDER: Record<VoteStatus, number> = {
  ongoing: 0,
  upcoming: 1,
  ended: 2,
}

type VoteFilter = 'active' | 'ended' | 'all'

const VOTE_FILTER_LABELS: Record<VoteFilter, string> = {
  active: '진행중인 투표',
  ended: '종료된 투표',
  all: '전체 보기',
}

const VOTE_FILTERS: VoteFilter[] = ['active', 'ended', 'all']

export default function Vote() {
  const { isAdmin } = useCurrentUser()

  const [votes, setVotes] = useState<VoteItem[]>([])
  const [loading, setLoading] = useState(true)
  const [listError, setListError] = useState<string | null>(null)
  const [statusFilter, setStatusFilter] = useState<VoteFilter>('active')
  const [newModalOpen, setNewModalOpen] = useState(false)

  async function loadVotes() {
    setLoading(true)
    setListError(null)
    try {
      const data = await api.get<VoteItem[]>('/api/votes')
      setVotes(data)
    } catch (err) {
      setListError(authErrorMessage(err, '목록을 불러오지 못했습니다.'))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadVotes()
  }, [])

  const visibleVotes = useMemo(() => {
    const now = Date.now()
    return votes
      .filter((v) => {
        if (statusFilter === 'all') return true
        const status = getStatus(v, now)
        // '진행중인 투표' 탭엔 아직 안 끝난 것(진행중+예정)을 같이 보여준다.
        return statusFilter === 'ended' ? status === 'ended' : status !== 'ended'
      })
      .sort((a, b) => {
        const statusDiff = STATUS_ORDER[getStatus(a, now)] - STATUS_ORDER[getStatus(b, now)]
        if (statusDiff !== 0) return statusDiff
        return new Date(a.end_at).getTime() - new Date(b.end_at).getTime()
      })
  }, [votes, statusFilter])

  async function handleDelete(voteId: string) {
    if (!confirm('이 투표를 삭제할까요?')) return
    try {
      await api.delete(`/api/votes/${voteId}`)
      await loadVotes()
    } catch (err) {
      alert(authErrorMessage(err, '삭제 중 오류가 발생했습니다.'))
    }
  }

  return (
    <div className="card">
      {isAdmin && (
        <div className="row">
          <button type="button" className="primary" onClick={() => setNewModalOpen(true)}>
            투표 등록
          </button>
        </div>
      )}

      <div className="board-tabs">
        {VOTE_FILTERS.map((f) => (
          <button
            key={f}
            type="button"
            className={`board-tab${statusFilter === f ? ' active' : ''}`}
            onClick={() => setStatusFilter(f)}
          >
            {VOTE_FILTER_LABELS[f]}
          </button>
        ))}
      </div>

      {loading && <div className="muted">불러오는 중...</div>}
      {listError && <div className="muted warn">{listError}</div>}
      {!loading && !listError && visibleVotes.length === 0 && (
        <div className="muted">진행중인 투표가 없습니다.</div>
      )}

      {visibleVotes.map((v) => {
        const status = getStatus(v, Date.now())
        return (
          <div className="list-item" key={v.vote_id}>
            <div className="row">
              <strong>[{STATUS_LABELS[status]}]</strong>
              <span>{v.title}</span>
            </div>
            <div className="muted">
              {VOTE_CATEGORY_LABELS[v.category]} · {v.organizer} · {formatDate(v.start_at)} ~{' '}
              {formatDate(v.end_at)}
            </div>
            {v.member.length > 0 && <div className="muted">멤버: {v.member.join(', ')}</div>}
            <div>{v.content}</div>
            {v.link && (
              <div>
                <a href={v.link} target="_blank" rel="noopener noreferrer">
                  투표하러 가기
                </a>
              </div>
            )}
            {isAdmin && (
              <div className="row">
                <button type="button" onClick={() => handleDelete(v.vote_id)}>
                  삭제
                </button>
              </div>
            )}
          </div>
        )
      })}

      {newModalOpen && <VoteFormModal onClose={() => setNewModalOpen(false)} onSaved={loadVotes} />}
    </div>
  )
}
