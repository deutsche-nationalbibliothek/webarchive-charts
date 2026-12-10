from textwrap import dedent

from airflow.providers.amazon.aws.hooks.s3 import S3Hook
from airflow.providers.cncf.kubernetes.secret import Secret
from airflow.sdk import Connection, dag, task, task_group
from airflow.sdk.exceptions import AirflowSkipException
from boilerplate import (
    PROV_BASE_IRI,
    update_file_status,
)
from boilerplate import titleextract_job_asset as job_asset
from common_context import get_cc
from requests.exceptions import JSONDecodeError

cc, cc_source = get_cc()

## Uses the following connections
# sparql_update_default: sparql-update-connection-secret
# s3_default: s3-connection-secret

# Define secrets - reference k8s secrets by connection ID label
secret_sparql_update_default = Secret(
    "env", "SECRET_SPARQL_UPDATE_DEFAULT", "sparql-update-connection-secret", "value"
)
secret_s3_default = Secret("env", "SECRET_S3_DEFAULT", "s3-connection-secret", "value")

PROV_IRI = f"<{PROV_BASE_IRI}title-extract-warc:v1>"

JOB_IRI_LOCAL_PART = "TitledataExtractJob"
JOB_TYPE_QNAME = "dalajobs:" + JOB_IRI_LOCAL_PART


@dag(
    schedule=job_asset,  # "@once"
    description="Remove failed files from ingest bucket",
    tags=["wa", "job"],
    max_active_runs=1,
)
def maintenance_clean_files():
    """
    Files that are successfully recompressed can be deleted from the waingest bucket.
    Files for which the recompression failed due to an error of the file can be deleted from the waingest bucket.
    """

    @task
    def get_files_to_delete():

        sparql_query_conn = Connection.get("sparql_query_default")

        file_query = dedent("""
        PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
        PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
        PREFIX dalajobs: <https://d-nb.info/standards/vocab/datalakejobs#>
        PREFIX wal: <https://d-nb.info/standards/elementset/wal#>
        PREFIX jobstatus: <https://d-nb.info/standards/vocab/jobstatus#>
        PREFIX filestatus: <https://d-nb.info/standards/vocab/filestatus#>
        PREFIX prov: <http://www.w3.org/ns/prov#>

        SELECT ?source_file ?filename WHERE {

            # ?job a wal:Job ;
            #     wal:file ?file ;
            #     wal:report ?report .

            ?file wal:bucket "webarchive" ;
                wal:fileStatus filestatus:clean ;
                prov:wasDerivedFrom ?source_file .

            ?source_file wal:bucket "waingest" ;
                wal:filename ?filename ;

            FILTER NOT EXISTS {
                ?source_file wal:fileStatus filestatus:deleted
            }

        } LIMIT 100
        """)

        print(file_query)
        r = cc.sparql_query(sparql_query_conn, file_query)

        if not r.json()["results"]["bindings"]:
            raise AirflowSkipException

        projection = ["source_file", "filename"]

        try:
            return [
                {
                    "job_iri": None,
                    **{var: job[var]["value"] for var in projection},
                    "bucket": "waingest",
                }
                for job in r.json()["results"]["bindings"]
            ]
        except JSONDecodeError:
            print("Error")
            print(file_query)
            print(r.text)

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

    # dedent("""
    # PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
    # PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
    # PREFIX dalajobs: <https://d-nb.info/standards/vocab/datalakejobs#>
    # PREFIX wal: <https://d-nb.info/standards/elementset/wal#>
    # PREFIX jobstatus: <https://d-nb.info/standards/vocab/jobstatus#>
    # PREFIX filestatus: <https://d-nb.info/standards/vocab/filestatus#>

    # SELECT * WHERE {

    # ?job a wal:Job ;
    #     wal:file ?file ;
    #     wal:jobStatus jobstatus:failed;
    #     wal:report ?report .

    #     FILTER NOT EXISTS {
    #         ?file wal:fileStatus filestatus:deleted
    #     }

    # } LIMIT 100

    # """)


maintenance_clean_files()
