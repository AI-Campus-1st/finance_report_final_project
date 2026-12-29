'''예시 리포트가 모델과 같은 구조인지 확인'''
import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models import Report, ReportClaim

FIXTURES = Path(__file__).resolve().parents[2] / 'tests' / 'fixtures'


@pytest.mark.parametrize('kind', ['market', 'sector'])
def test_sample_report_fits_models(kind):
    sample = json.loads((FIXTURES / f'report_{kind}.json').read_text(encoding='utf-8'))
    claims = sample.pop('claims')
    sample |= {key: date.fromisoformat(sample[key]) for key in ('report_date', 'base_date')}
    engine = create_engine('sqlite://')
    for model in (Report, ReportClaim):
        model.__table__.create(engine)
    with Session(engine) as db:
        report = Report(**sample)
        db.add(report)
        db.flush()
        db.add_all(ReportClaim(report_id=report.report_id, **claim) for claim in claims)
        db.commit()
        assert db.query(Report).one().body == sample['body']
        assert [c.values for c in db.query(ReportClaim).order_by(ReportClaim.seq)] == [c['values'] for c in claims]
    assert len(sample['headline']) <= 60 and len(sample['summary']) <= 3
