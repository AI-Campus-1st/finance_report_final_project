'''종목 리포트나 산업군 화면을 띄워 달라는 질문에 그 화면의 링크로 답변. 대상은 분류 LLM이 고르고(open_pages) 코드가 실제로 있는지 확인'''

from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.chat.company_financials import Company, find_listed, parse_company
from app.chat.events import pick_sector
from app.models import Report
from app.sectors import latest_sector_names

MAX_LINKS = 5


@dataclass(frozen=True)
class OpenPages:
    stocks: tuple[Company, ...]
    sectors: tuple[str, ...]


def parse_open_pages(raw) -> OpenPages | None:
    '''허용한 항목만 읽고 띄울 화면이 없으면 None'''
    if not isinstance(raw, dict):
        return None
    stocks, sectors = (raw.get(key) if isinstance(raw.get(key), list) else [] for key in ('stocks', 'sectors'))
    companies = dict.fromkeys(filter(None, map(parse_company, stocks)))
    names = dict.fromkeys(name.strip()[:40] for name in sectors if isinstance(name, str) and name.strip())
    return OpenPages(tuple(companies), tuple(names)) if companies or names else None


def page_links(db: Session, report: Report, pages: OpenPages, find_code: Callable[[str], str | None]) -> tuple[str, list[dict]]:
    '''(답변 문장, 링크 목록). path는 frontend/src/App.jsx의 화면 주소'''
    links, missing = {}, []
    for company in pages.stocks:
        stock = find_listed(db, report, company, find_code)
        if stock is None:
            missing.append(company.name)
        else:
            links[f'/reports/stocks/{stock.stock_code}'] = f'{stock.stock_name} 종목 리포트'
    sectors = latest_sector_names(db)
    for asked in pages.sectors:
        name = pick_sector(sectors, asked)
        if name is None:
            missing.append(asked)
        else:
            links[f'/sectors/{quote(name, safe="")}'] = f'{name} 산업군'
    lines = []
    if links:
        lines.append('아래 링크를 누르면 화면이 열려요.')
    if len(links) > MAX_LINKS:
        lines.append(f'한 번에 {MAX_LINKS}개까지만 보여 드려요.')
    if missing:
        lines.append(f'{", ".join(missing)} 화면은 찾지 못했어요. 국내 상장 종목과 산업군 화면만 열 수 있어요.')
    return '\n'.join(lines), [{'label': label, 'path': path} for path, label in list(links.items())[:MAX_LINKS]]
