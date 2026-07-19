import cgi
import hashlib
import json
import mimetypes
import queue
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, Optional
from urllib.parse import parse_qs, quote, urlparse

from subtitle_pipeline.pipeline import PipelineOptions, process_file_with_translator
from subtitle_pipeline.dubbing import DEFAULT_EDGE_TTS_VOICE, normalize_edge_tts_voice
from subtitle_pipeline.srt import parse_srt
from subtitle_pipeline.translate import ChatCompletionsTranslator


STATIC_DIR = Path(__file__).with_name("static")
WORKSPACE_DIR = Path(__file__).resolve().parents[1] / "web-workspace"
CHINESE_VIDEO_DIR = Path(__file__).resolve().parents[2] / "中文字幕视频"
SUBTITLE_POSITIONS = {"bottom", "lowest", "top", "middle", "three_quarter"}
SUBTITLE_FONT_SIZES = {60, 70, 80}
SUBTITLE_BACKGROUND_OPACITIES = {50, 60, 70, 80}


def create_batch_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]


@dataclass
class Job:
    id: str
    media_path: Path
    subtitle_path: Optional[Path]
    output_dir: Path
    api_key: str
    base_url: str
    model: str
    target_language: str
    whisper_model: str
    batch_id: str = ""
    position: int = 1
    total: int = 1
    source_language: str = ""
    mux: bool = False
    burn: bool = False
    subtitle_position: str = "bottom"
    subtitle_font_size: int = 60
    subtitle_background: bool = False
    subtitle_background_opacity: int = 50
    dub: bool = False
    dub_provider: str = "edge"
    dub_voice: str = DEFAULT_EDGE_TTS_VOICE
    dub_mode: str = "mix"
    original_volume: float = 0.25
    dub_volume: float = 1.6
    background_volume: float = 0.2
    status: str = "queued"
    stage: str = "queued"
    progress: int = 0
    message: str = "等待处理"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    outputs: Dict[str, str] = field(default_factory=dict)
    cancel_requested: bool = False

    def to_public_dict(self) -> dict:
        refresh_downloadable_outputs(self)
        return {
            "id": self.id,
            "file": self.media_path.name,
            "subtitle": self.subtitle_path.name if self.subtitle_path else "",
            "base_url": self.base_url,
            "model": self.model,
            "target_language": self.target_language,
            "whisper_model": self.whisper_model,
            "batch_id": self.batch_id,
            "position": self.position,
            "total": self.total,
            "source_language": self.source_language,
            "mux": self.mux,
            "burn": self.burn,
            "subtitle_position": self.subtitle_position,
            "subtitle_font_size": self.subtitle_font_size,
            "subtitle_background": self.subtitle_background,
            "subtitle_background_opacity": self.subtitle_background_opacity,
            "dub": self.dub,
            "dub_provider": self.dub_provider,
            "dub_voice": self.dub_voice,
            "dub_mode": self.dub_mode,
            "original_volume": self.original_volume,
            "dub_volume": self.dub_volume,
            "background_volume": self.background_volume,
            "status": self.status,
            "stage": self.stage,
            "progress": self.progress,
            "message": self.message,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "outputs": self.outputs,
        }

    def set_status(self, status: str, message: str) -> None:
        self.status = status
        self.message = message
        self.updated_at = time.time()

    def set_progress(self, progress: int, stage: str, message: str) -> None:
        self.progress = max(0, min(100, int(progress)))
        self.stage = stage
        self.message = message
        self.updated_at = time.time()

    def request_cancel(self) -> None:
        self.cancel_requested = True
        self.stage = "cancelled"
        self.set_status("cancelled", "任务已暂停")

    def request_pause(self) -> None:
        if self.status == "queued":
            self.cancel_requested = False
            self.stage = "paused"
            self.set_status("paused", "已暂停，等待继续")

    def request_resume(self) -> None:
        if self.status in {"paused", "cancelled", "failed"}:
            self.cancel_requested = False
            self.stage = "queued"
            self.progress = 0
            self.set_status("queued", "已重新加入队列")


class JobStore:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.uploads = root / "uploads"
        self.outputs = root / "outputs"
        self.cache = root / "cache"
        self.batches = root / "batches"
        self.jobs: Dict[str, Job] = {}
        self.lock = threading.Lock()
        self.job_queue: "queue.Queue[tuple[Job, object]]" = queue.Queue()
        self.worker_started = False
        self.uploads.mkdir(parents=True, exist_ok=True)
        self.outputs.mkdir(parents=True, exist_ok=True)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.batches.mkdir(parents=True, exist_ok=True)

    def batch_dir(self, batch_id: str) -> Path:
        path = self.batches / batch_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def add(self, job: Job) -> None:
        with self.lock:
            self.jobs[job.id] = job

    def get(self, job_id: str) -> Optional[Job]:
        with self.lock:
            return self.jobs.get(job_id)

    def remove(self, job_id: str) -> Optional[Job]:
        with self.lock:
            return self.jobs.pop(job_id, None)

    def all(self) -> list:
        with self.lock:
            return sorted(self.jobs.values(), key=lambda job: job.created_at, reverse=True)

    def enqueue(self, job: Job, runner) -> None:
        self.job_queue.put((job, runner))
        with self.lock:
            if self.worker_started:
                return
            self.worker_started = True
        threading.Thread(target=self._run_queue, daemon=True).start()

    def _run_queue(self) -> None:
        while True:
            job, runner = self.job_queue.get()
            try:
                if job.status not in {"paused", "cancelled"} and not job.cancel_requested:
                    runner(job)
            finally:
                self.job_queue.task_done()


def create_job(
    store: JobStore,
    media_path: Path,
    subtitle_path: Optional[Path],
    form: Dict[str, str],
    batch_id: str = "",
    batch_dir: Optional[Path] = None,
    position: int = 1,
    total: int = 1,
) -> Job:
    job_id = uuid.uuid4().hex[:12]
    original_volume = float(form.get("original_volume", "0.25") or 0.25)
    dub_volume = float(form.get("dub_volume", "1.6") or 1.6)
    background_volume = float(form.get("background_volume", "0.2") or 0.2)
    base_url = form.get("base_url", "https://api.deepseek.com").strip() or "https://api.deepseek.com"
    model = form.get("model", "deepseek-v4-flash").strip() or "deepseek-v4-flash"
    target_language = form.get("target_language", "zh-CN").strip() or "zh-CN"
    whisper_model = form.get("whisper_model", "medium").strip() or "medium"
    source_language = form.get("source_language", "").strip()
    subtitle_position = form.get("subtitle_position", "bottom").strip() or "bottom"
    if subtitle_position not in SUBTITLE_POSITIONS:
        subtitle_position = "bottom"
    try:
        subtitle_font_size = int(form.get("subtitle_font_size", "60") or 60)
    except ValueError:
        subtitle_font_size = 60
    if subtitle_font_size not in SUBTITLE_FONT_SIZES:
        subtitle_font_size = 60
    subtitle_background = form.get("subtitle_background") == "on"
    try:
        subtitle_background_opacity = int(form.get("subtitle_background_opacity", "50") or 50)
    except ValueError:
        subtitle_background_opacity = 50
    if subtitle_background_opacity not in SUBTITLE_BACKGROUND_OPACITIES:
        subtitle_background_opacity = 50
    dub_provider = form.get("dub_provider", "edge").strip() or "edge"
    dub_voice = form.get("dub_voice", DEFAULT_EDGE_TTS_VOICE).strip() or DEFAULT_EDGE_TTS_VOICE
    if dub_provider == "edge":
        dub_voice = normalize_edge_tts_voice(dub_voice)
    dub_mode = "replace"
    original_volume = max(0.0, min(1.0, original_volume))
    dub_volume = max(0.0, min(4.0, dub_volume))
    background_volume = max(0.0, min(1.5, background_volume))
    fingerprint = media_fingerprint(media_path)
    cache_root = (batch_dir / "cache") if batch_dir else store.cache
    cache_key = pipeline_cache_key(
        media_fingerprint=fingerprint,
        subtitle_fingerprint=media_fingerprint(subtitle_path) if subtitle_path else "",
        model=model,
        target_language=target_language,
        whisper_model=whisper_model,
        source_language=source_language,
        mux=form.get("mux") == "on",
        burn=form.get("burn") == "on",
        subtitle_position=subtitle_position,
        subtitle_font_size=subtitle_font_size,
        subtitle_background=subtitle_background,
        subtitle_background_opacity=subtitle_background_opacity,
        dub=form.get("dub") == "on",
        dub_provider=dub_provider,
        dub_voice=dub_voice,
        dub_mode=dub_mode,
        original_volume=original_volume,
        dub_volume=dub_volume,
        background_volume=background_volume,
    )
    job = Job(
        id=job_id,
        media_path=media_path,
        subtitle_path=subtitle_path,
        output_dir=cache_root / "media" / fingerprint / cache_key,
        api_key=form["api_key"],
        base_url=base_url,
        model=model,
        target_language=target_language,
        whisper_model=whisper_model,
        batch_id=batch_id,
        position=position,
        total=total,
        source_language=source_language,
        mux=form.get("mux") == "on",
        burn=form.get("burn") == "on",
        subtitle_position=subtitle_position,
        subtitle_font_size=subtitle_font_size,
        subtitle_background=subtitle_background,
        subtitle_background_opacity=subtitle_background_opacity,
        dub=form.get("dub") == "on",
        dub_provider=dub_provider,
        dub_voice=dub_voice,
        dub_mode=dub_mode,
        original_volume=original_volume,
        dub_volume=dub_volume,
        background_volume=background_volume,
    )
    store.add(job)
    return job


def media_fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()[:24]


def pipeline_cache_key(**values: object) -> str:
    payload = json.dumps(values, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def content_disposition_for_download(filename: str) -> str:
    suffix = Path(filename).suffix
    ascii_fallback = f"download{suffix}" if suffix else "download"
    encoded = quote(filename, safe="")
    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded}"


def export_chinese_video(video_path: Path, export_dir: Path = CHINESE_VIDEO_DIR) -> Path:
    export_dir.mkdir(parents=True, exist_ok=True)
    destination = export_dir / video_path.name
    shutil.copy2(video_path, destination)
    return destination


def batch_chinese_video_dir(job: Job, export_root: Optional[Path] = None) -> Path:
    export_root = export_root or CHINESE_VIDEO_DIR
    if not job.batch_id:
        return export_root
    return export_root / f"批次 {job.batch_id}"


def write_chinese_subtitle_text(translated_srt: Path) -> Path:
    text_path = translated_srt.with_suffix(".txt")
    blocks = parse_srt(translated_srt.read_text(encoding="utf-8-sig"))
    lines = []
    for block in blocks:
        for line in block.text.splitlines():
            line = line.strip()
            if line:
                lines.append(line)
    text_path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8")
    return text_path


def format_job_error(job: Job, exc: Exception) -> str:
    message = str(exc)
    network_markers = (
        "urlopen error",
        "Operation timed out",
        "nodename nor servname",
        "Cannot connect to host",
        "Temporary failure in name resolution",
    )
    is_network_error = any(marker in message for marker in network_markers)
    if is_network_error and job.stage == "translate":
        return f"DeepSeek 翻译网络失败：{message}。请检查梯子/DNS/API 连接后重试。"
    if is_network_error and (job.stage.startswith("dub") or "speech.platform.bing.com" in message):
        return f"Edge TTS 配音网络失败：{message}。请检查梯子/DNS 后重试。"
    return message


def refresh_downloadable_outputs(job: Job) -> None:
    stem = job.media_path.stem
    source_srt = job.output_dir / "source_srt" / f"{stem}.source.srt"
    translated_srt = job.output_dir / "zh_srt" / f"{stem}.{job.target_language}.srt"

    if source_srt.exists():
        job.outputs.setdefault("source", str(source_srt))
    if translated_srt.exists():
        job.outputs.setdefault("translated", str(translated_srt))
        text_path = translated_srt.with_suffix(".txt")
        if not text_path.exists():
            text_path = write_chinese_subtitle_text(translated_srt)
        job.outputs.setdefault("translated_txt", str(text_path))


def run_job(job: Job) -> None:
    try:
        if job.cancel_requested:
            return
        job.status = "running"
        job.set_progress(1, "queued", "任务已开始")
        translator = ChatCompletionsTranslator(
            api_key=job.api_key,
            model=job.model,
            base_url=job.base_url,
            progress_callback=lambda done, total: job.set_progress(
                65 + int((done / total) * 20) if total else 65,
                "translate",
                f"正在翻译字幕 {done}/{total}",
            ),
        )
        source_subtitle = job.subtitle_path
        paths = process_file_with_translator(
            job.media_path,
            PipelineOptions(
                output_dir=job.output_dir,
                target_language=job.target_language,
                model_size=job.whisper_model,
            source_language=job.source_language,
            external_subtitle=source_subtitle,
                mux=job.mux,
                burn=job.burn,
                subtitle_position=job.subtitle_position,
                subtitle_font_size=job.subtitle_font_size,
                subtitle_background=job.subtitle_background,
                subtitle_background_opacity=job.subtitle_background_opacity,
                dub=job.dub,
                dub_provider=job.dub_provider,
                dub_voice=job.dub_voice,
                dub_mode=job.dub_mode,
                original_volume=job.original_volume,
                dub_volume=job.dub_volume,
                background_volume=job.background_volume,
                overwrite=False,
            ),
            translator,
            progress_callback=job.set_progress,
        )
        if job.cancel_requested:
            return
        outputs = {
            "source": str(paths.source_srt),
            "translated": str(paths.translated_srt),
            "translated_txt": str(write_chinese_subtitle_text(paths.translated_srt)),
        }
        export_dir = batch_chinese_video_dir(job)
        if job.mux:
            outputs["muxed"] = str(export_chinese_video(paths.muxed_video, export_dir))
        if job.burn and not job.dub:
            outputs["burned"] = str(export_chinese_video(paths.burned_video, export_dir))
        if job.dub:
            outputs["dubbed_audio"] = str(paths.dubbed_audio)
            dubbed_video = paths.dubbed_burned_video if job.burn else paths.dubbed_video
            outputs["dubbed"] = str(export_chinese_video(dubbed_video, export_dir))
        job.outputs = outputs
        job.progress = 100
        job.stage = "completed"
        job.set_status("completed", "完成，可以下载结果")
    except Exception as exc:
        if job.cancel_requested:
            return
        job.stage = "failed"
        job.set_status("failed", format_job_error(job, exc))


class SubtitleRequestHandler(BaseHTTPRequestHandler):
    store = JobStore(WORKSPACE_DIR)

    def do_HEAD(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/" or parsed.path.startswith("/static/"):
            self.send_response(HTTPStatus.OK)
            self.end_headers()
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self._send_static("index.html")
        elif parsed.path.startswith("/static/"):
            self._send_static(parsed.path.removeprefix("/static/"))
        elif parsed.path == "/api/jobs":
            self._send_json([job.to_public_dict() for job in self.store.all()])
        elif parsed.path.startswith("/api/jobs/") and parsed.path.endswith("/download"):
            self._send_download(parsed)
        elif parsed.path.startswith("/api/jobs/"):
            self._send_job(parsed.path.split("/")[3])
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/api/jobs/") and parsed.path.endswith("/cancel"):
            self._cancel_job(parsed.path.split("/")[3])
            return
        if parsed.path.startswith("/api/jobs/") and parsed.path.endswith("/pause"):
            self._pause_job(parsed.path.split("/")[3])
            return
        if parsed.path.startswith("/api/jobs/") and parsed.path.endswith("/resume"):
            self._resume_job(parsed.path.split("/")[3])
            return
        if self.path != "/api/jobs":
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            form, media_paths, subtitle_path, batch_id, batch_dir = self._read_multipart()
            if not form.get("api_key", "").strip():
                raise ValueError("请填写 DeepSeek API Key")
            if not media_paths:
                raise ValueError("请上传视频或音频文件")
            total = len(media_paths)
            jobs = [
                create_job(
                    self.store,
                    media_path,
                    subtitle_path,
                    form,
                    batch_id=batch_id,
                    batch_dir=batch_dir,
                    position=index,
                    total=total,
                )
                for index, media_path in enumerate(media_paths, start=1)
            ]
            for job in jobs:
                self.store.enqueue(job, run_job)
            payload = [job.to_public_dict() for job in jobs]
            self._send_json(payload[0] if len(payload) == 1 else payload, HTTPStatus.CREATED)
        except Exception as exc:
            self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        if not parsed.path.startswith("/api/jobs/"):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        job = self.store.remove(parsed.path.split("/")[3])
        if job is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        job.request_cancel()
        self._send_json({"ok": True})

    def _read_multipart(self) -> tuple:
        ctype, pdict = cgi.parse_header(self.headers.get("content-type", ""))
        if ctype != "multipart/form-data":
            raise ValueError("Content-Type must be multipart/form-data")
        pdict["boundary"] = bytes(pdict["boundary"], "utf-8")
        form_data = cgi.FieldStorage(
            fp=self.rfile,
            headers=self.headers,
            environ={
                "REQUEST_METHOD": "POST",
                "CONTENT_TYPE": self.headers.get("content-type"),
            },
        )
        batch_id = create_batch_id()
        batch_dir = self.store.batch_dir(batch_id)
        job_upload_dir = batch_dir / "uploads"
        job_upload_dir.mkdir(parents=True, exist_ok=True)
        form: Dict[str, str] = {}
        media_paths = []
        subtitle_path = None
        for key in form_data.keys():
            item = form_data[key]
            items = item if isinstance(item, list) else [item]
            for item in items:
                if item.filename:
                    destination = job_upload_dir / Path(item.filename).name
                    with destination.open("wb") as target:
                        shutil.copyfileobj(item.file, target)
                    if key == "subtitle":
                        subtitle_path = destination
                    else:
                        media_paths.append(destination)
                else:
                    form[key] = item.value
        return form, media_paths, subtitle_path, batch_id, batch_dir

    def _send_job(self, job_id: str) -> None:
        job = self.store.get(job_id)
        if job is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        self._send_json(job.to_public_dict())

    def _cancel_job(self, job_id: str) -> None:
        job = self.store.get(job_id)
        if job is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        if job.status not in {"completed", "failed", "cancelled"}:
            job.request_cancel()
        self._send_json(job.to_public_dict())

    def _pause_job(self, job_id: str) -> None:
        job = self.store.get(job_id)
        if job is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        job.request_pause()
        self._send_json(job.to_public_dict())

    def _resume_job(self, job_id: str) -> None:
        job = self.store.get(job_id)
        if job is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        was_resumable = job.status in {"paused", "cancelled", "failed"}
        job.request_resume()
        if was_resumable:
            self.store.enqueue(job, run_job)
        self._send_json(job.to_public_dict())

    def _send_download(self, parsed) -> None:
        job_id = parsed.path.split("/")[3]
        kind = parse_qs(parsed.query).get("kind", ["translated"])[0]
        job = self.store.get(job_id)
        if job is not None:
            refresh_downloadable_outputs(job)
        if job is None or kind not in job.outputs:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        path = Path(job.outputs[kind])
        if not path.exists():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mimetypes.guess_type(path.name)[0] or "application/octet-stream")
        self.send_header("Content-Disposition", content_disposition_for_download(path.name))
        self.send_header("Content-Length", str(path.stat().st_size))
        self.end_headers()
        with path.open("rb") as source:
            shutil.copyfileobj(source, self.wfile)

    def _send_static(self, filename: str) -> None:
        path = (STATIC_DIR / filename).resolve()
        if not str(path).startswith(str(STATIC_DIR.resolve())) or not path.exists():
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(path.stat().st_size))
        self.end_headers()
        with path.open("rb") as source:
            shutil.copyfileobj(source, self.wfile)

    def _send_json(self, payload, status=HTTPStatus.OK) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args) -> None:
        print(f"[web] {self.address_string()} - {format % args}")


def run(host: str = "127.0.0.1", port: int = 8787) -> None:
    server = ThreadingHTTPServer((host, port), SubtitleRequestHandler)
    print(f"Subtitle Pipeline web UI: http://{host}:{port}")
    server.serve_forever()
