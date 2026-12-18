"""A mypy check. Unused suppressions indicate a regression in the SDK."""

from proofline import ExportPage, models

valid = models.RunNowRequest(mode=models.RunNowMode.FULL)
mode = models.RunNowRequest(mode="TYPO")  # type: ignore[arg-type]
upload = models.CoverageUploadRequest(reports=[])  # type: ignore[call-arg]
change = models.NotificationChoiceChange(kind="ANSWER_READY", channel="EMAIL")  # type: ignore[call-arg]


def check_page(page: ExportPage) -> None:
    version: int = page.typed_rows()[0].dataset_version
    wrong: str = page.typed_rows()[0].dataset_version  # type: ignore[assignment]
