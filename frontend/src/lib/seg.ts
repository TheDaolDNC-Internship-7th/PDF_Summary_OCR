export interface SegOption { value: string; label: string; title?: string }

export type SearchMode = 'keyword' | 'similar'

export const SEARCH_MODE_OPTIONS: [SegOption, SegOption] = [
  { value: 'keyword', label: '키워드 검색', title: '문서명 또는 키워드로 검색합니다. 비우면 전체를 보여줍니다.' },
  { value: 'similar', label: '유사 문서 검색', title: '찾고 싶은 내용을 문장으로 입력하면 비슷한 문서를 찾아줍니다.' },
]

export const SUMMARY_MODE_OPTIONS: [SegOption, SegOption] = [
  { value: 'default', label: '기본', title: '문서 전체를 하나의 요약으로 만듭니다.' },
  {
    value: 'sections', label: '구간별',
    title: '원문의 제목 구조로 내용 구간을 나눠 구간마다 요약하고, 전체 요약도 함께 만듭니다.\n'
      + '짧거나 구조가 없는 문서는 전체 요약만 나옵니다. 기본보다 시간이 더 걸립니다.',
  },
]
