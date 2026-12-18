// 본문(자유 텍스트) 안의 URL을 찾아서 종류를 구분한다.
// - youtube: 영상 ID를 뽑아서 진짜 iframe으로 임베드(공식 스크립트 불필요)
// - card: 인스타/틱톡 등 — 이미 만들어둔 LinkPreview 카드(서버 OG 스크래핑)로 보여줌.
//   인스타/틱톡은 공식 임베드가 외부 스크립트(embed.js) 로딩을 요구해서, 사용자 콘텐츠가
//   올라오는 페이지에 제3자 스크립트를 넣는 걸 피하려고 카드로 대체함.
// - plain: 그 외 일반 링크 — 클릭 가능한 하이퍼링크로만 표시.
export const URL_REGEX = /(https?:\/\/[^\s<>"'\u3000]+)/g

// URL_REGEX는 공백 전까지 다 잡아서 "(https://a.com)"이나 "https://a.com."처럼 주소 뒤에 붙은
// 괄호·문장부호까지 주소로 먹는다. 끝의 문장부호와, 짝이 안 맞는 닫는 괄호는 주소에서 떼어
// [주소, 떼어낸 꼬리]로 돌려준다(위키백과처럼 주소 안에서 짝이 맞는 괄호는 유지).
export function trimUrlTail(raw: string): [string, string] {
  let url = raw
  for (;;) {
    const last = url.slice(-1)
    if ('.,!?;:'.includes(last) && url.length > 1) {
      url = url.slice(0, -1)
    } else if (last === ')' && url.split(')').length > url.split('(').length) {
      url = url.slice(0, -1)
    } else {
      break
    }
  }
  return [url, raw.slice(url.length)]
}

// [글자](https://mixxtopia.site/경로) — 크롤러가 타래 글 본문에 넣는 "타래 원글" 링크처럼,
// 글자 자체를 사이트 안 링크로 보여준다. 공식 게시판 상세에서만 켜고(LinkifiedText internalLinks),
// 그 안에서도 글자 뒤에 외부 주소를 숨기는 악용을 막으려고 우리 사이트 주소만 허용한다.
// split()하면 [텍스트, 글자, 경로, 텍스트, ...] 순서로 나온다.
export const INTERNAL_LINK_REGEX = /\[([^[\]\n]{1,30})\]\(https:\/\/mixxtopia\.site(\/[^\s()]*)\)/g

// 크롤러가 타래 글 본문 마지막 줄에 넣는 "타래 원글" 링크. 상세 화면에서 사진/영상 아래로
// 옮겨 보여주려고 본문과 분리한다(x_crawler/formatter.py thread_content와 짝).
const THREAD_LINK_RE = /(?:^|\n+)(\[타래 원글\]\(https:\/\/mixxtopia\.site\/[^\s()]*\))\s*$/

export function splitThreadLink(content: string): { body: string; threadLink: string | null } {
  const m = content.match(THREAD_LINK_RE)
  if (!m || m.index === undefined) return { body: content, threadLink: null }
  return { body: content.slice(0, m.index), threadLink: m[1] }
}

export type LinkKind = 'youtube' | 'card' | 'plain'

const YOUTUBE_ID_RE = /(?:youtube\.com\/(?:watch\?v=|shorts\/|embed\/)|youtu\.be\/)([\w-]{11})/
const CARD_HOST_RE = /^https?:\/\/(?:www\.|vm\.|vt\.)?(?:instagram\.com|tiktok\.com)\//

export function extractYoutubeId(url: string): string | null {
  const m = url.match(YOUTUBE_ID_RE)
  return m ? m[1] : null
}

export function detectLinkKind(url: string): LinkKind {
  if (YOUTUBE_ID_RE.test(url)) return 'youtube'
  if (CARD_HOST_RE.test(url)) return 'card'
  return 'plain'
}
