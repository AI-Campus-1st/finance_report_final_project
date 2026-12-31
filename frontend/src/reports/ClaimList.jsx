// 분석 문장, 그래프나 표(ClaimChart), [근거 보기] (RPT-03)
// - 근거 보기: 문장마다 적용한 규칙, 계산 값, 공시·시세·의견 근거를 펼쳐서 표시
import { IconChevron } from '../components/icons.jsx'
import ClaimChart, { hasClaimChart } from './ClaimChart.jsx'
import {
  Change, NOT_TRADED, RECLASSIFIED, SignedText, SourceLink, auditReasons, balanceDate, dartUrl, listingReasons, profitPeriod, receiptDate, signed,
} from './common.jsx'

// 규칙 이름이 저장되지 않은 리포트에 사용 (shared/ontology.json의 이름과 같음)
const RULE_NAMES = {
  sector_move: '산업 동반 움직임',
  stock_move: '종목 고유 움직임',
  event_surge: '사건 집중', // 지난 리포트에만 있는 문장
  opinion_gap: '의견과 흐름 비교',
  financial_burden: '재무 부담',
  earnings_turn: '실적 전환',
  audit_risk: '감사 위험',
  listing_risk: '상장 위험',
}
const TONES = { positive: '긍정적 근거', negative: '부정적 근거' }

const pct = (x) => signed(x, '%', 2)

// 규칙별 계산 값 1줄. 항목 이름은 pipeline/process/sector_rules.py의 values와 같음
const ITEM_TEXT = {
  sector_move: (i) =>
    `하루 등락률 중앙값 ${pct(i.sector_median)}, 시장 중앙값 ${pct(i.market_median)}, 종목 ${i.stock_count}개 중 ${i.same_direction}개가 함께 움직임`,
  stock_move: (i) => `하루 ${pct(i.change)}, ${i.sector_name} 중앙값 ${pct(i.sector_median)}`,
  event_surge: (i) => `${i.event_type} 공시 최근 1개월 ${i.recent}건, 월평균 ${i.monthly_average}건`,
  opinion_gap: (i) => `${i.opinion} 의견, 최근 1개월 수익률 ${pct(i.return_1m)}, 시장 ${pct(i.market_return_1m)}`,
  financial_burden: (i) =>
    i.capital_impaired
      ? `${balanceDate(i)} 자본잠식`
      : `${balanceDate(i)} 부채비율 ${i.debt_ratio?.toFixed(2) ?? '-'}%` +
        (i.sector_cutoff == null ? '' : `, 산업군 기준 ${i.sector_cutoff.toFixed(2)}%`),
  earnings_turn: (i) => `${profitPeriod(i)} 영업이익 ${i.turn}${i.reclassified ? `, ${RECLASSIFIED}` : ''}`,
  audit_risk: (i) => `${i.fiscal_year}년 ${auditReasons(i).join(', ')}`,
  listing_risk: (i) => [...listingReasons(i), ...(i.not_traded ? [NOT_TRADED] : [])].join(', '),
}

function EvidenceItem({ evidence: e, items }) {
  if (e.type === 'disclosure') {
    return (
      <li>
        <SourceLink url={dartUrl(e.rcept_no)}>{e.title || '공시 원문'}</SourceLink>
        <span className="meta">
          {e.stock_name && <span>{e.stock_name}</span>}
          <span>공시</span>
          <span>{receiptDate(e.rcept_no)}</span>
        </span>
      </li>
    )
  }
  if (e.type === 'price') {
    const change = e.change ?? items.find((i) => i.stock_code === e.stock_code)?.change
    return (
      <li>
        <span>
          {e.stock_name} <Change value={change} unit="%" />
        </span>
        <span className="meta">
          <span>시세</span>
          <span>{e.date}</span>
          {e.method === 'krx_reference'
            ? <span>KRX 기준가격 {e.reference_price.toLocaleString('ko-KR')}원</span>
            : <span>{e.previous_date}{e.method === 'krx_chain' ? '부터 기준가격 등락률 연결' : '과 비교'}</span>}
        </span>
      </li>
    )
  }
  if (e.type === 'analyst_opinion') {
    return (
      <li>
        <span>
          {e.broker} {e.stock_name && `${e.stock_name} `}의견
        </span>
        <span className="meta">
          <span>제3자 의견</span>
          <span>{e.published_at}</span>
        </span>
      </li>
    )
  }
  return null
}

function Claim({ claim }) {
  const { count, items = [] } = claim.values
  const itemText = ITEM_TEXT[claim.rule]
  const ruleName = claim.rule_name ?? RULE_NAMES[claim.rule]
  const hasChart = hasClaimChart(claim)
  return (
    <li className="claim">
      <div className={hasChart ? 'claim-main has-chart' : 'claim-main'}>
        <div>
          <p className="claim-head">
            {ruleName && <strong>{ruleName}</strong>}
            {TONES[claim.tone] && <span className="tag">{TONES[claim.tone]}</span>}
          </p>
          <p>
            <SignedText>{claim.text}</SignedText>
          </p>
        </div>
        {hasChart && <ClaimChart claim={claim} />}
      </div>
      <details className="claim-evidence">
        <summary>
          근거 보기
          <IconChevron />
        </summary>
        <dl className="soft-panel small">
          <div>
            <dt>적용한 규칙</dt>
            <dd>
              {ruleName ?? claim.rule}
              {claim.criteria && <span className="muted"> {claim.criteria}</span>}
            </dd>
          </div>
          {itemText && items.length > 0 && (
            <div>
              <dt>계산 값{count > items.length && ` (전체 ${count}개 중 ${items.length}개)`}</dt>
              <dd>
                <ul className="evidence-items">
                  {items.map((item, i) => (
                    <li key={i}>
                      <strong>{item.stock_name ?? item.sector_name}</strong> <SignedText>{itemText(item)}</SignedText>
                    </li>
                  ))}
                </ul>
              </dd>
            </div>
          )}
          <div>
            <dt>근거 자료</dt>
            <dd>
              <ul className="evidence-items">
                {claim.evidence.map((e, i) => (
                  <EvidenceItem key={i} evidence={e} items={items} />
                ))}
              </ul>
            </dd>
          </div>
        </dl>
      </details>
    </li>
  )
}

const DAILY_RULES = new Set(['sector_move', 'stock_move'])
const MONTHLY_RULES = new Set(['event_surge', 'opinion_gap'])

function Claims({ claims }) {
  return (
    <ul className="list">
      {claims.map((claim) => (
        <Claim key={claim.claim_id} claim={claim} />
      ))}
    </ul>
  )
}

function MarketClaims({ claims }) {
  const groups = [
    { title: '당일 움직임', claims: claims.filter((claim) => DAILY_RULES.has(claim.rule)) },
    { title: '최근 1개월 참고', claims: claims.filter((claim) => MONTHLY_RULES.has(claim.rule)) },
    { title: '기타 분석', claims: claims.filter((claim) => !DAILY_RULES.has(claim.rule) && !MONTHLY_RULES.has(claim.rule)) },
  ]

  return (
    <div className="stack">
      {groups.filter((group) => group.claims.length > 0).map((group) => (
        <div key={group.title}>
          <h3 className="eyebrow">{group.title}</h3>
          <Claims claims={group.claims} />
        </div>
      ))}
    </div>
  )
}

export default function ClaimList({ claims, isMarket = false }) {
  let content = <p className="muted">새로 확인된 판단이 없어요</p>
  if (claims.length > 0) {
    content = isMarket ? <MarketClaims claims={claims} /> : <Claims claims={claims} />
  }

  return (
    <section className="section">
      <h2 className="section-title">분석</h2>
      {content}
    </section>
  )
}
