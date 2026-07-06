import psycopg2

conn = psycopg2.connect(
    host="localhost",
    database="hrms_db",
    user="myuser",
    password="mypassword"
)

cur = conn.cursor()

# Departments
cur.execute("""
CREATE TABLE IF NOT EXISTS departments (
    department_id SERIAL PRIMARY KEY,
    department_name VARCHAR(100),
    budget NUMERIC(12,2)
);
""")

# Designations
cur.execute("""
CREATE TABLE IF NOT EXISTS designations (
    designation_id SERIAL PRIMARY KEY,
    title VARCHAR(100),
    grade VARCHAR(20)
);
""")

# Locations
cur.execute("""
CREATE TABLE IF NOT EXISTS locations (
    location_id SERIAL PRIMARY KEY,
    city VARCHAR(100),
    state VARCHAR(100),
    country VARCHAR(100)
);
""")

# Employees
cur.execute("""
CREATE TABLE IF NOT EXISTS employees (
    employee_id SERIAL PRIMARY KEY,
    first_name VARCHAR(100),
    last_name VARCHAR(100),
    email VARCHAR(150),
    salary NUMERIC(10,2),
    department_id INT REFERENCES departments(department_id),
    designation_id INT REFERENCES designations(designation_id),
    location_id INT REFERENCES locations(location_id)
);
""")
cur.execute("""
CREATE TABLE IF NOT EXISTS projects (
    project_id SERIAL PRIMARY KEY,
    project_name VARCHAR(200),
    budget NUMERIC(12,2),
    start_date DATE,
    end_date DATE
);
""")

cur.execute("""
CREATE TABLE IF NOT EXISTS employee_projects (
    employee_id INT REFERENCES employees(employee_id),
    project_id INT REFERENCES projects(project_id),
    role VARCHAR(100),
    PRIMARY KEY(employee_id, project_id)
);
""")

cur.execute("""
CREATE TABLE IF NOT EXISTS attendance (
    attendance_id SERIAL PRIMARY KEY,
    employee_id INT REFERENCES employees(employee_id),
    attendance_date DATE,
    check_in TIME,
    check_out TIME
);
""")

cur.execute("""
CREATE TABLE IF NOT EXISTS leaves (
    leave_id SERIAL PRIMARY KEY,
    employee_id INT REFERENCES employees(employee_id),
    leave_type VARCHAR(50),
    start_date DATE,
    end_date DATE,
    status VARCHAR(50)
);
""")

cur.execute("""
CREATE TABLE IF NOT EXISTS performance_reviews (
    review_id SERIAL PRIMARY KEY,
    employee_id INT REFERENCES employees(employee_id),
    reviewer_id INT,
    rating NUMERIC(2,1),
    comments TEXT
);
""")

conn.commit()
cur.close()
conn.close()

print("HRMS Tables Created")