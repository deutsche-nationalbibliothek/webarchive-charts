from datetime import timedelta

from airflow.sdk import AssetAlias, dag, task
from airflow.timetables.trigger import DeltaTriggerTimetable
from boilerplate import (
    aras_pull_job_asset,
    get_jobs,
    index_job_asset,
    metadataextract_job_asset,
    recompress_job_asset,
    titlebasicwash_job_asset,
    titleextract_job_asset,
)
from common_context import get_cc

## Uses the following connections
# sparql_update_default: sparql-update-connection-secret

cc, _ = get_cc()


job_triggers = {
    aras_pull_job_asset: "dalajobs:ArasPullJob",
    recompress_job_asset: "dalajobs:RecompressJob",
    titleextract_job_asset: "dalajobs:TitledataExtractJob",
    metadataextract_job_asset: "dalajobs:MetadataExtractJob",
    titlebasicwash_job_asset: "dalajobs:TitledataBasicWashJob",
    index_job_asset: "dalajobs:IndexJob",
}


job_assetalias = AssetAlias("job-alias")


@dag(
    schedule=DeltaTriggerTimetable(timedelta(minutes=3)),  # "@once"
    description="Creates jobs",
    tags=["wa", "schedule"],
    max_active_runs=1,
)
def schedule_trigger():

    @task(outlets=[job_assetalias])
    def query_jobs(*, outlet_events):
        for job_asset, type_qname in job_triggers.items():
            jobs = get_jobs(rdf_type=type_qname)

            if jobs:
                print(f"trigger jobs for {type_qname}, i.e. job_asset: {job_asset}")
                outlet_events[job_assetalias].add(job_asset)

    query_jobs()


schedule_trigger()
