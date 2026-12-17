from airflow.providers.cncf.kubernetes.secret import Secret
from airflow.sdk import dag, task, task_group
from boilerplate import get_jobs, job_done, job_failed_callback, job_finish_callback
from boilerplate import index_job_asset as job_asset
from common_context import get_cc

cc, cc_source = get_cc()

## Uses the following connections
# s3_default: s3-connection-secret
# cdx_default: cdx-connection-secret

secret_cdx_default = Secret(
    "env", "SECRET_CDX_DEFAULT", "cdx-connection-secret", "value"
)
secret_s3_default = Secret("env", "SECRET_S3_DEFAULT", "s3-connection-secret", "value")

warc_collection = "warcs"

JOB_IRI_LOCAL_PART = "IndexJob"
JOB_TYPE_QNAME = "dalajobs:" + JOB_IRI_LOCAL_PART


@dag(
    schedule=job_asset,  # "@once"
    description="A dag to index WARC files for the CDX index",
    tags=["wa", "job", "cdx"],
    max_active_runs=1,
)
def job_index():

    @task_group(group_id="index_workflow")
    def index_workflow(job: dict):
        """Task group for a single IndexJob"""

        @task.kubernetes(
            image="ghcr.io/deutsche-nationalbibliothek/cdxj-indexer:feature-oci-image-s3fs",
            secrets=[secret_s3_default, secret_cdx_default],
            env_vars={
                "WARC_COLLECTION": warc_collection,
            },
            do_xcom_push=True,
            on_failure_callback=job_failed_callback,
            on_success_callback=job_finish_callback,
            pod_template_dict={
                "spec": {
                    "containers": [
                        {
                            "name": "base",
                            "resources": {
                                "limits": {"cpu": "100m", "memory": "512Mi"},
                                "requests": {"cpu": "100m", "memory": "128Mi"},
                            },
                        },
                    ]
                }
            },
        )
        def index(cc_source: str, job: dict):
            import os
            from io import StringIO

            import requests
            from cdxj_indexer import CDXJIndexer
            from s3fs import S3FileSystem

            exec_locals = {}
            exec(cc_source, locals=exec_locals)  # noqa: S102
            cc = exec_locals["common_context"]

            cdx_conn = cc.Connection.from_json(
                value=os.getenv("SECRET_CDX_DEFAULT"),
                conn_id="cdx_default",
            )
            s3_conn = cc.Connection.from_json(
                value=os.getenv("SECRET_S3_DEFAULT"), conn_id="s3_default"
            )

            cdx_url, _ = cc.http_connection(cdx_conn)
            collection = os.environ.get("WARC_COLLECTION")
            cdx_endpoint = f"{cdx_url}/{collection}"

            cc.set_boto_env(s3_conn, os.environ)
            s3 = S3FileSystem()

            print(
                f"I will now read the file {job['source_file']} (bucket: {job['source_bucket']}, filename: {job['source_filename']}), index it and push the cdx record to outbackcdx. ({job['job_iri']})."
            )

            path_in_s3fs = f"s3://{job['source_bucket']}/{job['source_filename']}"

            cdx_stream = StringIO()

            try:
                with s3.open(path_in_s3fs, "rb") as source_file:
                    CDXJIndexer(None, None).process_one(
                        input_=source_file,
                        output=cdx_stream,
                        filename=job["source_filename"],
                    )
                    print(cdx_stream.getvalue())
                    response = requests.post(cdx_endpoint, data=cdx_stream.getvalue())
                    response.raise_for_status()

                    print(
                        f"Successfully uploaded CDX data for {job['source_filename']} ({job['job_iri']})"
                    )
            except Exception as e:  # noqa: BLE001, we want to report any exception
                return cc.report_exception(e)

            return job

        return job_done(index(cc_source=cc_source, job=job))

    triple_pattern = """
    ?source_file wal:filename ?source_filename ;
        wal:bucket ?source_bucket .
    """

    index_workflow.expand(
        job=get_jobs(
            ["source_file", "source_filename", "source_bucket"],
            JOB_TYPE_QNAME,
            {"wal:file": "?source_file"},
            triple_pattern=triple_pattern,
        )
    )


job_index()
