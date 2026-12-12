
import json
from pathlib import Path


# 1. Define input and output paths

PROJECT_PATH = Path(__file__).resolve().parent

INPUT_FILE = PROJECT_PATH / "artifacts" / "hive_inventory.json"

OUTPUT_FILE = (
    PROJECT_PATH
    / "artifacts"
    / "migration_assessment.json"
)


# 2. Read Hive inventory

with open(INPUT_FILE, "r", encoding="utf-8") as file:

    inventory = json.load(file)


# 3. Extract source metadata

database = inventory["database"]

table = inventory["table"]

table_type = str(
    inventory.get("table_type", "")
).upper()

file_format = str(
    inventory.get("file_format", "")
).lower()

storage_location = inventory.get("storage_location")

is_view = inventory.get("is_view", False)

columns = inventory.get("columns", [])

row_count = inventory.get("row_count")


# 4. Initialize assessment

issues = []

checks = {}


# 5. Check whether the object is a table or view

checks["not_a_view"] = not is_view

if is_view:

    issues.append(
        "View migration is not supported in Version 1"
    )


# 6. Check table type

checks["managed_table"] = (
    table_type == "MANAGED"
)

if table_type != "MANAGED":

    issues.append(
        "Version 1 supports only managed Hive tables"
    )


# 7. Check source file format

checks["parquet_format"] = (
    file_format == "parquet"
)

if file_format != "parquet":

    issues.append(
        "Version 1 supports only Parquet source tables"
    )


# 8. Check storage location

checks["storage_location_present"] = bool(
    storage_location
)

if not storage_location:

    issues.append(
        "Source storage location is missing"
    )


# 9. Check extracted schema

checks["schema_available"] = (
    isinstance(columns, list) and len(columns) > 0
)

if not checks["schema_available"]:

    issues.append(
        "Table schema is missing or empty"
    )


# 10. Determine migration assessment

if len(issues) == 0:

    assessment_status = "READY_FOR_POC"

    migration_method = (
        "PARQUET_EXPORT_TO_UC_VOLUME_AND_CREATE_DELTA"
    )

    reason = (
        "Source table matches the supported "
        "Version 1 migration scenario"
    )

else:

    assessment_status = "REQUIRES_REVIEW"

    migration_method = "MANUAL_REVIEW"

    reason = "; ".join(issues)


# 11. Create assessment result

assessment = {

    "source_database": database,

    "source_table": table,

    "source_type": table_type,

    "source_format": file_format,

    "source_location": storage_location,

    "row_count": row_count,

    "column_count": len(columns),

    "assessment_status": assessment_status,

    "recommended_migration_method": migration_method,

    "target_format": "DELTA",

    "requires_approval": True,

    "checks": checks,

    "issues": issues,

    "reason": reason

}


# 12. Save assessment JSON

with open(
    OUTPUT_FILE,
    "w",
    encoding="utf-8"
) as file:

    json.dump(
        assessment,
        file,
        indent=4
    )


# 13. Display assessment

print("\n========== MIGRATION ASSESSMENT ==========\n")

print(json.dumps(assessment, indent=4))

print("\nAssessment completed!")

print("Output:", OUTPUT_FILE)
