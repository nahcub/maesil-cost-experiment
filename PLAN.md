# 비용 비교: 매실 설계 vs Live API

자전거 실사 1회에 드는 AI 비용을 두 방식으로 잰다. 앱은 띄우지 않는다. 돈은 OpenAI 호출에서만 나가고, API는 요청이 앱에서 왔는지 스크립트에서 왔는지 모르기 때문이다.
`team03` 저장소 밖에 둔다. 저장소 코드는 읽기만 한다(`sys.path`로 `team03/app`을 불러 판정 함수와 기준 문장을 그대로 쓴다).

## 두 방식

| | 우리 방식 (`ours.py`) | Live (`live.py`) |
|---|---|---|
| 보내는 것 | 단계마다 가장 선명한 사진 1장 + 기준 사진 | 촬영 내내 사진(1초에 1장) + 체인 소리 |
| 부품 판정 | `judge_part()` 5회 (`gpt-4.1-mini`) | 모델이 `next_step(grade)`으로 직접 |
| 시리얼 | OCR 1회 | 모델이 `serial_read`로 직접 |
| 다음 단계로 | 기기가 판단 (0원). 단계 판정 8회는 선택 | 모델이 판단 |
| 안내 음성 | 고정 문구 TTS, 캐시 (실사마다 0원) | 모델이 직접 말한다 |
| 체인 소리 | 서버 로지스틱 회귀 (0원) | 모델이 듣는다 |
| 비용을 정하는 것 | 사진 장수 | 실사 시간 |

## Live 흐름

1. 세션 지시문에 9단계 순서(앱과 같음)와 `RUBRICS` 기준 문장을 넣는다. 기준 사진은 넣지 않는다(응답마다 다시 읽혀 비싸진다).
2. 스크립트가 카메라 역할: `photos/<단계>/`의 사진을 1초에 1장씩 보낸다. 시간은 흉내만 내고 실제로 기다리지 않는다.
3. 2초마다 `response.create`로 응답을 요청한다. Live 모델은 사진만 보고 혼자 말을 꺼내지 않아서 앱이 찔러야 한다. 응답마다 그때까지 쌓인 대화를 다시 읽으므로 Live 비용의 대부분이 여기서 나온다.
4. 모델이 `next_step`을 부르면 다음 단계 사진으로 넘어간다. 30초가 지나도 안 부르면 넘기고 `timeout`으로 적는다.
5. 응답마다 usage(텍스트, 이미지, 오디오, 캐시 토큰)를 남긴다.

## 돌리는 설정

| 이름 | 명령 |
|---|---|
| A 우리 방식 | `python ours.py` |
| A 단계 판정 없이 | `python ours.py --no-step-check` |
| B Live 기본 | `python live.py` (gpt-realtime-2.1, 1fps, 768px, 음성 출력) |
| C Live 절약형 | `python live.py --model gpt-realtime-2.1-mini --fps 0.5 --size 512 --output text --keep-frames 4` |
| B 마이크 계속 | `python live.py --audio stream` (오디오 비용의 위쪽 끝) |

마지막에 `python analyze.py` → `results/report.md`: 1회 비용, 실사 시간 2·4·8분일 때 Live 비용, 하루 100·1,000·10,000건의 월 비용, 비용이 같아지는 실사 시간.

## 순서

1. `photos/`에 사진을 넣는다 (`photos/README.md`).
2. `python ours.py --dry`, `python live.py --dry`로 단계별 사진이 잘 잡히는지 본다.
3. 맛보기: `python live.py --max-steps 1 --budget 0.3`
4. A, B, C를 돌리고 `python analyze.py`.

예산: 실행마다 `--budget`(ours $1, live $3 기본)을 넘으면 멈춘다. 가격은 `pricing.yaml` (2026-11-28 OpenAI 가격 페이지).
키: 이 폴더 `.env`의 `OPENAI_API_KEY`, 없으면 `goldset_eval/.env`.

## 한계 (보고서에 적는다)

- 비용만 잰다. 정확도는 비교하지 않는다.
- Live에 들어가는 사진은 모델의 말에 반응하지 않는다. 그래서 실사 시간은 2·4·8분 가정으로 범위를 보여 준다.
- 우리 방식의 OCR과 단계 판정은 서버에 아직 없어 같은 모델의 최소 호출로 대신했다. 응답 usage의 캐시 할인은 우리 방식에서 따로 보지 않는다(조금 비싸게 잡힌다).
- 서버, 클러스터, 저장 비용은 두 방식에 똑같이 들어서 뺐다.
