#!/usr/bin/env bash
# Arachne 설치 시작 (macOS·Linux) — 터미널에서 한 줄:
#     curl -fsSL https://raw.githubusercontent.com/TaewonyNet/ArachneControl/main/install/setup.sh | bash
# 옵션 전달:  ... | bash -s -- --no-claude --port 8100
#
# 하는 일은 둘뿐이다: uv 가 없으면 설치 → `uv run <저장소>/install/arachne_setup.py setup`.
# 몸통(프로그램 설치·설정·MCP 등록)은 arachne_setup.py 다. uv 가 이미 있으면 그 명령을 바로 쳐도 같다.
# 환경 변수: ARACHNE_SETUP_URL(설치기 주소 변경) · ARACHNE_SETUP_NO_UV_INSTALL=1(uv 자동 설치 안 함).
#
# 본문 전체를 { } 한 블록으로 묶는다 — `curl | bash` 에서 bash 가 블록을 다 읽은 뒤 실행해야
# 중간 명령이 표준 입력(스크립트 본문)을 삼키지 않고, 다운로드가 끊겨도 반쪽 실행이 안 된다.
set -eu
{
SETUP_URL="${ARACHNE_SETUP_URL:-https://raw.githubusercontent.com/TaewonyNet/ArachneControl/main/install/arachne_setup.py}"

fail() { printf '\n[멈춤] %s\n' "$*" >&2; exit 1; }

case "$SETUP_URL" in
  https://*) ;;
  *) fail "설치기 주소는 https:// 여야 합니다: $SETUP_URL" ;;
esac

find_uv() {
  if command -v uv >/dev/null 2>&1; then command -v uv; return; fi
  for p in "$HOME/.local/bin/uv" "$HOME/.cargo/bin/uv" /opt/homebrew/bin/uv /usr/local/bin/uv; do
    if [ -x "$p" ]; then printf '%s' "$p"; return; fi
  done
}

UV="$(find_uv || true)"
if [ -z "$UV" ]; then
  [ -n "${ARACHNE_SETUP_NO_UV_INSTALL:-}" ] && fail "uv 가 없습니다. https://docs.astral.sh/uv/ 에서 설치하세요."
  printf '%s\n' "uv 가 없어 설치합니다(https://astral.sh/uv)."
  curl -LsSf https://astral.sh/uv/install.sh | sh >/dev/null \
    || fail "uv 를 설치하지 못했습니다. https://docs.astral.sh/uv/ 에서 설치한 뒤 다시 실행하세요."
  UV="$(find_uv || true)"
  [ -n "$UV" ] || fail "uv 를 설치했는데 찾지 못했습니다. 터미널을 새로 열고 다시 실행하세요."
fi

# 표준 입력이 파이프(스크립트 본문)라 대화형 입력은 터미널에서 받는다(있을 때만).
if [ -r /dev/tty ] && [ -t 1 ]; then
  "$UV" run --no-project --quiet "$SETUP_URL" setup "$@" < /dev/tty
else
  "$UV" run --no-project --quiet "$SETUP_URL" setup "$@" < /dev/null
fi
}
