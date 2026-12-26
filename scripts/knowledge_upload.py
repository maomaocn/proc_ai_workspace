"""Batch upload and indexing completion checks for the local import scripts."""

import time


def queue_document(call, collection_id, filename, content):
    receipt = call(
        "POST",
        "/knowledge/documents/batch",
        data={"collection_id": collection_id},
        files=[("files", (filename, content, "text/markdown"))],
    )
    item = receipt["items"][0]
    if receipt["accepted"] != 1:
        raise RuntimeError(f"Upload failed for {filename}: {item.get('error_code')} {item.get('message')}")
    return item["document"]


def wait_for_index(call, document, *, timeout=1800):
    deadline = time.monotonic() + timeout
    endpoint = f"/knowledge/documents/{document['id']}"
    while document["status"] in {"PENDING", "INDEXING"} and time.monotonic() < deadline:
        time.sleep(1)
        document = call("GET", endpoint)
    if document["status"] != "READY":
        raise RuntimeError(
            f"Document not indexed: {document['filename']} "
            f"({document['status']}, {document.get('error_code') or 'no error code'})"
        )
    return document
