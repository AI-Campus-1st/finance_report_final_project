'''저장된 리포트의 근거 청크와 답변 수치 검사'''

import json
import re
from datetime import date
from decimal import Decimal
from urllib.parse import urlsplit

from app.chat.retrieval import Chunk
from app.models import Report, ReportClaim

RECEIPT = re.compile(r'[0-9]{14}')
DATE = re.compile(r'(?<!\d)(\d{4})(?:-|년\s*)(\d{1,2})(?:-|월\s*)(\d{1,2})(?:일)?(?!\d)')
NUMBER = re.compile(r'(?<!\d)([+\-−]?\d[\d,]*(?:\.\d+)?)\s*(%p|%|개월|년|월|일|조|억|만|원|주|건|곳|개|배)?')


def parse_date(value: str) -> date | None:
    try:
        return date.fromisoformat(value[:10])
    except (TypeError, ValueError):
        return None


def report_chunks(report: Report, claims: list[ReportClaim]) -> list[Chunk]:
    '''답변에 쓸 사실과 원문. 사실을 저장하지 않은 리포트는 기존 검색으로 연결'''
    facts = report.body.get('facts')
    if not isinstance(facts, list) or not facts:
        return []
    chunks: list[Chunk] = []

    def add(kind, key, content, title, published, url='', publisher=None):
        chunks.append(Chunk(len(chunks) + 1, kind, key, content, title, url, published, publisher, 1.0))

    opinions = report.body.get('analyst', [])
    lines = [f'시세 기준일 {report.base_date}', *facts]
    if opinions:
        lines.append(f'제3자 증권사 의견: {json.dumps(opinions, ensure_ascii=False)}')
    add('report', f'report:{report.report_id}', '\n'.join(lines), report.headline, report.report_date)

    for claim in claims:
        for evidence in claim.evidence:
            key = evidence.get('rcept_no') or ''
            if evidence.get('type') != 'disclosure' or not RECEIPT.fullmatch(key):
                continue
            title = evidence.get('title') or '공시'
            filed = parse_date(f'{key[:4]}-{key[4:6]}-{key[6:8]}')
            if filed:
                add('disclosure', key, claim.text, title, filed,
                    f'https://dart.fss.or.kr/dsaf001/main.do?rcpNo={key}', 'DART')

    for issue in report.body.get('issues', []):
        for source in issue.get('sources', []):
            url = source.get('url') or ''
            try:
                parsed = urlsplit(url)
            except ValueError:
                continue
            if parsed.scheme not in ('https', 'http') or not parsed.hostname:
                continue
            add('web', url, issue['text'], source['title'], parse_date(source.get('published_at') or ''),
                url, source.get('publisher'))

    return chunks


def number_values(text: str) -> set[tuple]:
    '''날짜는 한 항목으로 묶고 수치의 부호와 단위를 유지'''
    dates = set()
    for value in DATE.finditer(text):
        dates.add(tuple(int(part) for part in value.groups()))
    values = set()
    for digits, unit in NUMBER.findall(DATE.sub(' ', text)):
        value = Decimal(digits.replace(',', '').replace('−', '-'))
        values.add((value, unit))
    return dates | values


def numbers_supported(answer: str, chunks: list[Chunk]) -> bool:
    '''인용한 근거에 있는 수치만 허용'''
    allowed = set()
    for chunk in chunks:
        published = chunk.published_at or ''
        allowed.update(number_values(f'{published}\n{chunk.title}\n{chunk.content}'))
    return number_values(answer) <= allowed
