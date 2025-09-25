# routers/calendar.py
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from datetime import date
import calendar as pycal
from data.kanban_calendar_data import PROJECTS

router = APIRouter(prefix="/calendar", tags=["calendar"])
templates = Jinja2Templates(directory="templates")

@router.get("/view", response_class=HTMLResponse)
async def calendar_view(request: Request, year: int, month: int):
    d = date(year, month, 1)
    cal = pycal.Calendar(firstweekday=6)  # Sunday
    weeks = cal.monthdatescalendar(year, month)

    day_projects = {}
    for w in weeks:
        for day in w:
            day_projects[day.isoformat()] = [p for p in PROJECTS if p["start"] <= day <= p["end"]]

    return templates.TemplateResponse(
        "_calendar.html",
        {"request": request, "display_date": d, "weeks": weeks, "day_projects": day_projects},
    )
