from textwrap import dedent

from airflow.sdk import Connection, dag, task
from boilerplate import PREFIXES, classify_report
from common_context import get_cc

## Uses the following connections
# sparql_update_default: sparql-update-connection-secret

cc, _ = get_cc()


retry_classes = ["HTTP_400_BAD_REQUEST", "STORAGE_FULL", "POD_OOM", "POD_ERROR"]

failures_query = dedent("""
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX dalajobs: <https://d-nb.info/standards/vocab/datalakejobs#>
PREFIX wal: <https://d-nb.info/standards/elementset/wal#>
PREFIX jobstatus: <https://d-nb.info/standards/vocab/jobstatus#>

SELECT ?job ?report WHERE {

  ?job a wal:Job ;
    wal:jobStatus jobstatus:failed;
    wal:report ?report .

} LIMIT 100
""")


@dag(
    schedule=None,  # "@once"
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
