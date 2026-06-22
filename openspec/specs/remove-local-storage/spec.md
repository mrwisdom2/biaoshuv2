## Requirements

### Requirement: Worker deletes input files after OSS upload
After the Worker successfully uploads the annotated document and JSON result to OSS, it SHALL delete the corresponding local files from `local_storage/input/` and `local_storage/output/`. Deletion failures SHALL be logged as warnings but SHALL NOT affect the task status.

#### Scenario: Successful cleanup after task completion
- **WHEN** a review task completes and the annotated docx and JSON result are successfully uploaded to OSS
- **THEN** the local files `local_storage/input/{document_id}.docx`, `local_storage/output/{task_id}.docx`, and `local_storage/output/{task_id}_result.json` are deleted

#### Scenario: Deletion failure does not affect task status
- **WHEN** the local file deletion fails (e.g., file not found, permission error)
- **THEN** a warning is logged with the file path and error, but the task remains in `completed` status

### Requirement: Upload endpoint deletes local file after OSS upload
The `POST /upload` endpoint SHALL delete the local file from `local_storage/uploads/` after successfully uploading it to OSS. If OSS upload fails, the local file SHALL be retained as a fallback.

#### Scenario: Successful upload and cleanup
- **WHEN** a user uploads a file and the OSS upload succeeds
- **THEN** the local file in `local_storage/uploads/` is deleted

#### Scenario: OSS upload failure retains local file
- **WHEN** a user uploads a file but the OSS upload fails
- **THEN** the local file in `local_storage/uploads/` is retained and a warning is logged

### Requirement: Diagnosis results uploaded to OSS and cleaned up
The diagnosis pipeline SHALL upload the diagnosis JSON report to OSS after writing it to local disk. After successful OSS upload, the local JSON file SHALL be deleted. The OSS key SHALL follow the pattern `review_results/{task_id}_diagnosis.json`, consistent with the existing review result naming convention (`review_results/{task_id}_annotated.docx`, `review_results/{task_id}_result.json`).

#### Scenario: Diagnosis report uploaded to OSS
- **WHEN** a diagnosis task completes and generates a JSON report
- **THEN** the report is uploaded to OSS with key `review_results/{task_id}_diagnosis.json` and the local file is deleted

#### Scenario: Diagnosis OSS upload failure retains local file
- **WHEN** the diagnosis OSS upload fails
- **THEN** the local JSON file is retained and a warning is logged

### Requirement: Annotator keeps current disk-write mode
The annotation engine SHALL continue to write the annotated document to local disk (`local_storage/output/`) using its current implementation (temp directory + lxml injection + zipfile assembly). No in-memory refactoring is required.

#### Scenario: Annotator writes to local disk as before
- **WHEN** the annotation engine processes a document with risk items
- **THEN** the annotated docx is written to `local_storage/output/{task_id}.docx` using the existing temp directory + zipfile approach
