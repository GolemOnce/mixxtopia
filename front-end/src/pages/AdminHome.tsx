import { Link } from 'react-router-dom'

import { useCurrentUser } from '../auth/useCurrentUser'

export default function AdminHome() {
  const { user } = useCurrentUser()

  return (
    <div className="card">
      <div className="row">
        <Link to="/admin/bustercall">총공 캠페인 관리</Link>
      </div>
      <div className="row">
        <Link to="/admin/playlist">권장 플레이리스트 관리</Link>
      </div>
      <div className="row">
        <Link to="/official/new">오피셜 등록</Link>
      </div>
      <div className="row">
        {/* 일정 등록은 /schedule 페이지 안의 모달로 바뀌어서, 여기선 그 페이지로만 보낸다 */}
        <Link to="/schedule">일정 등록</Link>
      </div>
      <div className="row">
        <Link to="/admin/schedule-category">일정 종류 관리</Link>
      </div>
      <div className="row">
        {/* 투표 등록도 일정과 동일하게 /vote 페이지 안의 모달로 바뀜 */}
        <Link to="/vote">투표 등록</Link>
      </div>
      {/* manager는 접근 불가(admin 전용)라 링크 자체를 안 보여줌 */}
      {user?.role === 'admin' && (
        <div className="row">
          <Link to="/admin/access-log">접속기록</Link>
        </div>
      )}
    </div>
  )
}
