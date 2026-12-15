from textwrap import dedent

from airflow.providers.amazon.aws.hooks.s3 import S3Hook
from airflow.sdk import Connection, dag, task, task_group
from airflow.sdk.exceptions import AirflowSkipException
from boilerplate import (
    classify_report,
    update_file_status,
)
from common_context import get_cc
from requests.exceptions import JSONDecodeError

## Uses the following connections
# sparql_update_default: sparql-update-connection-secret

cc, _ = get_cc()

"""These are error classes from which we can currently not recover. So we can delete the source file."""
not_recover_classes = ["ASCII_ENCODING_ERROR"]

failures_query = dedent("""
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX dalajobs: <https://d-nb.info/standards/vocab/datalakejobs#>
PREFIX wal: <https://d-nb.info/standards/elementset/wal#>
PREFIX jobstatus: <https://d-nb.info/standards/vocab/jobstatus#>
PREFIX filestatus: <https://d-nb.info/standards/vocab/filestatus#>

SELECT ?job ?report ?source_file ?filename WHERE {

  ?job a wal:Job ;
    wal:file ?source_file ;
    wal:jobStatus jobstatus:failed;
    wal:report ?report .

  ?source_file wal:bucket "waingest" ;
    wal:filename ?filename .

  filter not exists { ?source_file wal:fileStatus filestatus:deleted }

} LIMIT 100
""")


@dag(
    schedule=None,  # "@once"
    description="Remove failed files from ingest bucket",
    tags=["wa", "schedule"],
    max_active_runs=1,
)
def maintenance_clean_failed_files():
    """
    Files for which the recompression failed due to an error of the file can be deleted from the waingest bucket.
    """

    @task()  # outlets=[schedule_trigger] <- does not yet exist
    def get_files_to_delete(*, outlet_events):
        sparql_query_conn = Connection.get("sparql_query_default")

        failures_response = cc.sparql_query(sparql_query_conn, failures_query)
        failures_response.raise_for_status()

        try:
            if not failures_response.json()["results"]["bindings"]:
                raise AirflowSkipException

            if failures_response.json()["results"]["bindings"]:
                jobs_to_clean = []
                for binding in failures_response.json()["results"]["bindings"]:
                    report = binding["report"]["value"].strip()
                    error_class = classify_report(report)

                    if error_class in not_recover_classes:
                        jobs_to_clean.append(binding)

            projection = ["source_file", "filename"]

            return [
                {
                    "job_iri": None,
                    **{var: job[var]["value"] for var in projection},
                    "bucket": "waingest",
                }
                for job in jobs_to_clean
            ]

        except JSONDecodeError:
            print("Error")
            print(failures_query)
            print(failures_response.text)

    @task_group(group_id="delete_file_workflow")
    def delete_file_workflow(job: dict):
        """Task group for a single file deletion"""

        @task
        def delete_file(job: dict):
            hook = S3Hook(aws_conn_id="s3_default")
            hook.delete_objects(bucket=job["bucket"], keys=job["filename"])
            return job

        update_file_status(delete_file(job), "filestatus:deleted", cc)

    delete_file_workflow.expand(job=get_files_to_delete())


maintenance_clean_failed_files()
