
import json
from pathlib import Path
from datetime import datetime, timezone


# ----------------------------------
# 1. Configuration
# ----------------------------------

PROJECT_PATH = Path(__file__).resolve().parent

INVENTORY_FILE = (
    PROJECT_PATH / "artifacts" / "hive_inventory.json"
)

ASSESSMENT_FILE = (
    PROJECT_PATH / "artifacts" / "migration_assessment.json"
)

OUTPUT_FILE = (
    PROJECT_PATH / "artifacts" / "migration_plan.json"
)


# Target Unity Catalog configuration
# Replace YOUR_CATALOG with your actual catalog name

TARGET_CATALOG = "workspace"
TARGET_SCHEMA = "default"
TARGET_TABLE = "orders"
TARGET_VOLUME = "migration_stage"


# ----------------------------------
# 2. Read input JSON files
# ----------------------------------

with open(INVENTORY_FILE, "r", encoding="utf-8") as file:
    inventory = json.load(file)

with open(ASSESSMENT_FILE, "r", encoding="utf-8") as file:
    assessment = json.load(file)


# ----------------------------------
# 3. Extract source information
# ----------------------------------

source_database = inventory["database"]

source_table = inventory["table"]

source_type = inventory["table_type"]

source_format = inventory["file_format"]

source_location = inventory["storage_location"]

row_count = inventory["row_count"]

columns = inventory["columns"]


# ----------------------------------
# 4. Define target information
# ----------------------------------

target_table_name = (
    f"{TARGET_CATALOG}."
    f"{TARGET_SCHEMA}."
    f"{TARGET_TABLE}"
)

volume_path = (
    f"/Volumes/{TARGET_CATALOG}/"
    f"{TARGET_SCHEMA}/"
    f"{TARGET_VOLUME}/"
    f"{TARGET_TABLE}/"
)


# ----------------------------------
# 5. Check assessment result
# ----------------------------------

if assessment["assessment_status"] != "READY_FOR_POC":

    plan_status = "BLOCKED"

    migration_steps = []

    reason = (
        "Source table did not pass migration assessment: "
        + assessment["reason"]
    )

else:

    plan_status = "READY_FOR_APPROVAL"

    reason = (
        "Source table is suitable for the configured "
        "Version 1 migration scenario"
    )

    # ----------------------------------
    # 6. Define migration steps
    # ----------------------------------

    migration_steps = [

        {
            "step": 1,
            "action": "EXPORT_PARQUET",
            "description": (
                "Read the source Hive table and export "
                "data as Parquet files"
            )
        },

        {
            "step": 2,
            "action": "UPLOAD_TO_VOLUME",
            "description": (
                "Upload exported Parquet files "
                "to the Unity Catalog Volume"
            )
        },

        {
            "step": 3,
            "action": "CREATE_DELTA_TABLE",
            "description": (
                "Read Parquet files from the Volume "
                "and create a managed Delta table"
            )
        },

        {
            "step": 4,
            "action": "VALIDATE_TARGET",
            "description": (
                "Compare source and target schema, "
                "row counts and data"
            )
        }

    ]


# ----------------------------------
# 7. Check target configuration
# ----------------------------------

if TARGET_CATALOG == "YOUR_CATALOG":

    plan_status = "CONFIGURATION_REQUIRED"

    reason = (
        "Update TARGET_CATALOG with the actual "
        "Unity Catalog catalog available in your workspace"
    )


# ----------------------------------
# 8. Create migration plan
# ----------------------------------

migration_plan = {

    "migration_id": "POC_MIGRATION_001",

    "generated_at": datetime.now(
        timezone.utc
    ).isoformat(),

    "plan_status": plan_status,

    "reason": reason,

    "source": {

        "catalog": inventory.get("source"),

        "database": source_database,

        "table": source_table,

        "table_type": source_type,

        "format": source_format,

        "location": source_location,

        "row_count": row_count,

        "columns": columns

    },

    "target": {

        "platform": "Databricks",

        "catalog": TARGET_CATALOG,

        "schema": TARGET_SCHEMA,

        "table": TARGET_TABLE,

        "full_table_name": target_table_name,

        "volume": TARGET_VOLUME,

        "volume_path": volume_path,

        "table_type": "MANAGED",

        "format": "DELTA"

    },

    "migration": {

        "strategy": (
            "LOCAL_PARQUET_EXPORT_TO_UC_VOLUME"
            "_THEN_CREATE_MANAGED_DELTA"
        ),

        "approval_required": True,

        "execution_status": "NOT_STARTED",

        "steps": migration_steps

    },

    "validation": {

        "check_table_exists": True,

        "check_schema": True,

        "check_row_count": True,

        "check_data": True

    },

    "approval": {

        "status": "PENDING",

        "approved_by": None,

        "approved_at": None

    }

}


# ----------------------------------
# 9. Save migration plan
# ----------------------------------

with open(
    OUTPUT_FILE,
    "w",
    encoding="utf-8"
) as file:

    json.dump(
        migration_plan,
        file,
        indent=4
    )


# ----------------------------------
# 10. Display migration plan
# ----------------------------------

print("\n========== MIGRATION PLAN ==========\n")

print(json.dumps(migration_plan, indent=4))

print("\nMigration plan generated!")

print("Plan status:", plan_status)

print("Output:", OUTPUT_FILE)
