'''온톨로지 정의(`shared/ontology.json`)가 표 구조, 관계, 코드와 맞는지 확인'''
import json
import re
import sys
from pathlib import Path
from string import Formatter

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'pipeline' / name) for name in ('collect', 'process', 'llm')]
import disclosure_events  # noqa: E402
import report_common  # noqa: E402

ONTOLOGY = json.loads((ROOT / 'shared' / 'ontology.json').read_text(encoding='utf-8'))
ENTITIES, RULES = ONTOLOGY['entities'], ONTOLOGY['rules']
LINKS = {(r['from'], r['to']) for r in ONTOLOGY['relations']}
SCHEMA = '\n'.join(p.read_text(encoding='utf-8') for p in sorted((ROOT / 'migrations' / 'versions').iterdir()) if p.suffix in ('.sql', '.py'))


def test_entities_exist_in_schema():
    for key, entity in ENTITIES.items():
        table = re.search(rf'CREATE TABLE {entity["table"]} \((.*?)\n\);', SCHEMA, flags=re.S)
        assert table, key
        for column in entity['key']:
            assert re.search(rf'^\s+{column}\s', table[1], flags=re.M), (key, column)


def test_relations_connect_defined_entities():
    assert {name for link in LINKS for name in link} == set(ENTITIES)


def test_rule_paths_follow_relations():
    for key, rule in RULES.items():
        assert rule['paths'], key
        for path in rule['paths']:
            for step in zip(path, path[1:]):
                assert step in LINKS, (key, step)


def test_event_types_match_code_and_schema():
    types = ENTITIES['event']['types']
    allowed = re.search(r'ck_events_event_type CHECK \(event_type IN \((.*?)\)\)', SCHEMA)[1]
    assert set(re.findall("'(.*?)'", allowed)) == set(types) == set(disclosure_events.CORE)
    assert set(RULES['financial_burden']['thresholds']['event_types']) <= set(types)


def test_criteria_use_every_threshold():
    '''기준 문장에 기준값이 빠지지 않고, 모두 thresholds에서 채워짐'''
    for key, rule in RULES.items():
        assert {name for _, name, _, _ in Formatter().parse(rule['criteria']) if name is not None} == set(rule['thresholds']), key
        assert not set('{}[]') & set(report_common.CRITERIA[key]), key
    assert report_common.CRITERIA['event_surge'].startswith(f'최근 1개월 건수가 {RULES["event_surge"]["thresholds"]["min_count"]}건 이상')
    assert f'산업군 {report_common.BURDEN_TOP}이고' in report_common.CRITERIA['financial_burden']


def test_every_rule_has_report_order():
    assert set(RULES) == {*report_common.CLAIM_ORDER, 'event_surge'}  # 사건 집중은 판단만 저장하고 문장은 쓰지 않음
