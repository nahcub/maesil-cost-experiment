# 실사 1회 AI 비용 비교

실험 코드: https://github.com/nahcub/maesil-cost-experiment

## 실행별 결과

| 방식 | 호출 | 총액 | 구성 | 흉내 낸 시간 | 1분당 |
|---|---|---|---|---|---|
| 우리 방식 | 16 | $0.0101 | step_check $0.0024, judge $0.0069, ocr $0.0008 | - | - |
| Live gpt-realtime-2.1 1fps 768px audio audio=vad | 79 | $1.9794 | live $1.9794 | 158초 | $0.7517 |
| Live gpt-realtime-2.1-mini 0.5fps 512px text audio=vad keep=4 | 12 | $0.0187 | live $0.0187 | 24초 | $0.0467 |

Live gpt-realtime-2.1 1fps 768px audio audio=vad 단계별: frame_chip good 2s, weld good 2s, tire_front worn 2s, tire_rear worn 2s, sprocket timeout 30s, chain_sound timeout 30s, overall timeout 30s, bottom_bracket timeout 30s, serial timeout 30s

Live gpt-realtime-2.1-mini 0.5fps 512px text audio=vad keep=4 단계별: frame_chip worn 4s, weld good 2s, tire_front worn 2s, tire_rear worn 2s, sprocket worn 2s, chain_sound good 2s, overall none 2s, bottom_bracket none 2s, serial none 6s

## 실사 1회 비용 (가정별)

| 방식 | 재촬영 0% | 재촬영 20% | 재촬영 50% |
|---|---|---|---|
| 우리 방식 | $0.0101 | $0.0122 | $0.0152 |

| Live | 2분 | 4분 | 8분 |
|---|---|---|---|
| Live gpt-realtime-2.1 1fps 768px audio audio=vad | $1.5033 | $3.0067 | $6.0134 |
| Live gpt-realtime-2.1-mini 0.5fps 512px text audio=vad keep=4 | $0.0934 | $0.1868 | $0.3737 |

## 한 달 비용 (30일)

| 방식 | 하루 100건 | 하루 1,000건 | 하루 10,000건 |
|---|---|---|---|
| 우리 방식 (재촬영 20%) | $37 | $365 | $3,651 |
| Live gpt-realtime-2.1 1fps 768px audio audio=vad (4분) | $9,020 | $90,200 | $902,003 |
| Live gpt-realtime-2.1-mini 0.5fps 512px text audio=vad keep=4 (4분) | $561 | $5,606 | $56,055 |

## 비용이 같아지는 실사 시간

- Live gpt-realtime-2.1 1fps 768px audio audio=vad: 1초 (우리 방식 재촬영 20% 기준 $0.0122). 4분이면 우리 방식의 247배
- Live gpt-realtime-2.1-mini 0.5fps 512px text audio=vad keep=4: 16초 (우리 방식 재촬영 20% 기준 $0.0122). 4분이면 우리 방식의 15배

## 이 실험이 다루지 않은 것

- 정확도. 비용만 비교했다
- 실제 사람의 움직임. Live 는 모델이 뭐라고 하든 미리 찍은 사진이 순서대로 들어갔다
- 서버, 클러스터, 저장소 비용. 두 방식에 똑같이 들어서 뺐다
- 우리 방식의 OCR, 단계 판정은 서버에 아직 없어 같은 모델의 최소 호출로 대신했다
## 실행하면서 본 것 (2026-11-28)

- Live 기본(B)은 톱니 단계에서 멈췄다. 체인링 가드에 톱니가 가려 모델이 계속 다시 찍으라고 했고, 뒤의 단계에 다른 사진이 들어와도 톱니를 다시 요구해 남은 5단계가 모두 30초 제한에 걸렸다. 실사 1회에 $1.98을 썼다.
- B는 응답 하나의 비용이 $0.019에서 $0.042로 커졌다. 응답마다 다시 읽는 사진 맥락이 646에서 51,034토큰으로 늘었기 때문이다(대부분 캐시 할인). 그래서 4분, 8분 추정은 실제보다 낮게 나왔을 수 있다.
- Live 절약형(C)은 최근 사진 4장만 남겨서 응답 하나가 $0.001~0.003으로 거의 일정했다. 실제 실행은 24초 만에 끝나 $0.019였다. 모델이 단계마다 첫 응답에서 통과시켰는데, 실제 사람은 이보다 오래 걸린다.
- 앞뒤 타이어 판정이 서로 달랐다. 우리 방식은 replace, C는 worn이었다. 정확도는 이 실험에서 보지 않았다.
- 이 실험에 쓴 비용은 모두 약 $2.03이다.
