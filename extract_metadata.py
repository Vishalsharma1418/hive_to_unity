
from pathlib import Path
from datetime import datetime
import json

from pyspark.sql import SparkSession


# ----------------------------------
# 1. Configuration
# ----------------------------------

PROJECT_PATH = Path(__file__).resolve().parent

WAREHOUSE_PATH = PROJECT_PATH / "data" / "hive_warehouse"

ARTIFACT_PATH = PROJECT_PATH / "artifacts"

ARTIFACT_PATH.mkdir(parents=True, exist_ok=True)

DATABASE_NAME = "sales_db"
TABLE_NAME = "orders"


# ----------------------------------
# 2. Create Spark session
# ----------------------------------

spark = (
    SparkSession.builder
    .appName("HiveMetadataExtraction")
    .master("local[*]")
    .config(
        "spark.sql.warehouse.dir",
        WAREHOUSE_PATH.as_uri()
    )
    .enableHiveSupport()
    .getOrCreate()
)

spark.sparkContext.setLogLevel("WARN")


try:

    # ----------------------------------
    # 3. Check Hive table
    # ----------------------------------

    print("Connecting to Hive Metastore...")

    tables = spark.catalog.listTables(DATABASE_NAME)

    table_info = next(
        (t for t in tables if t.name == TABLE_NAME),
        None
    )

    if table_info is None:
        raise ValueError(
            f"Table not found: {DATABASE_NAME}.{TABLE_NAME}"
        )

    print("Table found:", DATABASE_NAME + "." + TABLE_NAME)


    # ----------------------------------
    # 4. Extract table schema
    # ----------------------------------

    full_table_name = (
        f"`{DATABASE_NAME}`.`{TABLE_NAME}`"
    )

    table_df = spark.table(full_table_name)

    columns = []

    for field in table_df.schema.fields:

        columns.append({
            "column_name": field.name,
            "data_type": field.dataType.simpleString(),
            "nullable": field.nullable
        })


    # ----------------------------------
    # 5. Extract table properties
    # ----------------------------------

    description = spark.sql(
        f"DESCRIBE TABLE EXTENDED {full_table_name}"
    ).collect()

    table_properties = {}

    for row in description:

        key = row["col_name"]

        value = row["data_type"]

        if key and value:

            table_properties[key.strip()] = value.strip()


    table_type = table_properties.get(
        "Type",
        table_info.tableType
    )

    file_format = table_properties.get("Provider")

    storage_location = table_properties.get("Location")


    # ----------------------------------
    # 6. Extract row count
    # ----------------------------------

    row_count = table_df.count()


    # ----------------------------------
    # 7. Prepare metadata
    # ----------------------------------

    inventory = {

        "source": "local_hive_metastore",

        "database": DATABASE_NAME,

        "table": TABLE_NAME,

        "table_type": table_type,

        "file_format": file_format,

        "storage_location": storage_location,

        "is_view": "VIEW" in table_type.upper(),

        "row_count": row_count,

        "column_count": len(columns),

        "columns": columns,

        "extracted_at": datetime.utcnow().isoformat()

    }


    # ----------------------------------
    # 8. Save metadata as JSON
    # ----------------------------------

    output_file = ARTIFACT_PATH / "hive_inventory.json"

    with open(
        output_file,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            inventory,
            file,
            indent=4
        )


    # ----------------------------------
    # 9. Display results
    # ----------------------------------

    print("\n========== HIVE METADATA ==========")

    print(json.dumps(inventory, indent=4))

    print("\nMetadata saved successfully!")

    print("Output:", output_file)


finally:

    spark.stop()
