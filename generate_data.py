"""Create a deterministic CSV of 100 deliberately messy, synthetic leads."""
import csv
import random
from pathlib import Path

random.seed(41)
OUT = Path(__file__).parent / "data" / "leads.csv"
OUT.parent.mkdir(parents=True, exist_ok=True)

first = ["Ava", "Noah", "Mia", "Liam", "Zoe", "Ethan", "Isha", "Arjun", "Maya", "Leo", "Nina", "Omar", "Ella", "Kai", "Sara", "Theo", "Anya", "Ravi", "June", "Max"]
last = ["Shah", "Patel", "Kim", "Garcia", "Brown", "Singh", "Chen", "Miller", "Khan", "Davis", "Roy", "Wilson", "Mehta", "Lopez", "Taylor", "Das", "Moore", "Ali", "Bose", "Clark"]
companies = ["Northstar Labs", "Brightside Health", "Acme Analytics", "Greenfield Foods", "Orbit Systems", "Cedar & Co", "Bluebird Finance", "Juniper Works", "Vertex Cloud", "Maple Robotics"]
titles = ["VP of Sales", "Marketing Director", "Founder", "Operations Lead", "Head of Growth", "IT Manager", "Product Manager", "Chief Technology Officer"]
domains = ["example.com", "sample.org", "demo.test", "mail.invalid"]
rows = []
for i in range(88):
    f, l = first[i % len(first)], last[(i * 7) % len(last)]
    email = f"{f}.{l}{i}@{domains[i % len(domains)]}"
    row = {"first_name": f, "last_name": l, "email": email, "company": companies[i % len(companies)], "title": titles[i % len(titles)], "phone": f"+1 (555) {i % 1000:03d}-{(i * 37) % 10000:04d}", "website": f"https://www.{companies[i % len(companies)].lower().replace(' & ', '').replace(' ', '')}.com", "source": ["webinar", "Website form", "Referral", "trade show"][i % 4]}
    # Introduce whitespace, inconsistent casing, missing values and invalid data.
    if i % 9 == 0: row["first_name"] = f" {f.upper()} "
    if i % 7 == 0: row["email"] = row["email"].upper() + " "
    if i % 11 == 0: row["company"] = " " + row["company"].upper() + " "
    if i % 13 == 0: row["phone"] = ""
    if i % 17 == 0: row["website"] = ""
    if i % 19 == 0: row["title"] = ""
    rows.append(row)
# Twelve repeated records with deliberately messy formatting, and two malformed emails.
for i in range(12):
    dupe = rows[i * 3].copy()
    dupe["first_name"] = dupe["first_name"].strip().title()
    dupe["email"] = "  " + dupe["email"].strip().lower() + " "
    if i % 2 == 0: dupe["title"] = ""
    rows.append(dupe)
rows.extend([
    {"first_name": "Bad", "last_name": "Email", "email": "not-an-email", "company": "Broken Co", "title": "Lead", "phone": "123", "website": "", "source": "import"},
    {"first_name": "Missing", "last_name": "Contact", "email": "", "company": "No Email Inc", "title": "Lead", "phone": "", "website": "", "source": "import"},
])
random.shuffle(rows)
with OUT.open("w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
print(f"Wrote {len(rows)} synthetic rows to {OUT}")
