'''회사 2곳의 재무 값을 각자의 최근 정기보고서로 비교'''

from app.chat.events import EventAnswer, amount_text, rounded
from app.chat.statements import ACCOUNTS, SIGNED, Statement, cards, state
from app.peers import FINANCIAL_SECTOR

OBJECT = {'부채총계': '를'}  # '부채총계를', 그 밖의 항목은 '을'


def ratio_lines(metric: str, pair: list[Statement], marks: list[str]) -> list[str]:
    values, lines = [], []
    for item, mark in zip(pair, marks):
        name, value = item.stock.stock_name, item.ratio(metric)
        missing = '부채비율을 계산할 자료가 없어요' if metric == '부채비율' else '매출액을 확인할 수 없어 계산할 수 없어요'
        if metric == '부채비율' and value is not None and value < 0:
            value, missing = None, '자본총계가 0보다 작아 부채비율로 비교할 수 없어요(자본잠식)'
        values.append((value, name))
        lines.append(f'- {name}: {missing if value is None else f"{value:,.1f}%"}{mark}')
    if all(value is not None for value, _ in values):
        (low, _), (high, name) = sorted(values)
        lines.append(f'{name} 쪽이 {round(high - low, 1):,.1f}%p 더 높아요.' if high != low else '두 회사가 같아요.')  # 화면에 표시한 두 값의 차이
    if metric == '부채비율' and any(item.stock.sector_name == FINANCIAL_SECTOR for item in pair):
        lines.append('금융업은 부채비율로 재무 부담을 판단하지 않아요.')
    return lines


def amount_lines(metric: str, pair: list[Statement], marks: list[str]) -> list[str] | None:
    found = [(item.amount(ACCOUNTS[metric]), item.row(ACCOUNTS[metric])) for item in pair]
    if any(amount is None and (row is not None or metric != '매출') for amount, row in found):
        return None
    lines = [f'- {item.stock.stock_name}: {state(metric, amount, row.currency) if row else item.no_revenue}{mark}'
             for item, (amount, row), mark in zip(pair, found, marks)]
    if any(row is None for _, row in found):
        return lines
    if len({row.currency or 'KRW' for _, row in found}) > 1:
        return [*lines, '두 회사가 보고서에 쓴 통화가 달라 금액의 크기는 비교할 수 없어요.']
    (low, _), (high, name) = values = sorted((rounded(amount), item.stock.stock_name) for item, (amount, _) in zip(pair, found))
    gap = amount_text(high - low, found[0][1].currency)
    if high == low:
        lines.append('두 회사가 같아요.')
    elif low >= 0 or metric not in SIGNED:
        lines.append(f'{name} 쪽이 {gap} 더 많아요.')
    elif high <= 0:
        lines.append(f'{values[0][1]} 쪽의 적자가 {gap} 더 커요.')
    else:
        lines.append(f'{name} 쪽만 흑자예요.')
    return lines


def compare_companies(pair: list[Statement], metrics: tuple[str, ...]) -> EventAnswer | None:
    '''회사 2곳의 값을 비교. 매출액 항목이 없는 회사는 없다고 표시하고, 다른 금액을 확인할 수 없으면 None'''
    same = len({item.label for item in pair}) == 1
    marks = ['' if same else f' ({item.label if item.period else f"{item.year}년 {item.basis}"})' for item in pair]
    title = pair[0].label if same else '최근 보고서' if any(item.period for item in pair) else '최근 사업보고서'

    lines = []
    for metric in metrics:
        compared = amount_lines(metric, pair, marks) if metric in ACCOUNTS else ratio_lines(metric, pair, marks)
        if compared is None:
            return None
        lines += [f'{title}의 {metric}{OBJECT.get(metric, "을")} 비교했어요.', *compared]
    if not same:
        lines.append('두 회사의 보고 기간이나 재무제표 기준(연결·별도)이 달라 차이는 참고로만 봐 주세요.')
    return EventAnswer('\n'.join(lines), *cards(pair, named=True), stocks=[item.stock.stock_code for item in pair])
