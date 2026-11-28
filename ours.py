"""우리 방식(A)의 실사 1회 AI 비용을 잰다. 앱 없이 서버가 부를 함수를 직접 부른다.

    python ours.py --dry               # API 없이 입력만 확인
    python ours.py                     # 부품 판정 5 + 시리얼 OCR 1 + 단계 판정 8
    python ours.py --no-step-check     # 단계 판정(FRM-05, P1) 없이

들어가는 호출
- 부품 판정: team03 의 judge_part() 그대로. 단계마다 가장 선명한 프레임 1장(긴 변 1280, 품질 0.82) + 기준 사진
- 시리얼 OCR: 서버에 아직 없다. 같은 모델로 사진 1장을 읽는 최소 호출로 대신한다
- 단계 판정: 서버에 아직 없다 (P1). 앱이 보낼 저해상도 2장(480, 0.6)으로 통과 여부만 묻는 최소 호출로 대신한다
- 안내 음성: 고정 문구를 캐시하므로 실사마다 만들지 않는다. 0원으로 적는다
- 체인 소리: 서버의 로지스틱 회귀. 0원
"""

import argparse
import os

from common import (JUDGED, STEPS, BudgetExceeded, Recorder, describe_inputs, frames_for, jpeg, load_env,
                    now_ms, placeholder, sharpest, use_team_app)

OCR_PROMPT = ("Read the bicycle frame serial number engraved in the photo. "
              "If it is not readable, set readable to false and serial to an empty string.")
OCR_SCHEMA = {"type": "object", "properties": {"readable": {"type": "boolean"}, "serial": {"type": "string"}},
              "required": ["readable", "serial"], "additionalProperties": False}
STEP_PROMPT = ("You check one capture step of a used-bicycle inspection video. Step goal: {goal}. "
               "From the 2 low-resolution frames, decide if the target is visible, close enough, sharp and lit. "
               "reason is one of ok, too_far, part_missing, glare, too_dark, blurry, no_motion.")
STEP_SCHEMA = {"type": "object",
               "properties": {"pass": {"type": "boolean"},
                              "reason": {"type": "string", "enum": ["ok", "too_far", "part_missing", "glare",
                                                                     "too_dark", "blurry", "no_motion"]}},
               "required": ["pass", "reason"], "additionalProperties": False}


def tokens_of(r) -> dict:
    # Responses API 는 이미지도 입력 토큰에 합쳐서 준다. 캐시 구분은 ai.AiResult 에 없어 전부 캐시 안 됨으로 친다
    return {"text": r.input_tokens, "out_text": r.output_tokens}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gpt-4.1-mini")
    ap.add_argument("--no-step-check", action="store_true", help="단계 판정 호출을 빼요")
    ap.add_argument("--budget", type=float, default=1.0)
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    if args.dry:
        describe_inputs()
        return

    load_env()
    os.environ["OPENAI_VISION_MODEL"] = args.model
    use_team_app()
    import ai
    from judges.part_vision import judge_part

    rec = Recorder("ours", args.budget, {"model": args.model, "step_check": not args.no_step_check})
    try:
        for step_id, check_id, instruction in STEPS:
            frames, src = frames_for(step_id)
            images = [f for f in frames]

            if not args.no_step_check and step_id != "chain_sound":
                low = [jpeg(p, 480, 0.6) for p in images[:2]] or [placeholder(480)]
                t = now_ms()
                r = ai.ask([{"type": "input_text", "text": STEP_PROMPT.format(goal=instruction)},
                            *[ai.image_part(b) for b in low]],
                           schema=STEP_SCHEMA, schema_name="step_check", model=args.model, temperature=0)
                rec.add(model=r.model, step_id=step_id, component="step_check", tokens=tokens_of(r),
                        latency_ms=now_ms() - t, note=r.text)

            if step_id in JUDGED:
                best = jpeg(sharpest(images), 1280, 0.82) if images else placeholder(1280)
                t = now_ms()
                j = judge_part(check_id, [best])
                rec.add(model=j.model, step_id=step_id, component="judge",
                        tokens={"text": j.input_tokens, "out_text": j.output_tokens},
                        latency_ms=now_ms() - t, note=f"{j.grade} {j.confidence:.2f} ({src})")

            elif step_id == "serial":
                best = jpeg(sharpest(images), 1280, 0.82) if images else placeholder(1280)
                t = now_ms()
                r = ai.ask([{"type": "input_text", "text": OCR_PROMPT}, ai.image_part(best)],
                           schema=OCR_SCHEMA, schema_name="serial", model=args.model, temperature=0)
                rec.add(model=r.model, step_id=step_id, component="ocr", tokens=tokens_of(r),
                        latency_ms=now_ms() - t, note=r.text)

            elif step_id == "chain_sound":
                rec.add(model="local", step_id=step_id, component="chain_sound", tokens={}, cost=0.0,
                        note="서버 로지스틱 회귀, API 호출 없음")

        chars = sum(len(s[2]) for s in STEPS)
        rec.add(model="gpt-4o-mini-tts", step_id="-", component="tts", tokens={}, cost=0.0,
                note=f"고정 문구 {len(STEPS)}개 {chars}자, 캐시라 실사마다 새로 만들지 않음")
    except BudgetExceeded as e:
        print(e)
    finally:
        rec.close()


if __name__ == "__main__":
    main()
