from airflow.providers.cncf.kubernetes.secret import Secret
from airflow.sdk import dag, task, task_group
from boilerplate import (
    PROV_BASE_IRI,
    get_jobs,
    job_done,
    job_failed_callback,
    job_finish_callback,
    record_file_outputs,
)
from boilerplate import aras_pull_job_asset as job_asset
from common_context import get_cc

cc, cc_source = get_cc()

## Uses the following connections
# sparql_update_default: sparql-update-connection-secret
# s3_default: s3-connection-secret
# aras_default: aras-connection-secret

JOB_IRI_LOCAL_PART = "ArasPullJob"

PROV_IRI = f"<{PROV_BASE_IRI}oGet>"
JOB_TYPE_QNAME = "dalajobs:" + JOB_IRI_LOCAL_PART

# Define secrets - reference k8s secrets by connection ID label
secret_aras_default = Secret(
    "env", "SECRET_ARAS_DEFAULT", "aras-connection-secret", "value"
)
secret_s3_default = Secret("env", "SECRET_S3_DEFAULT", "s3-connection-secret", "value")

target_bucket_name = "waingest"
aras_repo = "warc"


@dag(
    schedule=job_asset,  # "@once"
    description="Job to pull WARC files from the Aras interface",
    tags=["wa", "job", "ingest"],
    max_active_runs=1,
)
def job_aras_pull():

    @task_group(group_id="aras_pull_job_workflow")
    def aras_pull_job_workflow(job: dict):
        """Task group for a single ArasPullJob"""

        @task.kubernetes(
            image="ghcr.io/deutsche-nationalbibliothek/aras-py:main-s3",
            secrets=[secret_aras_default, secret_s3_default],
            env_vars={
                "TARGET_BUCKET_NAME": target_bucket_name,
                "ARAS_REPO": aras_repo,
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
                                "requests": {"cpu": "100m", "memory": "512Mi"},
                            },
                        },
                        # The xcom-sidecar resources are retrieved via sidecar_container_resources=self.hook.get_xcom_sidecar_container_resources()
                        # https://github.com/apache/airflow/blob/1b246e8c1eb9b077b180df5b8f0fd7b10e83b0ab/providers/cncf/kubernetes/src/airflow/providers/cncf/kubernetes/operators/pod.py#L1665
                        #  {
                        #     "name": "airflow-xcom-sidecar",
                        #     "resources": {
                        #         "limits": {"cpu": "50m", "memory": "128Mi"},
                        #         "requests": {"cpu": "50m", "memory": "128Mi"},
                        #     },
                        # },
                    ]
                }
            },
        )
        def aras_download(cc_source: str, job: dict):
            import os
            from shutil import copyfileobj

            from aras_py.run import get_stream
            from s3fs import S3FileSystem

            exec_locals = {}
            exec(cc_source, locals=exec_locals)  # noqa: S102
            cc = exec_locals["common_context"]

            aras_conn = cc.Connection.from_json(
                value=os.getenv("SECRET_ARAS_DEFAULT"),
                conn_id="aras_default",
            )
            s3_conn = cc.Connection.from_json(
                value=os.getenv("SECRET_S3_DEFAULT"), conn_id="s3_default"
            )

            aras_rest_base, _ = cc.http_connection(aras_conn)
            cc.set_boto_env(s3_conn, os.environ)

            target_bucket_name = os.environ["TARGET_BUCKET_NAME"]
            aras_repo = os.environ["ARAS_REPO"]

            print(
                f"I will now create the bucke for {job['idn']}: {target_bucket_name}. ({job['job_iri']})"
            )

            s3 = S3FileSystem(
                client_kwargs={
                    "region_name": os.environ.get("AWS_REGION")
                    or os.environ.get("AWS_DEFAULT_REGION")
                }
            )

            try:
                s3.mkdir(target_bucket_name, create_parents=True)
            except FileExistsError:
                pass

            print(
                f"I will now download the files for {job['idn']} and upload them to the s3 bucket {target_bucket_name}. ({job['job_iri']})."
            )
            print(
                f'aras_rest_base: "{aras_rest_base}", aras_repo: "{aras_repo}". ({job["job_iri"]}).'
            )

            try:
                stream_iter = get_stream(aras_rest_base, aras_repo, job["idn"])

                job["files"] = []

                for file_name, stream, metadata in stream_iter:
                    print(
                        f"download idn: {job['idn']}, metadata: {metadata!s} to {file_name}"
                    )
                    with (
                        s3.open(f"{target_bucket_name}/{file_name}", "wb") as target_io,
                        stream() as source_io,
                    ):
                        copyfileobj(source_io, target_io)
                    job["files"] += [
                        {"filename": file_name, "bucket": target_bucket_name}
                    ]

                print(s3.info(target_bucket_name))
                print(s3.ls(target_bucket_name))
            except Exception as e:  # noqa: BLE001, we want to report any exception
                return cc.report_exception(e)

            return job

        # Define the workflow within the task group
        return job_done(
            record_file_outputs(
                aras_download(cc_source=cc_source, job=job), PROV_IRI, cc
            )
        )

    aras_pull_job_workflow.expand(
        job=get_jobs(["idn"], JOB_TYPE_QNAME, {"wal:idn": "?idn"})
    )
    # job_done.expand(job=job_execution.expand(job=get_jobs("?idn", "wal:ArasPullJob", {"wal:idn": "?idn"})))


job_aras_pull()
