
import json
from pathlib import Path
from datetime import datetime, timezone

from pyspark.sql import SparkSession


# ----------------------------------
# 1. Configuration
# ----------------------------------

PROJECT_PATH = Path(__file__).resolve().parent

PLAN_FILE = PROJECT_PATH / "artifacts" / "migration_plan.json"

STAGING_PATH = PROJECT_PATH / "data" / "staging" / "orders"

WAREHOUSE_PATH = PROJECT_PATH / "data" / "hive_warehouse"


# ----------------------------------
# 2. Read migration plan
# ----------------------------------

with open(PLAN_FILE, "r", encoding="utf-8") as file:

    plan = json.load(file)


# ----------------------------------
# 3. Check user approval
# ----------------------------------

if plan["approval"]["status"] != "APPROVED":

    print("Migration not approved.")

    print("Please approve the migration first.")

    raise SystemExit(1)


# ----------------------------------
# 4. Get source table information
# ----------------------------------

database = plan["source"]["database"]

table = plan["source"]["table"]

table_type = plan["source"]["table_type"]

file_format = plan["source"]["format"]


# Only support our Version 1 scenario

if table_type.upper() != "MANAGED":
    raise ValueError("Only managed Hive tables are supported.")

if file_format.lower() != "parquet":
    raise ValueError("Only Parquet source tables are supported.")


# ----------------------------------
# 5. Create Spark session
# ----------------------------------

spark = (
    SparkSession.builder
    .appName("HiveDataExport")
    .master("local[*]")
    .config(
        "spark.sql.warehouse.dir",
        WAREHOUSE_PATH.resolve().as_uri()
    )
    .enableHiveSupport()
    .getOrCreate()
)

spark.sparkContext.setLogLevel("WARN")


try:

    # ----------------------------------
    # 6. Read source Hive table
    # ----------------------------------

    print("\nReading Hive table...")

    source_df = spark.table(
        f"`{database}`.`{table}`"
    )

    source_count = source_df.count()

    print("Source table:", f"{database}.{table}")

    print("Source records:", source_count)


    # ----------------------------------
    # 7. Export data as Parquet
    # ----------------------------------

    print("\nExporting data to Parquet...")

    (
        source_df.write
        .format("parquet")
        .mode("overwrite")
        .save(str(STAGING_PATH))
    )

    print("Parquet export completed.")


    # ----------------------------------
    # 8. Read exported Parquet files
    # ----------------------------------

    print("\nVerifying exported data...")

    exported_df = spark.read.parquet(
        str(STAGING_PATH)
    )

    exported_count = exported_df.count()

    print("Exported records:", exported_count)


    # ----------------------------------
    # 9. Validate row count
    # ----------------------------------

    if source_count != exported_count:

        raise ValueError(
            "Row count mismatch between Hive and Parquet export"
        )

    print("Row count validation: PASSED")


    # ----------------------------------
    # 10. Update migration plan
    # ----------------------------------

    plan["migration"]["execution_status"] = "DATA_EXPORTED"

    plan["migration"]["export_details"] = {

        "staging_path": str(STAGING_PATH),

        "format": "PARQUET",

        "source_row_count": source_count,

        "exported_row_count": exported_count,

        "validation_status": "PASSED",

        "exported_at": datetime.now(
            timezone.utc
        ).isoformat()

    }


    with open(
        PLAN_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            plan,
            file,
            indent=4
        )


    # ----------------------------------
    # 11. Final result
    # ----------------------------------

    print("\n========== EXPORT SUMMARY ==========")

    print("Source:", f"{database}.{table}")

    print("Format: PARQUET")

    print("Source records:", source_count)

    print("Exported records:", exported_count)

    print("Staging location:", STAGING_PATH)

    print("Migration status: DATA_EXPORTED")

    print("\nData export completed successfully!")


finally:

    spark.stop()
