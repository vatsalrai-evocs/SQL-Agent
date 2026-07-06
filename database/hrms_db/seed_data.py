from faker import Faker
from datetime import date, timedelta
import random
import psycopg2
fake = Faker()

conn = psycopg2.connect(
    host="localhost",
    database="hrms_db",
    user="myuser",
    password="mypassword"
)

cur = conn.cursor()

departments = [
    "Engineering",
    "HR",
    "Finance",
    "Marketing",
    "Sales",
    "Operations",
    "Legal",
    "IT",
    "Support",
    "Product"
]

for dept in departments:
    cur.execute(
        "INSERT INTO departments (department_name, budget) VALUES (%s,%s)",
        (dept, 1000000)
    )

designations = [
    ("Software Engineer", "G1"),
    ("Senior Software Engineer", "G2"),
    ("Tech Lead", "G3"),
    ("Engineering Manager", "G4"),
    ("HR Executive", "G1"),
    ("HR Manager", "G3"),
    ("Financial Analyst", "G2"),
    ("Marketing Specialist", "G2"),
    ("Sales Executive", "G1"),
    ("Product Manager", "G4")
]

for title, grade in designations:
    cur.execute(
        """
        INSERT INTO designations (title, grade)
        VALUES (%s, %s)
        """,
        (title, grade)
    )

locations = [
    ("Delhi", "Delhi", "India"),
    ("Mumbai", "Maharashtra", "India"),
    ("Bangalore", "Karnataka", "India"),
    ("Hyderabad", "Telangana", "India"),
    ("Chennai", "Tamil Nadu", "India"),
    ("Pune", "Maharashtra", "India"),
    ("Kolkata", "West Bengal", "India"),
    ("Ahmedabad", "Gujarat", "India"),
    ("Noida", "UP", "India"),
    ("Gurgaon", "Haryana", "India")
]

for city, state, country in locations:
    cur.execute(
        """
        INSERT INTO locations (city, state, country)
        VALUES (%s, %s, %s)
        """,
        (city, state, country)
    )


for _ in range(500):
    cur.execute(
        """
        INSERT INTO employees
        (
            first_name,
            last_name,
            email,
            salary,
            department_id,
            designation_id,
            location_id
        )
        VALUES (%s,%s,%s,%s,%s,%s,%s)
        """,
        (
            fake.first_name(),
            fake.last_name(),
            fake.unique.email(),
            random.randint(30000, 250000),
            random.randint(1, 10),
            random.randint(1, 10),
            random.randint(1, 10)
        )
    )
for i in range(1, 51):

    start_date = date(2023, 1, 1) + timedelta(
        days=random.randint(0, 730)  # random date within ~2 years
    )

    end_date = start_date + timedelta(
        days=random.randint(30, 365)  # project lasts 1–12 months
    )

    cur.execute(
        """
        INSERT INTO projects
        (project_name, budget, start_date, end_date)
        VALUES (%s, %s, %s, %s)
        """,
        (
            f"Project_{i}",
            random.randint(500000, 5000000),
            start_date,
            end_date
        )
    )
for _ in range(1000):
    cur.execute(
        """
        INSERT INTO employee_projects
        (employee_id, project_id, role)
        VALUES (%s,%s,%s)
        ON CONFLICT DO NOTHING
        """,
        (
            random.randint(1, 500),
            random.randint(1, 50),
            random.choice([
                "Developer",
                "Tester",
                "Analyst",
                "Manager",
                "Architect"
            ])
        )
    )
for _ in range(2000):
    cur.execute(
        """
        INSERT INTO performance_reviews
        (employee_id, reviewer_id, rating, comments)
        VALUES (%s,%s,%s,%s)
        """,
        (
            random.randint(1, 500),
            random.randint(1, 500),
            round(random.uniform(1, 5), 1),
            fake.sentence()
        )
    )
for _ in range(2000):
    cur.execute(
        """
        INSERT INTO leaves
        (employee_id, leave_type, start_date, end_date, status)
        VALUES (%s,%s,CURRENT_DATE,CURRENT_DATE + 2,%s)
        """,
        (
            random.randint(1, 500),
            random.choice(["Sick", "Casual", "Earned"]),
            random.choice(["Approved", "Pending", "Rejected"])
        )
    )
for _ in range(5000):
    cur.execute(
        """
        INSERT INTO attendance
        (employee_id, attendance_date, check_in, check_out)
        VALUES (%s,CURRENT_DATE,'09:00','18:00')
        """,
        (
            random.randint(1, 500),
        )
    )

conn.commit()
cur.close()
conn.close()

print("Departments inserted")