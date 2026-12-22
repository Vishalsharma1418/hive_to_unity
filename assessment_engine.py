
from pathlib import Path
from urllib.parse import urlparse, unquote


def assess_inventory(inventory):

    # Read source information
    table_type = str(
        inventory.get("table_type", "")
    ).upper()

    file_format = str(
        inventory.get("file_format", "")
    ).lower()

    location = inventory.get("storage_location")

    columns = inventory.get("columns", [])

    is_view = inventory.get("is_view", False)

    # Check table type
    is_managed = (
        "MANAGED" in table_type
        and "EXTERNAL" not in table_type
    )

    # Check file format
    is_parquet = file_format == "parquet"

    # Check local storage location
    location_exists = False

    if location:

        parsed = urlparse(location)

        if parsed.scheme == "file":

            local_path = Path(
                unquote(parsed.path)
            )

            location_exists = local_path.exists()

        elif not parsed.scheme:

            location_exists = Path(location).exists()

    # Check schema
    schema_available = len(columns) > 0

    # Identify issues
    issues = []

    if is_view:
        issues.append("Views are not supported in Version 1")

    if not is_managed:
        issues.append("Only managed tables are supported")

    if not is_parquet:
        issues.append("Only Parquet tables are supported")

    if not location_exists:
        issues.append("Source storage location is unavailable")

    if not schema_available:
        issues.append("Table schema is missing")

    # Assessment result
    if not issues:

        status = "READY_FOR_POC"

        reason = (
            "Table matches the supported "
            "Version 1 migration scenario"
        )

    else:

        status = "REQUIRES_REVIEW"

        reason = "; ".join(issues)

    assessment = {

        "source_database": inventory["database"],

        "source_table": inventory["table"],

        "assessment_status": status,

        "recommended_migration_method": (
            "PARQUET_EXPORT_TO_UC_VOLUME_AND_CREATE_DELTA"
            if status == "READY_FOR_POC"
            else "MANUAL_REVIEW"
        ),

        "checks": {

            "managed_table": is_managed,

            "parquet_format": is_parquet,

            "not_a_view": not is_view,

            "storage_location_available": location_exists,

            "schema_available": schema_available

        },

        "issues": issues,

        "reason": reason,

        "requires_approval": True

    }

    return assessment
