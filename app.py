"""
豆包 AI 图片优化工具 - 主应用
基于 Seedream 图片生成模型的高清修复/美化
"""

import os
import json
import logging
import asyncio
import time
from datetime import datetime
from pathlib import Path
from typing import Optional
from contextlib import asynccontextmanager

from fastapi import FastAPI, File, UploadFile, HTTPException
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse
from pydantic import BaseModel
import uvicorn

from doubao_client import DoubaoClient
from image_processor import get_all_images, is_supported_image, get_image_format, enhance_image

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 配置
# ---------------------------------------------------------------------------
CONFIG_FILE = Path("config.json")
DEFAULT_CONFIG = {
    "api_key": "",
    "api_base": "https://ark.cn-beijing.volces.com/api/v3",
    "vision_model": "",          # 视觉分析模型（分析原图），留空=用 doubao-vision-pro-32k
    "generation_model": "",      # 生成模型/Endpoint ID，留空=用 vision_model
    "source_folder": "",
    "output_folder": "",
    "keywords": "",
    "negative_prompt": "模糊, 噪点, 变形, 水印",
    "mode": "enhance",   # enhance=图像增强(流程图/表格)  generate=Seedream文生图(照片)
    "image_size": "2k",
    "use_vision_analysis": False,
}


def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r") as f:
                return {**DEFAULT_CONFIG, **json.load(f)}
        except Exception:
            pass
    return dict(DEFAULT_CONFIG)


def save_config(cfg: dict):
    with open(CONFIG_FILE, "w") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------------------
# 状态
# ---------------------------------------------------------------------------
class TaskState:
    def __init__(self):
        self.reset()

    def reset(self):
        self.running = False
        self.total = 0
        self.current = 0
        self.current_file = ""
        self.success_count = 0
        self.fail_count = 0
        self.start_time: Optional[float] = None
        self.elapsed = 0.0
        self.logs: list[dict] = []
        self.cancel_requested = False
        self.finished = False

    def freeze_elapsed(self):
        if self.start_time:
            self.elapsed = time.time() - self.start_time

    def to_dict(self):
        elapsed = self.elapsed
        if self.running and self.start_time:
            elapsed = time.time() - self.start_time
        return {
            "running": self.running,
            "total": self.total,
            "current": self.current,
            "current_file": self.current_file,
            "success_count": self.success_count,
            "fail_count": self.fail_count,
            "progress": round(self.current / self.total * 100, 1) if self.total > 0 else 0,
            "elapsed": round(elapsed, 1),
            "logs": self.logs[-100:],
            "finished": self.finished,
        }


task_state = TaskState()
config = load_config()
doubao_client: Optional[DoubaoClient] = None


def get_client() -> DoubaoClient:
    global doubao_client
    if not config.get("api_key"):
        raise HTTPException(status_code=400, detail="请先配置 API Key")
    if doubao_client is None:
        doubao_client = DoubaoClient(
            api_key=config["api_key"],
            api_base=config.get("api_base", DEFAULT_CONFIG["api_base"]),
            vision_model=config.get("vision_model", "") or None,
            chat_model="",
        )
    return doubao_client


def reset_client():
    global doubao_client
    if doubao_client:
        asyncio.create_task(doubao_client.close())
        doubao_client = None


def add_log(level: str, message: str, file: str = ""):
    task_state.logs.append({
        "time": datetime.now().strftime("%H:%M:%S"),
        "level": level,
        "message": message,
        "file": file,
    })
    getattr(logger, level.lower(), logger.info)(f"[{level}] {message}")


# ---------------------------------------------------------------------------
# FastAPI
# ---------------------------------------------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    if doubao_client:
        await doubao_client.close()


app = FastAPI(title="Doubao Seedream Image Optimizer", version="2.0.0", lifespan=lifespan)

STATIC_DIR = Path(__file__).parent / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")


# ---- 路径辅助 ---- #

PROJECT_ROOT = Path(__file__).parent.resolve()


def resolve_path(user_path: str) -> Path:
    p = Path(user_path)
    if p.exists():
        return p.resolve()
    p2 = PROJECT_ROOT / user_path
    if p2.exists():
        return p2.resolve()
    cleaned = user_path.strip('"\' ')
    if cleaned != user_path:
        return resolve_path(cleaned)
    return p


# ---------------------------------------------------------------------------
# API: 配置
# ---------------------------------------------------------------------------

class ConfigUpdate(BaseModel):
    api_key: Optional[str] = None
    api_base: Optional[str] = None
    vision_model: Optional[str] = None
    generation_model: Optional[str] = None
    source_folder: Optional[str] = None
    output_folder: Optional[str] = None
    keywords: Optional[str] = None
    negative_prompt: Optional[str] = None
    mode: Optional[str] = None
    image_size: Optional[str] = None
    use_vision_analysis: Optional[bool] = None


@app.get("/api/config")
async def get_config():
    cfg = dict(config)
    key = cfg.get("api_key", "")
    if len(key) > 8:
        cfg["api_key"] = key[:4] + "****" + key[-4:]
    elif key:
        cfg["api_key"] = "****"
    return cfg


@app.post("/api/config")
async def update_config(update: ConfigUpdate):
    global config
    changed_fields = set()
    for key, val in update.model_dump(exclude_none=True).items():
        if key in config and config[key] != val:
            config[key] = val
            changed_fields.add(key)

    if changed_fields:
        save_config(config)
        api_keys = {"api_key", "api_base", "vision_model", "generation_model"}
        if changed_fields & api_keys:
            reset_client()
        add_log("INFO", f"配置已更新")
    return {"status": "ok", "message": "配置已保存"}


# ---- 知识库 & 技能 ---- #

KNOWLEDGE_DIR = Path(__file__).parent / "knowledge"
SKILLS_DIR = Path(__file__).parent / "skills"


@app.get("/api/knowledge")
async def list_knowledge():
    KNOWLEDGE_DIR.mkdir(exist_ok=True)
    files = []
    for f in sorted(KNOWLEDGE_DIR.iterdir()):
        if f.is_file():
            files.append({"name": f.name, "size": f.stat().st_size,
                          "mtime": datetime.fromtimestamp(f.stat().st_mtime).isoformat()})
    return files


@app.post("/api/knowledge/upload")
async def upload_knowledge(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(400, "文件名不能为空")
    KNOWLEDGE_DIR.mkdir(exist_ok=True)
    content = await file.read()
    if file.filename.endswith((".txt", ".md", ".json", ".yaml", ".yml", ".csv")):
        (KNOWLEDGE_DIR / file.filename).write_bytes(content)
        add_log("INFO", f"知识库已上传: {file.filename}")
        return {"status": "ok", "name": file.filename, "size": len(content)}
    raise HTTPException(400, "仅支持 .txt, .md, .json, .yaml, .yml, .csv")


@app.delete("/api/knowledge/{name}")
async def delete_knowledge(name: str):
    fp = KNOWLEDGE_DIR / name
    if fp.exists() and fp.is_file():
        fp.unlink()
        return {"status": "ok"}
    raise HTTPException(404, "文件不存在")


@app.get("/api/skills")
async def list_skills():
    SKILLS_DIR.mkdir(exist_ok=True)
    files = []
    for f in sorted(SKILLS_DIR.iterdir()):
        if f.is_file():
            files.append({"name": f.name, "size": f.stat().st_size,
                          "mtime": datetime.fromtimestamp(f.stat().st_mtime).isoformat()})
    return files


@app.post("/api/skills/upload")
async def upload_skill(file: UploadFile = File(...)):
    if not file.filename:
        raise HTTPException(400, "文件名不能为空")
    SKILLS_DIR.mkdir(exist_ok=True)
    content = await file.read()
    if file.filename.endswith((".txt", ".md", ".py", ".json")):
        (SKILLS_DIR / file.filename).write_bytes(content)
        add_log("INFO", f"技能已上传: {file.filename}")
        return {"status": "ok", "name": file.filename, "size": len(content)}
    raise HTTPException(400, "仅支持 .txt, .md, .py, .json")


@app.delete("/api/skills/{name}")
async def delete_skill(name: str):
    fp = SKILLS_DIR / name
    if fp.exists() and fp.is_file():
        fp.unlink()
        return {"status": "ok"}
    raise HTTPException(404, "文件不存在")


# ---- 预览 ---- #

@app.get("/api/preview")
async def preview_images():
    source = config.get("source_folder", "")
    if not source:
        raise HTTPException(400, "请先配置源文件夹路径")

    src = resolve_path(source)
    if not src.exists() or not src.is_dir():
        raise HTTPException(400, f"源文件夹不存在: {src}")

    imgs = get_all_images(str(src))
    result = [{"name": Path(p).name, "path": str(p), "size": Path(p).stat().st_size}
              for p in imgs]
    return {"images": result, "total": len(result), "source": str(src)}


# ---- 优化任务 ---- #

@app.post("/api/optimize/start")
async def start_optimize():
    if task_state.running:
        raise HTTPException(400, "任务正在进行中")

    source = config.get("source_folder", "")
    output = config.get("output_folder", "")
    if not source:
        raise HTTPException(400, "请先配置源文件夹路径")
    if not output:
        raise HTTPException(400, "请先配置输出文件夹路径")

    src = resolve_path(source)
    if not src.exists() or not src.is_dir():
        raise HTTPException(400, f"源文件夹不存在: {src}")

    out = resolve_path(output)
    out.mkdir(parents=True, exist_ok=True)

    imgs = get_all_images(str(src))
    if not imgs:
        raise HTTPException(400, f"源文件夹中没有支持的图片: {src}")

    task_state.reset()
    task_state.total = len(imgs)
    task_state.running = True
    task_state.start_time = time.time()

    gen_model = config.get("generation_model", "")
    if not gen_model:
        raise HTTPException(400, "请先配置 Generation Model / Endpoint ID")

    add_log("INFO", f"开始优化任务，共 {len(imgs)} 张图片")
    add_log("INFO", f"源文件夹: {src}")
    add_log("INFO", f"输出文件夹: {out}")
    add_log("INFO", f"生成模型: {gen_model}")
    if config.get("keywords"):
        add_log("INFO", f"优化关键词: {config['keywords']}")

    mode = config.get("mode", "enhance")
    mode_labels = {"enhance": "图像增强(保留原内容)", "generate": "Seedream AI 生成", "custom": "自定义 Prompt"}
    add_log("INFO", f"处理模式: {mode_labels.get(mode, mode)}")

    asyncio.create_task(_run_optimization(imgs, str(src), str(out), gen_model, mode))
    return {"status": "started", "total": len(imgs)}


@app.post("/api/optimize/cancel")
async def cancel_optimize():
    task_state.cancel_requested = True
    add_log("WARN", "用户请求取消任务")
    return {"status": "cancelling"}


@app.get("/api/optimize/status")
async def get_optimize_status():
    return task_state.to_dict()


async def _run_optimization(images: list[str], source: str, output: str, gen_model: str, mode: str):
    """后台执行：按 mode 分支处理"""
    try:
        client = get_client() if mode in ("generate", "custom") else None
        keywords = config.get("keywords", "")
        image_size = config.get("image_size", "2k")
        quality = config.get("quality", 92)
        know_ctx = await _load_texts(KNOWLEDGE_DIR)
        skill_ctx = await _load_texts(SKILLS_DIR)

        for idx, img_path in enumerate(images):
            if task_state.cancel_requested:
                add_log("WARN", "任务已被取消")
                break

            rel = Path(img_path).name
            task_state.current = idx + 1
            task_state.current_file = rel
            add_log("INFO", f"[{idx+1}/{len(images)}] {rel}")

            try:
                out_rel = Path(img_path).relative_to(source)
                out_path = Path(output) / out_rel

                if mode == "custom":
                    # === Custom 模式：用户的 prompt 原封不动传给 Seedream === #
                    if not keywords:
                        raise RuntimeError("Custom 模式必须填写提示词")
                    add_log("INFO", f"  执行自定义 prompt...", file=rel)
                    gen_data = await client.generate_image(
                        prompt=keywords,
                        model=gen_model,
                        size=image_size,
                    )
                    out_path = out_path.with_suffix(".png")
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_bytes(gen_data)

                elif mode == "generate":
                    # === Generate 模式：固定前缀 + 用户关键词 === #
                    prompt_parts = [f"请根据以下要求生成一张高质量图片（参考原图：{rel}）"]
                    if keywords:
                        prompt_parts.append(f"风格要求: {keywords}")
                    if know_ctx:
                        prompt_parts.append(f"参考知识: {know_ctx[:500]}")
                    if skill_ctx:
                        prompt_parts.append(f"处理指令: {skill_ctx[:500]}")

                    add_log("INFO", f"  正在生成...", file=rel)
                    gen_data = await client.generate_image(
                        prompt="\n".join(prompt_parts),
                        model=gen_model,
                        size=image_size,
                    )
                    out_path = out_path.with_suffix(".png")
                    out_path.parent.mkdir(parents=True, exist_ok=True)
                    out_path.write_bytes(gen_data)

                else:
                    # === Enhance 模式：PIL 增强，保留原内容 === #
                    add_log("INFO", f"  正在增强...", file=rel)
                    result = enhance_image(
                        input_path=img_path,
                        output_path=str(out_path),
                        keywords=keywords,
                        quality=quality,
                    )
                    if not result["success"]:
                        raise RuntimeError(result.get("error", "增强失败"))

                orig_size = Path(img_path).stat().st_size
                new_size = out_path.stat().st_size
                task_state.success_count += 1
                add_log("SUCCESS",
                    f"  ✓ {out_path.name} ({orig_size//1024}KB → {new_size//1024}KB)",
                    file=rel)

            except Exception as e:
                task_state.fail_count += 1
                add_log("ERROR", f"  ✗ {e}", file=rel)
                logger.exception(f"处理失败: {img_path}")

            await asyncio.sleep(2 if mode in ("generate", "custom") else 0.3)

    except Exception as e:
        add_log("ERROR", f"任务异常: {e}")
        logger.exception("优化任务异常")
    finally:
        task_state.running = False
        task_state.finished = True
        task_state.freeze_elapsed()
        add_log("INFO",
            f"完成！成功 {task_state.success_count} / 失败 {task_state.fail_count} "
            f"耗时 {task_state.elapsed:.1f}秒"
        )


async def _load_texts(directory: Path) -> str:
    parts = []
    if directory.exists():
        for f in sorted(directory.iterdir()):
            if f.is_file() and f.suffix in (".txt", ".md", ".json", ".yaml", ".yml", ".py"):
                try:
                    parts.append(f.read_text(encoding="utf-8"))
                except Exception:
                    pass
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------
@app.get("/")
async def root():
    idx = STATIC_DIR / "index.html"
    if idx.exists():
        return HTMLResponse(idx.read_text(encoding="utf-8"))
    return {"message": "前端页面未找到"}


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    print(f"🚀 启动 http://localhost:{port}")
    uvicorn.run("app:app", host="0.0.0.0", port=port, log_level="info")
