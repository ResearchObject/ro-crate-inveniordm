import json
import os
from unittest import mock

import pytest

import rocrate_inveniordm.upload.uploader as uploader

TEST_ENV = {
    "INVENIORDM_API_KEY": "test-key",
    "INVENIORDM_BASE_URL": "https://example.org",
}
METADATA = {"metadata": {"title": "Test"}}


@mock.patch.dict(os.environ, {"INVENIORDM_API_KEY": "test-key"})
def test_get_headers():
    input = "application/json"
    expected = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Authorization": "Bearer test-key",
    }

    result = uploader.get_headers(input)

    assert result == expected


@pytest.mark.parametrize(
    "record",
    [
        "123",
        " 123 ",
        "https://zenodo.org/records/123",
        "https://zenodo.org/records/123/",
        "https://zenodo.org/uploads/123",
        "https://zenodo.org/deposit/123",
        "https://zenodo.org/records/123/latest",
    ],
)
def test_parse_record_id__valid(record):
    """Record ids are found in bare ids and in record, upload and deposit URLs."""
    assert uploader.parse_record_id(record) == "123"


@pytest.mark.parametrize("record", ["", "https://zenodo.org/", "a/b"])
def test_parse_record_id__invalid(record):
    """Exits when no record id can be found."""
    with pytest.raises(SystemExit):
        uploader.parse_record_id(record)


def response(status_code, body=None):
    resp = mock.Mock(status_code=status_code, text="")
    resp.json.return_value = body or {}
    return resp


@mock.patch.dict(os.environ, TEST_ENV)
@mock.patch("rocrate_inveniordm.upload.uploader.requests")
def test_update_record__published(requests_mock):
    """A published record gets a new version draft with the new metadata."""
    requests_mock.get.return_value = response(200)
    requests_mock.post.return_value = response(201, {"id": "456"})
    requests_mock.put.return_value = response(200)

    result = uploader.update_record("https://example.org/records/123", METADATA)

    assert result == "456"
    requests_mock.post.assert_called_once_with(
        "https://example.org/api/records/123/versions", headers=mock.ANY
    )
    requests_mock.put.assert_called_once_with(
        "https://example.org/api/records/456/draft",
        data=json.dumps(METADATA),
        headers=mock.ANY,
    )
    requests_mock.delete.assert_not_called()


@mock.patch.dict(os.environ, TEST_ENV)
@mock.patch("rocrate_inveniordm.upload.uploader.requests")
def test_update_record__draft(requests_mock):
    """An unpublished draft is reused: its files are deleted, its metadata replaced."""
    requests_mock.get.side_effect = [
        response(404),
        response(200, {"entries": [{"key": "a.txt"}, {"key": "b.txt"}]}),
    ]
    requests_mock.delete.return_value = response(204)
    requests_mock.put.return_value = response(200)

    result = uploader.update_record("123", METADATA)

    assert result == "123"
    requests_mock.post.assert_not_called()
    assert [c.args[0] for c in requests_mock.delete.call_args_list] == [
        "https://example.org/api/records/123/draft/files/a.txt",
        "https://example.org/api/records/123/draft/files/b.txt",
    ]
    requests_mock.put.assert_called_once_with(
        "https://example.org/api/records/123/draft",
        data=json.dumps(METADATA),
        headers=mock.ANY,
    )


@mock.patch.dict(os.environ, TEST_ENV)
@mock.patch("rocrate_inveniordm.upload.uploader.requests")
def test_update_record__not_found(requests_mock):
    """Exits when the record is neither published nor a draft."""
    requests_mock.get.return_value = response(404)

    with pytest.raises(SystemExit):
        uploader.update_record("123", METADATA)
    requests_mock.put.assert_not_called()


@mock.patch.dict(os.environ, TEST_ENV)
@mock.patch("rocrate_inveniordm.upload.uploader.requests")
def test_update_record__new_version_fails(requests_mock):
    """Exits when the new version cannot be created."""
    requests_mock.get.return_value = response(200)
    requests_mock.post.return_value = response(400)

    with pytest.raises(SystemExit):
        uploader.update_record("123", METADATA)
    requests_mock.put.assert_not_called()


@mock.patch("rocrate_inveniordm.upload.uploader.upload_file")
@mock.patch("rocrate_inveniordm.upload.uploader.start_draft_files_upload")
@mock.patch("rocrate_inveniordm.upload.uploader.create_draft_record")
@mock.patch("rocrate_inveniordm.upload.uploader.update_record", return_value="456")
def test_upload__update(update_mock, create_mock, start_mock, upload_file_mock):
    """With update, files go to the updated record instead of a new one."""
    result = uploader.upload(METADATA, ["a.txt"], update="123")

    assert result == "456"
    update_mock.assert_called_once_with("123", METADATA)
    create_mock.assert_not_called()
    upload_file_mock.assert_called_once_with("456", "a.txt")
