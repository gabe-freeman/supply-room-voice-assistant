import sqlite3
import csv

csv_file = "hospital_supplies.csv"
db_file = "hospital_supplies.db"

# Connect to SQLite database (creates file if it doesn't exist)
conn = sqlite3.connect(db_file)
cursor = conn.cursor()

# Create table (adjust columns as needed)
cursor.execute("""
CREATE TABLE IF NOT EXISTS supplies (
    Supply TEXT,
    Location TEXT,
    `Nickname 1` TEXT,
    `Nickname 2` TEXT
)
""")

# Read CSV and insert into table
with open(csv_file, newline='', encoding='utf-8-sig') as f:
    reader = csv.DictReader(f)
    for row in reader:
        cursor.execute(
            "INSERT INTO supplies (Supply, Location, `Nickname 1`, `Nickname 2`) VALUES (?, ?, ?, ?)",
            (row['Supply'], row['Location'], row['Nickname 1'], row['Nickname 2'])
        )

conn.commit()
conn.close()
print("CSV data imported to SQLite database.")