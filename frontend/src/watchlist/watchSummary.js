// 관심 종목 비교 한 줄: 관심 종목 업종 요약 API(GET /api/me/watchlist/sector-trends) 항목의
// 업종 트렌드(시장 대비)와 내 종목 vs 대장주 비교를 한 문장으로 표시

// 내 종목 vs 대장주 (WAT-01, docs/spec/functions.md 4-4)
const COMPARE_LABEL = { similar: '업종 흐름과 비슷', stronger: '업종보다 강함', weaker: '업종보다 약함' }

// 최근 1개월 비교 한 줄. 계산할 수 없으면 null
// - 예: "최근 1개월 업종보다 강함 +5.3%p · 업종은 시장보다 강함"
export function trendLine(stock) {
  const c = stock.comparison?.['1m']
  if (!c?.label) return null
  const diff = `${c.diff > 0 ? '+' : ''}${c.diff}%p`
  const sector = stock.sector_trend?.['1m']?.trend
  const sectorText = sector && sector !== '데이터 부족' ? ` · 업종은 ${sector}` : ''
  return `최근 1개월 ${COMPARE_LABEL[c.label]} ${diff}${sectorText}`
}
