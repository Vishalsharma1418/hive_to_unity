
from pathlib import Path
import argparse
import json
from datetime import datetime, timezone

from pyspark.sql import SparkSession


PROJECT_PATH = Path(__file__).resolve().parent


def extract_metadata(database, table, warehouse_path):

    warehouse_path = Path(warehouse_path).resolve()

    # Create Spark session
    spark = (
        SparkSession.builder
        .appName("HiveMetadataExtraction")
        .master("local[*]")
        .config(
            "spark.sql.warehouse.dir",
            warehouse_path.as_uri()
        )
        .enableHiveSupport()
        .getOrCreate()
    )

    spark.sparkContext.setLogLevel("WARN")

    try:

        # Find the source table
        tables = spark.catalog.listTables(database)

        table_info = next(
            (
                item for item in tables
                if item.name == table and not item.isTemporary
            ),
            None
        )

        if table_info is None:
            raise ValueError(
                f"Table not found: {database}.{table}"
            )

        # Quote identifiers
        db_name = database.replace("`", "``")
        tbl_name = table.replace("`", "``")

        full_name = f"`{db_name}`.`{tbl_name}`"

        # Read table
        df = spark.table(full_name)

        # Extract columns
        columns = []

        for field in df.schema.fields:

            columns.append({
                "column_name": field.name,
                "data_type": field.dataType.simpleString(),
                "nullable": field.nullable
            })

        # Extract extended metadata
        description = spark.sql(
            f"DESCRIBE TABLE EXTENDED {full_name}"
        ).collect()

        properties = {}
        detail_section = False

        for row in description:

            key = row["col_name"]
            value = row["data_type"]

            if not key:
                continue

            key = key.strip()

            if "Detailed Table Information" in key:
                detail_section = True
                continue

            if detail_section and value is not None:
                properties[key] = value.strip()

        table_type = (
            properties.get("Type")
            or table_info.tableType
        )

        file_format = properties.get("Provider")

        storage_location = properties.get("Location")

        row_count = df.count()

        # Prepare metadata
        inventory = {

            "source": "local_hive_metastore",

            "database": database,

            "table": table,

            "table_type": table_type,

            "file_format": file_format,

            "storage_location": storage_location,

            "is_view": "VIEW" in table_type.upper(),

            "row_count": row_count,

            "column_count": len(columns),

            "columns": columns,

            "extracted_at": datetime.now(
                timezone.utc
            ).isoformat()

        }

        return inventory

    finally:

        spark.stop()

# ----------------------------------
# Run metadata extraction separately
# ----------------------------------

if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument("--database", required=True)

    parser.add_argument("--table", required=True)

    parser.add_argument("--warehouse-path", required=True)

    parser.add_argument(
        "--output",
        required=True
    )

    args = parser.parse_args()

    # Create inventory using a separate Spark process
    inventory = extract_metadata(
        args.database,
        args.table,
        args.warehouse_path
    )

    # Save JSON
    output_file = Path(args.output)

    if not output_file.is_absolute():
        output_file = PROJECT_PATH / output_file

    output_file.parent.mkdir(
        parents=True,
        exist_ok=True
    )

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

    print("Metadata extraction completed!")

    print("Output:", output_file)

