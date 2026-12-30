// POP-10 애널리스트 의견 (심화: F-54, screen_spec 20절)
// - 관심 종목 화면 [애널리스트 의견]을 누르면 열림. GET /api/analyst/stocks/{code} 응답을 그대로 표시
// - E01 머리(종목명·기준일), E02 의견 분포 막대그래프(바이·홀드·셀 고정 순서, 0이어도 칸 표시),
//   E03 증권사별 최신 의견, E04 안내·출처, E05 닫기
// - 최근 1주일 의견이 없으면 서버가 가장 최신 의견 1건만 보내고 latest_only = true → 안내 문구 표시
// - 목표주가는 표시하지 않음 (응답에도 없음)
import { useEffect, useState } from 'react'
import { api } from '../api.js'
import Modal from '../components/Modal.jsx'
import { Empty, ErrorState, Loading } from '../components/StatusView.jsx'

// 막대 순서는 항상 이 순서 (응답 counts의 키 순서에 기대지 않음)
const OPINIONS = ['바이', '홀드', '셀']

function OpinionBars({ counts }) {
  // 가장 큰 값을 100% 높이로 삼아 나머지를 비율로 그림. 모두 0이면 0으로 나누지 않도록 최소 1
  const max = Math.max(1, ...OPINIONS.map((o) => counts[o] ?? 0))

  return (
    <ul className="opinion-bars" aria-label="의견 분포 (의견별 증권사 수)">
      {OPINIONS.map((opinion) => {
        const n = counts[opinion] ?? 0
        return (
          <li key={opinion} className="bar-item">
            <span className="bar-value">{n}</span>
            <span className="bar-track" aria-hidden="true">
              {/* style의 height: 막대 높이를 비율(%)로 지정 */}
              <span className="bar-fill" style={{ height: `${(n / max) * 100}%` }} />
            </span>
            <span className="bar-label">{opinion}</span>
          </li>
        )
      })}
    </ul>
  )
}

export default function AnalystStockModal({ stock, onClose }) {
  const [state, setState] = useState({ loading: true, data: null, error: null })

  function load() {
    setState({ loading: true, data: null, error: null })
    api
      .analystStock(stock.code)
      .then((data) => setState({ loading: false, data, error: null }))
      .catch((e) => setState({ loading: false, data: null, error: e.message }))
  }

  // 종목이 바뀔 때마다 다시 불러옴 ([stock.code]: 이 값이 바뀌면 다시 실행)
  useEffect(load, [stock.code])

  const data = state.data

  return (
    <Modal title={`${stock.name} 애널리스트 의견`} onClose={onClose}>
      <p className="meta">
        <span>{stock.code}</span>
        {data && <span>기준일 {data.as_of}</span>}
      </p>

      {state.loading && <Loading />}
      {state.error && <ErrorState message={state.error} onRetry={load} />}

      {data &&
        (data.opinions.length === 0 ? (
          <Empty title="아직 수집된 의견이 없어요" />
        ) : (
          <>
            <OpinionBars counts={data.counts} />
            {data.latest_only && (
              <p className="notice small">최근 1주일 의견이 없어 가장 최근 의견을 보여 줘요</p>
            )}
            <ul className="list">
              {data.opinions.map((o) => (
                <li key={o.broker} className="opinion-row">
                  <span>{o.broker}</span>
                  <span className="meta">
                    <strong>{o.opinion}</strong>
                    <span>{o.published_at}</span>
                  </span>
                </li>
              ))}
            </ul>
          </>
        ))}

      {/* E04 안내·출처: 의견이 없어도 유지 */}
      <p className="notice warn small">증권사 의견이며 투자 권유가 아니에요. 출처: 미래에셋증권 리서치 리포트</p>
    </Modal>
  )
}
