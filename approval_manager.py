
import json
from pathlib import Path
from datetime import datetime, timezone


# ----------------------------------
# 1. File configuration
# ----------------------------------

PROJECT_PATH = Path(__file__).resolve().parent

PLAN_FILE = (
    PROJECT_PATH
    / "artifacts"
    / "migration_plan.json"
)


# ----------------------------------
# 2. Read migration plan
# ----------------------------------

with open(PLAN_FILE, "r", encoding="utf-8") as file:

    migration_plan = json.load(file)


# ----------------------------------
# 3. Display migration information
# ----------------------------------

print("\n========== MIGRATION APPROVAL ==========\n")

print("Migration ID:",
      migration_plan["migration_id"])

print("Plan Status:",
      migration_plan["plan_status"])


# ----------------------------------
# 4. Check whether plan is ready
# ----------------------------------

if migration_plan["plan_status"] != "READY_FOR_APPROVAL":

    print("\nMigration plan is not ready for approval.")

    print("Reason:", migration_plan["reason"])

    raise SystemExit(1)


# ----------------------------------
# 5. Display source details
# ----------------------------------

source = migration_plan["source"]

target = migration_plan["target"]

migration = migration_plan["migration"]


print("\nSOURCE DETAILS")

print("Database:", source["database"])

print("Table:", source["table"])

print("Format:", source["format"])

print("Table Type:", source["table_type"])

print("Rows:", source["row_count"])


# ----------------------------------
# 6. Display target details
# ----------------------------------

print("\nTARGET DETAILS")

print("Catalog:", target["catalog"])

print("Schema:", target["schema"])

print("Table:", target["table"])

print("Format:", target["format"])

print("Full Table Name:", target["full_table_name"])


# ----------------------------------
# 7. Display migration strategy
# ----------------------------------

print("\nMIGRATION STRATEGY")

print("Strategy:", migration["strategy"])

print("\nMIGRATION STEPS")

for step in migration["steps"]:

    print(
        f'{step["step"]}. {step["description"]}'
    )


# ----------------------------------
# 8. Ask for user approval
# ----------------------------------

print("\n========================================")

print("Do you approve this migration?")

print("Enter Y to approve")

print("Enter N to reject")

decision = input("Your decision: ").strip().lower()


# ----------------------------------
# 9. Update approval status
# ----------------------------------

if decision == "y":

    approver = input(
        "Enter approver name: "
    ).strip()

    if not approver:
        print("Approver name cannot be empty.")
        raise SystemExit(1)

    migration_plan["approval"]["status"] = "APPROVED"

    migration_plan["approval"]["approved_by"] = approver

    migration_plan["approval"]["approved_at"] = (
        datetime.now(timezone.utc).isoformat()
    )

    migration_plan["migration"]["execution_status"] = (
        "NOT_STARTED"
    )

    print("\nMigration approved successfully!")

elif decision == "n":

    migration_plan["approval"]["status"] = "REJECTED"

    migration_plan["approval"]["approved_by"] = None

    migration_plan["approval"]["approved_at"] = None

    migration_plan["migration"]["execution_status"] = (
        "NOT_STARTED"
    )

    print("\nMigration rejected.")

else:

    print("\nInvalid choice. Enter Y or N.")

    raise SystemExit(1)


# ----------------------------------
# 10. Save updated migration plan
# ----------------------------------

with open(
    PLAN_FILE,
    "w",
    encoding="utf-8"
) as file:

    json.dump(
        migration_plan,
        file,
        indent=4
    )


print("\nApproval status:",
      migration_plan["approval"]["status"])

print("\nUpdated file:", PLAN_FILE)
