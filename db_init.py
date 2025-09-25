import csv
from pathlib import Path
from models import Base, engine, SessionLocal, Team, TeamMember, Management

DATA_DIR = Path(__file__).parent / "data"

def _read_csv_rows(path: Path):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        sample = f.read(2048)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
        except Exception:
            class _D: delimiter = ","
            dialect = _D()
        f.seek(0)
        reader = csv.DictReader(f, dialect=dialect)
        reader.fieldnames = [(h or "").strip().replace("\ufeff","") for h in reader.fieldnames]
        for row in reader:
            clean = { (k or "").strip().replace("\ufeff",""): (v or "").strip() for k, v in row.items() }
            if not any(clean.values()): continue
            yield clean

def load_teams(db):
    rows = list(_read_csv_rows(DATA_DIR / "teams.csv"))
    for row in rows:
        db.add(Team(
            name=row.get("name",""),
            lead_name=row.get("lead_name",""),
            lead_email=row.get("lead_email",""),
        ))
    db.flush()

def load_management(db):
    rows = list(_read_csv_rows(DATA_DIR / "management.csv"))
    for row in rows:
        db.add(Management(
            full_name=row.get("full_name",""),
            role=row.get("role",""),
            email=row.get("email",""),
        ))

def load_members(db):
    rows = list(_read_csv_rows(DATA_DIR / "members.csv"))
    teams = {t.name: t.id for t in db.query(Team).all()}
    missing = set()
    for row in rows:
        tn = row.get("team_name","")
        if tn not in teams:
            missing.add(tn)
            continue
        db.add(TeamMember(full_name=row.get("full_name",""), email=row.get("email",""), team_id=teams[tn]))
    if missing:
        print(f"[WARN] Found members with unknown teams: {sorted(missing)}")

def main():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        load_teams(db)
        load_management(db)
        load_members(db)
        db.commit()
        print("DB initialized from CSV.")
    finally:
        db.close()

if __name__ == "__main__":
    main()
