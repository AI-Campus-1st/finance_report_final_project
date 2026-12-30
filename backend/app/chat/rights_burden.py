'''산업군 리포트에 저장된 유상증자와 재무 부담 근거로 응답'''

import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.chat.events import EventAnswer
from app.chat.guard import is_advice_text
from app.chat.report import sector_names
from app.models import Report
from app.reports import latest_report

DISPLAY_LIMIT = 5


def answer_rights_burden(db: Session, report: Report | None, question: str) -> EventAnswer | None:
    compact = ''.join(question.split())
    if ('유상증자' not in compact or not re.search('재무부담|부채비율', compact)
            or not re.search('회사|기업|종목|어디|몇곳|몇개', compact)
            or re.search('전환사채|무상증자|대신|제외|때문|이유|왜|이회사|이종목', compact)
            or is_advice_text(question)):
        return None
    if re.search(r'유상증자(?:공시)?(?:이후|후|이전|전)|부채비율(?:의)?(?:변화|증가|감소|추이)', compact):
        return EventAnswer('이 조회는 유상증자 공시 여부와 기준 사업연도의 부채비율 조건을 함께 확인해요. 유상증자 전후의 부채비율 변화는 확인할 수 없어요.', [], [])
    if report is None or report.kind == 'stock':
        return EventAnswer('이 질문은 산업군 리포트에서 확인할 수 있어요. 산업군을 선택해 주세요.', [], [])

    market = report if report.kind == 'market' else latest_report(db, report.report_date)
    names = sector_names(market) if market is not None else []
    matched = [name for name in names if ''.join(name.split()) in compact]
    if len(matched) > 1:
        return EventAnswer('한 번에 산업군 하나만 확인할 수 있어요.', [], [])
    sector = matched[0] if matched else report.sector_name
    if not sector:
        return EventAnswer('비교할 산업군 이름을 적거나 해당 산업군 리포트에서 물어봐 주세요.', [], [])
    if report.kind != 'sector' or report.sector_name != sector:
        report = db.scalar(select(Report).where(
            Report.kind == 'sector', Report.sector_name == sector,
            Report.report_date == report.report_date, Report.base_date == report.base_date,
        ))
    snapshot = report.body.get('rights_burden') if report else None
    if snapshot is None:
        return EventAnswer(f'{sector}의 해당 기준일 리포트에 연결된 유상증자·재무 부담 근거가 없어요.', [], [])
    if not snapshot['eligible']:
        return EventAnswer(f'{sector}에는 현재 부채비율 기반 재무 부담 규칙을 적용하지 않아요.', [], [])
    if re.search(
        r'\d+년|\d+주|\d+일(?:간|전|후)?|\d+개월(?:전|후)|올해|작년|지난달|지난분기'
        r'|부채비율(?:이|은)?[+-]?\d+(?:\.\d+)?%|하위', compact,
    ):
        return EventAnswer('저장된 리포트 기준일과 재무 부담 규칙의 조건으로만 확인할 수 있어요.', [], [])
    months = re.findall(r'(\d+)개월', compact)
    ranks = re.findall(r'상위(\d+(?:\.\d+)?)(?:%|퍼센트)', compact)
    if (any(int(n) != snapshot['months'] for n in months)
            or any(float(n) != snapshot['top_pct'] for n in ranks)):
        return EventAnswer(
            f'이 리포트에서 확인할 수 있는 조건은 최근 {snapshot["months"]}개월 유상증자와 '
            f'산업군 부채비율 상위 {snapshot["top_pct"]}%예요.', [], [],
        )
    if not snapshot['debt_sample_count']:
        return EventAnswer(f'{sector}의 부채비율 자료가 부족해 조건을 적용할 수 없어요.', [], [])

    matches = snapshot['matches']
    lines = [
        f'{sector}에서 공시 기준일 {snapshot["filing_date"]}까지 최근 {snapshot["months"]}개월에 '
        f'유상증자 공시가 있고 산업군 부채비율 상위 {snapshot["top_pct"]}% 기준에 해당하는 '
        f'회사는 {len(matches)}곳이에요.',
        f'부채비율을 확인한 산업군 표본은 {snapshot["debt_sample_count"]}곳이에요.',
    ]
    if any(item['capital_impaired'] for item in matches):
        lines.append('자본총계가 0 이하인 회사는 기존 재무 부담 규칙에 따라 자본잠식으로 따로 표시해요.')
    if snapshot['incomplete_count']:
        lines.append(f'재무 근거를 연결하지 못한 {snapshot["incomplete_count"]}곳은 집계에서 제외했어요.')
    if len(matches) > DISPLAY_LIMIT:
        lines.append(f'시가총액 상위 {DISPLAY_LIMIT}곳의 근거를 표시했어요. 전체 근거는 리포트 관계 보기에서 확인할 수 있어요.')

    sources, keys = [], []
    for item in matches[:DISPLAY_LIMIT]:
        debt = '자본잠식' if item['capital_impaired'] else f'부채비율 {item["debt_ratio"]:.2f}%'
        lines.append(f'- {item["stock_name"]} · {item["fiscal_year"]}년 {debt}')
        for evidence in item['evidence']:
            receipt = evidence['rcept_no']
            if receipt in keys:
                continue
            keys.append(receipt)
            label = '유상증자 공시' if evidence['role'] == 'funding' else '재무제표 근거'
            sources.append({
                'n': len(keys), 'source_type': 'disclosure', 'label': label,
                'title': evidence.get('title') or f'{item["stock_name"]} {label}', 'publisher': 'DART',
                'published_at': f'{receipt[:4]}-{receipt[4:6]}-{receipt[6:8]}',
                'url': f'https://dart.fss.or.kr/dsaf001/main.do?rcpNo={receipt}',
            })
    return EventAnswer('\n'.join(lines), sources, keys)
