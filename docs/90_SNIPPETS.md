# 90. 스니펫 (복붙용) + 리뷰 루프

> golbin: 상시 로딩하지 말고 **상황에 맞는 것만 프롬프트에 복붙**(순정 프롬프트 유지).

---

## SNIPPET: 기본 작업 프롬프트 골격
```
[목적/배경] 무엇을 왜.
[컨텍스트] 관련 스펙: docs/00_ARCHITECTURE.md, docs/specs/NN_*.md, docs/70_WORKING_AGREEMENT.md
[지시] Contract-First로 단위 X.Y 구현. units.json 순서 준수, 스킵 금지.
[완료] 'uv run python scripts/verify.py' 관련부 green + 커밋 메시지에 변경 요약.
```

## SNIPPET: Production-Grade QA (구현 후)
```
방금 구현을 QA 관점에서 점검: 버그/엣지(빈데이터·잘못된봉투·중복·지연),
사이드이펙트(전역 싱글톤 동시성·이벤트루프·정리누락), 보안(입력검증·화이트리스트·로그마스킹·CORS),
무손실(write-ahead 순서·워커실패 잔존·멱등키). 발견 시 테스트 추가 후 수정.
```

## SNIPPET: E2E Focused (이음새)
```
docs/80_E2E_SCENARIOS.md의 SCENARIO를 그대로 자동화. lifespan 반드시 기동(worker 포함).
status=="stored" 전이를 단언. 부품 통과만으로 동작 보고 금지. 테스트에 GT-id 라벨.
```

## SNIPPET: Performance Critical Path
```
collect 202 응답 p95 < 200ms 확인. write-ahead 동기커밋이 핫패스를 막지 않는지,
워커 백프레셔, run_in_executor 사용 점검. 측정값을 progress에 기록.
```

## SNIPPET: BLOCKER 리포트 (막혔을 때)
```
### BLOCKER [단위 X.Y]
- 증상: (실제 에러/출력)
- 시도: (2회 이상 무엇을)
- 가설/필요한 스펙 수정: (어느 spec의 무엇이 모호/모순)
- 영향: critical 여부 / 우회 가능 단위
```

---

## golbin 18단계 자율 리뷰 루프 (큰 단위 완료 시)
1. 계획 → 2. 계획 검토 → 3. 과도한지 재검토 → 4. 구현 → 5. 구현 결과 검토
→ 6. 버그/보안/크리티컬 → 7. 개선점 → 8. 함수/파일 크기 → 9. 재사용
→ 10. 사이드이펙트 → 11. 전체 변경 재검토 → 12. 불필요 코드 정리 → 13. 코드 품질
→ 14. 사용자 흐름 → 15. 배포 가능 수준 → 16. (게이트) `uv run python scripts/verify.py`
→ 17. 변경 요약 정리 → 18. 커밋(push는 사람 승인).

> 이 루프는 **머신 게이트(16)를 포함**한다 — 수동 리뷰 + 자동 게이트 이중 안전.
