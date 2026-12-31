// 관계 보기(RPT-07) 자료: 리포트의 분석 문장과 근거를 산업군 → 회사 → 사건·판단 → 근거 자료로 연결
// - 새로 계산하지 않고 저장된 claims의 values와 evidence만 사용
// - 연결의 뜻은 shared/ontology.json의 관계(포함, 제출, 겪음, 대상, 같은 시기). 원인을 뜻하지 않음
import { NOT_TRADED, RECLASSIFIED, auditReasons, balanceDate, dartUrl, profitPeriod, receiptDate, signed } from './common.jsx'

const SECTOR_RULES = new Set(['sector_move', 'event_surge']) // 판단 대상이 회사가 아닌 산업군인 규칙

// 근거가 어느 대상(values.items)의 것인지 찾음. 확인할 수 없으면 undefined
// sector_name을 저장하기 전에 만든 오늘의 리포트는 여러 산업군을 묶은 문장이면 확인할 수 없음
function ownerOf({ rule, values }, e, reportSector) {
  const items = values.items ?? []
  if (values.count === 1) return items[0]
  const sector = e.sector_name ?? reportSector
  if (SECTOR_RULES.has(rule)) {
    // 한 산업군에 사건 종류가 여러 개면 공시 제목으로 구분
    const own = items.find((i) => i.sector_name === sector && (!i.event_type || e.title?.includes(i.event_type)))
    return own ?? (sector && { sector_name: sector })
  }
  const own = items.filter((i) => i.stock_code === e.stock_code && (!sector || i.sector_name === sector))
  if (own.some((i) => i.sector_name !== own[0].sector_name)) return undefined
  // 같은 대상에 증권사마다 의견이 다르면 어느 증권사의 의견인지 알 수 없어 의견 이름은 생략
  return own.some((i) => i.opinion !== own[0].opinion) ? { ...own[0], opinion: null } : own[0]
}

// 회사와 근거 사이의 사건 또는 판단
function stepOf(rule, item, e) {
  if (e.type === 'price') return { label: `하루 ${signed(e.change ?? item.change, '%', 2)}`, sub: '주가 움직임' }
  if (rule === 'stock_move') return { label: '같은 시기 공시', sub: '원인을 뜻하지 않음' }
  if (rule === 'event_surge') return { label: item.event_type ?? shortTitle(e.title), sub: '사건' }
  if (rule === 'opinion_gap') return { label: item.opinion ? `‘${item.opinion}’ 의견` : '증권사 의견', sub: '제3자 의견' }
  if (rule === 'earnings_turn') return { label: item.turn, sub: `${profitPeriod(item)} 영업이익${item.reclassified ? `, ${RECLASSIFIED}` : ''}` }
  if (rule === 'audit_risk') return { label: auditReasons(item).join(', '), sub: `${item.fiscal_year}년 감사` }
  if (rule === 'listing_risk') {
    const reason = item.reasons.find((r) => r.rcept_no === e.rcept_no)
    return reason ? { label: reason.stage, sub: item.not_traded ? NOT_TRADED : '최근 상태' } : null
  }
  if (rule === 'financial_burden') {
    if (e.event_type) return { label: e.event_type, sub: '사건' }
    const label = item.capital_impaired ? '자본잠식' : `부채비율 ${signed(item.debt_ratio, '%', 2).replace('+', '')}`
    return { label, sub: `${balanceDate(item)} 재무` }
  }
  return null
}

// '주요사항보고서(유상증자결정)'은 괄호 안의 이름만 표시
const shortTitle = (title) => title?.replace(/주요사항보고서\((.+)\)/, '$1') || '공시 원문'

function sourceOf(e) {
  if (e.type === 'disclosure')
    return { key: e.rcept_no, label: shortTitle(e.title), sub: `공시 ${receiptDate(e.rcept_no) ?? ''}`, url: dartUrl(e.rcept_no) }
  if (e.type === 'price') return { key: `price/${e.date}`, label: '거래소 시세', sub: `${e.date} 종가` }
  if (e.type === 'analyst_opinion') return { key: `${e.broker}/${e.post_id}`, label: e.broker, sub: `의견 ${e.published_at}` }
  return null
}

function child(parent, key, node, seq) {
  let found = parent.children.find((c) => c.key === key)
  if (!found) {
    found = { key, ...node, seqs: new Set(), children: [] }
    parent.children.push(found)
  }
  found.seqs.add(seq)
  return found
}

// sectors: 산업군 목록. 각 항목은 { key, kind, label, sub, seqs(관련 문장 번호), children }
// hidden: 산업군을 확인할 수 없어 그리지 않은 근거 수
// 산업군을 대상으로 한 의견은 회사가 없어 산업군에서 바로 이어짐
export function buildRelations(report) {
  const root = { children: [] }
  let hidden = 0
  for (const claim of report.claims) {
    for (const e of claim.evidence) {
      const item = ownerOf(claim, e, report.sector_name)
      const step = item?.sector_name && stepOf(claim.rule, item, e)
      const source = sourceOf(e)
      if (!step || !source) {
        hidden += 1 // 상세 화면의 [근거 보기]에는 표시됨
        continue
      }
      const { seq } = claim
      let parent = child(root, item.sector_name, { kind: 'sector', label: item.sector_name, sub: '산업군' }, seq)
      if (e.stock_code) parent = child(parent, e.stock_code, { kind: 'company', label: e.stock_name, sub: e.stock_code }, seq)
      parent = child(parent, `step/${step.label}`, { kind: 'step', ...step }, seq)
      child(parent, source.key, { kind: 'source', ...source }, seq)
    }
  }
  const burden = report.body?.rights_burden
  const seq = report.claims.find((claim) => claim.rule === 'financial_burden')?.seq
  for (const match of burden?.matches ?? []) {
    const sector = child(root, report.sector_name, { kind: 'sector', label: report.sector_name, sub: '산업군' }, seq)
    const company = child(sector, match.stock_code, { kind: 'company', label: match.stock_name, sub: match.stock_code }, seq)
    const debt = match.capital_impaired ? '자본잠식' : `부채비율 ${match.debt_ratio.toFixed(2)}%`
    const step = child(company, 'step/rights-burden', {
      kind: 'step', label: '유상증자·재무 부담', sub: `${balanceDate(match)} ${debt}`,
    }, seq)
    for (const e of match.evidence) {
      const source = sourceOf(e)
      const label = e.role === 'funding' ? '유상증자 공시' : '재무제표 근거'
      child(step, source.key, { kind: 'source', ...source, label: e.title ?? label, sub: `${label} · ${source.sub}` }, seq)
    }
  }
  return { sectors: root.children, hidden }
}

// 고른 문장과 관련된 항목을 앞으로 옮김. 앞의 순서는 유지
export const relatedFirst = (nodes, seq) =>
  seq == null ? nodes : [...nodes.filter((n) => n.seqs.has(seq)), ...nodes.filter((n) => !n.seqs.has(seq))]
