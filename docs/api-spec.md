# API 명세서
- 모든 API 라우터 prefix `/api`경로 추가

## auth
회원가입	POST	/auth/signup	인증	all
로그인	POST	/auth/login	인증	all
로그아웃	POST	/auth/logout	인증	admin,manager,user
토큰 재발급	POST	/auth/refresh	인증	admin,manager,user

## users(user.py)
프로필 조회	GET	/users/{user_id}	유저	admin,guest,user
프로필 수정	PATCH	/users/{user_id}	유저	admin,manager,owner
차단	POST	/users/{user_id}/block	유저	admin,manager,user
차단 해제	DELETE	/users/{user_id}/unblock	유저	admin,manager,user
차단 목록	GET	/users/{user_id}/blacklist	유저	admin,manager,owner
신고	POST	/users/{user_id}/report	유저	admin,manager,user

### 참고
- path param은 bustercall의 `{phrases_id}`와 일관되게 snake_case(`{user_id}`) 사용(명세엔 camelCase로 적혀있었으나 통일함)
- 프로필 조회는 인증 불필요(guest 포함 전체 공개), 닉네임만 반환(email 등 PII 비노출)
- "owner"는 `app.core.deps.require_self_or_roles`로 구현 — path의 `user_id`와 본인이거나 admin/manager
- 차단/차단해제는 "user"(로그인만 하면 누구나) 권한 — 자기 자신 차단은 400
- 신고는 suggest 컬렉션에 `category=report_user`로 저장(신고 목록 조회는 suggests 도메인에서 구현 예정)

## officials(official.py)
오피셜 목록 조회	GET	/officials	오피셜	all
오피셜 상세 조회	GET	/officials/{official_id}	오피셜	all
오피셜 글의 페이지 조회	GET	/officials/{official_id}/page	오피셜	all
오피셜 작성	POST	/officials	오피셜	admin,manager
오피셜 수정	PATCH	/officials/{official_id}	오피셜	admin,manager
오피셜 삭제	DELETE	/officials/{official_id}	오피셜	admin,manager

### 참고
- `GET /officials`는 쿼리파라미터 `account`(nmixx_official/we_nmixx), `page`, `page_size`(기본 20)로 필터링/페이지네이션. `posted_at` 내림차순(최신순) 정렬 — created_at이 아니라 실제 X 업로드 시각 기준
- account는 코드에서 분기(프론트 전체/공트/멤트 탭 구분)에 쓰여서 자유 문자열이 아니라 enum(`OfficialAccount`)으로 강제
- 수동 등록만 이 API로 가능. 크롤링/스크래핑 자동 등록은 `x_crawler/`(별도 배치 스크립트)가 이 API를 거치지 않고 DB에 직접 적재한다(이 때 created_by는 UUID 대신 문자열 "auto") — `x_crawler/mongo_sync.py`, 사용법은 `x_crawler/README.md` 참고
- `photo_links`/`video_links`는 각각 문자열 배열(최대 4개, X 자체 업로드 제한과 동일). 빈 배열이면 해당 미디어 없는 트윗
- 작성/수정/삭제 권한은 vote와 동일하게 owner 개념 없이 admin/manager만
- `GET /officials/{official_id}/page`는 쿼리파라미터 `page_size`(기본 30, `GET /officials` 호출 때 쓰는 값과 맞춰야 함)로, 그 글이 "전체" 탭·`posted_at` 내림차순 기준 몇 페이지에 있는지 반환(`{"page": N}`). 상세 페이지 하단에 목록을 보여줄 때 그 글이 있는 페이지로 바로 맞추는 용도

## votes(vote.py)
투표 목록 조회	GET	/votes	투표	all
투표 상세 조회	GET	/votes/{vote_id}	투표	all
투표 등록	POST	/votes	투표	admin,manager
투표 수정	PATCH	/votes/{vote_id}	투표	admin,manager
투표 삭제	DELETE	/votes/{vote_id}	투표	admin,manager

### 참고
- `GET /votes`는 쿼리파라미터 `member`, `organizer`(벅스/멜론/엠넷플러스 등 투표 매체, 프론트 UI 라벨은 "주최"), `category`로 필터링 가능. 기본 정렬은 `start_at` 오름차순
- category는 schedules와 달리 관리자 CRUD 없이 고정 enum(`VoteCategory`: musicbroad/음악방송, award/시상식, etc/기타) 3종만 — 종류가 늘어날 일이 거의 없다고 판단해 스케줄처럼 별도 컬렉션으로 분리하지 않음
- 등록/수정 시 start_at > end_at이면 400
- 삭제는 soft delete(BaseEntity의 deleted_at). schedules와 구조는 거의 동일하나 location 없음(category는 있음)

## schedules(schedule.py)
스케줄 조회	GET	/schedules	스케줄	all
스케줄 상세 조회	GET	/schedules/{schedule_id}	스케줄	all
스케줄 등록	POST	/schedules	스케줄	admin,manager
스케줄 수정	PATCH	/schedules/{schedule_id}	스케줄	admin,manager
스케줄 삭제	DELETE	/schedules/{schedule_id}	스케줄	admin,manager

### 참고
- category는 더 이상 enum도 자유 문자열도 아니고, 아래 schedule-categories 컬렉션에 등록된 category_id만 유효(등록/수정 시 없는 값이면 400 — 자세한 사유는 db-schema.md 참고)
- 등록/수정 시 start_at > end_at이면 400
- 삭제는 soft delete(BaseEntity의 deleted_at)
- "합법적으로 공개된 스케줄만" 정책은 코드로 검증할 수 없는 항목이라(비공식 루머 여부 판단 불가) admin/manager만 쓸 수 있게 하는 권한 제한 + 운영 정책으로 지킴
- `GET /schedules`는 year+month 등 필터 없이 호출돼도 응답이 무한정 커지지 않도록 최대 500건으로 제한됨(`MAX_LIST_LIMIT`)
- 카테고리 목록은 `GET /schedule-categories`(아래 참고)로 조회 — 과거엔 `GET /schedules/categories`(distinct 조회)였으나 카테고리가 관리자 CRUD 가능한 별도 컬렉션으로 분리되면서 폐지됨

## schedule-categories(schedule_category.py)
일정 종류 목록 조회	GET	/schedule-categories	일정종류	all
일정 종류 등록	POST	/schedule-categories	일정종류	admin,manager
일정 종류 수정	PATCH	/schedule-categories/{category_id}	일정종류	admin,manager
일정 종류 삭제	DELETE	/schedule-categories/{category_id}	일정종류	admin,manager

### 참고
- schedules.category가 참조하는 값을 관리자가 코드 배포 없이 추가/수정/삭제할 수 있게 분리한 도메인(자세한 배경은 db-schema.md 참고)
- category_id는 영문 소문자/숫자/`_`만 허용(`^[a-z0-9_]+$`)하고 생성 후 변경 불가(PATCH 대상에서 제외) — schedules.category가 이 값을 그대로 참조하므로 바꾸면 기존 일정과의 연결이 끊어짐
- color는 `#RRGGBB` 형식 문자열(캘린더/뱃지 표시용), label은 화면에 보여줄 이름
- order는 등록 순서대로 자동 증가(기존 최대값+1)되며, 등록 후 수정 불가 — 노출 순서를 바꾸는 API는 아직 없음(필요해지면 추가 예정)
- 조회(`GET /schedule-categories`)는 Redis에 캐싱(TTL 없이 두고 추가/수정/삭제 시점에만 무효화) — 일정 등록/수정마다 category_exists() 검증으로 조회되는 값이라 캐싱함
- 삭제는 soft delete가 아니라 컬렉션에서 완전히 제거(hard delete) — 이미 등록된 일정의 category 값은 그대로 남지만 참조 무결성은 강제하지 않음(프론트는 라벨/색상 매칭 실패 시 폴백 처리)

## photos(photo.py)
사진 목록 조회	GET	/photos	사진	all
사진 단일 조회	GET	/photos/{photoId}	사진	all
사진 등록	POST	/photos	사진	admin,manager
사진 삭제	DELETE	/photos/{photoId}	사진	admin,manager
사진으로 찾기	POST	/photos/searches	사진	all

### 참고
- `POST /photos/searches` — 사진을 올리면 비슷한 공식 게시판(officials) 사진과 그 글의 날짜를 돌려준다(명세 #5 "언제 사진인지 찾기")
  - 요청 본문이 이미지 자체(`Content-Type: image/jpeg|png|webp`, 최대 1MB — nginx 기본 한도와 같음). 프론트는 긴 변 1024px JPEG로 줄여서 보낸다. 형식·내용(파일 시그니처)이 안 맞으면 415, 크면 413
  - 쿼리 `limit`(기본 12, 1~24). 응답 `{"items": [{official_id, photo_url, account, posted_at, title, link, similarity}]}` — similarity는 코사인 유사도(1에 가까울수록 같은 사진), 높은 순
  - 비로그인도 사용 가능(조회 기능 정책). IP당 시간당 30회 제한
  - 올린 사진은 저장하지 않는다 — 백엔드가 임베딩 Lambda(`photo_embed/`)로 넘겨 벡터만 받고 버린 뒤, Atlas Vector Search(`photo_vectors`)로 찾는다. 이미지로 읽을 수 없으면 422, Lambda 미설정(`PHOTO_EMBED_FUNCTION`)·장애·벡터 인덱스 없음이면 503
  - 삭제된 글, 사진이 바뀐 글의 예전 벡터는 결과에서 뺀다

## posts(post.py)
게시글 목록 조회	GET	/posts	게시글	all
게시글 상세 조회	GET	/posts/{post_id}	게시글	all
게시글의 페이지 조회	GET	/posts/{post_id}/page	게시글	all
게시글 작성	POST	/posts	게시글	admin,manager,user
게시글 수정	PATCH	/posts/{post_id}	게시글	admin,manager,owner
게시글 삭제	DELETE	/posts/{post_id}	게시글	admin,manager,owner

### 참고
- `GET /posts`는 쿼리파라미터 `category`, `page`, `page_size`(기본 20)로 필터링/페이지네이션. `created_at` 내림차순(최신순) 정렬
- category(notice/free/question/suggestion) 중 notice(공지)는 admin/manager만 작성 가능(그 외 카테고리는 로그인한 모든 role)
- suggestion(건의) 카테고리는 admin/manager만 조회 가능(CLAUDE.md "건의글은 관리자만 조회 가능") — `category=suggestion`으로 명시 필터링하면 비관리자는 403, 필터 없는 전체 목록에서는 자동으로 제외되고, 상세 조회도 403. `GET /comments/{post_id}`·`POST /comments/{post_id}`도 대상 게시글이 건의글이면 동일하게 막힘(비로그인 포함 `app.core.deps.get_current_user_optional`로 판별)
- "owner"는 서비스 레벨에서 `post.author_id == 로그인한 유저`로 판단(admin/manager는 무조건 통과)
- 응답에 `author_id` 포함 — 프론트에서 "수정/삭제 버튼을 본인/관리자에게만 보여주는" 클라이언트 측 owner 판정에 씀(comments와 동일한 이유)
- 작성 시점 IP를 access_logs에 기록(`action=post_create`)
- category는 변경 불가(PATCH 대상에서 제외) — post_num이 category별로 매겨지므로 카테고리 이동은 새 글 작성으로 처리
- 조회수(view_count): `GET /posts/{post_id}` 호출 시 조회자(로그인 유저면 user_id, 아니면 IP)당 24시간에 한 번만 증가. `GET /posts`(목록)는 증가시키지 않음
- `GET /posts/{post_id}/page`는 쿼리파라미터 `page_size`(기본 30)로, 그 글이 "전체" 탭·`created_at` 내림차순 기준 몇 페이지에 있는지 반환(`{"page": N}`). 비건의글 제외 여부도 목록 조회와 동일하게 로그인 role에 따라 결정(officials의 동일 엔드포인트 참고)
- 목록 응답의 각 항목엔 `display_num`(카테고리 구분 없는 "전체" 탭 전용 가상 번호, `total - (page-1)*page_size - index`로 매 요청 계산)도 같이 내려감 — 특정 category로 필터링했을 때는 프론트에서 `post_num`을 쓰고, `category` 없이 전체 조회했을 때만 `display_num`을 쓰면 됨. 상세 조회(`GET /posts/{post_id}`) 응답에서는 항상 null

## comments(comment.py)
댓글 목록 조회	GET	/comments/{post_id}	댓글	all
댓글 작성	POST	/comments/{post_id}	댓글	admin,manager,user
댓글 삭제	DELETE	/comments/{comment_id}	댓글	admin,manager,owner

### 참고
- `GET /comments/{post_id}`는 최상위 댓글만 `sort`(asc/desc, 기본 asc)+`page`+`page_size`(기본 20)로 페이지네이션하고, 그 페이지에 포함된 댓글들의 답글은 전부(페이지네이션 없이) 같이 내려줌 — `replies` 필드에 중첩
- 저장은 2단계로 평탄화됨 — 답글에 또 답글을 달면(`parent_id`로 답글의 id를 보내도) 실제로는 그 답글의 원댓글(root)에 매달리고, `mention_to`만 실제로 답한 대상(그 답글의 작성자)으로 남음
- 답글 작성 시 부모 댓글 작성자 닉네임을 `mention_to`로 스냅샷 저장
- soft delete된 댓글은 목록에서 완전히 빠지지 않고 내용만 "삭제된 댓글입니다"로 대체 — 답글이 있는 채로 부모가 삭제돼도 스레드가 안 끊기게 하기 위함
- 댓글 작성 시점 IP를 access_logs에 기록(`action=comment_create`)
- 응답에 `author_id`(작성자 UUID) 포함 — 다른 도메인과 달리 프론트에서 "댓글 삭제 버튼을 본인/관리자에게만 보여주는" 클라이언트 측 owner 판정에 써야 해서 노출함(닉네임은 중복 가능해 비교 기준으로 못 씀)

## bustercall(bustercall.py)
총공	POST	/api/bustercall/click	총공	all
총공 문구 변경	GET	/api/bustercall/reroll	총공	all
총공 현황 조회	GET	/api/bustercall/stats	총공	all

### 관리자 전용
총공 캠페인 목록 조회	GET	/api/bustercall/campaigns	총공	admin,manager
총공 캠페인 신규 등록(초안)	POST	/api/bustercall/campaigns	총공	admin,manager
총공 캠페인 수정	PATCH	/api/bustercall/campaigns/{phrases_id}	총공	admin,manager
총공 캠페인 전환	POST	/api/bustercall/campaigns/{phrases_id}/activate	총공	admin,manager
총공 데이터 저장	POST	/api/bustercall/campaigns/{phrases_id}/sync-stats	총공	admin,manager
총공 캠페인 삭제	DELETE	/api/bustercall/campaigns/{phrases_id}	총공	admin,manager

### 참고
- 총공은 1회성 캠페인(한 번에 하나만 진행)이라 phrases 문서 중 `is_current: true`인 것만 실제 클릭 집계에 사용됨
- 등록/수정/전환/데이터 저장/삭제가 전부 분리된 액션 — 등록은 항상 is_current=false(초안)로 생성되고, 실제로 라이브로 바꾸려면 반드시 전환(activate)을 따로 호출해야 함
- `POST /api/bustercall/campaigns`는 (category, detail, member) 조합이 이미 있으면 409로 거절(실수로 기존 캠페인 덮어쓰기 방지)
- `PATCH /api/bustercall/campaigns/{phrases_id}`는 문구 내용(pairs/fixed2/fixed4)만 수정하고 is_current는 건드리지 않음. category/detail/member(식별자)는 변경 불가 — 바꾸려면 새로 등록
- `POST /api/bustercall/campaigns/{phrases_id}/activate`는 해당 캠페인을 is_current=true로, 나머지는 false로 전환만 함(Redis 집계는 건드리지 않음) — 전환 전에 반드시 데이터 저장(sync-stats)을 먼저 호출해야 직전 캠페인의 집계가 끊기지 않음("진행 중인 캠페인은 끝나기 전에 전환하지 않는다"는 운영 규칙을 전제로 함)
- `POST /api/bustercall/campaigns/{phrases_id}/sync-stats`는 현재 is_current인 캠페인에만 적용 가능(아니면 409) — Redis `total`/`unique_clients` 값을 그 문서의 `total_clicks`/`unique_clients`/`synced_at`에 저장하고 Redis 카운터를 리셋
- 관리자 페이지는 `GET /api/bustercall/campaigns`로 최신순 목록을 보여주고, 그중 하나를 선택하면 문구가 폼에 자동으로 채워짐(수정용), "새로 만들기"를 선택하면 빈 폼(신규 등록용)

## playlist(playlist.py)
곡 목록 조회	GET	/playlists	플레이리스트	all
권장 플레이리스트 조회	GET	/playlists/recommended	플레이리스트	all

### 관리자 전용
권장 플레이리스트 목록 조회	GET	/playlists/recommended/campaigns	플레이리스트	admin,manager
권장 플레이리스트 신규 등록	POST	/playlists/recommended/campaigns	플레이리스트	admin,manager
권장 플레이리스트 수정/전환	PATCH	/playlists/recommended/campaigns/{playlist_id}	플레이리스트	admin,manager
권장 플레이리스트 삭제	DELETE	/playlists/recommended/campaigns/{playlist_id}	플레이리스트	admin,manager

### 참고
- `GET /playlists`는 플레이리스트를 만들기 위한 곡 목록 조회(엔믹스 관련 곡만 존재). 모든 데이터(music 고유필드 전부)를 다 가져오고 (26.10.10 현재 109곡) 프론트에서 필터링(곡명, 앨범명)으로 검색, 선택해서 플레이리스트에 추가하는 기능을 메인으로 playlist페이지 구현
- "나만의 플레이리스트"(커스텀, 여러 개 생성/전환 가능)는 서버에 저장하지 않고 프론트 localStorage에만 보관 — 캐시 삭제 시 함께 사라짐. 그래서 전용 API 없음
- 원클릭 url → 플레이리스트 가져오기도 전용 API 없음 — url에서 사이트별 곡 번호를 뽑아 `GET /playlists`로 받아둔 곡 목록(melon/genie/bugs/flo/vibe 필드)과 프론트에서 매칭한다(front-end/src/lib/playlistImport.ts). 바이브는 원클릭 재생이 막혀 url 만들기(내보내기)에서만 빠졌고 가져오기는 지원
- "권장 플레이리스트"는 bustercall의 phrases와 동일한 구조(is_current 패턴) — 관리자(음원총공팀)가 등록/수정한 것 중 하나만 `is_current: true`로 공개 노출. 등록/수정 시 song_ids에 없는 곡 id가 섞여 있으면 400
- `PATCH /playlists/recommended/campaigns/{playlist_id}`는 bustercall과 동일하게 "내용 수정 + is_current로 전환" 의미(식별자 성격의 필드가 없어 title/song_ids 둘 다 수정 가능)
- 캐싱(Redis 등)은 아직 적용하지 않음 — 트래픽 보고 나중에 고려

## suggests(suggest.py)
건의/신고 목록 조회	GET	/suggests	건의함	admin,manager
건의/신고 상세 조회	GET	/suggests/{suggest_id}	건의함	admin,manager
건의 작성	POST	/suggests	건의함	admin,manager,user
건의/신고 처리 완료   POST    /suggests/{suggest_id}  건의함  admin,manager

### 참고
- `GET /suggests/{suggest_id}`는 명세엔 없었으나 추가함 — status가 pending이면 조회 시점에 read로 자동 전환(1회성)되는 흐름을 구현하려면 상세 조회 endpoint가 필요해서
- `GET /suggests`는 `category`, `status`, `page`, `page_size`(기본 20)로 필터링/페이지네이션, created_at 내림차순(최신순)
- `POST /suggests`는 category가 항상 suggestion으로 고정됨(로그인한 유저의 일반 건의). report_* 카테고리는 각 도메인의 `/{도메인}/{id}/report`류 endpoint를 통해서만 생성됨(예: `POST /users/{user_id}/report`)
- `POST /suggests/{suggest_id}`(처리 완료)는 상태를 무조건 done으로 전환(멱등)
- 프론트에는 created_by/updated_by/deleted_by 비노출(내부 감사용, 다른 도메인과 동일)

## access-logs(access_log.py)
접속기록 조회	GET	/access-logs	접속기록	admin

### 참고
- manager도 접근 불가, admin만(계정 단위 행위 기록이라 다른 도메인의 admin,manager 조합보다 더 좁게 제한)
- `action`(signup/login/logout/post_create/comment_create), `user_id` 쿼리파라미터로 필터링, `page`/`page_size`(기본 20)로 페이지네이션, created_at 내림차순
- 조회·호출(읽기 전용 API/페이지 방문)은 기록 대상이 아님 — nginx/uvicorn 컨테이너 로그가 이미 모든 요청을 남기고 있어 중복(docs/db-schema.md의 access_logs 참고)

## link-preview(link_preview.py)
링크 미리보기	GET	/link-preview	링크미리보기	all

### 참고
- 명세엔 없던 범용 endpoint — 일정/투표/오피셜 등 `link` 필드가 있는 도메인 전부에서 재사용(지금은 프론트의 Schedule 모달에서만 사용 중)
- 쿼리파라미터 `url`(필수)로 받은 주소의 HTML을 서버에서 fetch해 OpenGraph 메타태그(og:title/og:description/og:image/og:site_name, 없으면 `<title>`로 대체)를 파싱해 반환
- Mongo에 저장하지 않고 Redis에만 `link_preview:{url}` 키로 7일 캐싱(`app.service.link_preview`)
- `http`/`https`가 아닌 scheme이거나 호스트가 없으면 400, 대상 URL fetch 실패(상태코드 400대 이상, 타임아웃, DNS 실패 등)면 502
- 응답은 최대 1MB까지만 읽고, 타임아웃 5초, 리다이렉트 최대 3회로 제한(남용 방지)

## crawler-triggers(crawler_trigger.py)
크롤러 실행 요청	POST	/crawler-triggers	크롤러	토큰(X-Trigger-Token)
크롤러 실행 요청 가져가기	POST	/crawler-triggers/claim	크롤러	토큰(X-Claim-Token)

### 참고
- 휴대폰 자동화(MacroDroid)가 X 앱의 NMIXX_official·WE_NMIXX 새 글 알림을 받으면 실행 요청을 남기고, PC의 `x_crawler/watch.py`가 1분마다 가져가 크롤러를 돌린다. PC는 바깥으로 요청만 보내므로 포트를 열지 않는다(`docs/x_crawler/크롤러_자동화.md`)
- 로그인 사용자 권한이 아니라 서버 `.env`의 토큰 두 개로 인증한다. `CRAWLER_TRIGGER_TOKEN`(휴대폰, 요청만 가능)과 `CRAWLER_CLAIM_TOKEN`(PC, 가져가기만 가능)을 나눠서 휴대폰 토큰이 새도 요청을 빼낼 수는 없게 함. 토큰이 비어 있으면 두 API 모두 404(꺼짐)
- `POST /crawler-triggers` 본문 `{"account": "nmixx_official" | "we_nmixx"}`(생략 시 전 계정), 응답 202 `{"accepted": true}`. IP당 시간당 30회 제한
- `POST /crawler-triggers/claim` 응답 `{"accounts": [...], "requested_at": ...}` — 쌓인 요청을 한 번에 꺼내고 지운다(Redis `crawler_trigger:pending` SET을 SPOP). 알림이 몰려와도 한 번의 실행으로 합쳐지고, 하루 안에 안 가져가면 사라짐. IP당 시간당 180회 제한
- 토큰이 틀리면 401. 비교는 `hmac.compare_digest`
