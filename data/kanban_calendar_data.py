# data/kanban_calendar_data.py
from datetime import date
from typing import Dict, List, Literal

Stage = Literal["todo", "in_progress", "done"]

KANBAN: Dict[Stage, List[dict]] = {
    "todo": [
        {"id": "t1", "title": "הגדרת אפיון", "due": str(date.today())},
        {"id": "t2", "title": "איסוף נכסים", "due": str(date.today())},
    ],
    "in_progress": [
        {"id": "t3", "title": "עיצוב סקיצות", "due": str(date.today())},
    ],
    "done": [
        {"id": "t4", "title": "קיק-אוף", "due": str(date.today())},
    ],
}

PROJECTS = [
    {"id": "p1", "name": "אתר לקוח A", "start": date.today().replace(day=2), "end": date.today().replace(day=5)},
    {"id": "p2", "name": "אפליקציית מובייל", "start": date.today().replace(day=10), "end": date.today().replace(day=14)},
]
