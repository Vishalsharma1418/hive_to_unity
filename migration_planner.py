
from datetime import datetime, timezone
import uuid


def build_migration_plan(inventory, assessment, target_config):

    # Get target configuration
    catalog = target_config["catalog"]
    schema = target_config["schema"]
    volume = target_config["volume"]
    table = target_config["table"]

    required = [catalog, schema, volume, table]

    if not all(
        isinstance(value, str) and value.strip()
        for value in required
    ):
        raise ValueError(
            "Target catalog, schema, volume and table are required"
        )

    # Create target identifiers
    full_table_name = (
        f"{catalog}.{schema}.{table}"
    )

    volume_path = (
        f"/Volumes/{catalog}/{schema}/{volume}/{table}"
    )

    # Check assessment
    if assessment["assessment_status"] == "READY_FOR_POC":

        plan_status = "READY_FOR_APPROVAL"

        reason = assessment["reason"]

        steps = [

            "Export source Hive data as Parquet",

            "Upload Parquet files to Unity Catalog Volume",

            "Create managed Delta table",

            "Validate target table"

        ]

    else:

        plan_status = "BLOCKED"

        reason = assessment["reason"]

        steps = []

    # Create plan
    plan = {

        "migration_id": (
            "POC_MIGRATION_"
            + uuid.uuid4().hex[:8].upper()
        ),

        "generated_at": datetime.now(
            timezone.utc
        ).isoformat(),

        "plan_status": plan_status,

        "reason": reason,

        "source": {

            "database": inventory["database"],

            "table": inventory["table"],

            "table_type": inventory["table_type"],

            "format": inventory["file_format"],

            "location": inventory["storage_location"],

            "row_count": inventory["row_count"],

            "columns": inventory["columns"]

        },

        "target": {

            "platform": "databricks",

            "auth_profile": target_config["auth_profile"],

            "catalog": catalog,

            "schema": schema,

            "volume": volume,

            "table": table,

            "full_table_name": full_table_name,

            "volume_path": volume_path,

            "format": "DELTA",

            "table_type": "MANAGED"

        },

        "migration": {

            "strategy": (
                "PARQUET_EXPORT_TO_VOLUME_THEN_CREATE_DELTA"
            ),

            "approval_required": True,

            "execution_status": "NOT_STARTED",

            "steps": steps

        },

        "approval": {

            "status": "PENDING",

            "approved_by": None,

            "approved_at": None

        }

    }

    return plan
