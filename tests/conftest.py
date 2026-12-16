"""테스트 공통 설정.

P1 보안(specs/08 §5, D-auth-token)으로 **관리 인증이 기본 ON**(자동 생성 토큰)이 되면서,
인증 자체를 검증하는 테스트(`test_auth_token`·`test_ui_token`)를 제외한 나머지는 admin
엔드포인트를 무인증으로 호출한다. 그 호환을 위해 **테스트 하네스에서 명시적으로** 인증을 끈다
(`settings.DISABLE_AUTH`). 프로덕션 코드(`effective_admin_token`)는 테스트 환경을 탐지해선
안 된다(secure-by-default 우회 금지). 인증 검증 테스트는 자신이 `DISABLE_AUTH=False`로 켜서
secure-by-default를 직접 증명한다.
"""
from pathlib import Path

import pytest

from arachne.config import settings

# 디렉터리 = 크기(docs/TESTING.md). 파일을 옮기면 크기도 따라 바뀐다 — 손으로 마커를 달지 않는다.
_SIZE_BY_DIR = {"unit": "small", "integration": "medium", "e2e": "large"}


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """각 테스트에 크기 마커를 붙인다(tests/<dir>/ 기준). 셋 밖의 위치는 수집 오류로 막는다."""
    root = Path(__file__).parent
    for item in items:
        layer = Path(item.path).relative_to(root).parts[0]
        size = _SIZE_BY_DIR.get(layer)
        if size is None:
            raise pytest.UsageError(f"{item.nodeid}: 테스트는 tests/unit·integration·e2e 중 한 곳에 둔다")
        item.add_marker(size)


@pytest.fixture(scope="session", autouse=True)
def _disable_admin_auth_for_tests():
    """테스트 세션 기본: 관리 인증 비활성(명시적 설정 — env 탐지 아님).

    개별 인증 테스트는 본문/픽스처에서 DISABLE_AUTH=False로 덮어 secure-by-default를 검증한다.
    """
    settings.DISABLE_AUTH = True
    settings.DISABLE_TUNNEL = True
    yield
