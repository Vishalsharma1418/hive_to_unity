from databricks.sdk import WorkspaceClient

client = WorkspaceClient(
    profile="FREE_EDITION"
)

user = client.current_user.me()

print("Databricks connection successful!")
print("Logged in user:", user.user_name)