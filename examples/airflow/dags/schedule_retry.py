from textwrap import dedent

from airflow.sdk import AssetAlias, Connection, dag, task
from boilerplate import (
    PREFIXES,
    index_job_asset,
    job_creator_asset,
    metadataextract_job_asset,
    recompress_job_asset,
    titlebasicwash_job_asset,
    titleextract_job_asset,
)
from common_context import get_cc

## Uses the following connections
# sparql_update_default: sparql-update-connection-secret

cc, _ = get_cc()


# Classify errors based on patterns in the report
def classify_report(report):
    """Classify failure reasons into categories."""
    # ASCII encoding errors (German Umlaut issues)
    if "ascii" in report.lower() and "codec" in report:
        return "ASCII_ENCODING_ERROR"
    # HTTP 400 errors (CDX service issues)
    elif "400" in report and "Bad Request" in report:
        return "HTTP_400_BAD_REQUEST"
    # Storage full (disk space issues)
    elif "No space left on device" in report or "InsufficientStorage" in report:
        return "STORAGE_FULL"
    # Pod error (OOMKilled reason from Kubernetes)
    elif "terminated with reason" in report and "OOMKilled" in report:
        return "POD_OOM"
    # Pod error (Error reason from Kubernetes)
    elif "terminated with reason" in report and "Error" in report:
        return "POD_ERROR"
    # File not found / path errors
    elif "Exception: webarchive" in report:
        return "FILE_NOT_FOUND"
    # General error (fallback)
    elif "Error" in report or "error" in report.lower():
        return "GENERAL_ERROR"
    else:
        return "UNKNOWN"


retry_classes = ["HTTP_400_BAD_REQUEST", "STORAGE_FULL", "POD_OOM", "POD_ERROR"]

failures_query = dedent("""
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX dalajobs: <https://d-nb.info/standards/vocab/datalakejobs#>
PREFIX wal: <https://d-nb.info/standards/elementset/wal#>
PREFIX jobstatus: <https://d-nb.info/standards/vocab/jobstatus#>

SELECT ?job ?report WHERE {

  ?job a wal:Job ;
    wal:file ?file ;
    wal:jobStatus jobstatus:failed;
    wal:report ?report .

} LIMIT 100
""")


@dag(
    schedule=job_creator_asset,  # "@once"
    description="Retry jobs, by unsetting the status for failed jobs",
    tags=["wa", "schedule"],
    max_active_runs=1,
)
def schedule_retry():

    @task()  # outlets=[schedule_trigger] <- does not yet exist
    def retry_jobs(*, outlet_events):
        sparql_query_conn = Connection.get("sparql_query_default")
        sparql_update_conn = Connection.get("sparql_update_default")

        failures_response = cc.sparql_query(sparql_query_conn, failures_query)
        failures_response.raise_for_status()

        if failures_response.json()["results"]["bindings"]:
            values = ""

            for binding in failures_response.json()["results"]["bindings"]:
                report = binding["report"]["value"].strip()
                job = binding["job"]["value"]
                error_class = classify_report(report)

                if error_class in retry_classes:
                    values += dedent(f"""
                        (  <{job}> )
                    """)

            delete = dedent("""
            {
                GRAPH wag:jobs {
                    ?job wal:jobStatus jobstatus:failed ;
                        wal:report ?report .
                }
            }
            """)

            values_clause = "VALUES (?job) { " + values + " }"

            update = PREFIXES + f"DELETE {delete} WHERE {{ {values_clause} }}"

            print(update)

            update_response = cc.sparql_update(sparql_update_conn, update)
            update_response.raise_for_status()

    retry_jobs()


schedule_retry()
