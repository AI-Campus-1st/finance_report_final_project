'''리포트 상세 조회와 공용 근거 검증'''

import json
from datetime import date
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.db import get_db
from app.errors import register_error_handlers
from app.models import RawAuditOpinion, RawCorpCode, Report, ReportClaim, StockSector
from app.report_detail import load_report, router

FIXTURES = Path(__file__).resolve().parents[2] / 'tests' / 'fixtures'


@pytest.fixture
def api(db_session):
    app = FastAPI()
    register_error_handlers(app)
    app.include_router(router)

    def session():
        with db_session() as db:
            yield db

    app.dependency_overrides[get_db] = session
    with TestClient(app) as client:
        yield client


def seed(db_session, kind, data_only=False):
    data = json.loads((FIXTURES / f'report_{kind}.json').read_text(encoding='utf-8'))
    claims = data.pop('claims')
    for field in ('report_date', 'base_date'):
        data[field] = date.fromisoformat(data[field])
    if data_only:
        data['status'] = 'data_only'
        claims = []
    elif kind == 'sector':
        claims[0]['values'].update(rule_name='사건 집중', criteria='저장 당시 기준')
    else:  # 규칙 이름과 기준을 저장하기 전에 만든 리포트
        for key in ('rule_name', 'criteria'):
            claims[0]['values'].pop(key, None)
    data['body']['facts'] = ['챗봇용 근거']
    with db_session() as db:
        report = Report(**data)
        db.add(report)
        db.flush()
        report_id = report.report_id
        db.add_all(ReportClaim(report_id=report_id, **c) for c in reversed(claims))
        db.commit()
    return report_id, claims


def test_market_public_and_chat_facts(api, db_session):
    rid, claims = seed(db_session, 'market')
    response = api.get(f'/api/reports/{rid}')
    assert response.status_code == 200
    detail = response.json()
    assert detail['kind'] == 'market' and detail['status'] == 'generated'
    assert detail['claims'][0]['evidence'] == claims[0]['evidence']
    assert detail['claims'][0]['rule_name'] is None
    assert detail['claims'][0]['criteria'] is None
    assert 'facts' not in detail['body'] and 'usage' not in detail
    assert len(detail['suggested_questions']) == 3
    assert '종목' in detail['suggested_questions'][1]
    with db_session() as db:
        report, stored = load_report(db, rid, None)
        assert report.body['facts'] == ['챗봇용 근거']
        assert stored[0].claim_id == detail['claims'][0]['claim_id']


def test_sector_login_and_claim_order(api, db_session):
    rid, claims = seed(db_session, 'sector')
    path = f'/api/reports/{rid}'
    guest = api.get(path)
    assert guest.status_code == 401
    assert guest.json()['error']['code'] == 'UNAUTHORIZED'
    response = api.get(path, headers={'X-Dev-User': 'tester'})
    assert response.status_code == 200
    detail = response.json()
    assert [c['values'] for c in detail['claims']] == [c['values'] for c in claims]
    assert detail['claims'][0]['rule_name'] == '사건 집중'
    assert detail['claims'][0]['criteria'] == '저장 당시 기준'
    assert '자금 조달' in detail['suggested_questions'][0]


def test_missing_report(api):
    response = api.get('/api/reports/999')
    assert response.status_code == 404
    assert response.json()['error']['code'] == 'REPORT_NOT_FOUND'


def test_data_only_without_claims(api, db_session):
    seed(db_session, 'sector')
    rid, _ = seed(db_session, 'market', data_only=True)
    response = api.get(f'/api/reports/{rid}')
    assert response.status_code == 200
    detail = response.json()
    assert detail['status'] == 'data_only'
    assert detail['claims'] == []
    assert detail['body']['sectors']
    assert all('종목' not in q for q in detail['suggested_questions'])


def test_existing_sector_report_lists_matching_unknown_audit_companies(api, db_session):
    rid, _ = seed(db_session, 'sector')
    with db_session.begin() as db:
        report = db.get(Report, rid)
        report.body = {**report.body, 'audit_unknown': 2}
        db.add_all(StockSector(base_date=report.base_date, stock_code=code, stock_name=name,
                               market='KOSPI', sector_name=report.sector_name)
                   for code, name in [('000001', '확인불가회사'), ('000002', '늦게 공시한 회사'),
                                      ('000003', '감사의견 확인 회사')])
        db.add(StockSector(base_date=date(2026, 12, 29), stock_code='000004', stock_name='미래 분류',
                           market='KOSPI', sector_name=report.sector_name))
        db.add_all(RawCorpCode(corp_code=f'{n:08d}', corp_name=f'회사{n}', stock_code=f'{n:06d}')
                   for n in range(1, 4))
        db.add_all(RawAuditOpinion(corp_code=f'{n:08d}', bsns_year=2025, reprt_code='11011', row_no=1,
                                  term='당기', opinion_group=opinion, rcept_no=receipt)
                   for n, opinion, receipt in [(1, '확인 불가', '20260330000001'),
                                                (2, '적정', '20261229000002'),
                                                (3, '적정', '20260330000003')])

    response = api.get(f'/api/reports/{rid}', headers={'X-Dev-User': 'tester'})
    assert response.status_code == 200
    assert response.json()['body']['audit_unknown_companies'] == [
        {'stock_code': '000001', 'stock_name': '확인불가회사'},
        {'stock_code': '000002', 'stock_name': '늦게 공시한 회사'},
    ]
    with db_session.begin() as db:
        report = db.get(Report, rid)
        assert 'audit_unknown_companies' not in report.body
        report.body = {**report.body, 'audit_unknown': 3}
    body = api.get(f'/api/reports/{rid}', headers={'X-Dev-User': 'tester'}).json()['body']
    assert body['audit_unknown'] == 3 and 'audit_unknown_companies' not in body
