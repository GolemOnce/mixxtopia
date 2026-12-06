import { useState } from 'react'

import { api, authErrorMessage } from '../api/client'
import { toIso } from '../lib/date'
import { NMIXX_MEMBERS } from '../lib/members'
import { VOTE_CATEGORIES, VOTE_CATEGORY_LABELS, type VoteCategory } from '../lib/voteCategories'
import Modal from './Modal'

export default function VoteFormModal({
  onClose,
  onSaved,
}: {
  onClose: () => void
  onSaved: () => void
}) {
  const [category, setCategory] = useState<VoteCategory | null>(null)
  const [title, setTitle] = useState('')
  const [content, setContent] = useState('')
  const [members, setMembers] = useState<string[]>([])
  const [organizer, setOrganizer] = useState('')
  const [link, setLink] = useState('')
  const [startAt, setStartAt] = useState('')
  const [endAt, setEndAt] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const [formSuccess, setFormSuccess] = useState<string | null>(null)

  const allMembersSelected = NMIXX_MEMBERS.every((m) => members.includes(m))

  function toggleMember(m: string) {
    setMembers((prev) => (prev.includes(m) ? prev.filter((x) => x !== m) : [...prev, m]))
  }

  function toggleAllMembers() {
    setMembers(allMembersSelected ? [] : [...NMIXX_MEMBERS])
  }

  function resetForm() {
    setCategory(null)
    setTitle('')
    setContent('')
    setMembers([])
    setOrganizer('')
    setLink('')
    setStartAt('')
    setEndAt('')
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setFormError(null)
    setFormSuccess(null)

    if (!category) {
      setFormError('종류를 선택해 주세요.')
      return
    }

    setSubmitting(true)
    try {
      await api.post('/api/votes', {
        title,
        content,
        member: members,
        category,
        link,
        organizer,
        start_at: toIso(startAt),
        end_at: toIso(endAt),
      })
      setFormSuccess('투표를 등록했습니다.')
      resetForm()
      onSaved()
    } catch (err) {
      setFormError(authErrorMessage(err, '요청 중 오류가 발생했습니다.'))
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <Modal onClose={onClose}>
      <h2>투표 등록</h2>
      <form onSubmit={handleSubmit}>
        <div className="row">
          <div className="board-tabs">
            {VOTE_CATEGORIES.map((c) => (
              <button
                key={c}
                type="button"
                className={`board-tab${category === c ? ' active' : ''}`}
                onClick={() => setCategory(c)}
              >
                {VOTE_CATEGORY_LABELS[c]}
              </button>
            ))}
          </div>
        </div>
        <div className="row">
          <input
            className="board-new-title-input"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            maxLength={100}
            placeholder="제목을 입력해 주세요."
            required
          />
        </div>
        <div className="row">
          <textarea
            className="board-new-content-input"
            value={content}
            onChange={(e) => setContent(e.target.value)}
            maxLength={500}
            placeholder="내용을 입력해 주세요."
            required
          />
        </div>
        <div className="row">
          <div className="board-tabs">
            <button
              type="button"
              className={`board-tab${allMembersSelected ? ' active' : ''}`}
              onClick={toggleAllMembers}
            >
              전체
            </button>
            {NMIXX_MEMBERS.map((m) => (
              <button
                key={m}
                type="button"
                className={`board-tab${members.includes(m) ? ' active' : ''}`}
                onClick={() => toggleMember(m)}
              >
                {m}
              </button>
            ))}
          </div>
        </div>
        <div className="row row-half">
          <input
            value={organizer}
            onChange={(e) => setOrganizer(e.target.value)}
            maxLength={50}
            placeholder="주최"
            required
          />
          <input
            value={link}
            onChange={(e) => setLink(e.target.value)}
            maxLength={200}
            placeholder="링크"
            required
          />
        </div>
        <div className="row row-half">
          <label>
            시작{' '}
            <input
              type="datetime-local"
              value={startAt}
              onChange={(e) => setStartAt(e.target.value)}
              required
            />
          </label>
          <label>
            종료{' '}
            <input
              type="datetime-local"
              value={endAt}
              onChange={(e) => setEndAt(e.target.value)}
              required
            />
          </label>
        </div>
        <div className="row">
          <button className="primary" type="submit" disabled={submitting}>
            {submitting ? '등록 중...' : '투표 등록'}
          </button>
          <button type="button" onClick={onClose}>
            취소
          </button>
        </div>
      </form>
      {formError && <div className="muted warn">{formError}</div>}
      {formSuccess && <div className="muted">{formSuccess}</div>}
    </Modal>
  )
}
