import pytest

from src.agent import assemble as asm
from src.agent import orchestrator as orch
from src.agent.playbooks import hypotheses_from, load_playbooks, select_playbooks

FAILURE_CLASS_CASES = [
    ("data_pipeline", "pipeline_failure", "Airflow DAG task failed and downstream partition stale"),
    ("schema_or_contract_change", "schema_change", "Schema evolution renamed column user_account_id causing contract mismatch"),
    ("sql_or_transformation", "sql_error", "BigQuery SQL transformation syntax error in join query"),
    ("gcp_service", "gcp_service", "BigQuery quota exceeded bytes billed limit on GCP project"),
    ("auth_permissions_connectivity", "permissions", "HTTP 403 PermissionDenied for service account IAM role on bucket"),
    ("infrastructure_or_config_change", "infra_config", "Terraform config change modified worker memory limit and env var"),
    ("api_failure_or_rate_limit", "api_dependency", "Upstream partner REST API returning HTTP 429 rate limit and 503"),
    ("data_quality_or_source_data", "data_quality", "Malformed poison message and null values in source CSV feed"),
    ("framework_or_application_code", "app_code_defect", "Python AttributeError exception in Django application view"),
]


@pytest.mark.parametrize("domain,expected_playbook,signal", FAILURE_CLASS_CASES)
def test_all_nine_failure_classes_select_playbook_and_map_domain(domain, expected_playbook, signal):
    books = load_playbooks()
    assert expected_playbook in books
    chosen = select_playbooks(signal)
    ids = [p["id"] for p in chosen]
    assert expected_playbook in ids
    assert "generic" in ids
    hyps = hypotheses_from(chosen)
    assert len(hyps) >= 2
    assert asm.map_domain(domain) == domain


def test_unseen_incident_falls_back_to_generic_playbook():
    chosen = select_playbooks("quantum flux capacitor anomaly in unknown subsystem xyz123")
    ids = [p["id"] for p in chosen]
    assert "generic" in ids
    assert asm.map_domain("totally_novel_category") == "other_unclassified"


def test_refine_first_affected_component_updates_when_grounded():
    state = orch.State("bundle", "sig")
    state.triage = {"first_affected_component": "inventory_sync"}
    state.evidence = {"E1": {"excerpt": "extract_orders cron updated in schedules.yaml"}}
    orch._refine_first_affected_component(state, {"first_affected_component": "extract_orders"})
    assert state.triage["first_affected_component"] == "extract_orders"
    assert state.triage["initial_triage_component"] == "inventory_sync"
