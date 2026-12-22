
import json
from pathlib import Path
from datetime import datetime, timezone

from databricks.sdk import WorkspaceClient


# ==================================================
# 1. PROJECT CONFIGURATION
# ==================================================

PROJECT_PATH = Path(__file__).resolve().parent

PLAN_FILE = (
    PROJECT_PATH
    / "artifacts"
    / "migration_plan.json"
)


# ==================================================
# 2. READ MIGRATION PLAN
# ==================================================

with open(
    PLAN_FILE,
    "r",
    encoding="utf-8"
) as file:

    plan = json.load(file)


# ==================================================
# 3. CHECK MIGRATION APPROVAL
# ==================================================

if plan["approval"]["status"] != "APPROVED":

    raise ValueError(
        "Migration is not approved. Upload stopped."
    )


if plan["migration"]["execution_status"] != "DATA_EXPORTED":

    raise ValueError(
        "Parquet export is not completed. "
        "Run export_data.py first."
    )


# ==================================================
# 4. GET SOURCE CONFIGURATION
# ==================================================

source = plan["source"]

database = source["database"]

table = source["table"]

print("\nSource table:", f"{database}.{table}")


# ==================================================
# 5. GET LOCAL PARQUET FILES
# ==================================================

export_details = plan["migration"]["export_details"]

staging_path = Path(
    export_details["staging_path"]
).resolve()

if not staging_path.is_dir():

    raise FileNotFoundError(
        f"Staging directory not found: {staging_path}"
    )


parquet_files = sorted(
    staging_path.rglob("*.parquet")
)

if not parquet_files:

    raise FileNotFoundError(
        "No Parquet files found in staging directory."
    )


local_file_count = len(parquet_files)

print("Local Parquet files:", local_file_count)


# ==================================================
# 6. GET DATABRICKS CONFIGURATION
# ==================================================

target = plan["target"]

auth_profile = target.get(
    "auth_profile",
    "FREE_EDITION"
)

catalog = target["catalog"]

schema = target["schema"]

volume = target["volume"]

volume_base_path = (
    target["volume_path"].rstrip("/")
)


# Validate configured Volume path

expected_volume_root = (
    f"/Volumes/{catalog}/{schema}/{volume}/"
)

if not volume_base_path.startswith(expected_volume_root):

    raise ValueError(
        "Configured upload path does not belong to "
        "the target Unity Catalog Volume."
    )


print("\nTarget catalog:", catalog)

print("Target schema:", schema)

print("Target Volume:", volume)

print("Authentication profile:", auth_profile)


# ==================================================
# 7. CREATE UNIQUE DESTINATION DIRECTORY
# ==================================================

migration_id = plan["migration_id"]

timestamp = datetime.now(
    timezone.utc
).strftime("%Y%m%dT%H%M%S%fZ")

destination_path = (
    f"{volume_base_path}/"
    f"{migration_id}_{timestamp}"
)


# ==================================================
# 8. CONNECT TO DATABRICKS
# ==================================================

print("\nConnecting to Databricks...")

client = WorkspaceClient(
    profile=auth_profile
)

user = client.current_user.me()

print("Databricks connection successful!")

print("Authenticated user:", user.user_name)


# ==================================================
# 9. CREATE VOLUME DESTINATION DIRECTORY
# ==================================================

print("\nCreating destination directory...")

client.files.create_directory(
    destination_path
)

print("Destination:", destination_path)


# ==================================================
# 10. UPLOAD PARQUET FILES
# ==================================================

uploaded_files = []

print("\nUploading Parquet files...\n")

for local_file in parquet_files:

    # Maintain relative directory structure
    relative_path = local_file.relative_to(
        staging_path
    )

    remote_file_path = (
        f"{destination_path}/"
        f"{relative_path.as_posix()}"
    )

    # Create nested directory if necessary
    if relative_path.parent != Path("."):

        remote_directory = (
            f"{destination_path}/"
            f"{relative_path.parent.as_posix()}"
        )

        client.files.create_directory(
            remote_directory
        )

    print("Uploading:", local_file.name)

    client.files.upload_from(
        remote_file_path,
        str(local_file),
        overwrite=False
    )

    uploaded_files.append({

        "local_file": str(local_file),

        "remote_file": remote_file_path,

        "file_size_bytes": local_file.stat().st_size

    })

    print("Uploaded:", remote_file_path)


# ==================================================
# 11. VERIFY UPLOADED FILES
# ==================================================

print("\nVerifying uploaded files...")


def get_remote_parquet_files(directory):

    remote_files = []

    items = client.files.list_directory_contents(
        directory
    )

    for item in items:

        if item.is_directory:

            remote_files.extend(
                get_remote_parquet_files(item.path)
            )

        elif item.path.lower().endswith(".parquet"):

            remote_files.append(item.path)

    return remote_files


remote_files = get_remote_parquet_files(
    destination_path
)

remote_file_count = len(remote_files)


if remote_file_count != local_file_count:

    raise RuntimeError(
        "Upload verification failed. "
        f"Local files: {local_file_count}, "
        f"Remote files: {remote_file_count}"
    )


print("Local files:", local_file_count)

print("Remote files:", remote_file_count)

print("Upload validation: PASSED")


# ==================================================
# 12. UPDATE MIGRATION PLAN
# ==================================================

plan["migration"]["execution_status"] = (
    "FILES_UPLOADED"
)

plan["migration"]["upload_details"] = {

    "destination_path": destination_path,

    "uploaded_file_count": remote_file_count,

    "uploaded_files": uploaded_files,

    "upload_status": "SUCCESS",

    "uploaded_at": datetime.now(
        timezone.utc
    ).isoformat()

}


# ==================================================
# 13. SAVE UPDATED MIGRATION PLAN
# ==================================================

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


# ==================================================
# 14. FINAL UPLOAD SUMMARY
# ==================================================

print("\n========== UPLOAD SUMMARY ==========")

print(
    "Source table:",
    f"{database}.{table}"
)

print(
    "Destination:",
    destination_path
)

print(
    "Files uploaded:",
    remote_file_count
)

print(
    "Migration status: FILES_UPLOADED"
)

print("\nUpload completed successfully!")
