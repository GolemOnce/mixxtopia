# 테이블 명세서
- BaseEntity 모든 테이블에 적용
- 기본적으로 soft delete 방식, 조회 시 deleted_at 체크 필수

## BaseEntity
- created_at	TIMESTAMP	생성일
- created_by	UUID	생성자
- updated_at	TIMESTAMP	NULLABLE	수정일
- updated_by	UUID	NULLABLE	수정자
- deleted_at	TIMESTAMP	NULLABLE	삭제일
- deleted_by	UUID	NULLABLE	삭제자

## users(user.py)
- user_id	UUID	PK
- oauth	varchar(10)	outh종류(gmail, naver)
- nickname	varchar(8)	닉네임
- email	varchar(32)	NULLABLE 이메일(연동 여부)
- role	enum	인가 등급(admin, manager, user)
- terms_agreed_at	TIMESTAMP	서비스 이용약관 동의 시각
- privacy_agreed_at	TIMESTAMP	개인정보 수집·이용 동의 시각
- blocked_user_ids	array<UUID>	이 유저가 차단한 유저 id 목록

### 참고
- role, terms_agreed_at, privacy_agreed_at, blocked_user_ids는 최초 명세에는 없었으나, CLAUDE.md의 인가(role 기반 권한 분기)·필수 약관 동의 서명·차단 API 요구사항 구현을 위해 추가함
- (oauth, email) 조합에 unique index. Gmail/Naver 로그인 시 프론트가 받은 provider access token을 백엔드가 provider의 userinfo API로 검증해 이메일을 얻고, 이 조합으로 기존 회원을 조회함 — 즉 email은 OAuth 재로그인 매칭의 실질적 키이므로 회원가입 시 provider가 이메일을 내려주지 않으면(이메일 동의 거부 등) 가입 실패 처리
- _id(Mongo PK)에 user_id(UUID)를 문자열로 그대로 사용(중복 저장 방지)
- 차단은 별도 컬렉션 없이 유저 문서에 배열로 직접 관리(개인 차단목록이라 규모가 작음). 자기 자신 차단은 400으로 거절
- `GET/PATCH /users/{user_id}`는 프로필 조회/수정 — 조회는 인증 불필요(비로그인 포함 전체 공개), 수정은 본인 또는 admin/manager만(`require_self_or_roles`)
- 신고(`POST /users/{user_id}/report`)는 suggest 컬렉션에 `category=report_user`로 저장 — 아래 suggest 참고

## access_logs(신규, 접속기록)
- user_id	UUID	접속한 사용자(users_id 참조)
- ip	varchar(45)	접속 IP
- action	enum	기록 사유(signup, login, logout, post_create, comment_create)
- created_at	TIMESTAMP	기록 시각

### 참고
- 최초 명세에는 없던 컬렉션. CLAUDE.md "회원가입 시점 IP, 게시글/댓글 작성 시점 IP 3개월 저장" 요구사항 구현을 위해 추가
- created_at 기준 TTL 인덱스(90일)로 자동 만료
- "악성 사용자 활동 방지"라는 수집 목적에 맞춰 계정 단위 행위(가입/로그인/로그아웃/글·댓글 작성)만 기록한다 — 조회성 API/페이지 호출까지는 범위를 넓히지 않음(의도적 결정, 전면 요청 로깅은 수집 목적/약관 범위를 벗어남)
- `GET /api/access-logs`(admin 전용, manager도 불가)로 조회 가능. user_id/action 쿼리파라미터로 필터링, created_at 내림차순, 페이지네이션(page/page_size)

## officials(official.py)
- official_id	UUID	PK
- posted_at timestamp 업로드 시간
- account varchar(16) 계정
- link varchar(200) 링크
- title	varchar(100)	제목
- content	varchar(1000)	내용
- photo_links varchar(200)[] 사진 링크(최대 4장 — X 자체 업로드 제한과 동일)
- video_links varchar(200)[] 영상 링크(최대 4개, 동일한 로직)

### 참고
- X(nmixx_official(공식계정), we_nmixx(멤버계정)) 엔믹스 공식 채널에 올라오는 트윗을 업로드하는 게시판
- 기본적으로 크롤링 또는 스크래핑으로 가져오지만, 수동으로 등록할 수도 있게 함
- posted_at(업로드 시간)은 실제 X에 업로드 된 시간으로, created_at과 다름
- account는 nmixx_official(공식계정), we_nmixx(멤버계정)인지 구분하는 기준, 프론트에서 전체/공트(=공식계정)/멤트(=멤버계정) 구분해서 보여줄 수 있게 함. 여기서 멤버계정이라는 건 멤버 각각 해당되는 게 아니고 공식 계정과 다른, 멤버가 주도하여 올리는 공용 계정을 말함.
- created_at은 등록(수동, 자동 모두)시간으로 기록, 게시판 노출은 posted_at 기준 (`YYYY.MM.DD HH:MM`)
- created_by는 수동 등록 시 등록한 사람(UUID), 크롤링or스크래핑 등 자동 등록 시 auto
  - BaseEntity의 created_by(UUID 고정)와 달리 이 도메인만 UUID|str로 타입을 넓힘(`app/model/official.py`)
- 미디어 링크는 photo 게시판과 경로 매칭. 둘 다 빈 배열 가능(미디어 없는 트윗)
- x_crawler는 트윗의 사진/영상 원본을 전부 S3에 올리고, 타입별로 photo_links/video_links에 나눠 담는다
- x_crawler 자동 등록 글엔 API로 노출하지 않는 필드가 더 있음: source_tweet_id(원본 트윗 ID, 중복 등록 판정), source_conversation_id(타래 첫 트윗 ID)
- 타래(자기 트윗에 이어 단 트윗) 글은 제목이 `🧵 원글 제목`, 본문 마지막 줄이 `[타래 원글](https://mixxtopia.site/official/{원글 official_id})` — 상세 화면이 이 줄을 사진/영상 아래 글자 링크로 보여줌(`docs/x_crawler/261218_크롤러_정책_변경.md`)
- account는 자유 문자열이 아니라 enum(`OfficialAccount`: nmixx_official, we_nmixx)으로 관리 — 프론트 전체/공트/멤트 탭 분기에 코드가 그 값을 직접 참조하기 때문

## votes(vote.py)
- vote_id	UUID	PK
- title	varchar(100)	제목
- content	varchar(500)	내용
- member	array<string>	멤버
- category	enum	투표 종류
- link	varchar(200)	투표 링크
- organizer	varchar(50)	주관(벅스/멜론/엠넷플러스/팬앤스타/빅크/쿠궁 등 투표 매체, enum 아닌 자유 텍스트. 프론트 UI 라벨은 "주최")
- start_at	TIMESTAMP	시작
- end_at	TIMESTAMP	끝

### 참고
- schedules와 구조가 거의 동일(엔티티 구현도 동일 패턴)하나 location 없음
- category는 schedules.category와 달리 관리자가 추가/수정/삭제하는 컬렉션이 아니라 고정 enum(`VoteCategory`: musicbroad, award, etc / 화면 표시는 음악방송, 시상식, 기타) — 투표 종류는 3가지로 충분하다고 판단해 스케줄처럼 확장 가능한 구조로 만들지 않음
- 등록/수정 시 start_at이 end_at보다 늦으면 400으로 거절
- 목록 조회는 member/organizer/category 쿼리파라미터로 필터링, start_at 오름차순 정렬이 기본값

## schedules(schedule.py)
- schedule_id	UUID	PK
- title	varchar(100)	제목
- content	varchar(500)	내용
- member	array<string>	멤버
- category	varchar(20)	스케줄 종류
- link	varchar(200)	관련 링크
- organizer	varchar(50)	주관
- location	varchar(50) 장소
- start_at	TIMESTAMP	시작
- end_at	TIMESTAMP	끝

### 참고
- link의 설명이 원래 "투표 링크"로 되어있었는데 votes 테이블에서 복사하며 생긴 오타로 보여 "관련 링크"로 정정함(필드 자체는 그대로)
- category는 처음엔 고정 enum(`ScheduleCategory`: broadcast, award, festival, concert, fanmeeting, fansign, etc)이었다가, 새 종류가 생길 때마다 코드 배포가 필요해지는 문제로 한 번은 자유 문자열로 완화했었음. 결국 아래 schedule_categories 컬렉션을 참조하는 값으로 다시 바꿔서(등록/수정 시 그 컬렉션에 존재하는 category_id인지 서비스 레벨에서 검증), 코드 배포 없이 관리자가 추가/수정/삭제할 수 있으면서도 오탈자로 아무 문자열이나 들어가진 않는 중간 지점으로 자리잡음
- 등록/수정 시 start_at이 end_at보다 늦으면 400으로 거절
- 목록 조회는 category/member 쿼리파라미터로 필터링, start_at 오름차순 정렬이 기본값. "지난 일정 숨기기" 필터는 실제 달력/게시판 화면 만들 때 필요한 형태로 다시 추가 예정(빼둠)

## schedule_categories(schedule_category.py, 일정 종류)
- category_id	varchar(20)	PK(영문 소문자/숫자/`_`, 예: concert)
- label	varchar(20)	화면에 보여줄 이름(예: 콘서트)
- color	varchar(7)	`#RRGGBB` 형식 색상(캘린더/뱃지 표시용)
- order	INT	목록 노출 순서(등록 순서대로 자동 증가)

### 참고
- schedules.category가 참조하는 값을 관리자가 추가/수정/삭제할 수 있게 분리한 컬렉션(자세한 배경은 위 schedules 참고)
- BaseEntity 중 created_at/created_by/updated_at/updated_by만 사용하고 deleted_at/deleted_by는 없음 — soft delete 대신 hard delete(완전 삭제)
- _id(Mongo PK)에 category_id(문자열)를 그대로 사용 — users/phrases와 동일한 패턴
- 최초 배포 시(컬렉션이 비어 있을 때)만 과거 enum 9종(음방/라디오/방송/시상식/축제/콘서트/팬미팅/팬싸인회/기타)을 기본값으로 시드함(`ensure_indexes`) — 기존 서비스 하위호환을 위함
- 일정 등록/수정마다 category_exists()로 조회되는 데이터라 Redis에 캐싱(`schedule:categories` 키, TTL 없이 두고 추가/수정/삭제 시점에만 무효화) — bustercall의 현재 캠페인 캐싱(phrases 참고)과 동일한 패턴
- 삭제는 hard delete라 이미 등록된 일정의 category 값과의 참조 무결성은 강제하지 않음(삭제된 종류를 쓰던 기존 일정은 프론트에서 라벨/색상 매칭 실패 시 폴백 처리)

## posts(post.py)
- post_id	UUID	PK
- post_num INT 게시글 번호
- author_id UUID 작성자(users_id 참조)
- author  varchar(8)	작성자 닉네임(작성 시점 스냅샷)
- category enum 글 종류
- title	varchar(100)	제목
- content	varchar(1000)	내용
- view_count INT 조회수(기본 0)

### 참고
- post_num: category별 독립적인 int형(1부터 increase)으로 부여
  - app.service.post의 `__next_post_num`에서 category별 카운터(post_counters 컬렉션)를 원자적으로 증가시켜 생성
- category 공지(notice), 자유(free), 질문(question), 건의(suggestion) 구분
- author_id는 최초 명세에 없던 필드로, author(닉네임 스냅샷)만으로는 수정/삭제 권한의 "owner" 판별이 불가능해서(닉네임은 불변 식별자가 아님) 추가함
- category는 등록 후 변경 불가(PATCH 대상에서 제외) — 카테고리를 옮기면 post_num 체계가 깨짐
- view_count: `GET /posts/{post_id}` 조회마다 무조건 증가시키지 않고, Redis에 `post_view:{post_id}:{조회자키}`(로그인 유저면 user_id, 아니면 IP)를 24시간 TTL로 `SET NX`해서 처음 보는 조회자일 때만 `$inc`. 새로고침 연타/어뷰징 방지 목적
- display_num(DB에는 없음, 응답에만 존재): 게시판 "전체" 탭에서 category를 가리지 않고 보여줄 가상 번호. `total - (page-1)*page_size - index`로 응답 생성 시점에 계산만 하고 저장하지 않음(삭제되면 total이 줄어드는 것만으로 자연히 재계산됨) — 카테고리별 post_num과 별개

## comments(comment.py)
- comment_id	UUID	PK
- post_id	UUID	게시글 id(posts.post_id 참조)
- author_id UUID 작성자(users_id 참조)
- author	varchar(8)	작성자 닉네임(작성 시점 스냅샷)
- parent_id	UUID	NULLABLE 부모 댓글
- mention_to varchar(8) 부모 댓글 작성자 닉네임(작성 시점 스냅샷)
- content	varchar(100)	내용

### 참고
- 부모 댓글이 없는 경우 일반 댓글
- 부모 댓글이 있는 경우 대댓글(답글). 저장은 2단계로 평탄화됨 — 답글에 답글을 달아도 parent_id는 그 답글의 원댓글(root)을 가리키고, mention_to만 실제로 답한 대상(그 답글의 작성자)으로 남음
- post_id는 원래 명세에 INT로 적혀있었으나, posts_id가 UUID(post_id)+INT(post_num, category별 별도 번호)로 나뉘면서 post_num만으로는 글을 특정할 수 없어(공지#1, 자유#1처럼 category 넘어 중복) posts.post_id(UUID)를 참조하도록 정정함
- author_id는 posts와 동일한 사유로 추가(owner 판별용)
- 특정 게시글 조회 시, 해당 게시글의 모든 댓글(대댓글 포함) DB 쿼리 레벨에서 페이지네이션, 답글 트리 조립은 그 페이지 안에서만(최상위 댓글(최신순/등록순 브라우저에서 선택 가능) 기준으로 20개 페이지네이션하고, 그 댓글들의 답글도 통째로 같이 가져오는 방식)
  - 답글이 있는 댓글의 경우 "답글 n개"로 댓글 아래 표시 후, "답글 n개"를 누르면 답글 렌더링
- soft delete된 댓글은 조회에서 완전히 제외하지 않고 content를 "삭제된 댓글입니다"로 대체해서 반환 — 답글이 딸린 부모가 삭제돼도 스레드가 끊기지 않게 하기 위함(다른 도메인들과 달리 deleted_at으로 완전히 필터링하지 않는 유일한 케이스)

## phrases(bustercall.py, 총공문구 + 집계)
- BaseEntity 적용(phrases_id는 PK 역할, Mongo `_id`에 문자열로 그대로 사용 — users와 동일 패턴)
- phrases_id	UUID	PK
- category	enum	총공 종류(컴백, 생일, n주년)
- detail varchar(16) 총공 종류 상세
- member	varchar(16)	멤버
- pairs	array<array<string(50)>>	유동문구(3줄로 구성, 본문 1,3,5번째 줄)
- fixed2	varchar(50)	고정문구1(해시태그, 본문 2번째줄)
- fixed4	varchar(50)	고정문구2(해시태그, 본문 4번째줄)
- is_current	boolean	현재 진행 중인 캠페인
- total_clicks	integer	NULLABLE	총 클릭 수(sync 시점 집계)
- unique_clients	integer	NULLABLE	이용자 수(sync 시점 집계)
- synced_at	TIMESTAMP	NULLABLE	캠페인 종료(sync) 시점

### 참고
- category enum (컴백(comeback), 생일(birthday), n주년(anniversary), 데뷔(debut))
- detail 컴백의 경우 "곡 이름"(예_Heavy Seranade), 생일은 "YYYY"(예_2026), n주년은 데뷔 연도 기준
  연차로 환산할 "YYYY"(예_2027 → 데뷔(2022) 기준 5주년. 프론트의 BusterCall.tsx에서 계산),
  데뷔는 해외 데뷔용으로 "나라 이름"(예_일본)
- db에서 "mixxtopia" Database의 "phrases" 컬렉션에서 category와 detail조합으로
- member는 생일일 경우 단일 멤버 이름(lily, haewon, sullyoon, bae, jiwoo, kyujin)으로, 컴백, n주년, 데뷔는 nmixx로 구분.
- 유동문구1+고정문구1+유동문구2+고정문구2+유동문구3 으로 조합됨(app.service.bustercall의 get_phrases)
- is_current는 최초 명세에 없던 필드로, 관리자가 캠페인을 전환하면 해당 문서만 is_current=true, 나머지는 false로 내리기 위해 추가함. 등록(POST) 시점엔 항상 false(초안)이고, 전환(activate)을 따로 호출해야 true가 됨
- (category, detail, member) 조합에 unique index(partial, deleted_at:None인 문서끼리만) — member까지 포함해야 같은 해에 생일인 멤버가 둘 이상이어도 서로 다른 캠페인으로 구분됨(category+detail만으로는 충돌). soft delete 후엔 같은 조합으로 재등록 가능
- `GET /bustercall/reroll`은 is_current=true 문서를 조회하며, Redis(`hashtag:phrases`)에 캐싱해 매 요청마다 Mongo를 조회하지 않음. 전환(activate) 시 캐시도 함께 갱신(write-through), 진행 중인 캠페인의 문구를 수정(PATCH)한 경우도 캐시 갱신
- 기존 "hashtag" Mongo DB(레거시 총공 DB)는 더 이상 쓰지 않고 mixxtopia DB의 phrases 컬렉션으로 통합함(레거시로 이관된 기존 문서 1건은 BaseEntity 필드 없이 그대로 둠 — 더 이상 수정될 일 없는 데이터라 소급 반영 안 함)
- 원래 별도 컬렉션이었던 record(총공 집계 로그)를 여기로 통합함 — 캠페인당 문서가 1개뿐이라 분리 실익이 적었음. 단, 같은 캠페인을 여러 번 재실행(sync)하면 total_clicks/unique_clients/synced_at은 최신 값으로 덮어써지고 과거 회차별 집계 이력은 남지 않음(필요해지면 별도 로그로 재분리)
- 관리자 페이지의 "기존 캠페인 목록(최신순)" 조회는 updated_at 기준 정렬. 프론트에는 created_by/updated_by/deleted_by를 노출하지 않음(내부 감사용)

## music(music.py, 음원)
- music_id UUID PK
- song varchar(50) 곡명
- album varchar(100) 앨범명
- album_cover url 앨범 커버 이미지
- artist varchar(50) 아티스트명
- duration varchar(5) 곡 길이
- melon varchar(16) 멜론 곡 번호
- genie varchar(16) 지니 곡 번호
- bugs varchar(16) 벅스 곡 번호
- flo varchar(16) 플로 곡 번호
- vibe varchar(16) 바이브 곡 번호

### 참고
- 플레이리스트 커스텀용 테이블
- 앨범 커버 이미지 frontcloud + s3(테스트-localstack) 저장 후 presigned url 활용해 불러옴

## photo_vectors(photo.py, 사진으로 찾기 벡터)
- _id varchar PK `{official_id}:{사진 순번}`
- official_id UUID 공식 게시판 글
- idx int 글 안의 사진 순번(photo_links 인덱스)
- photo_url url 사진 주소(벡터를 만든 시점의 photo_links 값)
- account varchar(16) 계정(officials와 같음, 계정 필터용)
- posted_at timestamp 글 업로드 시간(officials 복사)
- model varchar 임베딩 모델 이름(`openclip/xlm-roberta-base-ViT-B-32/laion5b_s13b_b90k`)
- embedding binData vector(float32 × 512, 정규화) 이미지 벡터
- indexed_at timestamp 벡터를 만든 시간

### 참고
- 공식 게시판 사진만 넣는다(공식 X 계정). 버블·팬클럽 등 유료 콘텐츠는 이 컬렉션에 절대 넣지 않는다
- `x_crawler/photo_index.py`가 채운다(크롤 직후 새 사진만, 지워진 글·바뀐 사진의 벡터는 정리). 백엔드는 읽기만 함
- Atlas Vector Search 인덱스 `photo_vector_index`(terraform/atlas.tf) — embedding 512차원 dotProduct + account 필터
- 벡터 1개 약 2KB(float32 바이너리) — 사진 1만 장에 약 20MB. 배열로 저장하면 3배 이상 커져서 M0(0.5GB)에 부담
- BaseEntity를 쓰지 않는다(사람이 만들고 고치는 데이터가 아니라 officials에서 파생되는 색인)

## recommended_playlists(playlist.py, 권장 플레이리스트)
- playlist_id UUID PK
- title varchar(100) 플레이리스트 제목
- song_ids array(UUID) 곡 번호 목록(music_id 참조, 순서/중복 허용)
- is_current boolean 현재 공개 노출 여부

### 참고
- bustercall의 phrases와 동일한 is_current 패턴 — 관리자(음원총공팀)가 등록/수정한 것 중 is_current:true인 것 하나만 `GET /playlists/recommended`로 공개 노출되고, 나머지는 과거 등록 이력으로 soft delete 전까지 남음
- song_ids는 music 컬렉션의 music_id를 참조하되 FK 제약 없이(Mongo) 서비스 레벨에서 등록/수정 시점에 존재 여부만 검증(없는 id 섞이면 400)
- "나만의 플레이리스트"(사용자 커스텀)는 여기 저장하지 않고 프론트 localStorage에만 보관 — 여러 개 생성/전환 가능하지만 서버/DB에는 흔적이 없음(캐시 삭제 시 소실)

## suggest(suggest.py, 건의함)
- suggest_id    UUID    PK
- category enum varchar(20) 건의 종류
- title varchar(100)    제목
- content varchar(1000) 내용
- email varchar(200) 피드백 받을 이메일
- status enum(pending, read, done) 처리상태
- target_id UUID NULLABLE 신고 대상 id(유저/게시글 등)

### 참고
- 관리자 전용 페이지에서 조회
- 신고/건의를 category로 구분해서 한 번에 관리
  - bustercall(phrases), photo, post, comment, schedule, user, vote 모두 해당
- target_id는 최초 명세에 없던 필드로, report_* 카테고리일 때 신고 대상을 남기기 위해 추가함(건의는 None)
- category는 `app/model/suggest.py`의 `SuggestCategory`(suggestion, report_user, report_post, report_comment, report_photo, report_schedule, report_vote, report_bustercall)로 구현됨
- `GET/POST /suggests`, `GET/POST /suggests/{suggest_id}` 전부 구현됨. `POST /suggests`는 category=suggestion 고정, report_*는 각 도메인의 report endpoint를 통해서만 생성됨(현재 report_user만 구현, 나머지 도메인 report는 해당 도메인 작업 시 이어서 구현 예정)
- 상세 조회(`GET /suggests/{suggest_id}`) 시 status가 pending이면 read로 자동 전환(1회성 side effect). 처리 완료(`POST /suggests/{suggest_id}`)는 무조건 done으로 전환