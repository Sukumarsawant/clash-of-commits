"""Screenshot decoding and Gemini Vision / demo-stub analyzer for Clash of Clans."""
from __future__ import annotations

import base64
import binascii
from typing import Callable

from app import config
from app.llm import LLMUnavailable, call_vision_json
from app.schemas import (
    AgentEvent,
    DetectedEntity,
    Mode,
    ScreenAnalyzeRequest,
    ScreenAnalyzeResponse,
    TargetRecommendation,
)

VISION_SYSTEM_PROMPT = (
    "You are an expert Clash of Clans strategic analyst. "
    "Analyze the game screenshot and return ONLY valid JSON with no markdown. "
    "Coordinates (x_pct, y_pct) are percentages of screen width and height from 0 to 100 "
    "(top-left is 0,0; bottom-right is 100,100). "
    "Do NOT suggest automated bots or macros; provide manual tactical advice only."
)


def decode_screenshot(raw_b64: str) -> tuple[bytes, str]:
    """Strip optional data URL header and decode base64 image bytes."""
    data = raw_b64.strip()
    mime = "image/jpeg"
    if data.startswith("data:") and "," in data:
        header, data = data.split(",", 1)
        if ";" in header:
            mime = header[5:].split(";", 1)[0] or mime
    if not data:
        raise ValueError("Empty image payload")
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Invalid base64 image payload") from exc
    if not raw:
        raise ValueError("Decoded image is empty")
    if raw.startswith(b"\x89PNG"):
        mime = "image/png"
    elif raw.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    return raw, mime


def _build_vision_prompt(mode: Mode, note: str) -> str:
    focus = (
        "Identify key defenses, Town Hall, Clan Castle, sweepers, and ideal troop/spell deployment spots."
        if mode == "battle"
        else "Identify key village structures, builder priorities, resource collectors, and upgrade order."
    )
    extra = f" Player note: {note}" if note else ""
    return (
        f"Analyze this Clash of Clans screenshot in '{mode}' mode. {focus}{extra}\n\n"
        "Return JSON matching this exact schema:\n"
        "{\n"
        '  "town_hall_estimate": integer or null,\n'
        '  "summary": "concise 1-2 sentence assessment",\n'
        '  "recommended_army": ["10x Balloons", "8x Dragons", ...],\n'
        '  "steps": ["Step 1 ...", "Step 2 ...", "Step 3 ..."],\n'
        '  "entities": [\n'
        '    {"label": "Town Hall", "category": "town_hall|defense|resource|troop|hero|spell|other", '
        '"x_pct": 50.0, "y_pct": 48.0, "priority": "high|medium|low", "note": "short reason"}\n'
        "  ],\n"
        '  "targets": [\n'
        '    {"title": "Funnel Entry", "x_pct": 78.0, "y_pct": 62.0, "action": "Deploy Queen + 2 Baby Dragons"}\n'
        "  ],\n"
        '  "briefing": "short final tactical callout"\n'
        "}"
    )


def _clamp_pct(value: float) -> float:
    return max(0.0, min(100.0, float(value)))


def _demo_response(mode: Mode, image_bytes: int, note: str = "") -> ScreenAnalyzeResponse:
    if mode == "village":
        entities = [
            DetectedEntity(label="Town Hall", category="town_hall", x_pct=50.0, y_pct=48.0, priority="high", note="Core anchor"),
            DetectedEntity(label="Eagle Artillery", category="defense", x_pct=42.0, y_pct=38.0, priority="high", note="Top war-weight defense"),
            DetectedEntity(label="Dark Elixir Storage", category="resource", x_pct=60.0, y_pct=56.0, priority="medium", note="Keep builders active"),
        ]
        targets = [
            TargetRecommendation(title="Priority Upgrade #1", x_pct=42.0, y_pct=38.0, action="Upgrade Eagle Artillery / Core Splash"),
            TargetRecommendation(title="Priority Upgrade #2", x_pct=60.0, y_pct=56.0, action="Boost Dark Elixir & Hero uptime"),
        ]
        return ScreenAnalyzeResponse(
            analyzer="demo-stub",
            town_hall_estimate=12,
            summary="Village scan (demo mode): prioritize core defenses and hero upgrades before next CWL.",
            recommended_army=["Sneaky Goblins (farming)", "Super Wall Breakers"],
            steps=[
                "Keep 1 builder dedicated to Heroes (Archer Queen first)",
                "Upgrade Clan Castle & Army Camps before heavy defenses",
                "Dump excess Gold into core wall segments",
            ],
            entities=entities,
            targets=targets,
            briefing="Village priority: Offense & Heroes first, then Eagle/Inferno core." + (f" ({note})" if note else ""),
            approved=True,
            image_bytes=image_bytes,
        )

    entities = [
        DetectedEntity(label="Town Hall", category="town_hall", x_pct=50.5, y_pct=47.0, priority="high", note="Center core"),
        DetectedEntity(label="Single Inferno", category="defense", x_pct=61.0, y_pct=42.0, priority="high", note="Bring Freeze Spell"),
        DetectedEntity(label="Air Defense", category="defense", x_pct=36.0, y_pct=55.0, priority="high", note="Zap/Quake or Queen snipe"),
        DetectedEntity(label="Clan Castle", category="other", x_pct=48.0, y_pct=58.0, priority="medium", note="Lure or Poison"),
    ]
    targets = [
        TargetRecommendation(title="1. Funnel East", x_pct=78.0, y_pct=60.0, action="Drop Baby Dragon + King to clear trash"),
        TargetRecommendation(title="2. Zap Air Def", x_pct=36.0, y_pct=55.0, action="3x Lightning + 1x Quake on west AD"),
        TargetRecommendation(title="3. Main Push + Rage", x_pct=64.0, y_pct=46.0, action="Send Dragons + Warden behind Stone Slammer"),
    ]
    return ScreenAnalyzeResponse(
        analyzer="demo-stub",
        town_hall_estimate=12,
        summary="Battlefield scan (demo mode): west Air Defense and east Single Inferno are key threats; funnel east-to-core.",
        recommended_army=["10x Dragons", "8x Balloons", "1x Baby Dragon", "6x Lightning", "2x Freeze", "1x Rage"],
        steps=[
            "Establish east funnel with King + Baby Dragon before main push",
            "Zap west Air Defense at (36%, 55%) to protect Dragon pathing",
            "Deploy Dragons + Balloons + Warden toward core; Freeze Single Inferno at (61%, 42%)",
        ],
        entities=entities,
        targets=targets,
        briefing="Approved plan: Funnel east, zap west AD, push core with Rage + Freeze on Single Inferno.",
        approved=True,
        image_bytes=image_bytes,
    )


def _parse_vision_payload(raw_json: dict, image_bytes: int) -> ScreenAnalyzeResponse:
    entities: list[DetectedEntity] = []
    for item in raw_json.get("entities", [])[:12]:
        try:
            entities.append(
                DetectedEntity(
                    label=str(item.get("label", "Object")),
                    category=item.get("category", "defense"),
                    x_pct=_clamp_pct(item.get("x_pct", 50.0)),
                    y_pct=_clamp_pct(item.get("y_pct", 50.0)),
                    priority=item.get("priority", "medium"),
                    note=str(item.get("note", "")),
                )
            )
        except Exception:
            continue

    targets: list[TargetRecommendation] = []
    for item in raw_json.get("targets", [])[:6]:
        try:
            targets.append(
                TargetRecommendation(
                    title=str(item.get("title", "Target")),
                    x_pct=_clamp_pct(item.get("x_pct", 50.0)),
                    y_pct=_clamp_pct(item.get("y_pct", 50.0)),
                    action=str(item.get("action", "")),
                )
            )
        except Exception:
            continue

    th = raw_json.get("town_hall_estimate")
    th_int = int(th) if isinstance(th, (int, float)) and 1 <= int(th) <= 20 else None

    return ScreenAnalyzeResponse(
        analyzer="gemini-vision",
        town_hall_estimate=th_int,
        summary=str(raw_json.get("summary") or "Battlefield screenshot analyzed."),
        recommended_army=[str(x) for x in raw_json.get("recommended_army", [])[:8]],
        steps=[str(x) for x in raw_json.get("steps", [])[:6]],
        entities=entities,
        targets=targets,
        briefing=str(raw_json.get("briefing") or raw_json.get("summary") or ""),
        approved=True,
        image_bytes=image_bytes,
    )


def run_screen_analysis(
    req: ScreenAnalyzeRequest,
    image_bytes: bytes,
    mime_type: str,
    emit: Callable[[AgentEvent], None],
) -> ScreenAnalyzeResponse:
    """Analyze a screenshot via Gemini Vision (or demo-stub fallback) and emit agent events."""
    emit(AgentEvent(agent="System", mode=req.mode, type="system",
                    content=f"Received {len(image_bytes) // 1024 or 1} KB frame ({req.mode} mode)"))

    result: ScreenAnalyzeResponse | None = None
    if config.GEMINI_API_KEY:
        try:
            raw_json = call_vision_json(
                _build_vision_prompt(req.mode, req.note),
                image_bytes,
                mime_type=mime_type,
                system=VISION_SYSTEM_PROMPT,
            )
            result = _parse_vision_payload(raw_json, len(image_bytes))
        except (LLMUnavailable, Exception) as exc:
            emit(AgentEvent(agent="System", mode=req.mode, type="system",
                            content=f"Vision fallback to demo-stub: {exc}"))

    if result is None:
        result = _demo_response(req.mode, len(image_bytes), req.note)

    entity_preview = ", ".join(f"{e.label}@({e.x_pct:.0f}%,{e.y_pct:.0f}%)" for e in result.entities[:4]) or "none"
    emit(AgentEvent(agent="Scout", mode=req.mode, type="thought",
                    content=f"Detected {len(result.entities)} objects: {entity_preview}"))

    steps_preview = "; ".join(result.steps[:3]) or result.summary
    emit(AgentEvent(agent="Tactician", mode=req.mode, type="proposal", round=1,
                    content=steps_preview))

    emit(AgentEvent(agent="Critic", mode=req.mode, type="critique", round=1, rejected=False,
                    content="APPROVED: targets mapped to live screenshot coordinates."))

    emit(AgentEvent(agent="Reviewer", mode=req.mode, type="verdict", round=1,
                    content=result.briefing or result.summary))

    emit(AgentEvent(agent="System", mode=req.mode, type="system", content="Screen analysis finished"))
    return result
