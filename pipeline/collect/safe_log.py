'''로그와 실행 기록에 남기는 글에서 인증키를 가림

- 요청이 실패하면 오류 문구에 주소가 그대로 들어가는데, 아래 출처는 주소에 인증키가 있음
  - DART(`crtfc_key`), 공공데이터포털(`serviceKey`), 금융감독원(`authKey`), 한국은행 ECOS(`/StatisticSearch/<키>/`)
'''

import re

KEY_IN_URL = re.compile(r'''((?:crtfc_key|serviceKey|authKey)=)[^&\s'")]+|(/StatisticSearch/)[^/\s'")]+''')


def hide_keys(text):
    return KEY_IN_URL.sub(lambda match: f'{match[1] or match[2]}***', str(text))
