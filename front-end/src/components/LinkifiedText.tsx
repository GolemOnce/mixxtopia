import { Fragment, type ReactNode } from 'react'
import { Link } from 'react-router-dom'

import {
  detectLinkKind,
  extractYoutubeId,
  INTERNAL_LINK_REGEX,
  trimUrlTail,
  URL_REGEX,
  type LinkKind,
} from '../lib/linkify'
import LinkPreview from './LinkPreview'

interface Embed {
  url: string
  kind: LinkKind
}

// 게시글 본문(자유 텍스트)을 그대로 보여주되, 안에 있는 URL은 클릭 가능한 링크로 바꾸고
// 유튜브/인스타/틱톡 링크는 아래에 임베드까지 붙여준다. Board/Official 상세 둘 다 재사용.
// className은 호출하는 페이지에서 본문 래퍼에만 다른 스타일(예: BoardPost의 min-width)을
// 얹고 싶을 때만 넘긴다.
// internalLinks: [글자](https://mixxtopia.site/경로)를 글자 링크로 바꿀지. 크롤러가 넣는 "타래 원글"
// 링크용이라 공식 게시판 상세에서만 켠다. 게시판/일정처럼 사용자가 쓰는 글에선 꺼 두어
// 누구나 타래 링크처럼 보이는 글자 링크를 만들 수 없게 한다(꺼져 있으면 주소가 그대로 보임).
export default function LinkifiedText({
  text,
  className,
  internalLinks = false,
}: {
  text: string
  className?: string
  internalLinks?: boolean
}) {
  const embeds: Embed[] = []
  const seen = new Set<string>()

  const linkifyUrls = (chunk: string, keyPrefix: string): ReactNode[] =>
    chunk.split(URL_REGEX).map((part, i) => {
      const key = `${keyPrefix}-${i}`
      const isUrl = i % 2 === 1
      if (!isUrl) return <Fragment key={key}>{part}</Fragment>

      const [url, tail] = trimUrlTail(part)
      const kind = detectLinkKind(url)
      if (kind !== 'plain' && !seen.has(url)) {
        seen.add(url)
        embeds.push({ url, kind })
      }
      return (
        <Fragment key={key}>
          <a href={url} target="_blank" rel="noopener noreferrer">
            {url}
          </a>
          {tail}
        </Fragment>
      )
    })

  const segments = internalLinks ? text.split(INTERNAL_LINK_REGEX) : [text]
  const nodes: ReactNode[] = []
  for (let i = 0; i < segments.length; i += 3) {
    nodes.push(...linkifyUrls(segments[i], String(i)))
    if (i + 2 < segments.length) {
      nodes.push(
        <Link key={`internal-${i}`} to={segments[i + 2]}>
          {segments[i + 1]}
        </Link>,
      )
    }
  }

  return (
    <>
      <div className={className ? `post-content ${className}` : 'post-content'}>{nodes}</div>
      {embeds.length > 0 && (
        <div className="content-embeds">
          {embeds.map((embed) => {
            if (embed.kind === 'youtube') {
              const videoId = extractYoutubeId(embed.url)
              if (!videoId) return null
              return (
                <div className="embed-youtube" key={embed.url}>
                  <iframe
                    src={`https://www.youtube.com/embed/${videoId}`}
                    title="YouTube video player"
                    allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                    allowFullScreen
                  />
                </div>
              )
            }
            return <LinkPreview url={embed.url} key={embed.url} />
          })}
        </div>
      )}
    </>
  )
}
