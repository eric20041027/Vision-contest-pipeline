"""Platform registry. Importing this package registers the built-in platforms."""

from mlverify.submit.platforms.base import (
    PLATFORMS,
    Platform,
    PlatformList,
    PlatformSubmission,
    Runner,
    UploadResult,
    as_platform_list,
    default_runner,
    get_platform,
    merge_warnings,
    redact,
    register_platform,
    with_cli_warnings,
)
from mlverify.submit.platforms.kaggle import KagglePlatform
from mlverify.submit.platforms.manual import ManualPlatform

register_platform(ManualPlatform())
register_platform(KagglePlatform())

__all__ = [
    "PLATFORMS",
    "KagglePlatform",
    "ManualPlatform",
    "Platform",
    "PlatformList",
    "PlatformSubmission",
    "Runner",
    "UploadResult",
    "as_platform_list",
    "default_runner",
    "get_platform",
    "merge_warnings",
    "redact",
    "register_platform",
    "with_cli_warnings",
]
