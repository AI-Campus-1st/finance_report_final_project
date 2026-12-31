// 최근 1·3·6개월 산업군과 시장 수익률 막대 차트 (RPT-02). Recharts가 커서 SectorSections가 필요할 때만 내려받음
// - 시장 수익률은 산업군 수익률에서 시장 대비 차이를 뺀 값. 시세가 부족한 기간은 제외
import { Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { PERIODS, signed } from './common.jsx'

// 빨강과 파랑은 상승과 하락의 색이라 쓰지 않음. 비교 기준인 시장은 회색
const COLORS = { sector: 'var(--wine)', market: 'var(--line-input)' }

function ChartTooltip({ active, payload, label }) {
  if (!active || !payload?.length) return null
  return (
    <div className="chart-tooltip">
      <p className="small">{label}</p>
      <ul>
        {payload.map((p) => (
          <li key={p.dataKey} className="small">
            <span className="legend-dot" style={{ background: COLORS[p.dataKey] }} aria-hidden="true" />
            {p.name} <strong>{signed(p.value, '%')}</strong>
          </li>
        ))}
      </ul>
    </div>
  )
}

export default function TrendChart({ trend }) {
  const names = { sector: trend.sector_name, market: '시장 전체' }
  const data = PERIODS.filter(([key]) => trend[`return_${key}`] != null && trend[`excess_${key}`] != null).map(([key, label]) => ({
    period: `최근 ${label}`,
    sector: trend[`return_${key}`],
    market: trend[`return_${key}`] - trend[`excess_${key}`],
  }))

  return (
    <figure className="peers-chart">
      <ul className="chart-legend" aria-label="범례">
        {Object.entries(names).map(([key, name]) => (
          <li key={key} className="small">
            <span className="legend-dot" style={{ background: COLORS[key] }} aria-hidden="true" />
            {name}
          </li>
        ))}
      </ul>
      <div className="chart-box" role="img" aria-label={`${trend.sector_name} 산업군과 시장 전체의 기간별 수익률 막대 차트. 값은 수익률 표에도 있음`}>
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={data} margin={{ top: 8, right: 8, bottom: 0, left: 0 }} barGap={2}>
            <CartesianGrid stroke="var(--line)" vertical={false} />
            <XAxis dataKey="period" tick={{ fontSize: 12 }} tickLine={false} axisLine={false} />
            <YAxis tickFormatter={(v) => `${v}%`} tick={{ fontSize: 12 }} width={44} tickLine={false} axisLine={false} />
            <ReferenceLine y={0} stroke="var(--ink)" strokeOpacity={0.4} />
            <Tooltip content={<ChartTooltip />} cursor={{ fill: 'var(--surface)' }} />
            {Object.entries(names).map(([key, name]) => (
              <Bar key={key} dataKey={key} name={name} fill={COLORS[key]} maxBarSize={24} radius={[4, 4, 0, 0]} isAnimationActive={false} />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>
    </figure>
  )
}
