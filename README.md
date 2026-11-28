# 매실 실사 비용 비교: 우리 설계 vs Live API

중고 자전거 실사 1회에 드는 AI 비용을 두 방식으로 잰 실험 코드다.

- **우리 설계:** 기기에서 흐리거나 어두운 프레임을 거르고, 단계마다 가장 선명한 사진 1장만 `gpt-4.1-mini`로 판정한다. 시리얼은 OCR, 체인 소리는 서버의 작은 모델(0원), 안내 음성은 캐시한 고정 문구다.
- **Live API:** 촬영 내내 사진과 소리를 OpenAI Realtime 세션에 보내고, 모델 하나가 안내·단계 진행·판정을 모두 한다.

앱은 띄우지 않았다. 돈은 OpenAI 호출에서만 나가고, API는 요청이 앱에서 왔는지 스크립트에서 왔는지 구분하지 않기 때문이다. 스크립트가 카메라 역할을 해서 단계마다 찍어 둔 영상을 1초에 1장씩 보낸다.

## 결과 (2026-11-28)

| 방식 | 실제 실행 1회 | 1분당 | 하루 1,000건, 한 달 (Live는 4분 실사 가정) |
|---|---|---|---|
| 우리 설계 | $0.010 | 실사 시간과 상관없음 | 약 $365 |
| Live 절약형 (gpt-realtime-2.1-mini, 0.5fps, 텍스트로 답, 최근 사진 4장만 유지) | $0.019 (24초) | $0.047 | 약 $5,600 |
| Live 기본 (gpt-realtime-2.1, 1fps, 음성) | $1.98 (158초) | $0.75 | 약 $90,000 |

자세한 표와 관찰은 [results/report.md](results/report.md). 정확도는 비교하지 않았다.

## 파일

| 파일 | 내용 |
|---|---|
| [PLAN.md](PLAN.md) | 실험 설계, Live 흐름, 한계 |
| [ours.py](ours.py) | 우리 설계: 부품 판정 5, 단계 판정 8(선택), 시리얼 OCR 1 |
| [live.py](live.py) | Live: 9단계 지시문, 사진 송출, 2초마다 응답 요청, `next_step` 함수로 단계 진행 |
| [analyze.py](analyze.py) | 실행 결과 → `results/report.md` |
| [common.py](common.py) | 단계 목록, 사진·영상·소리 읽기, 가격 계산, 예산 상한 |
| [pricing.yaml](pricing.yaml) | 1M 토큰당 가격 (OpenAI 가격 페이지, 2026-11-28 확인) |
| [photos/README.md](photos/README.md) | 찍어 올 것 |

## 돌리는 법

판정 함수와 기준 문장은 팀 저장소(`team03/app`, 비공개)에서 불러온다. 그 저장소가 이 폴더 옆(`../team03`)에 있어야 돌아간다. 자전거 영상과 실행 기록(`results/*/calls.csv`)은 시리얼 번호가 들어 있어 올리지 않았다.

```
pip install -r requirements.txt     # ffmpeg 도 필요하다
echo OPENAI_API_KEY=... > .env
python live.py --dry                # API 없이 입력 확인
python ours.py
python live.py
python live.py --model gpt-realtime-2.1-mini --fps 0.5 --size 512 --output text --keep-frames 4
python analyze.py
```

실행마다 예산 상한(`--budget`)을 넘으면 멈춘다.
