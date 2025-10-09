import pandas as pd
from sqlalchemy import create_engine, Column, Integer, String, Float
from sqlalchemy.orm import declarative_base, sessionmaker

# ---------------------------------
# 1. Connect to SQLite database
# ---------------------------------
engine = create_engine("sqlite:///company.db", echo=False)
Base = declarative_base()

# ---------------------------------
# 2. Define ORM model
# ---------------------------------
class Employee(Base):
    __tablename__ = "employees"

    id = Column(Integer, primary_key=True)
    name = Column(String, nullable=False)
    department = Column(String)
    salary = Column(Float)

    def __repr__(self):
        return f"<Employee(name='{self.name}', department='{self.department}', salary={self.salary})>"

# Create table
Base.metadata.create_all(engine)

# ---------------------------------
# 3. Insert ORM data
# ---------------------------------
Session = sessionmaker(bind=engine)
session = Session()

employees = [
    Employee(name="Alice", department="HR", salary=55000),
    Employee(name="Bob", department="Engineering", salary=72000),
    Employee(name="Charlie", department="Finance", salary=65000),
]

session.add_all(employees)
session.commit()

# ---------------------------------
# 4. Insert data using pandas DataFrame
# ---------------------------------
df_new = pd.DataFrame({
    "name": ["David", "Eva"],
    "department": ["Engineering", "HR"],
    "salary": [80000, 60000]
})

# Write DataFrame to SQL table
df_new.to_sql("employees", con=engine, if_exists="append", index=False)

# ---------------------------------
# 5. Query data back into a DataFrame
# ---------------------------------
query = "SELECT * FROM employees"
df_all = pd.read_sql(query, con=engine)

print("\nAll Employee Records:")
print(df_all)

# ---------------------------------
# 6. Perform analysis in pandas
# ---------------------------------
avg_salary = df_all.groupby("department")["salary"].mean().reset_index()
print("\nAverage Salary by Department:")
print(avg_salary)

# ---------------------------------
# 7. Clean up
# ---------------------------------
session.close()
