#!/usr/bin/env bash
# build_client.sh — v2-B1 클라이언트 빌드 스크립트
#
# 순서:
#   1. commands.d.ts 재생성 (Python codegen, Node 不要)
#   2. 생성된 .d.ts를 ts/ 디렉터리에 복사
#   3. bun으로 loader.ts → loader.v2.js 빌드 (ES2017 타깃, ESM — <script src> 서빙용)
#   4. bun으로 loader.ts → loader.v2.iife.js 빌드 (IIFE — 인라인 북마크릿 임베딩용,
#      D-csp-script-src: script-src가 외부 <script> 태그를 막는 사이트 대응)
#
# 주의: v1 loader.js는 절대 덮어쓰지 않는다.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

echo "[build] 1/4  commands.d.ts 재생성..."
uv run python "${SCRIPT_DIR}/gen_dts.py"

echo "[build] 2/4  commands.d.ts → ts/ 디렉터리 복사..."
cp "${ROOT_DIR}/docs/generated/commands.d.ts" \
   "${ROOT_DIR}/src/arachne/client/ts/commands.d.ts"

echo "[build] 3/4  bun build loader.ts → loader.v2.js (ES2017, ESM)..."
bun build "${ROOT_DIR}/src/arachne/client/ts/loader.ts" \
    --outfile "${ROOT_DIR}/src/arachne/client/loader.v2.js" \
    --target browser \
    --format esm

echo "[build] 4/4  bun build loader.ts → loader.v2.iife.js (ES2017, IIFE)..."
bun build "${ROOT_DIR}/src/arachne/client/ts/loader.ts" \
    --outfile "${ROOT_DIR}/src/arachne/client/loader.v2.iife.js" \
    --target browser \
    --format iife

echo "[build] 완료: src/arachne/client/loader.v2.js · loader.v2.iife.js"
