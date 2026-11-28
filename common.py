"""ours.py, live.py, analyze.py 가 같이 쓰는 것: 단계 목록, 사진·소리 읽기, 가격 계산, 기록."""

import csv
import io
import json
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import yaml
from PIL import Image, ImageFilter, ImageStat

for _s in (sys.stdout, sys.stderr):  # 윈도우 콘솔에서 한글이 깨지거나 멈추지 않게
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass

HERE = Path(__file__).resolve().parent
TEAM_APP = HERE.parent / "team03" / "app"
GOLDSET = HERE.parent / "bike_goldset"
PHOTOS = HERE / "photos"
CACHE = HERE / ".cache"
RESULTS = HERE / "results"

# 앱과 같은 순서 (team03/frontend/src/api/mock-data.ts). (단계 ID, 체크 ID, 안내 문구)
STEPS = [
    ("frame_chip", "frame_chip", "탑튜브와 다운튜브 도장면을 가까이 비춰 주세요"),
    ("weld", "seat_tube_weld_crack", "안장 기둥이 프레임과 만나는 용접부를 가까이 비춰 주세요"),
    ("tire_front", "tire_sidewall_front", "앞 타이어 옆면을 가까이 비춰 주세요"),
    ("tire_rear", "tire_sidewall_rear", "뒷 타이어 옆면을 가까이 비춰 주세요"),
    ("sprocket", "sprocket_teeth", "페달을 천천히 돌리면서 톱니를 비춰 주세요"),
    ("chain_sound", "chain_sound", "체인 가까이에 대고 페달을 천천히 돌려 주세요"),
    ("overall", "overall", "뒤로 물러나 자전거 전체를 틀 안에 담아 주세요"),
    ("bottom_bracket", "serial_number", "끊지 말고 그대로 페달 축 아래로 내려가 주세요"),
    ("serial", "serial_number", "각인된 시리얼 번호를 틀 안에 맞춰 주세요"),
]
STEP_IDS = [s[0] for s in STEPS]
# 우리 방식에서 사진으로 등급을 매기는 단계 (judge_part)
JUDGED = {"frame_chip", "weld", "tire_front", "tire_rear", "sprocket"}
# 사용자 사진이 없을 때 대신 쓰는 골드셋 폴더 (드라이런용)
GOLDSET_FALLBACK = {
    "frame_chip": "frame_chip", "weld": "seat_tube_weld_crack", "tire_front": "tire_sidewall",
    "tire_rear": "tire_sidewall", "sprocket": "sprocket_teeth",
}
IMAGE_EXT = {".jpg", ".jpeg", ".png", ".heic", ".webp"}
VIDEO_EXT = {".mp4", ".mov", ".m4v"}
AUDIO_EXT = {".wav", ".m4a", ".mp3", ".aac"}


# ───────── 환경 ─────────

def load_env():
    """키는 이 폴더 .env 의 OPENAI_API_KEY. 없으면 goldset_eval/.env 를 본다."""
    for env in (HERE / ".env", HERE.parent / "goldset_eval" / ".env"):
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip())


def use_team_app():
    """team03/app 을 읽기 전용으로 불러온다 (판정 함수, 기준 문장)."""
    if str(TEAM_APP) not in sys.path:
        sys.path.insert(0, str(TEAM_APP))


# ───────── 사진, 영상, 소리 ─────────

def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise SystemExit("ffmpeg 가 필요해요 (영상이나 m4a 를 읽을 때)")
    return exe


def _open(path: Path) -> Image.Image:
    if path.suffix.lower() == ".heic":
        try:
            import pillow_heif
            pillow_heif.register_heif_opener()
        except ImportError as e:
            raise SystemExit(f"HEIC 를 읽으려면 pip install pillow-heif ({path})") from e
    im = Image.open(path)
    return im.convert("RGB")


def frames_for(step_id: str, fps: float = 1.0) -> tuple[list[Path], str]:
    """그 단계의 프레임 목록과 출처. photos/<단계>/ 에 영상이 있으면 fps 로 잘라 쓰고, 사진이면 그대로 쓴다."""
    folder = PHOTOS / step_id
    files = sorted(p for p in folder.glob("*") if p.is_file()) if folder.exists() else []
    videos = [p for p in files if p.suffix.lower() in VIDEO_EXT]
    images = [p for p in files if p.suffix.lower() in IMAGE_EXT]
    if videos:
        out = CACHE / f"{step_id}_{fps:g}fps"
        if not out.exists() or not any(out.iterdir()):
            out.mkdir(parents=True, exist_ok=True)
            for i, v in enumerate(videos):
                subprocess.run([_ffmpeg(), "-loglevel", "error", "-i", str(v), "-vf", f"fps={fps}",
                                "-q:v", "3", str(out / f"v{i}_%04d.jpg")], check=True)
        return sorted(out.glob("*.jpg")), "video"
    if images:
        return images, "photos"
    if step_id in GOLDSET_FALLBACK:
        gs = GOLDSET / GOLDSET_FALLBACK[step_id]
        gs_images = sorted(p for p in gs.rglob("*") if p.suffix.lower() in IMAGE_EXT)
        if gs_images:
            return gs_images[:10], "goldset"
    return [], "missing"


def jpeg(src: Path | Image.Image, max_side: int, quality: float = 0.82) -> bytes:
    """긴 변을 max_side 로 줄여 JPEG 로. 앱은 대표 프레임 1280/0.82, 단계 판정 480/0.6 을 쓴다."""
    im = _open(src) if isinstance(src, Path) else src
    im = im.copy()
    im.thumbnail((max_side, max_side))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=int(quality * 100))
    return buf.getvalue()


def placeholder(max_side: int) -> bytes:
    """사진이 없는 단계에 쓰는 회색 사진 (비용 모양만 보려고)."""
    return jpeg(Image.new("RGB", (max_side, max_side * 3 // 4), (128, 128, 128)), max_side)


def sharpness(path: Path) -> float:
    """앱의 대표 프레임 고르기(가장 선명한 것)를 흉내 낸다. 가장자리 세기의 분산."""
    im = _open(path).convert("L")
    im.thumbnail((480, 480))
    return ImageStat.Stat(im.filter(ImageFilter.FIND_EDGES)).var[0]


def sharpest(paths: list[Path]) -> Path:
    return max(paths, key=sharpness)


def chain_audio_pcm() -> tuple[bytes, str]:
    """체인 소리 단계에 보낼 소리. PCM 16bit 24kHz 모노. photos/chain_sound/ 의 녹음, 없으면 학습용 정상 녹음."""
    folder = PHOTOS / "chain_sound"
    found = sorted(folder.glob("*")) if folder.exists() else []
    # 소리 파일을 먼저, 없으면 영상의 소리를 쓴다
    clips = [p for p in found if p.suffix.lower() in AUDIO_EXT] + [p for p in found if p.suffix.lower() in VIDEO_EXT]
    src = clips[0] if clips else HERE.parent / "skala_sandbox" / "data" / "wav" / "normal_1.wav"
    if not src.exists():
        return silence_pcm(5), "silence"
    raw = subprocess.run([_ffmpeg(), "-loglevel", "error", "-i", str(src), "-f", "s16le", "-ac", "1",
                          "-ar", "24000", "-"], check=True, capture_output=True).stdout
    return raw, src.name


def silence_pcm(seconds: float) -> bytes:
    return b"\x00\x00" * int(24000 * seconds)


# ───────── 가격 ─────────

def load_prices() -> dict:
    return yaml.safe_load((HERE / "pricing.yaml").read_text(encoding="utf-8"))["models"]


def price_for(model: str, prices: dict) -> dict | None:
    names = sorted((n for n in prices if model.startswith(n)), key=len, reverse=True)
    return prices[names[0]] if names else None


TOKEN_KEYS = ["text", "cached_text", "image", "cached_image", "audio", "cached_audio", "out_text", "out_audio"]


def cost_usd(model: str, tokens: dict, prices: dict) -> float | None:
    """tokens 의 키는 TOKEN_KEYS. text, image, audio 는 캐시를 뺀 값이다."""
    p = price_for(model, prices)
    if p is None:
        return None
    total = 0.0
    for k in TOKEN_KEYS:
        n = tokens.get(k, 0) or 0
        if n:
            rate = p.get(k)
            if rate is None:  # 모르는 가격은 캐시 안 된 값으로 친다
                rate = p.get(k.replace("cached_", ""), 0)
            total += n * rate
    return round(total / 1_000_000, 6)


# ───────── 기록 ─────────

class BudgetExceeded(Exception):
    pass


class Recorder:
    """호출마다 calls.csv 에 한 줄. 누적 비용이 예산을 넘으면 BudgetExceeded."""

    FIELDS = ["arm", "model", "step_id", "component", "sim_sec", *TOKEN_KEYS, "cost_usd", "latency_ms", "note"]

    def __init__(self, arm: str, budget: float, meta: dict):
        self.arm = arm
        self.budget = budget
        self.total = 0.0
        self.prices = load_prices()
        self.dir = RESULTS / f"{datetime.now():%Y%m%d_%H%M%S}_{arm}"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.meta = {"arm": arm, "budget": budget, **meta}
        self._f = open(self.dir / "calls.csv", "w", newline="", encoding="utf-8-sig")
        self._w = csv.DictWriter(self._f, fieldnames=self.FIELDS)
        self._w.writeheader()

    def add(self, *, model: str, step_id: str, component: str, tokens: dict, latency_ms: float = 0,
            sim_sec: float = 0, note: str = "", cost: float | None = None) -> float | None:
        if cost is None:
            cost = cost_usd(model, tokens, self.prices)
        row = {"arm": self.arm, "model": model, "step_id": step_id, "component": component,
               "sim_sec": round(sim_sec, 1), **{k: tokens.get(k, 0) for k in TOKEN_KEYS},
               "cost_usd": cost if cost is not None else "", "latency_ms": round(latency_ms),
               "note": note.replace("\n", " ")[:200]}
        self._w.writerow(row)
        self._f.flush()
        self.total += cost or 0
        print(f"  [{component:12}] {step_id:14} ${(cost or 0):.5f}  누적 ${self.total:.4f}  {note[:60]}")
        if self.total > self.budget:
            raise BudgetExceeded(f"예산 ${self.budget} 초과 (${self.total:.4f}). 여기서 멈춰요")
        return cost

    def close(self, **extra):
        self.meta.update(extra, total_usd=round(self.total, 6))
        (self.dir / "meta.json").write_text(json.dumps(self.meta, ensure_ascii=False, indent=2), encoding="utf-8")
        self._f.close()
        print(f"\n총 ${self.total:.4f}  결과: {self.dir}")


def now_ms() -> float:
    return time.perf_counter() * 1000


def describe_inputs(fps: float = 1.0):
    """--dry: API 를 부르지 않고 단계별로 무엇이 들어갈지 보여 준다."""
    print("단계별 입력 (photos/<단계>/)")
    for step_id, check_id, _ in STEPS:
        if step_id == "chain_sound":
            pcm, name = chain_audio_pcm()
            print(f"  {step_id:14} 소리 {len(pcm) / 48000:.1f}초 ({name})")
            frames, src = frames_for(step_id, fps)
            print(f"  {'':14} 프레임 {len(frames)}장 ({src})")
            continue
        frames, src = frames_for(step_id, fps)
        mark = "  ← 사진 없음, 회색 사진으로 대신해요" if src == "missing" else ""
        print(f"  {step_id:14} 프레임 {len(frames)}장 ({src}){mark}")
