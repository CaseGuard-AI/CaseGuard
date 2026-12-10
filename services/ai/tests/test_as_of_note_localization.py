from datetime import date

from caseguard_ai.research.answer import as_of_note


def test_reviewed_urdu_as_of_note_formats_the_date() -> None:
    assert as_of_note(date(2020, 5, 6), "ur").startswith("2020-05-06 کے مطابق قانون:")


def test_reviewed_roman_urdu_as_of_note_formats_the_date() -> None:
    assert as_of_note(date(2020, 5, 6), "roman_ur").startswith("2020-05-06 ke mutabiq qanoon:")
