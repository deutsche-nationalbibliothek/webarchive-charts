"""This file just keeps track of the used vocabulary untill we have a .ttl for that."""

from boilerplate import PREFIXES

(
    PREFIXES
    + """
filestatus:clean rdfs:label "clean" .
filestatus:indexed rdfs:label "indexed" .
filestatus:metadata_extracted rdfs:label "Metadata Extracted" .
filestatus:deleted rdfs:label "A File that is deleted" .
"""
)

(
    PREFIXES
    + """
jobstatus:done rdfs:label "done" .
jobstatus:failed rdfs:label "failed" .
jobstatus:skip rdfs:label "skip" .
"""
)

(
    PREFIXES
    + """
wapplan:oGet
wapplan:scoop
"""
)

(
    PREFIXES
    + """
wal:fileStatus
wal:jobStatus
wal:File
wal:Job
wal:bucket
wal:filename
wal:idn
wal:seed
"""
)

(
    PREFIXES
    + """
dalajobs:RecompressJob rdfs:label "Recompress Job" .
dalajobs:IndexJob rdfs:label "Index Job" .
dalajobs:MetadataExtractJob rdfs:label "Metadata Extract Job" .
dalajobs:ArasPullJob rdfs:label "Aras Pull Job" .
dalajobs:CrawlJob rdfs:label "Crawl Job" .
"""
)

