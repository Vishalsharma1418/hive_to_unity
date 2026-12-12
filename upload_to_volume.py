
import json
from pathlib import Path
from datetime import datetime, timezone

from databricks.sdk import WorkspaceClient


# ----------------------------------
# 1. File configuration
# ----------------------------------

PROJECT_PATH = Path(__file__).resolve().parent

PLAN_FILE = (
    PROJECT_PATH / "artifacts" / "migration_plan.json"
)


# ----------------------------------
# 2. Read migration plan
# ----------------------------------

with open(PLAN_FILE, "r", encoding="utf-8") as file:
    plan = json.load(file)


# ----------------------------------
# 3. Check approval
# ----------------------------------

if plan["approval"]["status"] != "APPROVED":
    raise ValueError(
        "Migration is not approved. Upload stopped."
    )


# Check whether local export completed

if plan["migration"]["execution_status"] != "DATA_EXPORTED":
    raise ValueError(
        "Parquet export is not completed. Run export_data.py first."
    )


# ----------------------------------
# 4. Get local staging path
# ----------------------------------

staging_path = Path(
    plan["migration"]["export_details"]["staging_path"]
)

if not staging_path.exists():
    raise FileNotFoundError(
        f"Staging folder not found: {staging_path}"
    )


# Find Parquet files

parquet_files = sorted(
    staging_path.rglob("*.parquet")
)

if not parquet_files:
    raise FileNotFoundError(
        "No Parquet files found in staging folder."
    )


print("Total local Parquet files:", len(parquet_files))


# ----------------------------------
# 5. Get destination Volume path
# ----------------------------------

target = plan["target"]

volume_base_path = target["volume_path"].rstrip("/")

migration_id = plan["migration_id"]

upload_time = datetime.now(
    timezone.utc
).strftime("%Y%m%dT%H%M%SZ")

# Create a unique folder for this migration run

destination_path = (
    f"{volume_base_path}/"
    f"{migration_id}_{upload_time}"
)


# ----------------------------------
# 6. Connect to Databricks
# ----------------------------------

print("\nConnecting to Databricks...")

client = WorkspaceClient()

print("Databricks connection initialized.")


# ----------------------------------
# 7. Create destination directory
# ----------------------------------

print("\nCreating destination directory...")

client.files.create_directory(destination_path)

print("Volume directory ready:", destination_path)


# ----------------------------------
# 8. Upload Parquet files
# ----------------------------------

uploaded_files = []

print("\nUploading Parquet files...\n")

for local_file in parquet_files:

    relative_path = local_file.relative_to(
        staging_path
    )

    remote_file_path = (
        f"{destination_path}/"
        f"{relative_path.as_posix()}"
    )

    # Create nested directory if required
    if relative_path.parent != Path("."):

        remote_parent = (
            f"{destination_path}/"
            f"{relative_path.parent.as_posix()}"
        )

        client.files.create_directory(remote_parent)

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


# ----------------------------------
# 9. Verify uploaded files
# ----------------------------------

print("\nVerifying uploaded files...")

remote_items = list(
    client.files.list_directory_contents(
        destination_path
    )
)

remote_parquet_files = [
    item for item in remote_items
    if item.path.lower().endswith(".parquet")
]

if len(remote_parquet_files) != len(parquet_files):

    raise RuntimeError(
        "Uploaded file count does not match local file count."
    )

print("Local Parquet files:", len(parquet_files))

print("Remote Parquet files:", len(remote_parquet_files))

print("Upload validation: PASSED")


# ----------------------------------
# 10. Update migration plan
# ----------------------------------

plan["migration"]["execution_status"] = "FILES_UPLOADED"

plan["migration"]["upload_details"] = {

    "destination_path": destination_path,

    "uploaded_file_count": len(uploaded_files),

    "uploaded_files": uploaded_files,

    "upload_status": "SUCCESS",

    "uploaded_at": datetime.now(
        timezone.utc
    ).isoformat()

}


# Save updated plan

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
# 11. Final summary
# ----------------------------------

print("\n========== UPLOAD SUMMARY ==========")

print("Source table:",
      plan["source"]["database"],
      ".",
      plan["source"]["table"],
      sep="")

print("Destination:", destination_path)

print("Files uploaded:", len(uploaded_files))

print("Migration status: FILES_UPLOADED")

print("\nUpload completed successfully!")
