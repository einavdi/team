# routers/kanban.py
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from data.kanban_calendar_data import KANBAN

router = APIRouter(prefix="/kanban", tags=["kanban"])
templates = Jinja2Templates(directory="templates")

@router.get("/view", response_class=HTMLResponse)
async def kanban_view(request: Request):
    return templates.TemplateResponse("_kanban.html", {"request": request, "kanban": KANBAN})

@router.post("/move")
async def kanban_move(payload: dict):
    src = payload.get("source")
    tgt = payload.get("target")
    ordered = payload.get("ordered_ids", [])

    # build id->task map
    all_tasks = {t["id"]: t for col in KANBAN.values() for t in col}

    # update target order
    KANBAN[tgt] = [all_tasks[i] for i in ordered if i in all_tasks]

    # remove from source if moved across columns
    if src != tgt:
        KANBAN[src] = [t for t in KANBAN[src] if t["id"] not in ordered]

    return {"ok": True}
