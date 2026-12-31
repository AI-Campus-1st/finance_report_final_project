'''종목 리포트나 산업군 화면을 띄워 달라는 질문에 그 화면의 링크로 답변. 대상은 분류 LLM이 고르고(open_pages) 코드가 실제로 있는지 확인'''

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.chat.company_financials import Company, find_listed, parse_company
from app.chat.events import named_sectors
from app.models import Report
from app.sectors import latest_sector_names

MAX_LINKS = 5
MAX_NAMED = 3  # 'IT'처럼 이름이 여러 산업군에 들어 있을 때 함께 표시할 산업군 수
MAX_COMPANIES = 7  # 업종마다 확인할 대표 회사 수


@dataclass(frozen=True)
class Industry:
    '''질문에 적힌 업종. 산업군 이름과 다르면 대표 회사가 속한 산업군으로 연결'''
    name: str
    companies: tuple[str, ...] = ()


@dataclass(frozen=True)
class OpenPages:
    stocks: tuple[Company, ...]
    sectors: tuple[Industry, ...]


def parse_industry(raw) -> Industry | None:
    if not isinstance(raw, dict) or not isinstance(raw.get('name'), str) or not raw['name'].strip():
        return None
    companies = raw.get('companies') if isinstance(raw.get('companies'), list) else []
    names = dict.fromkeys(name.strip()[:40] for name in companies if isinstance(name, str) and name.strip())
    return Industry(raw['name'].strip()[:40], tuple(names)[:MAX_COMPANIES])


def parse_open_pages(raw) -> OpenPages | None:
    '''허용한 항목만 읽고 띄울 화면이 없으면 None'''
    if not isinstance(raw, dict):
        return None
    stocks, sectors = (raw.get(key) if isinstance(raw.get(key), list) else [] for key in ('stocks', 'sectors'))
    companies = dict.fromkeys(filter(None, map(parse_company, stocks)))
    industries = dict.fromkeys(filter(None, map(parse_industry, sectors)))
    return OpenPages(tuple(companies), tuple(industries)) if companies or industries else None


def industry_sectors(db: Session, report: Report, industry: Industry, names: list[str], find_code: Callable[[str], str | None]) -> list[str]:
    '''업종이 속한 산업군. 이름으로 정할 수 없으면 대표 상장사 2곳 이상과 절반 이상이 속한 산업군(반씩 나뉘면 2개)'''
    if 1 <= len(named := named_sectors(names, industry.name)) <= MAX_NAMED:
        return named
    stocks = {stock.stock_code: stock for name in industry.companies if (stock := find_listed(db, report, Company(name, None, None), find_code))}
    counts = Counter(stock.sector_name for stock in stocks.values() if stock.sector_name in names)
    return [name for name, count in counts.most_common() if count >= 2 and count * 2 >= len(stocks)]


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
    lines = []
    for asked in pages.sectors:
        found = industry_sectors(db, report, asked, sectors, find_code)
        if not found:
            missing.append(asked.name)
        elif not set(found) & set(named_sectors(sectors, asked.name)):
            lines.append(f'{asked.name}: 대표 상장사가 {", ".join(found)} 산업군에 속해 있어요.')
        links.update({f'/sectors/{quote(name, safe="")}': f'{name} 산업군' for name in found})
    if links:
        lines.append('아래 링크를 누르면 화면이 열려요.')
    if len(links) > MAX_LINKS:
        lines.append(f'한 번에 {MAX_LINKS}개까지만 보여 드려요.')
    if missing:
        lines.append(f'{", ".join(missing)} 화면은 찾지 못했어요. 국내 상장 종목과 산업군 화면만 열 수 있어요.')
    return '\n'.join(lines), [{'label': label, 'path': path} for path, label in list(links.items())[:MAX_LINKS]]
