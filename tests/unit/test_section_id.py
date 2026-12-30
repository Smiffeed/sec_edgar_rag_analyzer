import pytest

from src.storage.section_id import section_id_text


@pytest.mark.parametrize(
    ("section_id", "expected"),
    [
        (("10-K", "1A"), "10-K/1A"),
        (("10-K405", "1A"), "10-K/1A"),
        (("10-Q", "II", "1A"), "10-Q/II/1A"),
    ],
)
def test_section_id_text(section_id, expected):
    assert section_id_text(section_id) == expected


def test_section_id_text_rejects_a_string():
    with pytest.raises(TypeError):
        section_id_text("10-K/1A")
