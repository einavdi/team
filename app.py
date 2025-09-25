# -*- coding: utf-8 -*-
# app.py

# ============
# Imports
# ============
import os
from datetime import datetime, date, timedelta
from pathlib import Path
from typing import List, Optional, Tuple, Dict, Set

import smtplib
from email.message import EmailMessage

from fastapi import FastAPI, Request, Form, Depends, Query
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from models import Base, engine, SessionLocal, Team, TeamMember, Management, Task, Update
from routers.kanban import router as kanban_router
from routers.calendar import router as calendar_router


# ============
# Consts
# ============
# סטטוסים להצגה (עברית) + ערכים קנוניים (אנגלית)
STATUS_CHOICES: List[Tuple[str, str]] = [
    ("Open", "תכנון"),
    ("In Progress", "בתהליך"),
    ("Blocked", "תקוע"),
    ("Done", "הסתיים"),
]
ENG_ALLOWED: Set[str] = {"Open", "In Progress", "Blocked", "Done"}
HEB2ENG: Dict[str, str] = {
    "תכנון": "Open", "פתוח": "Open",
    "בתהליך": "In Progress",
    "תקוע": "Blocked", "בהמתנה": "Blocked",
    "הושלם": "Done", "הסתיים": "Done",
}

PRIORITIES = ["נמוכה", "בינונית", "גבוהה", "קריטית"]

TEAM_BUCKETS: Dict[str, Set[str]] = {
    "הנהלה": {"הנהלה"},
    "תשתיתי": {"תשתית", "תשתיתי", "תשתיות"},
    "אפליקטיבי": {"אפליקטיבי"},
    "SOC": {"SOC", "SOC / אנליסטים", "SOC/אנליסטים", "אנליסטים"},
}

TEAM_COLORS: Dict[str, str] = {
    "תשתיות": "#6f42c1",
    "אפליקטיבי": "#17a2b8",
    "SOC / אנליסטים": "#e83e8c",
}


# ============
# App & IO
# ============
app = FastAPI(title="Team Portal")
BASE_DIR = Path(__file__).parent
app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
Base.metadata.create_all(bind=engine)   # יצירת סכימה


# ============
# DB utils
# ============
def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ============
# Normalizers
# ============
def normalize_status(s: Optional[str]) -> str:
    """עברית/אנגלית -> אנגלית קנונית."""
    if not s:
        return "Open"
    s = s.strip()
    if s in ENG_ALLOWED:
        return s
    if s in HEB2ENG:
        return HEB2ENG[s]
    sl = s.lower().replace(" ", "")
    if sl in {"open", ""}:
        return "Open"
    if sl in {"inprogress", "progress"}:
        return "In Progress"
    if sl in {"blocked", "hold", "waiting"}:
        return "Blocked"
    if sl in {"done", "complete", "completed", "closed"}:
        return "Done"
    return "Open"


def normalize_bucket(team_name: Optional[str]) -> Optional[str]:
    if not team_name:
        return None
    t = team_name.strip()
    for bucket, aliases in TEAM_BUCKETS.items():
        if t in aliases:
            return bucket
    return None


# ============
# Sync helpers
# ============
def sync_management_as_members(db: Session) -> None:
    """דואג שפרטי ההנהלה קיימים גם כ־TeamMember."""
    mgmt_team = db.query(Team).filter(Team.name == "הנהלה").first()
    if not mgmt_team:
        mgmt_team = Team(name="הנהלה")
        db.add(mgmt_team)
        db.commit()
        db.refresh(mgmt_team)

    existing = {m.email for m in db.query(TeamMember).all() if m.email}
    for mgr in db.query(Management).all():
        if mgr.email and mgr.email not in existing:
            db.add(TeamMember(full_name=mgr.full_name, email=mgr.email, team_id=mgmt_team.id))
    db.commit()


def sync_management_and_leads_as_members(db: Session) -> None:
    """הנהלה + ראשי צוותים כחברי צוות 'הנהלה' (לצורך שיוכים/התראות)."""
    mgmt_team = db.query(Team).filter(Team.name == "הנהלה").first()
    if not mgmt_team:
        mgmt_team = Team(name="הנהלה")
        db.add(mgmt_team)
        db.commit()
        db.refresh(mgmt_team)

    existing = {m.email for m in db.query(TeamMember).all() if m.email}

    for mgr in db.query(Management).all():
        if mgr.email and mgr.email not in existing:
            db.add(TeamMember(full_name=mgr.full_name, email=mgr.email, team_id=mgmt_team.id))

    for t in db.query(Team).all():
        if t.lead_email and t.lead_email not in existing:
            db.add(TeamMember(full_name=t.lead_name, email=t.lead_email, team_id=mgmt_team.id))

    db.commit()


def get_allowed_creators(db: Session) -> List[Tuple[str, str]]:
    """מורשים ליצור משימות: הנהלה + ראשי צוותים (unique)."""
    creators = [(m.full_name, m.email) for m in db.query(Management).all()]
    creators += [(t.lead_name, t.lead_email) for t in db.query(Team).all() if t.lead_name and t.lead_email]
    seen: Set[str] = set()
    uniq: List[Tuple[str, str]] = []
    for name, email in creators:
        if email and email not in seen:
            uniq.append((name, email))
            seen.add(email)
    return uniq


# ============
# Mail
# ============
def send_email(subject: str, body: str, to_list: List[str]) -> None:
    """אם אין SMTP -> כתיבה ל-outbox לצורך פיתוח."""
    smtp_host = os.environ.get("SMTP_HOST")
    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ.get("SMTP_USER")
    smtp_pass = os.environ.get("SMTP_PASS")
    smtp_from = os.environ.get("SMTP_FROM", "updates@team-portal.local")

    if not smtp_host or not smtp_user or not smtp_pass:
        outbox_dir = BASE_DIR / "outbox"
        outbox_dir.mkdir(exist_ok=True)
        with open(outbox_dir / "emails.log", "a", encoding="utf-8") as f:
            f.write(
                f"TO: {', '.join(sorted(set(to_list)))}\n"
                f"SUBJECT: {subject}\n{body}\n{'-'*60}\n"
            )
        return

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = smtp_from
    msg["To"] = ", ".join(sorted(set(to_list)))
    msg.set_content(body)

    with smtplib.SMTP(smtp_host, smtp_port) as server:
        server.starttls()
        server.login(smtp_user, smtp_pass)
        server.send_message(msg)


# ============
# Pages: Index
# ============
@app.get("/", response_class=HTMLResponse)
def index(
    request: Request,
    db: Session = Depends(get_db),
    status: Optional[List[str]] = Query(default=None),  # ?status=Blocked&status=In%20Progress
):
    """דף ראשי: ברירת־מחדל כל המשימות; אפשר סינון סטטוסים."""
    management = db.query(Management).all()
    all_tasks = db.query(Task).order_by(Task.id.desc()).all()

    if status:
        selected = {normalize_status(s) for s in status if s}
        selected &= ENG_ALLOWED
        tasks = [t for t in all_tasks if normalize_status(t.status) in selected]
    else:
        selected = set()
        tasks = all_tasks

    return templates.TemplateResponse(
        "index.html",
        {
            "request": request,
            "management": management,
            "tasks": tasks,                         # מציגים את כולם כברירת־מחדל
            "STATUS_CHOICES": STATUS_CHOICES,       # לצ'קבוקסים
            "selected_statuses": selected,          # סט נבחרים
            "colors": TEAM_COLORS,
        },
    )


# ============
# Pages: Teams
# ============
@app.get("/teams", response_class=HTMLResponse)
def teams_page(request: Request, db: Session = Depends(get_db)):
    management = db.query(Management).all()
    teams = db.query(Team).all()
    return templates.TemplateResponse("teams.html", {"request": request, "teams": teams, "management": management})


# ============
# Pages: Task New/Create
# ============
@app.get("/task/new", response_class=HTMLResponse)
def new_task(request: Request, db: Session = Depends(get_db)):
    sync_management_and_leads_as_members(db)

    members = db.query(TeamMember).all()
    creators = get_allowed_creators(db)

    groups = {"הנהלה": [], "תשתיתי": [], "אפליקטיבי": [], "SOC": []}
    for m in members:
        bucket = normalize_bucket(m.team.name if m.team else None)
        if bucket and bucket in groups:
            groups[bucket].append(m)

    return templates.TemplateResponse(
        "new_task.html",
        {
            "request": request,
            "creators": creators,
            "groups": groups,
            "STATUSES": [lbl for _, lbl in STATUS_CHOICES],  # לתצוגה בטופס (אם צריך)
            "PRIORITIES": PRIORITIES,
        },
    )


@app.post("/task/create")
async def create_task(request: Request, db: Session = Depends(get_db)):
    """תומך ב-JSON או FormData; נרמול סטטוס; שיוכים; commit ואז redirect."""
    ctype = (request.headers.get("content-type") or "")
    payload = {}

    if ctype.startswith("application/json"):
        try:
            payload = await request.json()
        except Exception:
            payload = {}
    else:
        form = await request.form()
        multi = {}
        for k, v in form.multi_items():
            multi.setdefault(k, []).append(v)
        for k, vals in multi.items():
            payload[k] = vals if k in {"team_ids", "assignee_ids"} else (vals[0] if len(vals) == 1 else vals)

    # שדות
    title = payload.get("title")
    description = payload.get("description")
    start_date = payload.get("start_date")
    end_date = payload.get("end_date")
    status_raw = payload.get("status") or "Open"
    creator_email = payload.get("creator_email")
    team_ids = payload.get("team_ids")
    assignee_ids = payload.get("assignee_ids")

    def to_int_list(v):
        if v is None or v == "":
            return []
        if isinstance(v, list):
            return [int(x) for x in v]
        return [int(v)]

    team_ids = to_int_list(team_ids)
    assignee_ids = to_int_list(assignee_ids)

    # הרשאה ליוצר
    allowed = {e for _, e in get_allowed_creators(db)}
    if not creator_email or creator_email not in allowed:
        return HTMLResponse("Creator not allowed", status_code=403)

    # תאריכים
    sd = datetime.strptime(start_date, "%Y-%m-%d").date() if start_date else None
    ed = datetime.strptime(end_date, "%Y-%m-%d").date() if end_date else None

    # שם יוצר
    creator_name = None
    for m in db.query(Management).all():
        if m.email == creator_email:
            creator_name = m.full_name
            break
    if not creator_name:
        for t in db.query(Team).all():
            if t.lead_email == creator_email:
                creator_name = t.lead_name
                break

    # יצירה
    task = Task(
        title=title,
        description=description,
        start_date=sd,
        end_date=ed,
        created_by_name=creator_name,
        created_by_email=creator_email,
        status=normalize_status(status_raw),
    )

    for tid in team_ids:
        team = db.get(Team, tid)
        if team:
            task.teams.append(team)

    for mid in assignee_ids:
        member = db.get(TeamMember, mid)
        if member:
            task.assignees.append(member)

    db.add(task)
    db.commit()
    return RedirectResponse(url=f"/task/{task.id}", status_code=303)


# ============
# Pages: Task View/Edit/Update/Status
# ============
@app.get("/task/{task_id}", response_class=HTMLResponse)
def view_task(task_id: int, request: Request, db: Session = Depends(get_db)):
    task = db.get(Task, task_id)
    if not task:
        return HTMLResponse("Task not found", status_code=404)

    return templates.TemplateResponse(
        "task.html",
        {
            "request": request,
            "task": task,
            "STATUS_CHOICES": STATUS_CHOICES,
            "CURRENT_STATUS": normalize_status(task.status),
        },
    )


@app.post("/task/{task_id}/status")
def change_status(task_id: int, status: str = Form(...), db: Session = Depends(get_db)):
    task = db.get(Task, task_id)
    if not task:
        return HTMLResponse("Task not found", status_code=404)
    task.status = normalize_status(status)
    db.commit()
    return RedirectResponse(url=f"/task/{task_id}", status_code=303)


@app.post("/task/{task_id}/update")
def add_update(
    task_id: int,
    author_id: int = Form(...),
    content: str = Form(...),
    db: Session = Depends(get_db),
):
    task = db.get(Task, task_id)
    author = db.get(TeamMember, author_id)
    if not task or not author:
        return HTMLResponse("Not found", status_code=404)

    if author.id not in {m.id for m in task.assignees}:
        return HTMLResponse("Forbidden: only assigned members can update this task", status_code=403)

    upd = Update(task_id=task.id, author_id=author.id, content=content)
    db.add(upd)
    db.commit()

    to_emails = set(m.email for m in task.assignees if m.email)
    to_emails |= {t.lead_email for t in task.teams if t.lead_email}
    to_emails |= {m.email for m in db.query(Management).all() if m.email}

    subject = f"[עדכון] משימה: {task.title} — מאת {author.full_name}"
    body = (
        f'נוסף עדכון למשימה "{task.title}"\n\n'
        f"מאת: {author.full_name} ({author.email})\n"
        f"צוותים מעורבים: {', '.join([t.name for t in task.teams])}\n"
        f"משתתפים: {', '.join([m.full_name for m in task.assignees])}\n\n"
        f"תוכן העדכון:\n{content}\n"
    )
    send_email(subject, body, list(to_emails))
    return RedirectResponse(url=f"/task/{task.id}", status_code=303)


@app.get("/task/{task_id}/edit", response_class=HTMLResponse)
def edit_task_form(request: Request, task_id: int, db: Session = Depends(get_db)):
    sync_management_as_members(db)
    task = db.get(Task, task_id)
    if not task:
        return HTMLResponse("Task not found", status_code=404)
    teams = db.query(Team).all()
    members = db.query(TeamMember).all()
    return templates.TemplateResponse(
        "task_edit.html",
        {"request": request, "task": task, "teams": teams, "members": members},
    )


@app.post("/task/{task_id}/edit")
def edit_task(
    task_id: int,
    title: str = Form(...),
    description: Optional[str] = Form(None),
    start_date: Optional[str] = Form(None),
    end_date: Optional[str] = Form(None),
    status: str = Form("Open"),
    team_ids: Optional[List[int]] = Form(None),
    assignee_ids: Optional[List[int]] = Form(None),
    db: Session = Depends(get_db),
):
    task = db.get(Task, task_id)
    if not task:
        return HTMLResponse("Task not found", status_code=404)

    task.title = title
    task.description = description
    task.status = normalize_status(status)
    task.start_date = date.fromisoformat(start_date) if start_date else None
    task.end_date = date.fromisoformat(end_date) if end_date else None

    team_ids = team_ids or []
    task.teams = db.query(Team).filter(Team.id.in_(team_ids)).all() if team_ids else []

    assignee_ids = assignee_ids or []
    task.assignees = db.query(TeamMember).filter(TeamMember.id.in_(assignee_ids)).all() if assignee_ids else []

    db.commit()
    return RedirectResponse(url=f"/task/{task_id}", status_code=303)


# ============
# Pages: Calendar
# ============
@app.get("/calendar", response_class=HTMLResponse)
def calendar_page(
    request: Request,
    month: Optional[int] = None,
    year: Optional[int] = None,
    teams: Optional[List[str]] = Query(None),
    status: Optional[List[str]] = Query(None),
    db: Session = Depends(get_db),
):
    """לוח חודשי עם פילטרים (ללא תלות ב-CDN)."""
    from calendar import monthrange

    today = date.today()
    year = year or today.year
    month = month or today.month

    def weekday_sun_first(d: date) -> int:
        return (d.weekday() + 1) % 7  # Sunday-first

    first_day = date(year, month, 1)
    _, last_num = monthrange(year, month)
    last_day = date(year, month, last_num)

    start = first_day - timedelta(days=weekday_sun_first(first_day))
    end = last_day + timedelta(days=(6 - weekday_sun_first(last_day)))

    tasks = db.query(Task).order_by(Task.id.desc()).all()

    if teams:
        tasks = [t for t in tasks if any(team.name in teams for team in t.teams)]

    if status:
        selected = {normalize_status(s) for s in status}
        tasks = [t for t in tasks if normalize_status(t.status) in selected]

    by_day: Dict[date, List[Task]] = {}
    d = start
    while d <= end:
        by_day[d] = []
        d += timedelta(days=1)

    for t in tasks:
        s = t.start_date or (t.created_at.date() if getattr(t, "created_at", None) else None)
        e = t.end_date or s
        if not s:
            continue
        cur = s
        while cur <= (e or s):
            if cur in by_day:
                by_day[cur].append(t)
            cur += timedelta(days=1)

    prev_month = 12 if month == 1 else month - 1
    prev_year = year - 1 if month == 1 else year
    next_month = 1 if month == 12 else month + 1
    next_year = year + 1 if month == 12 else year

    all_teams = [t.name for t in db.query(Team).order_by(Team.name).all()]
    all_status = list(ENG_ALLOWED)

    return templates.TemplateResponse(
        "calendar.html",
        {
            "request": request,
            "year": year,
            "month": month,
            "start": start,
            "end": end,
            "by_day": by_day,
            "prev_month": prev_month,
            "prev_year": prev_year,
            "next_month": next_month,
            "next_year": next_year,
            "all_teams": all_teams,
            "all_status": all_status,
            "selected_teams": teams or [],
            "selected_status": status or [],
            "timedelta": timedelta,
            "colors": TEAM_COLORS,
            "today": today,
        },
    )


# ============
# Pages: Kanban
# ============
@app.get("/kanban", response_class=HTMLResponse)
def kanban_page(request: Request, db: Session = Depends(get_db)):
    cols = ["Open", "In Progress", "Blocked", "Done"]
    tasks = db.query(Task).order_by(Task.id.desc()).all()
    board = {c: [] for c in cols}

    for t in tasks:
        board[normalize_status(t.status)].append(t)

    return templates.TemplateResponse("kanban.html", {"request": request, "board": board, "colors": TEAM_COLORS})


# ============
# Pages: Members
# ============
@app.get("/members", response_class=HTMLResponse)
def members_page(request: Request, db: Session = Depends(get_db)):
    teams = db.query(Team).all()
    members = db.query(TeamMember).all()
    management = db.query(Management).all()
    return templates.TemplateResponse(
        "members.html",
        {"request": request, "teams": teams, "members": members, "management": management},
    )


@app.post("/members/add")
def add_member(
    full_name: str = Form(...),
    email: Optional[str] = Form(None),
    team_id: Optional[int] = Form(None),
    db: Session = Depends(get_db),
):
    tm = TeamMember(full_name=full_name, email=email or None, team_id=team_id)
    db.add(tm)
    db.commit()
    return RedirectResponse(url="/members", status_code=303)


@app.post("/members/{member_id}/delete")
def delete_member(member_id: int, db: Session = Depends(get_db)):
    tm = db.get(TeamMember, member_id)
    if tm:
        db.delete(tm)
        db.commit()
    return RedirectResponse(url="/members", status_code=303)


# ============
# Dashboard (אופציונלי)
# ============
@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request):
    """דאשבורד שמרנדר קנבן ולוח שנה בפייג' יחיד."""
    return templates.TemplateResponse("dashboard_kc.html", {"request": request})


# ============
# Routers include
# ============
app.include_router(kanban_router)
app.include_router(calendar_router)
