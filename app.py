
import json
import re
import sys
import time
import subprocess

from pathlib import Path
from datetime import datetime, timezone

import streamlit as st

from assessment_engine import assess_inventory
from migration_planner import build_migration_plan


# =====================================================
# 1. PROJECT CONFIGURATION
# =====================================================

PROJECT_PATH = Path(__file__).resolve().parent

CONFIG_DIR = PROJECT_PATH / "config"
ARTIFACT_DIR = PROJECT_PATH / "artifacts"
DATA_DIR = PROJECT_PATH / "data"

WAREHOUSE_PATH = DATA_DIR / "hive_warehouse"
STAGING_PATH = DATA_DIR / "staging"

CONFIG_FILE = CONFIG_DIR / "app_config.json"

INVENTORY_FILE = ARTIFACT_DIR / "hive_inventory.json"
ASSESSMENT_FILE = ARTIFACT_DIR / "migration_assessment.json"
PLAN_FILE = ARTIFACT_DIR / "migration_plan.json"
REPORT_FILE = ARTIFACT_DIR / "migration_report.json"

for directory in [
    CONFIG_DIR,
    ARTIFACT_DIR,
    STAGING_PATH
]:
    directory.mkdir(parents=True, exist_ok=True)


# =====================================================
# 2. STREAMLIT CONFIGURATION
# =====================================================

st.set_page_config(
    page_title="Hive to Unity Catalog Migration Agent",
    page_icon="🔄",
    layout="wide"
)

st.markdown("""
<style>
    .block-container {padding-top: 1.6rem; padding-bottom: 3rem; max-width: 1450px;}
    [data-testid="stSidebar"] {border-right: 1px solid rgba(128,128,128,.22);}
    .hero {
        padding: 1.25rem 1.5rem; border-radius: 16px;
        background: linear-gradient(115deg, rgba(32,120,190,.16), rgba(80,170,140,.10));
        border: 1px solid rgba(128,128,128,.25); margin-bottom: 1rem;
    }
    .hero h1 {margin: 0 0 .35rem 0; font-size: 1.8rem;}
    .hero p {margin: 0; opacity: .78;}
    .stage-card {
        padding: .75rem .9rem; border: 1px solid rgba(128,128,128,.25);
        border-radius: 12px; margin: .35rem 0;
    }
    div.stButton > button {border-radius: 9px; font-weight: 600;}
    div[data-testid="stMetric"] {
        background: rgba(128,128,128,.06); padding: .75rem;
        border: 1px solid rgba(128,128,128,.18); border-radius: 12px;
    }
</style>
<div class="hero">
  <h1>🔄 Hive → Unity Catalog Migration Agent</h1>
  <p>Move local Hive tables into Databricks Unity Catalog with assessment, human approval and validation.</p>
</div>
""", unsafe_allow_html=True)

st.session_state.setdefault(
    "databricks_connected", False
)

st.session_state.setdefault(
    "connected_config_key", None
)


# =====================================================
# 3. COMMON HELPER FUNCTIONS
# =====================================================

def save_json(file_path, data):

    with open(
        file_path,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            data,
            file,
            indent=4
        )


def read_json(file_path):

    with open(
        file_path,
        "r",
        encoding="utf-8"
    ) as file:

        return json.load(file)


def valid_identifier(value):

    return bool(
        re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_]*",
            value
        )
    )


def quote_identifier(value):

    if not valid_identifier(value):

        raise ValueError(
            f"Invalid SQL identifier: {value}"
        )

    return f"`{value}`"


def get_config_key(config):

    return json.dumps(
        config,
        sort_keys=True
    )


def get_workflow_snapshot(connection_verified):
    """Build UI-only workflow statuses from the saved POC artifacts."""
    inventory_exists = INVENTORY_FILE.exists()
    assessment_exists = ASSESSMENT_FILE.exists()
    plan_exists = PLAN_FILE.exists()
    report_exists = REPORT_FILE.exists()

    plan = read_json(PLAN_FILE) if plan_exists else {}
    migration = plan.get("migration", {})
    approval = plan.get("approval", {})
    execution = migration.get("execution_status", "NOT_STARTED")
    approval_status = approval.get("status", "NOT_CREATED")

    steps = [
        ("Configuration", CONFIG_FILE.exists()),
        ("Databricks connection", connection_verified),
        ("Hive discovery", inventory_exists),
        ("Assessment and plan", assessment_exists and plan_exists),
        ("Manual approval", approval_status == "APPROVED"),
        ("Migration and validation", execution == "COMPLETED" and report_exists),
    ]
    completed = sum(1 for _, done in steps if done)
    return steps, completed, plan, execution, approval_status


# =====================================================
# 4. DATABRICKS SQL HELPER FUNCTIONS
# =====================================================

def get_response_state(response):

    state = response.status.state

    # Support both string and Enum responses
    state = getattr(state, "value", state)

    return str(state).split(".")[-1].upper()


def get_result_rows(response):

    if response.result is None:

        return []

    return response.result.data_array or []


def get_sql_warehouse_id(client):

    warehouses = list(
        client.warehouses.list()
    )

    if not warehouses:

        raise RuntimeError(
            "No accessible SQL warehouse found."
        )

    running = []

    for warehouse in warehouses:

        state = getattr(
            warehouse.state,
            "value",
            warehouse.state
        )

        if str(state).upper().endswith("RUNNING"):

            running.append(warehouse)

    warehouse = (
        running[0]
        if running
        else warehouses[0]
    )

    return warehouse.id


def execute_databricks_sql(
    client,
    warehouse_id,
    statement
):

    response = client.statement_execution.execute_statement(

        statement=statement,

        warehouse_id=warehouse_id,

        wait_timeout="50s"

    )

    attempts = 0

    while get_response_state(response) in (
        "PENDING",
        "RUNNING"
    ):

        if attempts >= 90:

            raise TimeoutError(
                "Databricks SQL execution timed out."
            )

        time.sleep(2)

        response = client.statement_execution.get_statement(
            statement_id=response.statement_id
        )

        attempts += 1

    state = get_response_state(response)

    if state != "SUCCEEDED":

        error = response.status.error

        message = (
            error.message
            if error
            else f"SQL execution failed: {state}"
        )

        raise RuntimeError(message)

    return response


# =====================================================
# 5. DATABRICKS CONNECTION TEST
# =====================================================

def test_databricks_connection(target):

    from databricks.sdk import WorkspaceClient

    client = WorkspaceClient(
        profile=target["auth_profile"]
    )

    user = client.current_user.me()

    warehouse_id = get_sql_warehouse_id(
        client
    )

    catalog = quote_identifier(
        target["catalog"]
    )

    schema = quote_identifier(
        target["schema"]
    )

    volume = target["volume"]

    response = execute_databricks_sql(

        client,

        warehouse_id,

        f"""
        SHOW VOLUMES IN {catalog}.{schema}
        LIKE '{volume}'
        """

    )

    rows = get_result_rows(response)

    volume_exists = any(

        any(
            str(value).lower() == volume.lower()
            for value in row
        )

        for row in rows

    )

    if not volume_exists:

        raise RuntimeError(
            f"Volume {volume} was not found in "
            f"{target['catalog']}.{target['schema']}."
        )

    return client, user.user_name, warehouse_id


# =====================================================
# 6. RUN LOCAL PYTHON SCRIPTS AS SUBPROCESSES
# =====================================================

def run_local_script(script_name, args=None):

    script_path = PROJECT_PATH / script_name

    if not script_path.exists():

        raise FileNotFoundError(
            f"Script not found: {script_name}"
        )

    command = [
        sys.executable,
        str(script_path)
    ]

    if args:

        command.extend(args)

    result = subprocess.run(

        command,

        cwd=str(PROJECT_PATH),

        capture_output=True,

        text=True,

        timeout=1800

    )

    if result.stdout:

        st.code(
            result.stdout,
            language="text"
        )

    if result.stderr:

        with st.expander(
            f"{script_name} logs"
        ):

            st.code(
                result.stderr,
                language="text"
            )

    if result.returncode != 0:

        raise RuntimeError(
            f"{script_name} failed. "
            "Check the execution logs."
        )


# =====================================================
# 7. APPLICATION HEADER
# =====================================================

st.divider()

st.header("1. Source and Target Configuration")


# =====================================================
# 8. LOAD EXISTING CONFIGURATION
# =====================================================

old_config = {}

if CONFIG_FILE.exists():

    old_config = read_json(
        CONFIG_FILE
    )

source_defaults = old_config.get(
    "source",
    {}
)

target_defaults = old_config.get(
    "target",
    {}
)


# =====================================================
# 9. CONFIGURATION FORM
# =====================================================

with st.form("migration_configuration"):

    source_col, target_col = st.columns(2)

    # ---------------------------------------------
    # SOURCE CONFIGURATION
    # ---------------------------------------------

    with source_col:

        st.subheader("📂 Source - Local Hive")

        st.text_input(
            "Source Type",
            value="Local Embedded Hive",
            disabled=True
        )

        source_database = st.text_input(
            "Hive Database",
            value=source_defaults.get(
                "database",
                "sales_db"
            )
        )

        source_table = st.text_input(
            "Hive Table",
            value=source_defaults.get(
                "table",
                "orders"
            )
        )

        st.text_input(
            "File Format",
            value="Auto detected from Hive",
            disabled=True
        )

        st.text_input(
            "Warehouse Path",
            value=str(WAREHOUSE_PATH),
            disabled=True
        )

    # ---------------------------------------------
    # TARGET CONFIGURATION
    # ---------------------------------------------

    with target_col:

        st.subheader("☁️ Target - Databricks")

        auth_profile = st.text_input(
            "Authentication Profile",
            value=target_defaults.get(
                "auth_profile",
                "FREE_EDITION"
            )
        )

        target_catalog = st.text_input(
            "Unity Catalog",
            value=target_defaults.get(
                "catalog",
                "workspace"
            )
        )

        target_schema = st.text_input(
            "Target Schema",
            value=target_defaults.get(
                "schema",
                "default"
            )
        )

        target_volume = st.text_input(
            "Target Volume",
            value=target_defaults.get(
                "volume",
                "migration_stage"
            )
        )

        target_table = st.text_input(
            "Target Table",
            value=target_defaults.get(
                "table",
                "orders_streamlit_poc"
            )
        )

        st.text_input(
            "Target Format",
            value="DELTA - Managed Table",
            disabled=True
        )

    st.divider()

    save_configuration = st.form_submit_button(
        "Save Configuration",
        type="primary",
        use_container_width=True
    )


# =====================================================
# 10. SAVE CONFIGURATION
# =====================================================

if save_configuration:

    identifiers = [
        source_database.strip(),
        source_table.strip(),
        target_catalog.strip(),
        target_schema.strip(),
        target_volume.strip(),
        target_table.strip()
    ]

    if not auth_profile.strip():

        st.error(
            "Databricks authentication profile is required."
        )

    elif not all(
        valid_identifier(value)
        for value in identifiers
    ):

        st.error(
            "Use valid identifiers containing letters, "
            "numbers and underscores."
        )

    else:

        new_config = {

            "source": {

                "type": "local_embedded_hive",

                "database": source_database.strip(),

                "table": source_table.strip(),

                "warehouse_path": str(
                    WAREHOUSE_PATH
                )

            },

            "target": {

                "platform": "databricks",

                "auth_profile": auth_profile.strip(),

                "catalog": target_catalog.strip(),

                "schema": target_schema.strip(),

                "volume": target_volume.strip(),

                "table": target_table.strip(),

                "format": "DELTA",

                "table_type": "MANAGED"

            }

        }

        # Invalidate previous artifacts if configuration changed

        if new_config != old_config:

            for file_path in [
                INVENTORY_FILE,
                ASSESSMENT_FILE,
                PLAN_FILE,
                REPORT_FILE
            ]:

                if file_path.exists():

                    file_path.unlink()

            st.session_state[
                "databricks_connected"
            ] = False

            st.session_state[
                "connected_config_key"
            ] = None

        save_json(
            CONFIG_FILE,
            new_config
        )

        st.success(
            "Configuration saved successfully!"
        )

        st.rerun()


# =====================================================
# 11. LOAD SAVED CONFIGURATION
# =====================================================

if not CONFIG_FILE.exists():

    st.warning(
        "Save the source and target configuration first."
    )

    st.stop()


config = read_json(
    CONFIG_FILE
)

source_config = config["source"]

target_config = config["target"]

current_config_key = get_config_key(
    config
)

connection_verified = (

    st.session_state["databricks_connected"]

    and

    st.session_state["connected_config_key"]
    == current_config_key

)


# =====================================================
# WORKFLOW SIDEBAR - LIVE STATUS
# =====================================================

workflow_steps, completed_steps, sidebar_plan, sidebar_execution, sidebar_approval = (
    get_workflow_snapshot(connection_verified)
)

with st.sidebar:
    st.markdown("## Migration workspace")
    st.caption("Local Hive → Databricks Free Edition")
    st.progress(completed_steps / len(workflow_steps))
    st.caption(f"{completed_steps} of {len(workflow_steps)} workflow checkpoints complete")
    st.divider()
    for step_name, is_done in workflow_steps:
        symbol = "🟢" if is_done else "⚪"
        st.markdown(f"{symbol} **{step_name}**")
    st.divider()
    st.markdown("**Current migration state**")
    st.write(f"Approval: `{sidebar_approval}`")
    st.write(f"Execution: `{sidebar_execution}`")
    if sidebar_plan:
        st.caption(f"Migration ID: {sidebar_plan.get('migration_id', 'N/A')}")
    st.divider()
    st.caption("Tip: complete each step in order. The migration button requires a verified connection and manual approval.")


# =====================================================
# 12. DISPLAY CONFIGURATION
# =====================================================

st.divider()

st.header("2. Configuration Summary")

col1, col2 = st.columns(2)

with col1:

    st.subheader("Source")

    st.write(
        "Database:",
        source_config["database"]
    )

    st.write(
        "Table:",
        source_config["table"]
    )

with col2:

    st.subheader("Target")

    st.write(
        "Catalog:",
        target_config["catalog"]
    )

    st.write(
        "Schema:",
        target_config["schema"]
    )

    st.write(
        "Volume:",
        target_config["volume"]
    )

    st.write(
        "Table:",
        target_config["table"]
    )

volume_root = (
    f"/Volumes/{target_config['catalog']}/"
    f"{target_config['schema']}/"
    f"{target_config['volume']}/"
)

st.code(
    volume_root,
    language="text"
)


summary_cols = st.columns(4)
summary_cols[0].metric("Source", source_config["database"] + "." + source_config["table"])
summary_cols[1].metric("Target", target_config["catalog"] + "." + target_config["schema"])
summary_cols[2].metric("Format", "Parquet → Delta")
summary_cols[3].metric("Approval", "Manual")


# =====================================================
# 13. TEST DATABRICKS CONNECTION
# =====================================================

st.divider()

st.header("3. Databricks Connection")

if st.button(
    "Test Databricks Connection",
    type="primary"
):

    st.session_state[
        "databricks_connected"
    ] = False

    st.session_state[
        "connected_config_key"
    ] = None

    try:

        with st.spinner(
            "Connecting to Databricks and checking Volume..."
        ):

            client, user_name, warehouse_id = (
                test_databricks_connection(
                    target_config
                )
            )

        st.session_state[
            "databricks_connected"
        ] = True

        st.session_state[
            "connected_config_key"
        ] = current_config_key

        st.success(
            "Databricks connection successful!"
        )

        st.write(
            "Authenticated user:",
            user_name
        )

        st.success(
            "Unity Catalog Volume is accessible!"
        )

    except Exception as error:

        st.session_state[
            "databricks_connected"
        ] = False

        st.error(
            f"Databricks connection failed: {error}"
        )


connection_verified = (

    st.session_state["databricks_connected"]

    and

    st.session_state["connected_config_key"]
    == current_config_key

)

if connection_verified:

    st.success(
        "Databricks connection: VERIFIED"
    )

else:

    st.warning(
        "Please test Databricks connection first."
    )


# =====================================================
# 14. HIVE METADATA DISCOVERY
# =====================================================

st.divider()

st.header("4. Hive Metadata Discovery")

if st.button(
    "Discover, Assess and Generate Migration Plan",
    type="primary",
    use_container_width=True
):

    try:

        # -----------------------------------------
        # A. Extract metadata using subprocess
        # -----------------------------------------

        with st.spinner(
            "Extracting Hive metadata..."
        ):

            run_local_script(

                "extract_metadata.py",

                [

                    "--database",
                    source_config["database"],

                    "--table",
                    source_config["table"],

                    "--warehouse-path",
                    source_config["warehouse_path"],

                    "--output",
                    str(INVENTORY_FILE)

                ]

            )

        inventory = read_json(
            INVENTORY_FILE
        )

        st.success(
            "Hive metadata extracted successfully!"
        )

        # -----------------------------------------
        # B. Assess metadata
        # -----------------------------------------

        with st.spinner(
            "Assessing migration eligibility..."
        ):

            assessment = assess_inventory(
                inventory
            )

            save_json(
                ASSESSMENT_FILE,
                assessment
            )

        st.success(
            "Migration assessment completed!"
        )

        # -----------------------------------------
        # C. Generate migration plan
        # -----------------------------------------

        with st.spinner(
            "Generating migration plan..."
        ):

            plan = build_migration_plan(

                inventory,

                assessment,

                target_config

            )

            # Ensure target configuration is complete

            plan["target"]["auth_profile"] = (
                target_config["auth_profile"]
            )

            plan["target"]["full_table_name"] = (
                f'{target_config["catalog"]}.'
                f'{target_config["schema"]}.'
                f'{target_config["table"]}'
            )

            plan["target"]["volume_path"] = (
                f'/Volumes/{target_config["catalog"]}/'
                f'{target_config["schema"]}/'
                f'{target_config["volume"]}/'
                f'{target_config["table"]}'
            )

            save_json(
                PLAN_FILE,
                plan
            )

        st.success(
            "Migration plan generated successfully!"
        )

    except Exception as error:

        st.error(
            f"Discovery or assessment failed: {error}"
        )


# =====================================================
# 15. DISPLAY HIVE INVENTORY
# =====================================================

if INVENTORY_FILE.exists():

    inventory = read_json(
        INVENTORY_FILE
    )

    st.divider()

    st.header("5. Hive Metadata")

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Database",
        inventory["database"]
    )

    col2.metric(
        "Table",
        inventory["table"]
    )

    col3.metric(
        "Row Count",
        inventory["row_count"]
    )

    st.dataframe(
        inventory["columns"],
        use_container_width=True
    )

    with st.expander(
        "View Complete Metadata"
    ):

        st.json(inventory)


# =====================================================
# 16. DISPLAY ASSESSMENT
# =====================================================

if ASSESSMENT_FILE.exists():

    assessment = read_json(
        ASSESSMENT_FILE
    )

    st.divider()

    st.header("6. Migration Assessment")

    if assessment["assessment_status"] == "READY_FOR_POC":

        st.success(
            "Source table is ready for migration assessment."
        )

    else:

        st.warning(
            "Source table requires manual review."
        )

    st.write(
        "Recommended method:",
        assessment["recommended_migration_method"]
    )

    st.write(
        "Reason:",
        assessment["reason"]
    )

    with st.expander(
        "View Assessment Details"
    ):

        st.json(assessment)


# =====================================================
# 17. DISPLAY MIGRATION PLAN
# =====================================================

if PLAN_FILE.exists():

    plan = read_json(
        PLAN_FILE
    )

    st.divider()

    st.header("7. Migration Plan")

    col1, col2 = st.columns(2)

    with col1:

        st.subheader("Source")

        st.write(
            f'{plan["source"]["database"]}.'
            f'{plan["source"]["table"]}'
        )

        st.write(
            "Format:",
            plan["source"]["format"]
        )

        st.write(
            "Rows:",
            plan["source"]["row_count"]
        )

    with col2:

        st.subheader("Target")

        st.write(
            plan["target"]["full_table_name"]
        )

        st.write(
            "Format:",
            plan["target"]["format"]
        )

        st.write(
            "Volume:",
            plan["target"]["volume"]
        )

    st.write(
        "Strategy:",
        plan["migration"]["strategy"]
    )

    st.write(
        "Migration ID:",
        plan["migration_id"]
    )

    with st.expander(
        "View Complete Migration Plan"
    ):

        st.json(plan)


# =====================================================
# 18. HUMAN APPROVAL
# =====================================================

if PLAN_FILE.exists():

    plan = read_json(
        PLAN_FILE
    )

    st.divider()

    st.header("8. Migration Approval")

    if plan["plan_status"] != "READY_FOR_APPROVAL":

        st.error(
            "Migration plan is not ready for approval."
        )

    elif plan["approval"]["status"] == "PENDING":

        approver_name = st.text_input(
            "Approver Name",
            key="approver_name"
        )

        approve_col, reject_col = st.columns(2)

        with approve_col:

            if st.button(
                "Approve Migration",
                type="primary",
                use_container_width=True
            ):

                if not approver_name.strip():

                    st.error(
                        "Please enter approver name."
                    )

                else:

                    plan["approval"]["status"] = "APPROVED"

                    plan["approval"]["approved_by"] = (
                        approver_name.strip()
                    )

                    plan["approval"]["approved_at"] = (
                        datetime.now(timezone.utc).isoformat()
                    )

                    save_json(
                        PLAN_FILE,
                        plan
                    )

                    st.success(
                        "Migration approved successfully!"
                    )

                    st.rerun()

        with reject_col:

            if st.button(
                "Reject Migration",
                use_container_width=True
            ):

                plan["approval"]["status"] = "REJECTED"

                plan["approval"]["approved_by"] = (
                    approver_name.strip() or None
                )

                plan["approval"]["approved_at"] = (
                    datetime.now(timezone.utc).isoformat()
                )

                save_json(
                    PLAN_FILE,
                    plan
                )

                st.warning(
                    "Migration rejected."
                )

                st.rerun()

    elif plan["approval"]["status"] == "APPROVED":

        st.success(
            "Migration approved by "
            + str(plan["approval"]["approved_by"])
        )

    else:

        st.warning(
            "Migration has been rejected."
        )


# =====================================================
# 19. START MIGRATION
# =====================================================

st.divider()

st.header("9. Start Migration")

if PLAN_FILE.exists():

    plan = read_json(
        PLAN_FILE
    )

    approval_status = (
        plan["approval"]["status"]
    )

    execution_status = (
        plan["migration"]["execution_status"]
    )

    migration_ready = (

        connection_verified

        and approval_status == "APPROVED"

        and plan["plan_status"] == "READY_FOR_APPROVAL"

        and execution_status in (
            "NOT_STARTED",
            "DATA_EXPORTED",
            "FILES_UPLOADED"
        )

    )

    if not connection_verified:

        st.warning(
            "Test Databricks connection before migration."
        )

    elif approval_status != "APPROVED":

        st.warning(
            "Migration approval is required."
        )

    elif execution_status == "COMPLETED":

        st.success(
            "This migration is already completed."
        )

    elif execution_status == "VALIDATION_FAILED":

        st.error(
            "Validation previously failed. Review the report "
            "before starting another migration."
        )

    elif migration_ready:

        st.success(
            "Databricks connected and migration approved."
        )

        st.write(
            "**Source:**",
            f'{plan["source"]["database"]}.'
            f'{plan["source"]["table"]}'
        )

        st.write(
            "**Target:**",
            plan["target"]["full_table_name"]
        )

        st.write(
            "**Execution status:**",
            execution_status
        )

        confirm_migration = st.checkbox(
            f"I confirm that {plan['source']['database']}.{plan['source']['table']} "
            f"should be migrated to {plan['target']['full_table_name']}.",
            key=f"confirm_migration_{plan['migration_id']}"
        )

        if st.button(
            "🚀 Start Migration",
            type="primary",
            use_container_width=True,
            disabled=not confirm_migration
        ):

            current_stage = "Initial checks"

            progress = st.progress(0)

            status_message = st.empty()

            try:

                # ----------------------------------
                # A. Verify current approval
                # ----------------------------------

                plan = read_json(
                    PLAN_FILE
                )

                if plan["approval"]["status"] != "APPROVED":

                    raise RuntimeError(
                        "Migration approval is missing."
                    )

                # Reconnect using the configured profile

                from databricks.sdk import WorkspaceClient

                client = WorkspaceClient(
                    profile=plan["target"]["auth_profile"]
                )

                client.current_user.me()

                warehouse_id = get_sql_warehouse_id(
                    client
                )

                target = plan["target"]

                catalog = quote_identifier(
                    target["catalog"]
                )

                schema = quote_identifier(
                    target["schema"]
                )

                table = quote_identifier(
                    target["table"]
                )

                target_name = (
                    f"{catalog}.{schema}.{table}"
                )

                # ----------------------------------
                # B. Check target table
                # ----------------------------------

                current_stage = "Target table check"

                status_message.info(
                    "Checking target table..."
                )

                existence_response = execute_databricks_sql(

                    client,

                    warehouse_id,

                    f"""
                    SHOW TABLES IN {catalog}.{schema}
                    LIKE '{target["table"]}'
                    """

                )

                existing_rows = get_result_rows(
                    existence_response
                )

                target_exists = any(

                    len(row) >= 2

                    and str(row[1]).lower()
                    == target["table"].lower()

                    for row in existing_rows

                )

                if target_exists:

                    raise RuntimeError(
                        f"Target table {target['full_table_name']} "
                        "already exists. Migration stopped to "
                        "avoid overwriting existing data. "
                        "Choose a different target table name."
                    )

                progress.progress(10)

                # ----------------------------------
                # C. Export Hive data
                # ----------------------------------

                if execution_status == "NOT_STARTED":

                    current_stage = "Parquet export"

                    status_message.info(
                        "Step 1/4: Exporting Hive table..."
                    )

                    with st.spinner(
                        "Exporting Hive data to Parquet..."
                    ):

                        run_local_script(
                            "export_data.py"
                        )

                    plan = read_json(
                        PLAN_FILE
                    )

                    if (
                        plan["migration"]["execution_status"]
                        != "DATA_EXPORTED"
                    ):

                        raise RuntimeError(
                            "Export status was not updated correctly."
                        )

                else:

                    st.info(
                        "Using the previously exported Parquet data."
                    )

                progress.progress(35)

                # ----------------------------------
                # D. Upload Parquet files
                # ----------------------------------

                if (
                    plan["migration"]["execution_status"]
                    == "DATA_EXPORTED"
                ):

                    current_stage = "Volume upload"

                    status_message.info(
                        "Step 2/4: Uploading Parquet files..."
                    )

                    with st.spinner(
                        "Uploading to Unity Catalog Volume..."
                    ):

                        run_local_script(
                            "upload_to_volume.py"
                        )

                    plan = read_json(
                        PLAN_FILE
                    )

                    if (
                        plan["migration"]["execution_status"]
                        != "FILES_UPLOADED"
                    ):

                        raise RuntimeError(
                            "Upload status was not updated correctly."
                        )

                progress.progress(60)

                # ----------------------------------
                # E. Validate uploaded destination
                # ----------------------------------

                upload_details = (
                    plan["migration"]["upload_details"]
                )

                uploaded_path = (
                    upload_details["destination_path"]
                )

                volume_root = (
                    f'/Volumes/{target["catalog"]}/'
                    f'{target["schema"]}/'
                    f'{target["volume"]}/'
                )

                if not uploaded_path.startswith(
                    volume_root
                ):

                    raise RuntimeError(
                        "Uploaded path does not belong "
                        "to the configured Volume."
                    )

                if upload_details["upload_status"] != "SUCCESS":

                    raise RuntimeError(
                        "Volume upload was not successful."
                    )

                # ----------------------------------
                # F. Create managed Delta table
                # ----------------------------------

                current_stage = "Unity Catalog table creation"

                status_message.info(
                    "Step 3/4: Creating Unity Catalog managed table..."
                )

                uploaded_path_sql = (
                    uploaded_path.replace("'", "''")
                )

                # Read original Hive metadata
                inventory = read_json(INVENTORY_FILE)

                source_columns = inventory["columns"]

                # Build schema using original Hive data types
                schema_ddl = ", ".join(
                    f"`{column['column_name']}` "
                    f"{column['data_type']}"
                    for column in source_columns
                )

                schema_ddl_sql = schema_ddl.replace("'", "''")

                # Create managed Delta table with source schema
                create_table_sql = f"""
                    CREATE TABLE {target_name}
                    USING DELTA
                    AS
                    SELECT *
                    FROM read_files(
                        '{uploaded_path_sql}',
                        format => 'parquet',
                        schema => '{schema_ddl_sql}',
                        schemaEvolutionMode => 'none'
                    )
                """

                with st.spinner(
                    "Creating managed Delta table..."
                ):

                    execute_databricks_sql(
                        client,
                        warehouse_id,
                        create_table_sql
                    )

                st.success(
                    "Unity Catalog managed Delta table created!"
                )

                progress.progress(80)

                # ----------------------------------
                # G. Validate migrated data
                # ----------------------------------

                current_stage = "Migration validation"

                status_message.info(
                    "Step 4/4: Validating source and target..."
                )

                inventory = read_json(
                    INVENTORY_FILE
                )

                # Use actual source count from export
                export_details = (
                    plan["migration"]["export_details"]
                )

                source_count = int(
                    export_details["exported_row_count"]
                )

                # Get target row count

                count_response = execute_databricks_sql(

                    client,

                    warehouse_id,

                    f"""
                    SELECT COUNT(*)
                    FROM {target_name}
                    """

                )

                target_count = int(
                    get_result_rows(
                        count_response
                    )[0][0]
                )

                row_count_match = (
                    source_count == target_count
                )

                # Get target schema

                schema_response = execute_databricks_sql(

                    client,

                    warehouse_id,

                    f"""
                    SELECT *
                    FROM {target_name}
                    LIMIT 0
                    """

                )

                if schema_response.manifest is None:

                    raise RuntimeError(
                        "Unable to retrieve target schema."
                    )

                target_columns = []

                for column in (
                    schema_response.manifest.schema.columns
                ):

                    target_columns.append({

                        "column_name": column.name,

                        "data_type": column.type_text

                    })

                source_columns = inventory["columns"]

                def normalize_type(data_type):

                    return str(
                        data_type
                    ).strip().lower()

                source_schema = [

                    (
                        column["column_name"].lower(),

                        normalize_type(
                            column["data_type"]
                        )

                    )

                    for column in source_columns

                ]

                target_schema = [

                    (
                        column["column_name"].lower(),

                        normalize_type(
                            column["data_type"]
                        )

                    )

                    for column in target_columns

                ]

                schema_match = (
                    source_schema == target_schema
                )

                validation_passed = (
                    row_count_match and schema_match
                )

                validation_status = (
                    "PASSED"
                    if validation_passed
                    else "FAILED"
                )

                # ----------------------------------
                # H. Save migration report
                # ----------------------------------

                report = {

                    "migration_id": (
                        plan["migration_id"]
                    ),

                    "source_table": (
                        f'{inventory["database"]}.'
                        f'{inventory["table"]}'
                    ),

                    "target_table": (
                        target["full_table_name"]
                    ),

                    "source_format": (
                        inventory["file_format"]
                    ),

                    "target_format": "DELTA",

                    "source_row_count": source_count,

                    "target_row_count": target_count,

                    "source_schema": source_columns,

                    "target_schema": target_columns,

                    "checks": {

                        "target_table_exists": True,

                        "row_count_match": row_count_match,

                        "schema_match": schema_match

                    },

                    "validation_status": validation_status,

                    "completed_at": datetime.now(
                        timezone.utc
                    ).isoformat()

                }

                save_json(
                    REPORT_FILE,
                    report
                )

                # ----------------------------------
                # I. Update migration plan status
                # ----------------------------------

                plan = read_json(
                    PLAN_FILE
                )

                plan["migration"]["execution_status"] = (

                    "COMPLETED"
                    if validation_passed
                    else "VALIDATION_FAILED"

                )

                plan["migration"]["validation_status"] = (
                    validation_status
                )

                save_json(
                    PLAN_FILE,
                    plan
                )

                progress.progress(100)

                if validation_passed:

                    st.balloons()

                    status_message.success(
                        "Migration completed and validation passed!"
                    )

                else:

                    status_message.error(
                        "Target table created, but validation failed."
                    )

                # ----------------------------------
                # J. Display migration summary
                # ----------------------------------

                st.subheader(
                    "Migration Summary"
                )

                col1, col2, col3 = st.columns(3)

                col1.metric(
                    "Source Records",
                    source_count
                )

                col2.metric(
                    "Target Records",
                    target_count
                )

                col3.metric(
                    "Validation",
                    validation_status
                )

                st.write(
                    "Source:",
                    report["source_table"]
                )

                st.write(
                    "Target:",
                    report["target_table"]
                )

                st.write(
                    "Report:",
                    str(REPORT_FILE)
                )

                st.json(report)

                if not validation_passed:

                    st.error(
                        "Migration is not marked as completed."
                    )

            except Exception as error:

                st.error(
                    f"Migration failed during {current_stage}: {error}"
                )

                # Save error without changing the last
                # successfully completed execution state.

                try:

                    failed_plan = read_json(
                        PLAN_FILE
                    )

                    failed_plan["migration"]["last_error"] = (
                        str(error)
                    )

                    failed_plan["migration"]["failed_stage"] = (
                        current_stage
                    )

                    save_json(
                        PLAN_FILE,
                        failed_plan
                    )

                except Exception:

                    pass

                st.warning(
                    "Previous migration state has been preserved. "
                    "Review the error before retrying. "
                    "Do not overwrite an existing target table."
                )


# =====================================================
# 20. DISPLAY MIGRATION REPORT
# =====================================================

if REPORT_FILE.exists():

    st.divider()

    st.header("10. Migration Report")

    report = read_json(
        REPORT_FILE
    )

    if report["validation_status"] == "PASSED":

        st.success(
            "Migration validation passed."
        )

    else:

        st.error(
            "Migration validation failed."
        )

    st.json(report)


# =====================================================
# 21. AI ASSISTANT
# =====================================================

st.divider()

st.header("11. AI Migration Assistant")

st.info(
    "The current workflow uses deterministic Python rules. "
    "LLM-based migration planning, explanations and "
    "error troubleshooting will be integrated separately."
)

st.caption(
    "Hive to Unity Catalog Migration Agent | POC V1"
)
