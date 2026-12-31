// 헤더의 코스피·코스닥 (COM-01): 이름, 종가, 전 거래일 대비 변화율, 최근 20거래일 그래프
// - GET /api/market/indices. 화면을 처음 열 때 한 번 조회하고, 실패하거나 자료가 없으면 표시하지 않음
// - 그래프는 하루씩 이은 선. 오른 날은 빨강, 내린 날은 파랑이라 마지막 선의 색이 변화율의 색과 같음
// - 639px 이하는 자리가 좁아 종가와 기준일을 숨김 (기준일은 푸터에도 표시)
import { api } from '../api.js'
import useRequest from '../hooks/useRequest.js'
import { Change, shortDate, signed } from '../reports/common.jsx'

const WIDTH = 64
const HEIGHT = 28
const PAD = 2 // 선 굵기가 잘리지 않게 두는 여백

function Sparkline({ closes }) {
  const low = Math.min(...closes)
  const range = Math.max(...closes) - low || 1
  const points = closes.map((close, i) => [
    PAD + (i / (closes.length - 1)) * (WIDTH - PAD * 2),
    HEIGHT - PAD - ((close - low) / range) * (HEIGHT - PAD * 2),
  ])
  return (
    <svg className="index-graph" viewBox={`0 0 ${WIDTH} ${HEIGHT}`} aria-hidden="true">
      {points.slice(1).map(([x, y], i) => (
        <line
          key={i}
          x1={points[i][0]}
          y1={points[i][1]}
          x2={x}
          y2={y}
          className={closes[i + 1] > closes[i] ? 'is-up' : closes[i + 1] < closes[i] ? 'is-down' : undefined}
        />
      ))}
    </svg>
  )
}

const price = (x) => x.toLocaleString('ko-KR', { minimumFractionDigits: 2, maximumFractionDigits: 2 })

export default function IndexTicker() {
  const { data } = useRequest(api.marketIndices)
  if (!data?.length) return null
  return (
    <ul className="index-ticker" aria-label="코스피와 코스닥">
      {data.map((x) => (
        <li key={x.code} title={`${x.name} ${price(x.value)}, 전 거래일 대비 ${signed(x.change, '%')}. ${shortDate(x.date)} 종가, 그래프는 최근 ${x.closes.length}거래일`}>
          <span className="index-text">
            <span className="index-name">
              {x.name} <span className="index-detail muted">{shortDate(x.date)}</span>
            </span>
            <span className="index-value">
              <strong className="index-detail">{price(x.value)}</strong> <Change value={x.change} unit="%" />
            </span>
          </span>
          <Sparkline closes={x.closes} />
        </li>
      ))}
    </ul>
  )
}
