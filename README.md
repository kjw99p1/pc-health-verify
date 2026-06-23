# PC 건강검진 — 웹 검증 서버 (MVP)

측정결과를 업로드하면 **변조 불가능한 공유 검증링크**를 발급. 바이럴 루프의 심장.

## 로컬 실행
```bash
pip install -r requirements.txt
python app.py            # http://localhost:5000
```

## 엔드포인트
- `POST /upload` — 측정 JSON(body) → `{id, url, hash}` 반환
- `GET /verify/<id>` — 서버가 렌더링한 검증 인증서 (판매자 변조 불가)
- `GET /` — 랜딩

## 도구와 연결
패키지의 `scripts/upload.ps1`이 `%TEMP%\pc_health.json`을 `/upload`로 전송.
서버 주소는 환경변수로 지정:
```
set PCHEALTH_SERVER=https://your-domain.com
```

## 신뢰 모델 (정직하게)
- ✅ 보장: 업로드 **후** 데이터를 판매자가 못 고침(서버 렌더링) + 서버 측정시각 + 해시
- ⚠️ 한계: 업로드 **전** JSON 조작 여지 있음 → 완전 위변조 방지는 v2(측정기 직접 업로드 + 서명)
- 그래도 "이메일로 받은 편집가능 HTML"보다 신뢰 훨씬 높음

## 배포 (무료/저가 옵션)
| 옵션 | 비고 |
|------|------|
| **Render / Railway** | Flask 그대로, 무료 티어(유휴시 슬립) |
| **Fly.io** | 무료 티어, 슬립 없음 |
| **PythonAnywhere** | 무료, 한국 접근 OK |
| **Cloudflare Tunnel** | 집 PC를 임시 공개(테스트용) |
배포 후 `BASE_URL` 환경변수를 실제 도메인으로 설정.

## 다음 (V2)
- DB를 SQLite → Postgres(영속) / 검증 통계
- 측정기 직접 업로드(파일 경유 제거)로 위변조 강화
- 매입업체 리드 / 쿠팡 제휴 링크를 verify 페이지에 삽입(수익화)
