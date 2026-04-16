"""Property-based tests for the file classifier.

Feature: ec2-rclone-migration
"""

import sys
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

hypothesis = pytest.importorskip("hypothesis")

from hypothesis import given, settings, assume
from hypothesis import strategies as st

from classifier import Classification, Pass2Result, classify_pass1, classify_file
from patterns import IMAGE_EXTENSIONS


# ---------------------------------------------------------------------------
# Strategies
# ---------------------------------------------------------------------------

# Random file extensions — mix of image and non-image
_all_extensions = sorted(IMAGE_EXTENSIONS) + [
    ".txt", ".csv", ".xlsx", ".mp4", ".zip", ".py", ".html", ".json", ".md",
]

_file_extension = st.sampled_from(_all_extensions)

# Random path segments (printable, no null bytes)
_path_segment = st.text(
    alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\x00"),
    min_size=1,
    max_size=30,
)

_file_path = st.builds(
    lambda parts, ext: "/".join(parts) + ext,
    parts=st.lists(_path_segment, min_size=1, max_size=4),
    ext=_file_extension,
)

# Strategy for Pass2Result values (used to mock Pass 2 outcomes)
_pass2_result = st.sampled_from([Pass2Result.DOCUMENT, Pass2Result.PHOTO, Pass2Result.UNCERTAIN])
_pass2_char_count = st.integers(min_value=0, max_value=500)

# Strategy for Pass3 (Gemini) outcomes
_pass3_result = st.sampled_from([Classification.DOCUMENT, Classification.PHOTO])


# ---------------------------------------------------------------------------
# Property 1: Classifier completeness
# ---------------------------------------------------------------------------


@settings(max_examples=100)
@given(filepath=_file_path)
def test_classify_pass1_completeness(filepath: str) -> None:
    """**Validates: Requirements 4.1**

    Feature: ec2-rclone-migration, Property 1: Classifier completeness

    Sub-property: For any file path, classify_pass1() SHALL return exactly one
    of Classification.DOCUMENT or None (advance to Pass 2). It must never raise
    an exception or return any other value.
    """
    result = classify_pass1(filepath)
    assert result in {Classification.DOCUMENT, None}, (
        f"classify_pass1({filepath!r}) returned {result!r}, "
        f"expected Classification.DOCUMENT or None"
    )


@settings(max_examples=100)
@given(
    filepath=_file_path,
    p2_result=_pass2_result,
    p2_chars=_pass2_char_count,
    p3_result=_pass3_result,
)
def test_classify_file_completeness(
    filepath: str,
    p2_result: Pass2Result,
    p2_chars: int,
    p3_result: Classification,
) -> None:
    """**Validates: Requirements 4.1**

    Feature: ec2-rclone-migration, Property 1: Classifier completeness

    For any file with a valid path and extension, the full classify_file()
    pipeline SHALL return exactly one of Classification.DOCUMENT or
    Classification.PHOTO — never an error, empty result, or other value.

    Pass 2 and Pass 3 are mocked to isolate the pipeline routing logic.
    """
    mock_local_path = MagicMock(spec=Path)
    mock_gemini = MagicMock()

    with patch("classifier.classify_pass2", return_value=(p2_result, p2_chars)), \
         patch("classifier.classify_pass3", return_value=p3_result):
        classification, pass_name, ocr_chars = classify_file(
            filepath, mock_local_path, mock_gemini
        )

    assert isinstance(classification, Classification), (
        f"classify_file({filepath!r}) returned type {type(classification)}, "
        f"expected Classification enum"
    )
    assert classification in {Classification.DOCUMENT, Classification.PHOTO}, (
        f"classify_file({filepath!r}) returned {classification!r}, "
        f"expected Classification.DOCUMENT or Classification.PHOTO"
    )
    assert pass_name in {"pass1", "pass2", "pass3"}, (
        f"classify_file({filepath!r}) returned pass_name={pass_name!r}, "
        f"expected 'pass1', 'pass2', or 'pass3'"
    )
