
from pathlib import Path
from pyspark.sql import SparkSession


# 1. Create Spark session

project_path = Path(__file__).resolve().parent

warehouse_path = project_path / "data" / "hive_warehouse"

warehouse_path.mkdir(parents=True, exist_ok=True)

spark = (
    SparkSession.builder
    .appName("HiveMigrationPOC")
    .master("local[*]")
    .config(
        "spark.sql.warehouse.dir",
        warehouse_path.as_uri()
    )
    .enableHiveSupport()
    .getOrCreate()
)

spark.sparkContext.setLogLevel("WARN")


# 2. Create Hive database

spark.sql("""
    CREATE DATABASE IF NOT EXISTS sales_db
""")


# 3. Create sample data

data = [
    (101, 1, 5000),
    (102, 2, 7000),
    (103, 1, 3000),
    (104, 3, 9000)
]

columns = [
    "order_id",
    "customer_id",
    "amount"
]

orders_df = spark.createDataFrame(data, columns)


# 4. Create managed Parquet table

spark.sql("""
    DROP TABLE IF EXISTS sales_db.orders
""")

orders_df.write \
    .format("parquet") \
    .mode("overwrite") \
    .saveAsTable("sales_db.orders")


# 5. Display table data

spark.sql("""
    SELECT * FROM sales_db.orders
""").show()


# 6. Verify table count

count = spark.sql("""
    SELECT COUNT(*) FROM sales_db.orders
""").first()[0]

print("Total records:", count)

print("Hive table created successfully!")


# 7. Stop Spark

spark.stop()
