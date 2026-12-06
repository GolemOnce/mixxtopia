export type VoteCategory = 'musicbroad' | 'award' | 'etc'

export const VOTE_CATEGORIES: VoteCategory[] = ['musicbroad', 'award', 'etc']

export const VOTE_CATEGORY_LABELS: Record<VoteCategory, string> = {
  musicbroad: '음악방송',
  award: '시상식',
  etc: '기타',
}
