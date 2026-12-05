from app.schemas.hh import HHVacancyItem
from tests.factories import hh_item


def test_salary_range_is_preferred_over_deprecated_salary():
    item = HHVacancyItem.model_validate(
        hh_item(
            salary_range={"from": 200000, "to": 300000, "currency": "RUR", "gross": False},
            salary={"from": 1, "to": 2, "currency": "USD"},
        )
    )
    data = item.to_vacancy_data()
    assert (data["salary_from"], data["salary_to"], data["salary_currency"]) == (200000, 300000, "RUR")


def test_falls_back_to_salary_when_no_salary_range():
    item = HHVacancyItem.model_validate(hh_item(salary={"from": 150000, "to": None, "currency": "RUR"}))
    data = item.to_vacancy_data()
    assert data["salary_from"] == 150000
    assert data["salary_to"] is None


def test_no_salary_at_all():
    data = HHVacancyItem.model_validate(hh_item()).to_vacancy_data()
    assert data["salary_from"] is None and data["salary_to"] is None and data["salary_currency"] is None


def test_maps_fields_and_handles_missing_employer():
    raw = hh_item("42")
    raw["employer"] = None
    data = HHVacancyItem.model_validate(raw).to_vacancy_data()
    assert data["hh_id"] == "42"
    assert data["title"] == "Python Developer 42"
    assert data["url"] == "https://hh.ru/vacancy/42"
    assert data["company"] == "Не указана"
    assert data["published_at"].year == 2026


def test_long_title_is_truncated_to_column_size():
    raw = hh_item()
    raw["name"] = "x" * 1000
    assert len(HHVacancyItem.model_validate(raw).to_vacancy_data()["title"]) == 255
