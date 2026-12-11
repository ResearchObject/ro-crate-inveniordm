"""
    Uploads a record to the repository.
    Used by deposit.py.

    :author: Philipp Beer
    :author: Milan Szente
"""

import json
import os
import sys
from urllib.parse import urlparse

import requests
import rocrate_inveniordm.upload.credentials as credentials


def get_headers(content_type: str):
    headers = {
        "Accept": "application/json",
        "Content-Type": content_type,
        "Authorization": f"Bearer {credentials.get_api_key()}",
    }
    return headers


def deposit(metadata, files, publish=False, update: str | None = None):
    """
    Entry point.
    Uploads and publishes a record to the repository.

    :param metadata: The record's DataCite metadata.
    :param files: The record's files.
    :param publish: Whether to publish the record after uploading.
    :param update: Id or URL of an existing record to update instead of creating a
        new record. A published record gets a new version, a draft is overwritten.
    """
    record_id = upload(metadata, files, update)
    if publish:
        publish_record(record_id)
    return record_id


def create_draft_record(metadata):
    """
    Creates a draft record in the repository.
    Exits the program if the request fails.

    :param metadata: The record's metadata.
    :param files: The record's files.
    :returns: The record's id.
    """
    api_url = credentials.get_repository_base_url()
    resp = requests.post(
        f"{api_url}/api/records",
        data=json.dumps(metadata),
        headers=get_headers("application/json"),
    )

    if resp.status_code != 201:
        print(f"Could not create record: {resp.status_code} {resp.text}")
        sys.exit(1)
    return resp.json().get("id")


def parse_record_id(record: str) -> str:
    """
    Extracts the record id from a record id or URL, e.g.
    https://zenodo.org/records/123, https://zenodo.org/uploads/123 or 123.
    Exits the program if no id is found.

    :param record: The record's id or URL.
    :returns: The record's id.
    """
    parts = [p for p in urlparse(record.strip()).path.split("/") if p]
    for i, part in enumerate(parts[:-1]):
        if part in ("records", "uploads", "deposit"):
            return parts[i + 1]
    if len(parts) == 1:
        return parts[0]
    print(f"Could not find a record id in {record}")
    sys.exit(1)


def update_record(record: str, metadata) -> str:
    """
    Prepares an existing record for a new upload: a published record gets a new
    version draft, an unpublished draft is reused after removing its files.
    In both cases the draft's metadata is replaced.
    Exits the program if a request fails.

    :param record: The record's id or URL.
    :param metadata: The record's new metadata.
    :returns: The id of the draft to upload the files to.
    """
    record_id = parse_record_id(record)
    api_url = credentials.get_repository_base_url()
    headers = get_headers("application/json")

    resp = requests.get(f"{api_url}/api/records/{record_id}", headers=headers)
    if resp.status_code == 200:
        resp = requests.post(
            f"{api_url}/api/records/{record_id}/versions", headers=headers
        )
        if resp.status_code != 201:
            print(f"Could not create new version: {resp.status_code} {resp.text}")
            sys.exit(1)
        draft_id = resp.json().get("id")
        print(f"Creating new version {draft_id} of record {record_id}")
    else:
        draft_id = record_id
        delete_draft_files(draft_id)
        print(f"Updating draft record {draft_id}")

    resp = requests.put(
        f"{api_url}/api/records/{draft_id}/draft",
        data=json.dumps(metadata),
        headers=headers,
    )
    if resp.status_code != 200:
        print(f"Could not update record: {resp.status_code} {resp.text}")
        sys.exit(1)
    return draft_id


def delete_draft_files(record_id: str):
    """
    Deletes all files of a draft record.
    Exits the program if a request fails, e.g. if the draft does not exist.

    :param record_id: The draft record's id.
    """
    api_url = credentials.get_repository_base_url()
    headers = get_headers("application/json")
    files_url = f"{api_url}/api/records/{record_id}/draft/files"

    resp = requests.get(files_url, headers=headers)
    if resp.status_code != 200:
        print(f"Could not find record {record_id}: {resp.status_code} {resp.text}")
        sys.exit(1)
    for entry in resp.json().get("entries", []):
        resp = requests.delete(f"{files_url}/{entry['key']}", headers=headers)
        if resp.status_code != 204:
            print(f"Could not delete file: {resp.status_code} {resp.text}")
            sys.exit(1)


def start_draft_files_upload(record_id, files):
    """
    Starts the draft file upload.
    This function does NOT upload any files, but initializes the upload process.
    Exits the program if the request fails.

    :param record_id: The record's id.
    :param files: The files to be uploaded.
    """
    payload = []
    for file in files:
        _, filename = os.path.split(file)
        payload.append({"key": filename})

    api_url = credentials.get_repository_base_url()
    resp = requests.post(
        f"{api_url}/api/records/{record_id}/draft/files",
        data=json.dumps(payload),
        headers=get_headers("application/json"),
    )
    if resp.status_code != 201:
        print(f"Could not initiate file upload: {resp.status_code} {resp.text}")
        sys.exit(1)
    return


def upload_file(record_id, file_path):
    """
    Uploads a file to the record.
    Exits the program if the request fails.

    :param record_id: The record's id.
    :param file_path: The path of the file to upload.
    """
    _, file_name = os.path.split(file_path)
    print(file_name)

    # Upload file content
    api_url = credentials.get_repository_base_url()
    upload_url = f"{api_url}/api/records/{record_id}/draft/files/{file_name}/content"

    with open(file_path, "rb") as f:
        resp = requests.put(
            upload_url,
            data=f,
            headers=get_headers("application/octet-stream"),
        )

    if resp.status_code != 200:
        print(f"Could not upload file content: {resp.status_code} {resp.text}")
        sys.exit(1)

    # Complete draft file upload
    resp = requests.post(
        f"{api_url}/api/records/{record_id}/draft/files/{file_name}/commit",
        headers=get_headers("application/json"),
    )
    if resp.status_code != 200:
        print(f"Could not commit file upload: {resp.status_code} {resp.text}")
        sys.exit(1)


def upload(metadata, files, update: str | None = None):
    """
    Uploads a draft record to the repository.
    Exits the program if the request fails.

    :param metadata: The record's metadata.
    :param files: The record's files.
    :param update: Id or URL of an existing record to update, see deposit().
    :returns: The draft record's id.
    """

    if update:
        record_id = update_record(update, metadata)
    else:
        record_id = create_draft_record(metadata)
    print(f"Preparing to upload {len(files)} files...")
    start_draft_files_upload(record_id, files)

    print(f"Uploading {len(files)} files...")
    for file in files:
        upload_file(record_id, file)

    print(f"All {len(files)} files uploaded.")
    return record_id


def publish_record(record_id):
    """
    Publishes a record.
    Exits the program if the request fails.

    :param record_id: The record's id.
    """
    api_url = credentials.get_repository_base_url()
    resp = requests.post(
        f"{api_url}/api/records/{record_id}/draft/actions/publish",
        headers=get_headers("application/json"),
    )
    if resp.status_code != 202:
        print(f"Could not publish record: {resp.status_code} {resp.text}")
        sys.exit(1)
