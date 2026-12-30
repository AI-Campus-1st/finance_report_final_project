// 종목 시세 차트 (RPT-06). 기간 선택, 선·캔들 전환, 이동평균선. Recharts가 커서 StockTimeline이 필요할 때만 내려받음
// - 이동평균은 서버가 계산. 시세가 부족하거나 계산 기간에 가격 조정일이 있으면 null이라 선이 끊김
import { useState } from 'react'
import {
  Bar, CartesianGrid, ComposedChart, DefaultZIndexes, Line, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis, ZIndexLayer,
  useActiveTooltipDataPoints,
} from 'recharts'
import { IconCandleChart, IconLineChart } from '../components/icons.jsx'

const DAY = 86400000
const monthDay = (date) => date.slice(5)

// group이 바뀌는 첫 거래일만 가로축에 표시: 날짜, 주(월요일 시작), 월, 분기
const PERIODS = [
  { key: '2w', label: '2주', days: 14, group: (date) => date, format: monthDay },
  { key: '60d', label: '60일', days: 60, group: (date) => Math.floor((Date.parse(date) / DAY + 3) / 7), format: monthDay },
  { key: '6m', label: '6개월', days: 182, group: (date) => date.slice(0, 7), format: monthDay },
  { key: '2y', label: '2년', days: 730, group: (date) => date.slice(0, 4) + Math.ceil(date.slice(5, 7) / 3), format: (date) => date.slice(0, 7) },
]
const AVERAGES = { 5: '#e08a00', 20: '#008a17', 60: '#6a4ce2', 120: '#00a0a8', 200: '#8a4b14' }
const UP = '#d6293e'
const DOWN = '#2a78d6'
const ADJUSTMENTS = { split: '주식 분할', merge: '주식 병합', rights: '권리락', other: '가격 조정' }
const QUOTES = [['open', '시가'], ['high', '고가'], ['low', '저가'], ['close', '종가']]
const AXIS_WIDTH = 68

const won = (price) => price.toLocaleString('ko-KR')

function Candle({ x, y, width, height, payload: { open, high, low, close } }) {
  const color = close > open ? UP : close < open ? DOWN : 'var(--ink)'
  const at = (price) => (high === low ? y : y + ((high - price) / (high - low)) * height)
  const top = at(Math.max(open, close))
  return (
    <g fill={color}>
      <rect x={x + width / 2 - 0.5} y={y} width={1} height={height} />
      <rect x={x} y={top} width={Math.max(width, 1)} height={Math.max(at(Math.min(open, close)) - top, 1)} />
    </g>
  )
}

// 세로축 위의 가격. 눈금 글자와 같은 층에 나중에 그려 눈금을 덮음. 직접 정한 층은 다시 그릴 때 Recharts가 지워 가격이 사라짐
function PriceTag({ viewBox: { x, y, width }, price, color }) {
  return (
    <ZIndexLayer zIndex={DefaultZIndexes.label}>
      <rect x={x + width} y={y - 10} width={AXIS_WIDTH} height={20} rx={4} fill={color} />
      <text x={x + width + AXIS_WIDTH / 2} y={y} fill="var(--canvas)" textAnchor="middle" dominantBaseline="central">
        {won(price)}
      </text>
    </ZIndexLayer>
  )
}

// 가격 높이의 파선
function PriceLine({ price, color }) {
  return <ReferenceLine y={price} stroke={color} strokeDasharray="4 4" label={<PriceTag price={price} color={color} />} />
}

function ActivePriceLine() {
  const row = useActiveTooltipDataPoints()?.[0]
  return row ? <PriceLine price={row.close} color="var(--gray)" /> : null
}

function PriceTooltip({ active, payload, averages }) {
  const row = active && payload?.[0]?.payload
  if (!row) return null
  return (
    <div className="chart-tooltip">
      <p className="small">
        {row.date}
        {row.adjustment && <strong>{ADJUSTMENTS[row.adjustment]}</strong>}
      </p>
      <ul>
        {QUOTES.filter(([key]) => row[key] != null).map(([key, label]) => (
          <li key={key} className="small">
            {label} <strong>{won(row[key])}원</strong>
          </li>
        ))}
        {averages.filter((n) => row[`ma${n}`] != null).map((n) => (
          <li key={n} className="small">
            <span className="legend-dot" style={{ background: AVERAGES[n] }} aria-hidden="true" />
            {n}일 평균 <strong>{won(Math.round(row[`ma${n}`]))}원</strong>
          </li>
        ))}
      </ul>
    </div>
  )
}

export default function PriceChart({ prices, moves }) {
  const [period, setPeriod] = useState(PERIODS[1])
  const [isCandle, setIsCandle] = useState(false)
  const [averages, setAverages] = useState([5, 20, 60])

  const last = prices.at(-1)
  const start = Date.parse(last.date) - (period.days - 1) * DAY
  const rows = prices.filter(({ date }) => Date.parse(date) >= start)
  const ticks = rows.map(({ date }) => date).filter((date, i, dates) => i === 0 || period.group(date) !== period.group(dates[i - 1]))
  const closes = rows.map(({ close }) => close)
  const moveDates = new Set(moves.map(({ date }) => date))
  const hasMoves = rows.some(({ date }) => moveDates.has(date))
  const hasGap = averages.some((n) => rows.some((row) => row[`ma${n}`] == null))

  const toggleAverage = (n) =>
    setAverages((on) => (on.includes(n) ? on.filter((x) => x !== n) : [...on, n].sort((a, b) => a - b)))
  // 자료가 연결된 날의 점. 캔들에서는 고가 위에 표시
  const dot = ({ key, cx, cy, payload }) =>
    cy != null && (moveDates.has(payload.date) || (rows.length === 1 && !isCandle)) ? (
      <circle key={key} cx={cx} cy={isCandle ? cy - 8 : cy} r={4} fill="var(--ink)" />
    ) : null

  return (
    <figure className="peers-chart">
      <div className="chart-controls">
        <div className="chips" role="group" aria-label="기간">
          {PERIODS.map((p) => (
            <button key={p.key} type="button" aria-pressed={p === period} onClick={() => setPeriod(p)}>
              {p.label}
            </button>
          ))}
        </div>
        <div className="chips" role="group" aria-label="차트 종류">
          <button type="button" aria-label="선 차트" title="선 차트" aria-pressed={!isCandle} onClick={() => setIsCandle(false)}>
            <IconLineChart />
          </button>
          <button type="button" aria-label="캔들 차트" title="캔들 차트" aria-pressed={isCandle} onClick={() => setIsCandle(true)}>
            <IconCandleChart />
          </button>
        </div>
        <div className="chips" role="group" aria-label="이동평균선">
          {Object.entries(AVERAGES).map(([key, color]) => (
            <button key={key} type="button" aria-pressed={averages.includes(Number(key))} onClick={() => toggleAverage(Number(key))}>
              <span className="legend-dot" style={{ background: color }} aria-hidden="true" />
              {key}일선
            </button>
          ))}
        </div>
      </div>
      <div className="chart-box">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart
            data={rows}
            margin={{ top: 16, right: 0, bottom: 0, left: 8 }}
            role="img"
            aria-label={`${rows[0].date}부터 ${last.date}까지의 시세 ${isCandle ? '캔들' : '선'} 차트. 최신 종가 ${won(last.close)}원`}
          >
            <CartesianGrid stroke="var(--line)" vertical={false} />
            <XAxis dataKey="date" ticks={ticks} tickFormatter={period.format} minTickGap={12} tick={{ fontSize: 12 }} tickLine={false} axisLine={false} />
            <YAxis orientation="right" domain={['auto', 'auto']} tickFormatter={won} tick={{ fontSize: 12 }} width={AXIS_WIDTH} tickLine={false} axisLine={false} />
            <Tooltip content={<PriceTooltip averages={averages} />} cursor={{ stroke: 'var(--gray)', strokeDasharray: '4 4', fill: 'none' }} isAnimationActive={false} />
            {isCandle && (
              <Bar dataKey={({ open, high, low }) => (open == null ? null : [low, high])} shape={Candle} maxBarSize={14} isAnimationActive={false} />
            )}
            {averages.map((n) => (
              <Line key={n} dataKey={`ma${n}`} stroke={AVERAGES[n]} strokeWidth={1.5} dot={false} activeDot={false} isAnimationActive={false} />
            ))}
            <Line dataKey={isCandle ? 'high' : 'close'} stroke={isCandle ? 'none' : 'var(--ink)'} strokeWidth={2} dot={dot} activeDot={!isCandle} isAnimationActive={false} />
            <PriceLine price={last.close} color="var(--ink)" />
            <ActivePriceLine />
          </ComposedChart>
        </ResponsiveContainer>
      </div>
      <figcaption className="meta">
        <span>{rows[0].date}~{last.date}</span>
        <span>KRX 원 종가 {won(Math.min(...closes))}~{won(Math.max(...closes))}원</span>
        {hasMoves && <span>점은 아래 자료가 있는 날</span>}
      </figcaption>
      {hasGap && <p className="small muted">시세가 부족하거나 계산 기간에 분할·병합·권리락이 있는 이동평균은 표시하지 않아요</p>}
    </figure>
  )
}
