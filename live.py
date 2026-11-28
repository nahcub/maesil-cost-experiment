"""Live 방식(B, C)의 실사 1회 AI 비용을 잰다. 스크립트가 카메라 역할을 한다.

    python live.py --dry                                  # API 없이 입력과 지시문만 확인
    python live.py --max-steps 1 --budget 0.3             # 맛보기: 첫 단계만
    python live.py                                        # B: gpt-realtime-2.1, 1fps, 음성 출력
    python live.py --model gpt-realtime-2.1-mini --fps 0.5 --size 512 --output text --keep-frames 4   # C: 절약형

흐름
1. 세션 지시문에 9단계 순서와 판정 기준(team03 RUBRICS)을 넣는다.
2. 단계마다 photos/<단계>/ 의 프레임을 fps 에 맞춰 사진으로 보낸다 (시간은 흉내만 낸다. 실제로 기다리지 않는다).
3. poke 초마다 "지금 답해"(response.create)를 보낸다. Live 모델은 혼자 말을 꺼내지 않아서, 앱이 이렇게 찔러야 한다.
4. 모델이 next_step 을 부르면 다음 단계 사진으로 넘어간다. max-step-sec 이 지나도 안 부르면 넘기고 timeout 으로 적는다.
5. 응답마다 usage(텍스트, 이미지, 오디오, 캐시 토큰)를 calls.csv 에 남긴다.

오디오
- vad (기본): 사용자가 말하지 않는다고 본다. 체인 소리 단계에서만 녹음 한 토막을 보낸다.
- stream: 마이크를 계속 보낸다고 본다. poke 마다 그 시간만큼의 소리(무음)를 보낸다. 오디오 비용의 위쪽 끝.
"""

import argparse
import base64
import json
from collections import deque

from common import (STEP_IDS, STEPS, BudgetExceeded, Recorder, chain_audio_pcm, describe_inputs, frames_for,
                    jpeg, load_env, now_ms, placeholder, silence_pcm, use_team_app)

TOOLS = [
    {"type": "function", "name": "next_step",
     "description": "현재 단계가 끝났을 때 부른다. 부품 단계면 등급도 같이 준다.",
     "parameters": {"type": "object", "properties": {
         "step_id": {"type": "string", "enum": STEP_IDS},
         "grade": {"type": "string", "enum": ["good", "worn", "replace", "none"],
                   "description": "부품 등급. 등급이 없는 단계(overall, bottom_bracket, serial)는 none"},
         "observations": {"type": "string"},
         "confidence": {"type": "number"},
     }, "required": ["step_id", "grade"]}},
    {"type": "function", "name": "retake",
     "description": "멀거나, 어둡거나, 흔들리거나, 부위가 안 보일 때 부른다.",
     "parameters": {"type": "object", "properties": {
         "step_id": {"type": "string", "enum": STEP_IDS},
         "reason": {"type": "string", "enum": ["too_far", "part_missing", "glare", "too_dark", "blurry", "no_motion"]},
     }, "required": ["step_id", "reason"]}},
    {"type": "function", "name": "serial_read",
     "description": "시리얼 단계에서 각인된 번호를 읽었을 때 부른다.",
     "parameters": {"type": "object", "properties": {"serial": {"type": "string"}}, "required": ["serial"]}},
]


def instructions() -> str:
    use_team_app()
    from judges.part_vision.part_vision_judge import CHECK_RUBRIC, criteria_text

    lines = ["너는 중고 자전거 실사 도우미다. 판매자가 카메라로 자전거를 비추고, 사진이 1초 안팎 간격으로 들어온다.",
             "아래 순서대로 한 번에 하나씩, 짧은 한국어 한 문장으로 안내해라.", ""]
    for i, (step_id, _, instruction) in enumerate(STEPS, 1):
        lines.append(f"{i}. {step_id}: {instruction}")
    lines += ["", "규칙",
              "- 지금 단계의 부위가 선명하게 보이면 next_step 을 부르고, 다음 단계를 한 문장으로 안내한다.",
              "- 멀거나, 어둡거나, 흔들리거나, 부위가 안 보이면 retake 를 부르고 고칠 점 하나만 말한다.",
              "- chain_sound 단계는 들어온 소리로 체인 상태를 판단한다 (good 정상, replace 이상한 소리).",
              "- serial 단계에서 번호를 읽으면 serial_read 를 부른다.",
              "- 할 말이 없으면 아주 짧게 답한다.", "", "부품 판정 기준"]
    for step_id, check_id, _ in STEPS:
        if check_id in CHECK_RUBRIC:
            lines += [f"[{step_id}]", criteria_text(check_id)]
    return "\n".join(lines)


def tokens_of(usage) -> dict:
    """Realtime usage → common.TOKEN_KEYS. 모달리티별 값에서 캐시를 뺀다."""
    if usage is None:
        return {}
    inp = usage.input_token_details
    out = usage.output_token_details
    cd = inp.cached_tokens_details if inp else None
    ct, ci, ca = (cd.text_tokens or 0, cd.image_tokens or 0, cd.audio_tokens or 0) if cd else (0, 0, 0)
    return {
        "text": max((inp.text_tokens or 0) - ct, 0) if inp else 0, "cached_text": ct,
        "image": max((inp.image_tokens or 0) - ci, 0) if inp else 0, "cached_image": ci,
        "audio": max((inp.audio_tokens or 0) - ca, 0) if inp else 0, "cached_audio": ca,
        "out_text": (out.text_tokens or 0) if out else 0,
        "out_audio": (out.audio_tokens or 0) if out else 0,
    }


def said(resp) -> str:
    """응답에서 모델이 한 말(자막)과 부른 함수를 한 줄로."""
    parts = []
    for item in resp.output or []:
        if item.type == "function_call":
            parts.append(f"{item.name}({item.arguments})")
        elif item.type == "message":
            for c in item.content or []:
                text = getattr(c, "transcript", None) or getattr(c, "text", None)
                if text:
                    parts.append(text)
    return " / ".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="gpt-realtime-2.1")
    ap.add_argument("--fps", type=float, default=1.0, help="1초에 보내는 사진 수")
    ap.add_argument("--size", type=int, default=768, help="사진 긴 변 픽셀")
    ap.add_argument("--poke", type=float, default=2.0, help="몇 초마다 응답을 요청하나")
    ap.add_argument("--max-step-sec", type=float, default=30, help="한 단계 최대 시간. 넘으면 다음 단계로")
    ap.add_argument("--audio", choices=["vad", "stream"], default="vad")
    ap.add_argument("--output", choices=["audio", "text"], default="audio")
    ap.add_argument("--keep-frames", type=int, default=0, help="최근 N장만 대화에 남긴다 (0 = 다 남김)")
    ap.add_argument("--max-steps", type=int, default=len(STEPS), help="앞에서 몇 단계만 돌릴지 (맛보기)")
    ap.add_argument("--budget", type=float, default=3.0)
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()

    if args.dry:
        describe_inputs(args.fps)
        text = instructions()
        print(f"\n세션 지시문 {len(text)}자\n" + "-" * 40 + f"\n{text}\n" + "-" * 40)
        return

    load_env()
    import openai

    steps = STEPS[:args.max_steps]
    rec = Recorder("live", args.budget, {k: v for k, v in vars(args).items() if k != "dry"})
    sim = 0.0                       # 흉내 낸 실사 시간 (초)
    outcome = []                    # 단계별 결과
    kept = deque()                  # 대화에 남아 있는 사진 item id
    n_img = 0
    per_poke = max(1, round(args.fps * args.poke))

    client = openai.OpenAI()
    with client.realtime.connect(model=args.model) as conn:
        session = {"type": "realtime", "instructions": instructions(), "tools": TOOLS, "tool_choice": "auto",
                   "output_modalities": [args.output],
                   "audio": {"input": {"format": {"type": "audio/pcm", "rate": 24000}, "turn_detection": None}}}
        if args.output == "audio":
            session["audio"]["output"] = {"format": {"type": "audio/pcm", "rate": 24000}, "voice": "marin"}
        conn.session.update(session=session)

        def send_image(b: bytes):
            nonlocal n_img
            n_img += 1
            item_id = f"img_{n_img:05d}"
            conn.conversation.item.create(item={"id": item_id, "type": "message", "role": "user", "content": [
                {"type": "input_image", "image_url": "data:image/jpeg;base64," + base64.b64encode(b).decode()}]})
            kept.append(item_id)
            while args.keep_frames and len(kept) > args.keep_frames:
                conn.conversation.item.delete(item_id=kept.popleft())

        def send_audio(pcm: bytes):
            conn.conversation.item.create(item={"type": "message", "role": "user", "content": [
                {"type": "input_audio", "audio": base64.b64encode(pcm).decode()}]})

        def respond(step_id: str):
            """응답을 하나 요청하고 끝날 때까지 기다린다. 부른 함수 목록을 돌려준다."""
            t = now_ms()
            conn.response.create()
            for event in conn:
                if event.type == "error":
                    rec.add(model=args.model, step_id=step_id, component="error", tokens={}, sim_sec=sim,
                            cost=0.0, note=str(event.error.message))
                    continue
                if event.type == "response.done":
                    resp = event.response
                    note = said(resp) or f"(status {resp.status})"
                    rec.add(model=args.model, step_id=step_id, component="live", tokens=tokens_of(resp.usage),
                            latency_ms=now_ms() - t, sim_sec=sim, note=note)
                    calls = [i for i in resp.output or [] if i.type == "function_call"]
                    for c in calls:  # 함수 결과를 돌려준다. 다음 응답은 다음 poke 에서 요청한다
                        conn.conversation.item.create(item={"type": "function_call_output", "call_id": c.call_id,
                                                            "output": "ok"})
                    return calls
            return []

        try:
            for step_id, _, _ in steps:
                print(f"\n== {step_id}")
                paths, src = frames_for(step_id, args.fps)
                images = [jpeg(p, args.size) for p in paths] or [placeholder(args.size)]
                if step_id == "chain_sound":
                    pcm, name = chain_audio_pcm()
                    send_audio(pcm)
                step_t, i, result = 0.0, 0, "timeout"
                while step_t < args.max_step_sec:
                    for _ in range(per_poke):      # poke 사이에 들어오는 프레임 (끝나면 처음부터 돌려 쓴다)
                        send_image(images[i % len(images)])
                        i += 1
                    if args.audio == "stream":
                        send_audio(silence_pcm(args.poke))
                    sim += args.poke
                    step_t += args.poke
                    calls = respond(step_id)
                    done = [c for c in calls if c.name == "next_step"
                            and json.loads(c.arguments or "{}").get("step_id") == step_id]
                    if done:
                        result = json.loads(done[0].arguments).get("grade", "?")
                        break
                outcome.append({"step_id": step_id, "result": result, "sec": step_t, "frames_from": src})
        except BudgetExceeded as e:
            print(e)
        finally:
            rec.close(sim_seconds=sim, steps=outcome, frames_sent=n_img)


if __name__ == "__main__":
    main()
