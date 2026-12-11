// 원클릭 url → 플레이리스트 변환. lib/playlist.ts의 SITE_VARIANTS가 만드는 url을 거꾸로
// 읽는다. 멜론/바이브처럼 중복 곡 때문에 링크가 여러 개로 나뉜 경우도, 링크들을 입력 순서대로
// 이어 붙이면 원래 순서(중복 포함)가 그대로 복원된다.

import type { PlaylistSite, PlaylistSong } from './playlist'

interface SiteRule {
  site: PlaylistSite
  // url 앞부분(스킴 또는 웹 주소). 소문자로 비교한다.
  prefixes: string[]
  // 곡 번호 목록이 들어 있는 쿼리 파라미터 이름. 소문자로 비교한다.
  params: string[]
}

const SITE_RULES: SiteRule[] = [
  {
    site: 'melon',
    prefixes: ['melonapp://', 'meloniphone://', 'melonipad://', 'melonplayer://'],
    params: ['cid', 'clist'],
  },
  { site: 'bugs', prefixes: ['bugs3://'], params: ['track_ids'] },
  {
    site: 'genie',
    prefixes: ['cromegenie://', 'ktolleh00167://', 'https://www.genie.co.kr/player/'],
    params: ['landing_target', 'xgnm'],
  },
  { site: 'flo', prefixes: ['flomusic://'], params: ['ids'] },
  // trackids: 우리 사이트가 만드는 vibe://listen 링크, id: 다른 원클릭 생성기들이 쓰는
  // vibe://play/track 링크
  { site: 'vibe', prefixes: ['vibe://'], params: ['trackids', 'id'] },
]

// 사이트마다 구분자가 다르다(멜론/플로/바이브 ',', 벅스 '|', 지니 ';').
const ID_SEPARATOR = /[,|;]/

export interface ParsedLink {
  site: PlaylistSite
  ids: string[]
}

export interface ParseResult {
  links: ParsedLink[]
  // url처럼 보이지만 어느 사이트 형식에도 안 맞는 줄
  unrecognized: string[]
}

function parseLink(url: string): ParsedLink | null {
  const lower = url.toLowerCase()
  const rule = SITE_RULES.find((r) => r.prefixes.some((p) => lower.startsWith(p)))
  if (!rule) return null

  const queryStart = url.indexOf('?')
  if (queryStart < 0) return null

  const params = new URLSearchParams(url.slice(queryStart + 1))
  for (const [key, value] of params) {
    if (!rule.params.includes(key.toLowerCase())) continue
    const ids = value
      .split(ID_SEPARATOR)
      .map((id) => id.trim())
      .filter(Boolean)
    if (ids.length > 0) return { site: rule.site, ids }
  }
  return null
}

// 붙여넣은 텍스트(또는 .txt 내용)에서 url을 하나씩 찾아 해석한다. 줄바꿈/공백으로 구분된
// 여러 링크를 받으며, url이 아닌 텍스트("링크 1 / 3" 같은 안내 문구)는 무시한다.
export function parsePlaylistText(text: string): ParseResult {
  const links: ParsedLink[] = []
  const unrecognized: string[] = []

  for (const token of text.split(/\s+/)) {
    if (!token.includes('://')) continue
    const parsed = parseLink(token)
    if (parsed) links.push(parsed)
    else unrecognized.push(token)
  }
  return { links, unrecognized }
}

export interface ResolveResult {
  // 곡 목록에서 찾은 곡의 music_id(순서/중복 유지)
  songIds: string[]
  // 곡 목록에 없는 곡 번호 수(엔믹스와 무관한 곡이거나 아직 등록 안 된 곡)
  unknownCount: number
  sites: PlaylistSite[]
}

export function resolveToSongs(links: ParsedLink[], songs: PlaylistSong[]): ResolveResult {
  const indexBySite = new Map<PlaylistSite, Map<string, string>>()
  function indexFor(site: PlaylistSite) {
    let index = indexBySite.get(site)
    if (!index) {
      index = new Map()
      for (const s of songs) {
        const id = s[site]
        if (id && !index.has(id)) index.set(id, s.music_id)
      }
      indexBySite.set(site, index)
    }
    return index
  }

  const songIds: string[] = []
  let unknownCount = 0
  for (const link of links) {
    const index = indexFor(link.site)
    for (const id of link.ids) {
      const musicId = index.get(id)
      if (musicId) songIds.push(musicId)
      else unknownCount++
    }
  }

  const sites = [...new Set(links.map((l) => l.site))]
  return { songIds, unknownCount, sites }
}
