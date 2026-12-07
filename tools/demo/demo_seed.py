from __future__ import annotations

import argparse
import csv
import json
import random
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SCHOOL = "Northfield Public Schools Music"
DOMAIN = "northfield-demo.example"
ADMIN = {"email": f"director@{DOMAIN}", "password": "DemoDirector2026!", "first": "Alex", "last": "Rivera"}  # fake demo logins
STAFF = {"email": f"sam.okoro@{DOMAIN}", "password": "DemoStaff2026!", "first": "Sam", "last": "Okoro"}

TODAY = date(2026, 9, 7)  # fixed date so every build looks the same
SCHOOL_YEAR_END = date(2027, 6, 15)
SUMMER_END = date(2027, 8, 15)

INSTRUMENTS = [
    ("Yamaha", "Trumpet", "High School", "Good", "Bb, lacquer finish. Case latch replaced 2025."),
    ("Bach", "Trumpet", "High School", "Excellent", "Stradivarius 37. Reserved for jazz band lead."),
    ("Yamaha", "Trumpet", "Middle School", "Fair", "Student model. Third valve sticks when cold."),
    ("Getzen", "Cornet", "Middle School", "Good", ""),
    ("King", "Trombone", "High School", "Good", "Tenor with F attachment."),
    ("Yamaha", "Trombone", "Middle School", "Fair", "Small dent in bell, plays fine."),
    ("Conn", "Trombone", "High School", "Excellent", "Bass trombone. Marching only."),
    ("Selmer", "Alto Saxophone", "High School", "Good", "Neck strap included."),
    ("Yamaha", "Alto Saxophone", "Middle School", "Good", ""),
    ("Yamaha", "Alto Saxophone", "Middle School", "Poor", "Needs full repad. Do not check out."),
    ("Yanagisawa", "Tenor Saxophone", "High School", "Excellent", ""),
    ("Selmer", "Tenor Saxophone", "High School", "Good", "Case handle taped."),
    ("Yamaha", "Baritone Saxophone", "High School", "Good", "Floor peg included."),
    ("Buffet", "Clarinet", "High School", "Excellent", "R13, wooden. Keep in climate-controlled room."),
    ("Yamaha", "Clarinet", "Middle School", "Good", "Plastic body."),
    ("Vito", "Clarinet", "Middle School", "Fair", "Two barrels in case."),
    ("Yamaha", "Bass Clarinet", "High School", "Good", "Low Eb."),
    ("Gemeinhardt", "Flute", "Middle School", "Good", "Offset G, curved headjoint."),
    ("Yamaha", "Flute", "High School", "Excellent", "Open hole with plugs."),
    ("Yamaha", "Flute", "Middle School", "Good", ""),
    ("Yamaha", "Piccolo", "High School", "Good", ""),
    ("Fox", "Oboe", "High School", "Good", "Renard 330. Reeds not included."),
    ("Fox", "Bassoon", "High School", "Fair", "Bocal #2 only. Seat strap in case."),
    ("Conn", "French Horn", "High School", "Good", "Double horn. Rotor oiled June 2026."),
    ("Holton", "French Horn", "Middle School", "Fair", "Single F horn."),
    ("Yamaha", "Euphonium", "High School", "Good", "4 valve, compensating."),
    ("King", "Baritone", "Middle School", "Good", ""),
    ("Yamaha", "Tuba", "High School", "Good", "BBb 4/4. Stays at school."),
    ("Jupiter", "Sousaphone", "High School", "Fair", "Fiberglass, marching. Bell cover included."),
    ("Ludwig", "Snare Drum", "Middle School", "Good", "With stand and practice pad."),
    ("Pearl", "Snare Drum", "High School", "Excellent", "Marching snare, carrier included."),
    ("Yamaha", "Bells", "Middle School", "Good", "Glockenspiel kit with mallets."),
    ("Yamaha", "Cello", "High School", "Good", "4/4 size. Bow rehaired 2026."),
    ("Eastman", "Cello", "Middle School", "Good", "3/4 size."),
    ("Yamaha", "Violin", "Middle School", "Good", "3/4 size, shoulder rest included."),
    ("Eastman", "Violin", "High School", "Excellent", "4/4 size."),
    ("Eastman", "Viola", "High School", "Good", "15 inch."),
    ("Engelhardt", "Double Bass", "High School", "Fair", "3/4 size. Stays in the orchestra room."),
    ("Fender", "Bass Guitar", "High School", "Good", "Jazz band. Amp separate."),
    ("Yamaha", "Acoustic Guitar", "Middle School", "Good", "Guitar class set #4."),
]

TYPE_PREFIX = {  # uuid prefix per type
    "Trumpet": "TPT", "Cornet": "CNT", "Trombone": "TBN", "Alto Saxophone": "ASX", "Tenor Saxophone": "TSX",
    "Baritone Saxophone": "BSX", "Clarinet": "CLA", "Bass Clarinet": "BCL", "Flute": "FLT", "Piccolo": "PIC",
    "Oboe": "OBO", "Bassoon": "BSN", "French Horn": "FHN", "Euphonium": "EUP", "Baritone": "BAR", "Tuba": "TBA",
    "Sousaphone": "SOU", "Snare Drum": "SNR", "Bells": "BEL", "Cello": "CEL", "Violin": "VLN", "Viola": "VLA",
    "Double Bass": "DBS", "Bass Guitar": "BGT", "Acoustic Guitar": "AGT",
}

STUDENTS = [
    ("Jordan", "Lee", 2027), ("Maya", "Chen", 2028), ("Riley", "Novak", 2027), ("Sam", "Patel", 2029),
    ("Priya", "Raman", 2028), ("Diego", "Alvarez", 2030), ("Hannah", "Okafor", 2031), ("Ethan", "Brooks", 2027),
    ("Zoe", "Martin", 2029), ("Luis", "Ortega", 2031), ("Aisha", "Khan", 2028), ("Noah", "Fischer", 2030),
    ("Grace", "Kim", 2027), ("Omar", "Haddad", 2029), ("Lily", "Nguyen", 2032), ("Ben", "Schwartz", 2028),
]

PHOTOS = {
    "Trumpet": "trumpet", "Cornet": "trumpet", "Trombone": "trombone", "Alto Saxophone": "alto-sax",
    "Clarinet": "clarinet", "Flute": "flute", "Cello": "cello", "Violin": "violin", "Viola": "viola",
    "Snare Drum": "snare", "French Horn": "french-horn", "Tuba": "tuba", "Oboe": "oboe", "Bassoon": "bassoon",
    "Euphonium": "euphonium", "Baritone": "euphonium", "Double Bass": "double-bass",
}
PHOTO_MAX_PX = 1000  #keeps the zip small


LOCATIONS = ["Band room cabinet A", "Band room cabinet B", "Orchestra room", "Instrument closet 114",
             "Percussion cage", "Middle school music room"]


def student_email(first: str, last: str) -> str:
    return f"{first.lower()}.{last.lower()}@{DOMAIN}"


def student_id(index: int) -> str:
    return f"NF{240000 + index * 37:06d}"  # fake but stable ids



def build_rows(rng: random.Random):
    cnts: dict[str, int] = {}
    insts = []
    hist = []
    for i, (brand, itype, lvl, cond, notes) in enumerate(INSTRUMENTS):
        pre = TYPE_PREFIX[itype]
        cnts[pre] = cnts.get(pre, 0) + 1
        uid = f"{pre}-{cnts[pre]:03d}"
        sn = f"{brand[:2].upper()}{rng.randint(100000, 999999)}"
        rec = {
            "brand": brand, "instrument_type": itype, "serial_number": sn, "uuid": uid,
            "condition": cond, "checked_out": "No", "location": rng.choice(LOCATIONS),
            "student_name": "", "student_email": "", "grad_year": "", "student_id": "",
            "checkout_term": "", "checkout_date": "", "due_date": "", "notes": notes, "images": "",
            "school_level": lvl,
        }
        insts.append(rec)

    for k in range(18):  # old returned checkouts so history isnt empty
        inst = rng.choice(insts)
        first, last, grad = rng.choice(STUDENTS)
        d_out = TODAY - timedelta(days=rng.randint(200, 420))
        d_back = d_out + timedelta(days=rng.randint(60, 200))
        sid = student_id(STUDENTS.index((first, last, grad)))
        base = {
            "instrument_uuid": inst["uuid"], "student_name": f"{first} {last}",
            "student_email": student_email(first, last), "student_id": sid, "grad_year": str(grad),
            "checkout_term": "School Year", "condition_images": "", "storage_location": "local",
            "local_image_paths": "", "cloud_file_ids": "",
        }
        hist.append({**base, "timestamp": datetime.combine(d_out, datetime.min.time()).replace(hour=15, minute=rng.randint(0, 59)).isoformat(sep=" ", timespec="seconds"),
                        "action_type": "checkout", "admin_notes": "Checked out for the school year."})
        hist.append({**base, "timestamp": datetime.combine(d_back, datetime.min.time()).replace(hour=14, minute=rng.randint(0, 59)).isoformat(sep=" ", timespec="seconds"),
                        "action_type": "checkin", "admin_notes": rng.choice(["Returned in good shape.", "Returned; case needs new latch.", "Returned at end of term.", ""])})

    checked = rng.sample([r for r in insts if r["condition"] != "Poor"], 14)  #never hand out the poor ones
    stus = rng.sample(STUDENTS, len(checked))
    for inst, (first, last, grad) in zip(checked, stus):
        term = rng.choice(["School Year", "School Year", "School Year", "Both", "Summer"])
        d_out = TODAY - timedelta(days=rng.randint(3, 40))
        due = {"School Year": SCHOOL_YEAR_END, "Both": SUMMER_END, "Summer": date(2026, 8, 15)}[term]
        if term == "Summer":  # summer ones went out in june
            d_out = date(2026, 6, 20)
        inst.update({
            "checked_out": "Yes", "student_name": f"{first} {last}", "student_email": student_email(first, last),
            "grad_year": str(grad), "student_id": student_id(STUDENTS.index((first, last, grad))),
            "checkout_term": term,
            "checkout_date": datetime.combine(d_out, datetime.min.time()).replace(hour=15, minute=rng.randint(0, 59)).isoformat(sep=" ", timespec="minutes"),
            "due_date": due.isoformat(),
        })
        hist.append({
            "timestamp": inst["checkout_date"] + ":00", "instrument_uuid": inst["uuid"], "student_name": inst["student_name"],
            "student_email": inst["student_email"], "student_id": inst["student_id"], "grad_year": inst["grad_year"],
            "checkout_term": term, "condition_images": "", "action_type": "checkout",
            "admin_notes": "", "storage_location": "local", "local_image_paths": "", "cloud_file_ids": "",
        })
    hist.sort(key=lambda r: r["timestamp"])
    return insts, hist



def attach_photos(instruments: list[dict], uploads: Path, rng: random.Random) -> None:
    from PIL import Image

    pdir = ROOT / "tools" / "demo" / "photos"
    done: dict[str, bytes] = {}
    for r in instruments:
        slug = PHOTOS.get(r["instrument_type"])
        if not slug or rng.random() < 0.2:  # some with no photo so it looks real
            continue
        if slug not in done:
            with Image.open(pdir / f"{slug}.jpg") as img:
                img = img.convert("RGB")
                img.thumbnail((PHOTO_MAX_PX, PHOTO_MAX_PX))
                import io
                buf = io.BytesIO()
                img.save(buf, "JPEG", quality=78, optimize=True, progressive=True)  # quality=85
                done[slug] = buf.getvalue()
        fname = f"{r['uuid'].lower()}-{slug}.jpg"
        (uploads / fname).write_bytes(done[slug])
        r["images"] = fname


def write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=20260907)
    args = ap.parse_args()
    out = Path(args.out).resolve()
    if out.exists():
        shutil.rmtree(out)
    (out / "data").mkdir(parents=True)
    (out / "static" / "uploads").mkdir(parents=True)

    rng = random.Random(args.seed)
    insts, hist = build_rows(rng)
    attach_photos(insts, out / "static" / "uploads", rng)

    inst_cols = ["brand", "instrument_type", "serial_number", "uuid", "condition", "checked_out", "location",
                         "student_name", "student_email", "grad_year", "student_id", "checkout_term",
                         "checkout_date", "due_date", "notes", "images", "school_level"]
    hist_cols = ["timestamp", "instrument_uuid", "student_name", "student_email", "student_id", "grad_year",
                      "checkout_term", "condition_images", "action_type", "admin_notes", "storage_location",
                      "local_image_paths", "cloud_file_ids"]
    write_csv(out / "data" / "instruments.csv", inst_cols, insts)
    write_csv(out / "data" / "checkout_history.csv", hist_cols, hist)

    import bcrypt
    usrs = [{"first_name": STAFF["first"], "last_name": STAFF["last"], "email": STAFF["email"],
              "password": bcrypt.hashpw(STAFF["password"].encode(), bcrypt.gensalt(rounds=4)).decode(), "role": "user"},  # low rounds, its just the demo
             {"first_name": "Dana", "last_name": "Whitfield", "email": f"dana.whitfield@{DOMAIN}",
              "password": bcrypt.hashpw(b"Orchestra-2026!", bcrypt.gensalt(rounds=4)).decode(), "role": "user"}]
    write_csv(out / "data" / "users.csv", ["first_name", "last_name", "email", "password", "role"], usrs)

    (out / "data" / ".initialized").write_text(datetime(2026, 8, 20, 9, 0).isoformat() + "\n")  # skips the setup wizard
    shutil.copy2(ROOT / "feature_settings.json", out / "feature_settings.json")

    avail = [r for r in insts if r["checked_out"] == "No" and r["condition"] != "Poor"]
    picks = rng.sample(avail, 3)
    reqers = [s for s in STUDENTS if s[0] not in {"Jordan", "Maya"}][:4]
    reqs = []
    for i, ((first, last, grad), inst) in enumerate(zip(reqers, picks + [None])):
        when = datetime.combine(TODAY - timedelta(days=3 - i), datetime.min.time()).replace(hour=16 + i, minute=7 * (i + 1))
        reqs.append({
            "row_number": 2 + i,
            "timestamp": when.strftime("%m/%d/%Y %H:%M:%S"),
            "uuid": inst["uuid"] if inst else "TPT-099",  #last one points at a uuid that doesnt exist
            "student_name": f"{first} {last}",
            "student_email": student_email(first, last),
            "student_id": student_id(STUDENTS.index((first, last, grad))),
            "grad_year": str(grad),
            "checkout_term": ["School Year", "School Year", "Both", "School Year"][i],
            "condition_images": "",
        })
    (out / "demo_requests.json").write_text(json.dumps(reqs, indent=2))

    accts = {
        "school": SCHOOL,
        "start": "/",
        "accounts": {
            "admin": {"email": ADMIN["email"], "password": ADMIN["password"], "home": "/admin"},
            "staff": {"email": STAFF["email"], "password": STAFF["password"], "home": "/admin/dashboard"},
        },
    }
    (out / "demo_accounts.json").write_text(json.dumps(accts, indent=2))
    print(f"seed written to {out}: {len(insts)} instruments, {len(hist)} history rows, {len(usrs)} users")
    return 0



if __name__ == "__main__":
    raise SystemExit(main())
